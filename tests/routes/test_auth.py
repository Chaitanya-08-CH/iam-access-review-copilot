import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.config import Settings
from app.main import create_app
from app.models import Role
from tests.conftest import PASSWORD, DemoOrganisation, SignInAs, form_token, sign_in


def scalar(engine: Engine, statement: str) -> object:
    with engine.connect() as connection:
        return connection.scalar(text(statement))


def change(engine: Engine, statement: str) -> None:
    with engine.begin() as connection:
        connection.execute(text(statement))


@pytest.mark.parametrize(
    ("role", "first_page"), [(Role.ADMIN, "/snapshots"), (Role.AUDITOR, "/audit")]
)
def test_sign_in_opens_the_first_page_of_the_role(
    alpha: DemoOrganisation, signed_in_as: SignInAs, role: Role, first_page: str
) -> None:
    client = signed_in_as(alpha, role)
    assert client.get("/").headers["location"] == first_page
    assert client.get(first_page).status_code == 200


def test_reviewers_start_on_their_reviews(alpha: DemoOrganisation, signed_in_as: SignInAs) -> None:
    assert "My reviews" in signed_in_as(alpha, Role.REVIEWER).get("/reviews").text


def test_email_ignores_case_and_spaces(alpha: DemoOrganisation, client: TestClient) -> None:
    assert sign_in(client, " ADMIN@Alpha.example ") == 303


def test_cookies_are_locked_down(settings: Settings, alpha: DemoOrganisation) -> None:
    secure = settings.model_copy(update={"cookie_secure": True})
    with TestClient(create_app(secure), "https://testserver", follow_redirects=False) as client:
        form = {
            "csrf_token": form_token(client),
            "email": alpha.email(Role.ADMIN),
            "password": PASSWORD,
        }
        header = client.post("/login", data=form).headers["set-cookie"]
    assert header.startswith("__Host-session=")
    for part in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
        assert part in header


def test_only_a_hash_of_the_session_token_is_stored(
    alpha: DemoOrganisation, signed_in_as: SignInAs, superuser: Engine
) -> None:
    token = signed_in_as(alpha, Role.ADMIN).cookies["session"]
    stored = scalar(superuser, "SELECT token_hash FROM sessions")
    assert isinstance(stored, str)
    assert len(stored) == 64
    assert token not in stored


def test_every_failure_looks_the_same(
    alpha: DemoOrganisation, client: TestClient, superuser: Engine
) -> None:
    change(superuser, "UPDATE users SET is_active = false WHERE role = 'auditor'")
    pages = set()
    for email, password in (
        ("admin@alpha.example", "wrong password"),
        ("auditor@alpha.example", PASSWORD),
        ("nobody@alpha.example", PASSWORD),
        ("not an address", PASSWORD),
        ("nul\x00@alpha.example", PASSWORD),
    ):
        client.cookies.clear()
        token = form_token(client)
        response = client.post(
            "/login", data={"csrf_token": token, "email": email, "password": password}
        )
        assert response.status_code == 422
        assert "session" not in client.cookies
        assert password not in response.text
        pages.add(response.text.split("</form>")[0].split('role="alert"')[1].split("<form")[0])
    assert len(pages) == 1


def test_unknown_address_is_logged_without_the_address(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="app"):
        sign_in(client, "nobody@alpha.example")
    assert "without an account" in caplog.text
    assert "nobody" not in caplog.text


def test_sign_ins_are_audited(
    alpha: DemoOrganisation, client: TestClient, superuser: Engine
) -> None:
    sign_in(client, alpha.email(Role.ADMIN), "wrong password")
    sign_in(client, alpha.email(Role.ADMIN))
    client.post("/logout", data={"csrf_token": form_token(client, "/users")})
    with superuser.connect() as connection:
        rows = connection.execute(
            text("SELECT action, actor_id FROM audit_events ORDER BY sequence DESC LIMIT 3")
        ).all()
    admin = alpha.user_ids[Role.ADMIN]
    assert [tuple(row) for row in rows] == [
        ("signed_out", admin),
        ("signed_in", admin),
        ("sign_in_failed", None),
    ]


def test_sign_out_ends_the_session_on_the_server(
    alpha: DemoOrganisation, signed_in_as: SignInAs
) -> None:
    client = signed_in_as(alpha, Role.ADMIN)
    token = client.cookies["session"]
    assert (
        client.post("/logout", data={"csrf_token": form_token(client, "/users")}).status_code == 303
    )
    client.cookies.clear()
    client.cookies.set("session", token)
    assert client.get("/users").headers["location"] == "/login"


@pytest.mark.parametrize(
    ("change_made", "still_works"),
    [
        ("last_seen_at = now() - interval '29 minutes'", True),
        ("last_seen_at = now() - interval '31 minutes'", False),
        ("expires_at = now() + interval '1 minute'", True),
        ("expires_at = now() - interval '1 second'", False),
    ],
)
def test_sessions_expire(
    alpha: DemoOrganisation,
    signed_in_as: SignInAs,
    superuser: Engine,
    change_made: str,
    still_works: bool,
) -> None:
    client = signed_in_as(alpha, Role.ADMIN)
    change(superuser, f"UPDATE sessions SET {change_made}")  # noqa: S608
    assert client.get("/users").status_code == (200 if still_works else 303)


def test_a_session_lasts_eight_hours_and_activity_is_saved(
    alpha: DemoOrganisation, signed_in_as: SignInAs, superuser: Engine
) -> None:
    client = signed_in_as(alpha, Role.ADMIN)
    assert scalar(superuser, "SELECT expires_at - created_at = '8 hours' FROM sessions") is True
    change(superuser, "UPDATE sessions SET last_seen_at = now() - interval '20 minutes'")
    client.get("/users")
    recent = "SELECT last_seen_at > now() - interval '1 minute' FROM sessions"
    assert scalar(superuser, recent) is True


def test_five_failures_lock_one_email_only(alpha: DemoOrganisation, client: TestClient) -> None:
    email = alpha.email(Role.ADMIN)
    assert [sign_in(client, email, "wrong password") for _ in range(6)] == [422] * 5 + [429]
    assert sign_in(client, email.upper()) == 429
    assert sign_in(client, alpha.email(Role.AUDITOR)) == 303


def test_twenty_failures_lock_the_address(alpha: DemoOrganisation, client: TestClient) -> None:
    for number in range(20):
        assert sign_in(client, f"nobody{number}@alpha.example") == 422
    assert sign_in(client, alpha.email(Role.ADMIN)) == 429


def test_successful_sign_ins_do_not_count(alpha: DemoOrganisation, client: TestClient) -> None:
    assert {sign_in(client, alpha.email(Role.ADMIN)) for _ in range(21)} == {303}
