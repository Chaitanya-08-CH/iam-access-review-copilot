"""Builds a real database for the tests, with the same limited accounts as the demo.

The tables belong to `test_owner` and the app connects as `test_app`. Neither is a
superuser. That matters, because PostgreSQL skips row-level security for superusers.
"""

import os
import re
import secrets
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import pytest
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import SessionFactory, build_engine, build_session_factory, organisation_session
from app.main import create_app
from app.models import Role
from app.security import passwords
from app.services.organisations import create_organisation
from app.services.users import create_user

PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def quick_password_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Full-strength hashing is slow on purpose. Its settings have their own test."""
    monkeypatch.setattr(passwords, "_hasher", PasswordHasher(1, 8, 1))


@pytest.fixture(scope="session")
def database() -> Iterator[tuple[str, Engine]]:
    """Yield the app's connection address, and a superuser engine for test setup only."""
    address = os.environ.get("TEST_DATABASE_URL")
    if not address:
        pytest.fail("Set TEST_DATABASE_URL to a throwaway PostgreSQL server. See README.md.")
    server = make_url(address)
    name = f"access_review_test_{secrets.token_hex(4)}"
    password = secrets.token_hex(16)
    maintenance = create_engine(server, isolation_level="AUTOCOMMIT")
    owner, app = f"{name}_owner", f"{name}_app"
    with maintenance.connect() as connection:
        connection.execute(text(f"CREATE ROLE {owner} LOGIN PASSWORD '{password}'"))
        connection.execute(text(f"CREATE ROLE {app} LOGIN PASSWORD '{password}'"))
        connection.execute(text(f"CREATE DATABASE {name} OWNER {owner}"))
    owner_url = server.set(database=name, username=owner, password=password)
    app_url = server.set(database=name, username=app, password=password)
    superuser = create_engine(server.set(database=name))
    try:
        with superuser.begin() as connection:
            connection.execute(text(f"GRANT CREATE, USAGE ON SCHEMA public TO {owner}"))
            connection.execute(text(f"GRANT USAGE ON SCHEMA public TO {app}"))
            for rights in (
                "SELECT, INSERT, UPDATE, DELETE ON TABLES",
                "USAGE ON SEQUENCES",
            ):
                connection.execute(
                    text(
                        f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
                        f"GRANT {rights} TO {app}"
                    )
                )
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("MIGRATION_DATABASE_URL", owner_url.render_as_string(False))
            command.upgrade(Config("alembic.ini"), "head")
        yield app_url.render_as_string(False), superuser
    finally:
        superuser.dispose()
        with maintenance.connect() as connection:
            connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
            connection.execute(text(f"DROP ROLE {app}"))
            connection.execute(text(f"DROP ROLE {owner}"))
        maintenance.dispose()


@pytest.fixture
def superuser(database: tuple[str, Engine]) -> Engine:
    """Ignores every rule in the database. Use it to arrange or inspect, never to test access."""
    return database[1]


@pytest.fixture
def settings(database: tuple[str, Engine]) -> Iterator[Settings]:
    # AI is turned off here, so that a key in the developer's own environment is never used.
    yield Settings(
        database_url=SecretStr(database[0]),
        secret_key=SecretStr("x" * 32),
        cookie_secure=False,
        ai_provider=None,
        ai_model=None,
        ai_api_key=None,
    )
    with database[1].begin() as connection:
        # Skips the append-only trigger for this one transaction.
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(text("TRUNCATE organisations RESTART IDENTITY CASCADE"))


@pytest.fixture
def factory(settings: Settings) -> Iterator[SessionFactory]:
    engine = build_engine(settings.database_url.get_secret_value())
    yield build_session_factory(engine)
    engine.dispose()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), follow_redirects=False) as test_client:
        yield test_client


@dataclass(frozen=True)
class DemoOrganisation:
    id: int
    domain: str
    user_ids: dict[Role, int]

    def email(self, role: Role) -> str:
        return f"{role.value}@{self.domain}"


def add_organisation(factory: SessionFactory, name: str) -> DemoOrganisation:
    domain = f"{name.lower()}.example"
    organisation_id = create_organisation(
        factory,
        name=name,
        admin_email=f"admin@{domain}",
        admin_name=f"{name} admin",
        admin_password=PASSWORD,
    )
    with organisation_session(factory, organisation_id) as db:
        user_ids = {Role.ADMIN: db.execute(text("SELECT id FROM users")).scalar_one()}
        for role in (Role.REVIEWER, Role.AUDITOR):
            user_ids[role] = create_user(
                db,
                organisation_id=organisation_id,
                actor_id=None,
                email=f"{role.value}@{domain}",
                display_name=f"{name} {role.value}",
                role=role.value,
                password=PASSWORD,
            ).id
    return DemoOrganisation(organisation_id, domain, user_ids)


@pytest.fixture
def alpha(factory: SessionFactory) -> DemoOrganisation:
    return add_organisation(factory, "Alpha")


@pytest.fixture
def beta(factory: SessionFactory) -> DemoOrganisation:
    return add_organisation(factory, "Beta")


@pytest.fixture
def alpha_db(factory: SessionFactory, alpha: DemoOrganisation) -> Iterator[Session]:
    with organisation_session(factory, alpha.id) as db:
        yield db


def form_token(client: TestClient, path: str = "/login") -> str:
    found = re.search(r'name="csrf_token" value="([0-9a-f]{64})"', client.get(path).text)
    assert found is not None
    return found.group(1)


def sign_in(client: TestClient, email: str, password: str = PASSWORD) -> int:
    client.cookies.clear()
    form = {"csrf_token": form_token(client), "email": email, "password": password}
    return client.post("/login", data=form).status_code


SignInAs = Callable[[DemoOrganisation, Role], TestClient]


@pytest.fixture
def signed_in_as(client: TestClient) -> SignInAs:
    def start(organisation: DemoOrganisation, role: Role) -> TestClient:
        assert sign_in(client, organisation.email(role)) == 303
        return client

    return start
