from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import SessionFactory, organisation_session
from app.models import Role
from app.services import audit
from tests.conftest import DemoOrganisation, SignInAs, sign_in


def tamper(superuser: Engine, statement: str) -> None:
    """Change the table the way someone with full database access could."""
    with superuser.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(text(statement))


def test_an_untouched_log_verifies(alpha_db: Session) -> None:
    result = audit.verify(alpha_db)
    assert result.is_intact
    assert result.event_count == 4  # the organisation and three users


@pytest.mark.parametrize(
    "change",
    [
        "occurred_at = occurred_at + interval '1 microsecond'",
        "actor_id = 1",
        "action = 'signed_in'",
        "object_type = 'other'",
        "object_id = '999'",
        """details = '{"role": "admin", "extra": true}'""",
        "previous_hash = event_hash",
        "event_hash = previous_hash",
        "sequence = 99",
    ],
)
def test_changing_any_field_breaks_verification(
    alpha_db: Session, superuser: Engine, change: str
) -> None:
    tamper(superuser, f"UPDATE audit_events SET {change} WHERE sequence = 3")  # noqa: S608
    assert audit.verify(alpha_db).broken_at == 3


def test_removing_an_event_breaks_verification(alpha_db: Session, superuser: Engine) -> None:
    tamper(superuser, "DELETE FROM audit_events WHERE sequence = 2")
    assert audit.verify(alpha_db).broken_at == 2


@pytest.mark.parametrize(
    "statement", ["UPDATE audit_events SET action = 'x'", "DELETE FROM audit_events"]
)
def test_the_app_cannot_change_the_log(alpha_db: Session, statement: str) -> None:
    with pytest.raises(DBAPIError, match="append-only"):
        alpha_db.execute(text(statement))


def test_events_written_at_the_same_time_keep_one_chain(
    factory: SessionFactory, alpha: DemoOrganisation
) -> None:
    def write(number: int) -> None:
        with organisation_session(factory, alpha.id) as db:
            audit.record(
                db,
                organisation_id=alpha.id,
                actor_id=None,
                action=audit.Action.USER_CHANGED,
                object_type="user",
                object_id=number,
            )
            db.commit()

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(write, range(24)))
    with organisation_session(factory, alpha.id) as db:
        result = audit.verify(db)
    assert result.is_intact
    assert result.event_count == 28


def test_the_page_reports_tampering(
    alpha: DemoOrganisation, signed_in_as: SignInAs, superuser: Engine
) -> None:
    client = signed_in_as(alpha, Role.AUDITOR)
    assert "Verified" in client.get("/audit").text
    tamper(superuser, "UPDATE audit_events SET object_id = '0' WHERE sequence = 1")
    assert "Verification failed at event 1" in client.get("/audit").text


def test_events_without_a_user_say_where_they_came_from(
    alpha: DemoOrganisation, client: TestClient
) -> None:
    sign_in(client, alpha.email(Role.AUDITOR), "wrong password")
    sign_in(client, alpha.email(Role.AUDITOR))
    assert "Not signed in" in client.get("/audit?action=sign_in_failed").text
    created = client.get("/audit?action=user_created").text
    assert "Setup command" in created
    assert "Not signed in" not in created


def test_filter_and_unknown_values(alpha: DemoOrganisation, signed_in_as: SignInAs) -> None:
    client = signed_in_as(alpha, Role.AUDITOR)
    filtered = client.get("/audit?action=signed_in").text
    assert '<td data-label="Event">Signed in</td>' in filtered
    assert '<td data-label="Event">User created</td>' not in filtered
    for query in ("action=nope", "page=-1", "page=x", "page=999999999", "page=" + "9" * 40):
        assert client.get(f"/audit?{query}").status_code == 200


def test_pages_hold_fifty_events(alpha: DemoOrganisation, alpha_db: Session) -> None:
    for number in range(48):
        audit.record(
            alpha_db,
            organisation_id=alpha.id,
            actor_id=None,
            action=audit.Action.USER_CHANGED,
            object_type="user",
            object_id=number,
        )
    first, last = audit.list_events(alpha_db, None, 1), audit.list_events(alpha_db, None, 9)
    assert (len(first.events), first.position.last_number) == (50, 2)
    assert (len(last.events), last.position.number) == (2, 2)
