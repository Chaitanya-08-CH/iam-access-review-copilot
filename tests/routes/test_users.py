from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.db import SessionFactory, organisation_session
from app.errors import Conflict
from app.models import Role
from app.services.users import change_user
from tests.conftest import PASSWORD, DemoOrganisation, SignInAs, form_token, sign_in

NEW_USER = {
    "email": "New@Alpha.example",
    "display_name": "New Person",
    "role": "reviewer",
    "password": "another long password",
}


@pytest.fixture
def admin(alpha: DemoOrganisation, signed_in_as: SignInAs) -> TestClient:
    return signed_in_as(alpha, Role.ADMIN)


def post(client: TestClient, path: str, **values: str) -> tuple[int, str]:
    data = {"csrf_token": form_token(client, "/users"), **values}
    response = client.post(path, data=data)
    return response.status_code, response.text


def test_a_new_user_can_sign_in(admin: TestClient, superuser: Engine) -> None:
    assert post(admin, "/users", **NEW_USER)[0] == 303
    assert sign_in(admin, "new@alpha.example", NEW_USER["password"]) == 303
    with superuser.connect() as connection:
        details = connection.scalar(
            text("SELECT details::text FROM audit_events WHERE sequence = 6")
        )
    assert details == '{"role": "reviewer"}'


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("email", "not an address", "Enter an email address"),
        ("email", "a@b", "Enter an email address"),
        ("email", "nul\x00@alpha.example", "Enter an email address"),
        ("email", "ADMIN@alpha.example", "This email address can&#39;t be used"),
        ("display_name", "  ", "Enter a name"),
        ("display_name", "line\nbreak", "Enter a name"),
        ("display_name", "n" * 101, "Enter a name"),
        ("role", "owner", "Choose a role"),
        ("password", "short", "Use 12 to 128 characters"),
        ("password", "p" * 129, "Use 12 to 128 characters"),
    ],
)
def test_invalid_users_are_refused_and_the_form_keeps_its_values(
    admin: TestClient, field: str, value: str, message: str
) -> None:
    status, page = post(admin, "/users", **(NEW_USER | {field: value}))
    assert status == 422
    assert message in page
    assert NEW_USER["password"] not in page
    kept = "email" if field == "display_name" else "display_name"
    assert f'value="{NEW_USER[kept]}"' in page


def test_an_address_used_in_another_organisation_is_refused(
    admin: TestClient, beta: DemoOrganisation
) -> None:
    status, page = post(admin, "/users", **(NEW_USER | {"email": beta.email(Role.ADMIN)}))
    assert status == 422
    assert "Beta" not in page


def test_names_are_escaped(admin: TestClient) -> None:
    post(admin, "/users", **(NEW_USER | {"display_name": "<script>alert(1)</script>"}))
    page = admin.get("/users").text
    assert "<script>alert" not in page
    assert "&lt;script&gt;alert" in page


def test_a_role_change_applies_to_an_open_session(
    admin: TestClient, alpha: DemoOrganisation, factory: SessionFactory
) -> None:
    with organisation_session(factory, alpha.id) as db:
        change_user(
            db,
            organisation_id=alpha.id,
            actor_id=alpha.user_ids[Role.ADMIN],
            user_id=alpha.user_ids[Role.AUDITOR],
            role="admin",
            is_active=True,
        )
    own = f"/users/{alpha.user_ids[Role.ADMIN]}"
    assert post(admin, own, role="reviewer", status="active")[0] == 303
    assert admin.get("/users").status_code == 403


def test_deactivating_a_user_ends_their_session(
    admin: TestClient, alpha: DemoOrganisation, superuser: Engine
) -> None:
    admin_token = admin.cookies["session"]
    sign_in(admin, alpha.email(Role.AUDITOR))
    auditor_token = admin.cookies["session"]

    admin.cookies.clear()
    admin.cookies.set("session", admin_token)
    path = f"/users/{alpha.user_ids[Role.AUDITOR]}"
    assert post(admin, path, role="auditor", status="inactive")[0] == 303
    with superuser.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM sessions")) == 1

    admin.cookies.clear()
    admin.cookies.set("session", auditor_token)
    assert admin.get("/audit").headers["location"] == "/login"
    assert sign_in(admin, alpha.email(Role.AUDITOR), PASSWORD) == 422


@pytest.mark.parametrize(
    ("role", "status"), [("reviewer", "active"), ("admin", "inactive"), ("auditor", "inactive")]
)
def test_the_last_active_admin_stays(
    admin: TestClient, alpha: DemoOrganisation, role: str, status: str
) -> None:
    code, page = post(admin, f"/users/{alpha.user_ids[Role.ADMIN]}", role=role, status=status)
    assert code == 409
    assert "last active admin" in page
    assert admin.get("/users").status_code == 200


def test_two_admins_cannot_remove_each_other_at_once(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    with superuser.begin() as connection:
        connection.execute(text("UPDATE users SET role = 'admin' WHERE role = 'auditor'"))

    def demote(role: Role) -> str:
        with organisation_session(factory, alpha.id) as db:
            try:
                change_user(
                    db,
                    organisation_id=alpha.id,
                    actor_id=alpha.user_ids[Role.REVIEWER],
                    user_id=alpha.user_ids[role],
                    role="reviewer",
                    is_active=True,
                )
            except Conflict:
                return "refused"
        return "done"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(demote, (Role.ADMIN, Role.AUDITOR))) == ["done", "refused"]


@pytest.mark.parametrize("values", [{"role": "owner"}, {"status": "gone"}, {}])
def test_unknown_values_are_refused(
    admin: TestClient, alpha: DemoOrganisation, values: dict[str, str]
) -> None:
    path = f"/users/{alpha.user_ids[Role.AUDITOR]}"
    form = {} if not values else {"role": "auditor", "status": "active"} | values
    assert post(admin, path, **form)[0] == 422


@pytest.mark.parametrize("user_id", ["999999", "abc", "9" * 30])
def test_missing_users_are_not_found(admin: TestClient, user_id: str) -> None:
    assert post(admin, f"/users/{user_id}", role="auditor", status="active")[0] == 404
