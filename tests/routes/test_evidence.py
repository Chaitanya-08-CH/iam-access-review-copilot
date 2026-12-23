import csv
import hashlib
import io
import json
import zipfile
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.db import SessionFactory, organisation_session
from app.models import Role
from app.services import decisions
from app.services.evidence import write_csv
from tests.campaigns import REASON, add_company, assignments, close, decide_all, launch
from tests.conftest import DemoOrganisation, SignInAs


def read_rows(content: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))


def unpack(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def files_that_differ(files: dict[str, bytes]) -> set[str]:
    """What an auditor does by hand: hash each file and compare it with the manifest."""
    expected = json.loads(files["manifest.json"])["files"]
    assert expected.keys() == files.keys() - {"manifest.json"}
    return {
        name for name, value in expected.items() if hashlib.sha256(files[name]).hexdigest() != value
    }


@dataclass(frozen=True)
class Closed:
    client: TestClient
    address: str


@pytest.fixture
def closed(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine, signed_in_as: SignInAs
) -> Closed:
    """One item is revoked, and one decision was changed on the way."""
    campaign_id = launch(factory, alpha, add_company(factory, alpha))
    omar = assignments(superuser, campaign_id)["omar: Read"][0]
    with organisation_session(factory, alpha.id) as db:
        decisions.save_decision(
            db,
            organisation_id=alpha.id,
            reviewer_id=alpha.user_ids[Role.REVIEWER],
            item_id=omar,
            outcome="keep",
            reason="=HYPERLINK(1) for Zoë",
            used_ai_draft=True,
        )
    decide_all(factory, alpha, campaign_id, frozenset({omar}))
    close(factory, alpha, campaign_id)
    return Closed(signed_in_as(alpha, Role.AUDITOR), f"/campaigns/{campaign_id}")


def test_the_revoke_list_holds_only_final_revokes(closed: Closed) -> None:
    response = closed.client.get(f"{closed.address}/revocations.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"].startswith("attachment;")
    [row] = read_rows(response.content)
    assert row.pop("decided_at").endswith("+00:00")
    assert row == {
        "person": "Omar Oak",
        "employee_id": "E4",
        "application": "CRM",
        "username": "omar",
        "entitlement": "Read",
        "reason": REASON,
        "decided_by": "Alpha reviewer",
    }


def test_the_pack_holds_the_whole_story(closed: Closed) -> None:
    files = unpack(closed.client.get(f"{closed.address}/evidence.zip").content)
    assert files.keys() == {
        "decisions.csv",
        "findings.csv",
        "revocations.csv",
        "audit_events.jsonl",
        "manifest.json",
    }
    rows = read_rows(files["decisions.csv"])
    assert len(rows) == 9  # eight items, one of them decided twice
    assert [
        (row["outcome"], row["reason"], row["used_ai_draft"], row["final"])
        for row in rows
        if row["username"] == "omar"
    ] == [
        ("keep", "'=HYPERLINK(1) for Zoë", "true", "false"),
        ("revoke", REASON, "false", "true"),
    ]
    assert {(row["rule"], row["username"]) for row in read_rows(files["findings.csv"])} == {
        ("LEAVER_ACTIVE", "omar"),
        ("ORPHAN_ACCOUNT", "robot"),
    }
    assert [row["username"] for row in read_rows(files["revocations.csv"])] == ["omar"]


def test_a_changed_file_no_longer_matches_the_manifest(closed: Closed) -> None:
    files = unpack(closed.client.get(f"{closed.address}/evidence.zip").content)
    assert files_that_differ(files) == set()
    files["decisions.csv"] = files["decisions.csv"].replace(b"revoke", b"keep", 1)
    assert files_that_differ(files) == {"decisions.csv"}


def test_the_exported_audit_log_can_be_checked_without_the_app(closed: Closed) -> None:
    files = unpack(closed.client.get(f"{closed.address}/evidence.zip").content)
    previous = "0" * 64
    events = [json.loads(line) for line in files["audit_events.jsonl"].splitlines()]
    for number, event in enumerate(events, start=1):
        event_hash = event.pop("event_hash")
        assert (event["sequence"], event["previous_hash"]) == (number, previous)
        encoded = json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
        assert hashlib.sha256(encoded).hexdigest() == event_hash
        previous = event_hash
    assert events[-1]["action"] == "evidence_exported"
    assert events[-1]["details"] == {"file": "evidence_pack"}
    assert json.loads(files["manifest.json"])["audit_log"] == {
        "events": len(events),
        "final_hash": previous,
        "intact": True,
        "first_problem_at": None,
    }


def test_the_manifest_reports_a_changed_audit_log(closed: Closed, superuser: Engine) -> None:
    with superuser.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(text("UPDATE audit_events SET object_id = '9' WHERE sequence = 2"))
    files = unpack(closed.client.get(f"{closed.address}/evidence.zip").content)
    log = json.loads(files["manifest.json"])["audit_log"]
    assert (log["intact"], log["first_problem_at"]) == (False, 2)


@pytest.mark.parametrize("file", ["revocations.csv", "evidence.zip"])
def test_every_download_is_audited(closed: Closed, superuser: Engine, file: str) -> None:
    assert file in closed.client.get(closed.address).text
    closed.client.get(f"{closed.address}/{file}")
    with superuser.connect() as connection:
        count = connection.scalar(
            text("SELECT count(*) FROM audit_events WHERE action = 'evidence_exported'")
        )
    assert count == 1


@pytest.mark.parametrize("file", ["revocations.csv", "evidence.zip"])
def test_open_and_foreign_campaigns_have_no_downloads(
    alpha: DemoOrganisation,
    beta: DemoOrganisation,
    factory: SessionFactory,
    signed_in_as: SignInAs,
    file: str,
) -> None:
    still_open = launch(factory, alpha, add_company(factory, alpha))
    foreign = launch(factory, beta, add_company(factory, beta))
    decide_all(factory, beta, foreign)
    close(factory, beta, foreign)
    client = signed_in_as(alpha, Role.ADMIN)
    assert client.get(f"/campaigns/{still_open}/{file}").status_code == 409
    assert file not in client.get(f"/campaigns/{still_open}").text
    assert client.get(f"/campaigns/{foreign}/{file}").status_code == 404


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_formulas_become_plain_text(start: str) -> None:
    [row] = read_rows(write_csv(["value"], [[f"{start}1+1"]]))
    assert row["value"] == f"'{start}1+1"


def test_ordinary_values_stay_as_they_are() -> None:
    [row] = read_rows(write_csv(["a", "b", "c", "d"], [['Say "hi", x-1\nthere', None, True, 7]]))
    assert row == {"a": 'Say "hi", x-1\nthere', "b": "", "c": "true", "d": "7"}
