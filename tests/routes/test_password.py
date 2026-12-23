import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.models import Role
from tests.conftest import PASSWORD, DemoOrganisation, SignInAs, form_token, sign_in

NEW = "a brand new password"


def submit(
    client: TestClient, current: str = PASSWORD, new: str = NEW, repeated: str | None = None
) -> tuple[int, str]:
    form = {
        "csrf_token": form_token(client, "/password"),
        "current_password": current,
        "new_password": new,
        "repeated_password": new if repeated is None else repeated,
    }
    response = client.post("/password", data=form)
    return response.status_code, response.text


@pytest.mark.parametrize("role", list(Role))
def test_everyone_can_change_their_own_password(
    alpha: DemoOrganisation, signed_in_as: SignInAs, superuser: Engine, role: Role
) -> None:
    client = signed_in_as(alpha, role)
    assert submit(client)[0] == 303
    assert "Your password was changed" in client.get("/password?changed=yes").text
    with superuser.connect() as connection:
        event = connection.execute(
            text(
                "SELECT action, actor_id, details::text FROM audit_events "
                "ORDER BY sequence DESC LIMIT 1"
            )
        ).one()
    assert tuple(event) == ("password_changed", alpha.user_ids[role], "{}")
    assert sign_in(client, alpha.email(role), PASSWORD) == 422
    assert sign_in(client, alpha.email(role), NEW) == 303


def test_other_users_keep_their_password(alpha: DemoOrganisation, signed_in_as: SignInAs) -> None:
    client = signed_in_as(alpha, Role.REVIEWER)
    submit(client)
    assert sign_in(client, alpha.email(Role.ADMIN)) == 303


def test_every_older_session_ends(alpha: DemoOrganisation, signed_in_as: SignInAs) -> None:
    other_device = signed_in_as(alpha, Role.ADMIN).cookies["session"]
    client = signed_in_as(alpha, Role.ADMIN)
    this_device = client.cookies["session"]
    submit(client)
    assert client.cookies["session"] not in (other_device, this_device)
    assert client.get("/users").status_code == 200
    for old in (other_device, this_device):
        client.cookies.clear()
        client.cookies.set("session", old)
        assert client.get("/users").headers["location"] == "/login"


@pytest.mark.parametrize(
    ("current", "new", "repeated", "message"),
    [
        ("wrong password", NEW, NEW, "The current password is wrong"),
        (PASSWORD, "short", "short", "Use 12 to 128 characters"),
        (PASSWORD, "p" * 129, "p" * 129, "Use 12 to 128 characters"),
        (PASSWORD, PASSWORD, PASSWORD, "password different from the current one"),
        (PASSWORD, NEW, NEW + "!", "are not the same"),
    ],
)
def test_mistakes_change_nothing_and_are_explained(
    alpha: DemoOrganisation,
    signed_in_as: SignInAs,
    current: str,
    new: str,
    repeated: str,
    message: str,
) -> None:
    client = signed_in_as(alpha, Role.ADMIN)
    status, page = submit(client, current, new, repeated)
    assert status == 422
    assert message in page
    assert f'value="{new}"' not in page
    assert client.get("/users").status_code == 200
    assert sign_in(client, alpha.email(Role.ADMIN), PASSWORD) == 303


def test_guessing_the_current_password_is_limited(
    alpha: DemoOrganisation, signed_in_as: SignInAs
) -> None:
    client = signed_in_as(alpha, Role.ADMIN)
    assert [submit(client, "wrong password")[0] for _ in range(6)] == [422] * 5 + [429]
    assert submit(client)[0] == 429
