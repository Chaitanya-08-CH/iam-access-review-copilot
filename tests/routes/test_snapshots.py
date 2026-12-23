import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import SessionFactory, organisation_session
from app.models import Role
from app.services.imports import SnapshotFiles
from app.services.snapshots import import_snapshot, list_snapshots
from sample_data.generate import as_files, generate
from tests.conftest import DemoOrganisation, SignInAs, form_token
from tests.unit.test_imports import ACCESS, LOGINS, PEOPLE

GOOD = {"identities": PEOPLE, "accounts": LOGINS, "grants": ACCESS}
FORM = {"name": "December", "taken_on": "2026-12-01"}


def upload(
    client: TestClient, files: dict[str, str] | None = None, **values: str
) -> tuple[int, str]:
    response = client.post(
        "/snapshots/new",
        data={"csrf_token": form_token(client, "/snapshots/new"), **FORM, **values},
        files={
            name: (f"{name}.csv", content, "text/csv")
            for name, content in (GOOD if files is None else files).items()
        },
    )
    return response.status_code, response.headers.get("location", response.text)


def count(superuser: Engine, table: str) -> object:
    with superuser.connect() as connection:
        return connection.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608


@pytest.fixture
def admin(alpha: DemoOrganisation, signed_in_as: SignInAs) -> TestClient:
    return signed_in_as(alpha, Role.ADMIN)


def add_snapshot(factory: SessionFactory, organisation: DemoOrganisation, name: str) -> int:
    with organisation_session(factory, organisation.id) as db:
        return import_snapshot(
            db,
            organisation_id=organisation.id,
            actor_id=organisation.user_ids[Role.ADMIN],
            name=name,
            taken_on="2026-12-01",
            files=SnapshotFiles(PEOPLE.encode(), LOGINS.encode(), ACCESS.encode()),
            dormant_days=90,
        )


def test_an_import_is_saved_listed_and_audited(admin: TestClient, superuser: Engine) -> None:
    assert "There are none yet" in admin.get("/snapshots").text
    status, address = upload(admin)
    assert status == 303
    page = admin.get(address).text
    assert "3, of which 1 match no person" in page
    assert "Accounts with unknown MFA: 1. Accounts with an unknown last sign-in: 1." in page
    assert f'<a href="{address}">December</a>' in admin.get("/snapshots").text
    with superuser.connect() as connection:
        details = connection.scalar(
            text("SELECT details FROM audit_events WHERE action = 'snapshot_imported'")
        )
        owners = connection.execute(
            text("""
            SELECT a.username, i.employee_id, count(g.id) FROM accounts a
            LEFT JOIN identities i ON i.id = a.identity_id
            LEFT JOIN grants g ON g.account_id = a.id GROUP BY 1, 2 ORDER BY 1
            """)
        ).all()
    assert details == {"source": "csv", "identities": 2, "accounts": 3, "grants": 3, "findings": 1}
    assert [tuple(row) for row in owners] == [
        ("lee", "E2", 0),
        ("mona", "E1", 2),
        ("robot", None, 1),
    ]


def test_one_bad_row_means_nothing_is_saved(admin: TestClient, superuser: Engine) -> None:
    bad = GOOD | {"grants": ACCESS.replace("CRM,robot", "<b>CRM</b>,robot")}
    status, page = upload(admin, bad)
    assert status == 422
    assert "Nothing was imported" in page
    assert '<td data-label="Row">4</td>' in page
    assert 'value="December"' in page
    for table in ("snapshots", "identities", "accounts", "grants"):
        assert count(superuser, table) == 0


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"name": " "}, "Enter a name"),
        ({"name": "n" * 101}, "Enter a name"),
        ({"taken_on": ""}, "Enter the day"),
        ({"taken_on": "2999-01-01"}, "Enter the day"),
    ],
)
def test_the_name_and_date_are_checked(
    admin: TestClient, values: dict[str, str], message: str
) -> None:
    status, page = upload(admin, None, **values)
    assert status == 422
    assert message in page


def test_names_are_unique_within_an_organisation_only(
    admin: TestClient, beta: DemoOrganisation, factory: SessionFactory
) -> None:
    add_snapshot(factory, beta, "December")
    assert upload(admin)[0] == 303
    status, page = upload(admin)
    assert status == 422
    assert "already has this name" in page


def test_missing_and_oversized_files_are_explained(admin: TestClient) -> None:
    status, page = upload(admin, {"identities": PEOPLE})
    assert status == 422
    assert "Choose accounts.csv." in page
    assert "Choose grants.csv." in page
    status, page = upload(admin, GOOD | {"grants": "x" * (5 * 1024 * 1024 + 1)})
    assert status == 413
    assert "grants.csv is larger than 5 MB." in page
    status, _ = upload(admin, dict.fromkeys(GOOD, "x" * (6 * 1024 * 1024)))
    assert status == 413


def test_a_browser_form_without_files_is_explained(admin: TestClient) -> None:
    token = form_token(admin, "/snapshots/new")
    boundary = "form"
    parts = [("csrf_token", token), ("name", "December"), ("taken_on", "2026-12-01")]
    body = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in parts
    ) + "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename=""\r\n'
        "Content-Type: application/octet-stream\r\n\r\n\r\n"
        for name in GOOD
    )
    response = admin.post(
        "/snapshots/new",
        content=f"{body}--{boundary}--\r\n",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert response.status_code == 422
    assert "Choose identities.csv." in response.text


def test_auditors_can_look_but_not_import(
    alpha: DemoOrganisation, signed_in_as: SignInAs, factory: SessionFactory
) -> None:
    snapshot_id = add_snapshot(factory, alpha, "December")
    client = signed_in_as(alpha, Role.AUDITOR)
    assert client.get(f"/snapshots/{snapshot_id}").status_code == 200
    assert "Import a snapshot" not in client.get("/snapshots").text


@pytest.mark.parametrize("snapshot_id", ["999999", "abc", "9" * 30])
def test_missing_snapshots_are_not_found(admin: TestClient, snapshot_id: str) -> None:
    assert admin.get(f"/snapshots/{snapshot_id}").status_code == 404


def test_another_organisation_cannot_see_a_snapshot(
    admin: TestClient, beta: DemoOrganisation, factory: SessionFactory, alpha_db: Session
) -> None:
    snapshot_id = add_snapshot(factory, beta, "Beta only")
    assert admin.get(f"/snapshots/{snapshot_id}").status_code == 404
    assert "Beta only" not in admin.get("/snapshots").text
    # And without the service's own check:
    for table in ("snapshots", "identities", "accounts", "grants"):
        assert alpha_db.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608


@pytest.mark.parametrize("table", ["snapshots", "identities", "accounts", "grants"])
def test_a_saved_snapshot_cannot_change(alpha_db: Session, table: str) -> None:
    for statement in (f"DELETE FROM {table}", f"UPDATE {table} SET organisation_id = 1"):  # noqa: S608
        with pytest.raises(DBAPIError, match="append-only"):
            alpha_db.execute(text(statement))
        alpha_db.rollback()


def test_the_list_has_pages(alpha: DemoOrganisation, alpha_db: Session, superuser: Engine) -> None:
    with superuser.begin() as connection:
        connection.execute(
            text("""
            INSERT INTO snapshots (organisation_id, name, source, taken_on, imported_at)
            SELECT :id, 'Snapshot ' || n, 'csv', '2026-12-01', now() FROM generate_series(1, 51) n
            """),
            {"id": alpha.id},
        )
    assert len(list_snapshots(alpha_db, 1).snapshots) == 50
    assert len(list_snapshots(alpha_db, 2).snapshots) == 1


def test_five_thousand_grants_import_within_the_limit(
    alpha: DemoOrganisation, alpha_db: Session, superuser: Engine
) -> None:
    files = as_files(generate(people=950))
    assert files["grants.csv"].count("\n") > 5000
    start = time.perf_counter()
    import_snapshot(
        alpha_db,
        organisation_id=alpha.id,
        actor_id=None,
        name="Large",
        taken_on="2026-12-01",
        files=SnapshotFiles(*(files[name].encode() for name in files)),
        dormant_days=90,
    )
    seconds = time.perf_counter() - start
    print(f"{count(superuser, 'grants')} grants in {seconds:.2f} s")
    assert seconds < 10
