"""Organisations can't see each other, even if a service forgets to check."""

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session

from app.db import SessionFactory
from app.models import Role, User
from app.services import audit
from tests.conftest import DemoOrganisation, SignInAs

TABLES = [
    "organisations",
    "users",
    "sessions",
    "audit_events",
    "snapshots",
    "identities",
    "accounts",
    "grants",
    "sod_rules",
    "findings",
    "campaigns",
    "review_items",
    "decisions",
]
# The job queue is the one planned exception. Its rows hold only IDs. See DATABASE.md.
WITHOUT_POLICY = {"alembic_version", "jobs"}


def test_every_table_has_a_forced_policy(superuser: Engine) -> None:
    with superuser.connect() as connection:
        rows = connection.execute(
            text("""
            SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity AND EXISTS (
              SELECT 1 FROM pg_policy p
              WHERE p.polrelid = c.oid AND p.polname = 'organisation_isolation')
            FROM pg_class c
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')
            """)
        ).all()
    protected = {name for name, is_protected in rows if is_protected}
    assert {name for name, _ in rows} - WITHOUT_POLICY == protected
    assert protected >= set(TABLES)


def test_the_app_account_has_no_special_rights(factory: SessionFactory) -> None:
    with factory() as db:
        row = db.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).one()
        owned = db.scalar(text("SELECT count(*) FROM pg_tables WHERE tableowner = current_user"))
    assert tuple(row) == (False, False)
    assert owned == 0


@pytest.mark.parametrize("table", TABLES)
def test_no_rows_without_an_organisation(
    factory: SessionFactory, alpha: DemoOrganisation, table: str
) -> None:
    with factory() as db:
        assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608


def test_the_organisation_is_not_left_on_a_pooled_connection(
    factory: SessionFactory, alpha_db: Session
) -> None:
    assert alpha_db.scalar(text("SELECT count(*) FROM users")) == 3
    alpha_db.commit()
    alpha_db.close()
    with factory() as db:
        assert db.scalar(text("SELECT count(*) FROM users")) == 0


def test_the_organisation_is_set_again_after_a_commit(alpha_db: Session) -> None:
    alpha_db.commit()
    assert alpha_db.scalar(text("SELECT count(*) FROM users")) == 3


def test_the_database_blocks_reads_without_any_service_check(
    alpha_db: Session, beta: DemoOrganisation
) -> None:
    assert alpha_db.get(User, beta.user_ids[Role.ADMIN]) is None
    assert {user.organisation_id for user in alpha_db.scalars(select(User))} != {beta.id}
    assert alpha_db.scalar(text("SELECT count(*) FROM organisations")) == 1


def test_the_database_blocks_changes_without_any_service_check(
    alpha_db: Session, beta: DemoOrganisation, superuser: Engine
) -> None:
    alpha_db.execute(
        text("UPDATE users SET role = 'reviewer' WHERE id = :id"),
        {"id": beta.user_ids[Role.ADMIN]},
    )
    alpha_db.commit()
    with superuser.connect() as connection:
        role = connection.scalar(
            text("SELECT role FROM users WHERE id = :id"), {"id": beta.user_ids[Role.ADMIN]}
        )
    assert role == "admin"

    with pytest.raises(ProgrammingError, match="row-level security"):
        alpha_db.execute(text("UPDATE users SET organisation_id = :id"), {"id": beta.id})


def test_a_row_cannot_point_into_another_organisation(
    alpha_db: Session, alpha: DemoOrganisation, beta: DemoOrganisation
) -> None:
    with pytest.raises(DBAPIError, match="foreign key"):
        audit.record(
            alpha_db,
            organisation_id=alpha.id,
            actor_id=beta.user_ids[Role.ADMIN],
            action=audit.Action.USER_CHANGED,
            object_type="user",
            object_id=1,
        )


def test_an_admin_cannot_reach_another_organisation_through_the_pages(
    alpha: DemoOrganisation, beta: DemoOrganisation, signed_in_as: SignInAs
) -> None:
    client = signed_in_as(alpha, Role.ADMIN)
    users_page = client.get("/users").text
    assert alpha.domain in users_page
    assert beta.domain not in users_page
    assert "Beta" not in client.get("/audit").text

    token = users_page.split('name="csrf_token" value="')[1][:64]
    response = client.post(
        f"/users/{beta.user_ids[Role.REVIEWER]}",
        data={"csrf_token": token, "role": "admin", "status": "active"},
    )
    assert response.status_code == 404
