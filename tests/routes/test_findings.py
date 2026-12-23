import json
import re
import time
from collections import Counter

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import SessionFactory, organisation_session
from app.models import Role
from app.services.imports import SnapshotFiles
from app.services.snapshots import import_snapshot
from sample_data.generate import TAKEN_ON, TRUTH, as_files, generate
from tests.campaigns import assignments, close, decide_all, launch, move_closing
from tests.conftest import DemoOrganisation, SignInAs
from tests.routes.test_snapshots import add_snapshot

type Key = tuple[str, str, str, str | None]


def add_sample(
    factory: SessionFactory,
    organisation: DemoOrganisation,
    people: int = 320,
    name: str = "Sample",
) -> int:
    files = as_files(generate(people=people))
    with organisation_session(factory, organisation.id) as db:
        return import_snapshot(
            db,
            organisation_id=organisation.id,
            actor_id=None,
            name=name,
            taken_on=TAKEN_ON.isoformat(),
            files=SnapshotFiles(*(files[name].encode() for name in files)),
            dormant_days=90,
        )


def expected_findings() -> set[Key]:
    """The planted problems, as one entry per account, or per grant for rules about grants."""
    expected: set[Key] = set()
    for planted in json.loads(TRUTH.read_text(encoding="utf-8"))["findings"]:
        if planted["grants"]:
            expected |= {(planted["rule"], a, u, e) for a, u, e in planted["grants"]}
        else:
            expected |= {(planted["rule"], a, u, None) for a, u in planted["accounts"]}
    return expected


def test_the_rules_find_every_planted_problem_and_nothing_else(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    # Some of the planted access was revoked earlier, so an earlier campaign has to say so.
    revoked = {key[2:] for key in expected_findings() if key[0] == "REVOKED_STILL_PRESENT"}
    assert len(revoked) == 3
    earlier = add_sample(factory, alpha, name="Earlier")
    campaign_id = launch(factory, alpha, earlier, applications=("Travel",))
    items = assignments(superuser, campaign_id)
    revoked_items = {items[f"{username}: {entitlement}"][0] for username, entitlement in revoked}
    decide_all(factory, alpha, campaign_id, frozenset(revoked_items))
    close(factory, alpha, campaign_id)
    move_closing(superuser, campaign_id, "2026-11-01 12:00+00")

    snapshot_id = add_sample(factory, alpha)
    with superuser.connect() as connection:
        rows = connection.execute(
            text("""
            SELECT f.rule, a.application, a.username, g.entitlement FROM findings f
            JOIN accounts a ON a.id = f.account_id LEFT JOIN grants g ON g.id = f.grant_id
            WHERE f.snapshot_id = :id
            """),
            {"id": snapshot_id},
        ).all()
    found = Counter[Key]((rule, app, user, grant) for rule, app, user, grant in rows)
    assert set(found) == expected_findings()
    assert set(found.values()) == {1}
    assert len(rows) == 37  # 32 planted problems; each of the 5 conflicts has two sides


def test_the_page_groups_and_filters_findings(
    alpha: DemoOrganisation, factory: SessionFactory, signed_in_as: SignInAs
) -> None:
    address = f"/snapshots/{add_sample(factory, alpha)}"
    client = signed_in_as(alpha, Role.AUDITOR)

    def titles(query: str) -> Counter[str]:
        page = client.get(address + query)
        assert page.status_code == 200
        return Counter(re.findall(r'data-label="Finding"><div>.*?<br>(.*?)</div>', page.text, re.S))

    everything = {
        "Leaver with an active account": 6,
        "Privileged access without MFA": 5,
        "Conflicting access": 10,
        "Account without an owner": 5,
        "Unused account": 8,
    }
    assert titles("") == everything
    assert list(titles("")) == list(everything)
    assert titles("?severity=medium") == {"Unused account": 8}
    assert titles("?rule=ORPHAN_ACCOUNT") == {"Account without an owner": 5}
    assert titles("?rule=nope&severity=nope&page=x") == everything
    assert "No findings match" in client.get(f"{address}?severity=medium&rule=PRIV_NO_MFA").text


def test_evidence_is_shown_and_imported_text_is_escaped(
    alpha: DemoOrganisation, factory: SessionFactory, signed_in_as: SignInAs
) -> None:
    with organisation_session(factory, alpha.id) as db:
        snapshot_id = import_snapshot(
            db,
            organisation_id=alpha.id,
            actor_id=None,
            name="Hostile",
            taken_on="2026-12-01",
            files=SnapshotFiles(
                b"employee_id,full_name,email,department,status,manager_employee_id\n"
                b"E1,<i>Mona</i>,m@example.com,Finance,active,\n",
                b"application,username,employee_id,enabled,mfa_enabled,created_on,last_sign_in_on\n"
                b"CRM,mona,E1,true,false,2020-01-01,2026-09-02\n",
                b"application,username,entitlement,privileged\nCRM,mona,<b>Root</b>,true\n",
            ),
            dormant_days=90,
        )
    page = signed_in_as(alpha, Role.ADMIN).get(f"/snapshots/{snapshot_id}").text
    assert "<b>Root" not in page
    assert "<i>Mona" not in page
    assert "<dt>Entitlement:</dt> <dd>&lt;b&gt;Root&lt;/b&gt;</dd>" in page
    assert "<dt>Days unused:</dt> <dd>90</dd>" in page


def test_a_snapshot_without_findings_says_so(
    alpha: DemoOrganisation, alpha_db: Session, signed_in_as: SignInAs, superuser: Engine
) -> None:
    with superuser.begin() as connection:
        snapshot_id = connection.scalar(
            text("""
            INSERT INTO snapshots (organisation_id, name, source, taken_on, imported_at)
            VALUES (:id, 'Empty', 'csv', '2026-12-01', now()) RETURNING id
            """),
            {"id": alpha.id},
        )
    page = signed_in_as(alpha, Role.ADMIN).get(f"/snapshots/{snapshot_id}").text
    assert "No findings in this snapshot." in page


def test_findings_stay_in_their_organisation_and_cannot_change(
    factory: SessionFactory, alpha_db: Session, beta: DemoOrganisation
) -> None:
    add_snapshot(factory, beta, "Beta only")
    assert alpha_db.scalar(text("SELECT count(*) FROM findings")) == 0
    assert alpha_db.scalar(text("SELECT count(*) FROM sod_rules")) == 5
    for statement in ("DELETE FROM findings", "UPDATE findings SET severity = 'medium'"):
        with pytest.raises(DBAPIError, match="append-only"):
            alpha_db.execute(text(statement))
        alpha_db.rollback()


def test_the_page_is_quick_with_five_thousand_grants(
    alpha: DemoOrganisation, factory: SessionFactory, signed_in_as: SignInAs
) -> None:
    address = f"/snapshots/{add_sample(factory, alpha, people=950)}"
    client = signed_in_as(alpha, Role.ADMIN)
    client.get(address)
    start = time.perf_counter()
    assert client.get(address).status_code == 200
    milliseconds = (time.perf_counter() - start) * 1000
    print(f"findings page took {milliseconds:.0f} ms")
    assert milliseconds < 500
