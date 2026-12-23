import re

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.config import Settings
from app.db import SessionFactory
from app.main import create_app
from app.models import Role
from app.security.access import Access, Public, check_every_route, declared_access
from tests.campaigns import add_company, assignments, launch
from tests.conftest import DemoOrganisation, SignInAs, form_token

ALL = frozenset(Role)
ADMIN = frozenset({Role.ADMIN})
ADMIN_AND_AUDITOR = frozenset({Role.ADMIN, Role.AUDITOR})
ADMIN_AND_REVIEWER = frozenset({Role.ADMIN, Role.REVIEWER})

# The expected roles, written out by hand from API.md. None means public.
EXPECTED: dict[tuple[str, str], frozenset[Role] | None] = {
    ("GET", "/health"): None,
    ("GET", "/login"): None,
    ("POST", "/login"): None,
    ("POST", "/logout"): ALL,
    ("GET", "/"): ALL,
    ("GET", "/password"): ALL,
    ("POST", "/password"): ALL,
    ("GET", "/users"): ADMIN,
    ("POST", "/users"): ADMIN,
    ("POST", "/users/{user_id}"): ADMIN,
    ("GET", "/snapshots"): ADMIN_AND_AUDITOR,
    ("GET", "/snapshots/new"): ADMIN,
    ("POST", "/snapshots/new"): ADMIN,
    ("GET", "/snapshots/{snapshot_id}"): ADMIN_AND_AUDITOR,
    ("GET", "/campaigns"): ADMIN_AND_AUDITOR,
    ("GET", "/campaigns/new"): ADMIN,
    ("POST", "/campaigns/new"): ADMIN,
    ("GET", "/campaigns/{campaign_id}"): ADMIN_AND_AUDITOR,
    ("POST", "/campaigns/{campaign_id}/close"): ADMIN,
    ("GET", "/campaigns/{campaign_id}/revocations.csv"): ADMIN_AND_AUDITOR,
    ("GET", "/campaigns/{campaign_id}/evidence.zip"): ADMIN_AND_AUDITOR,
    ("GET", "/reviews"): ADMIN_AND_REVIEWER,
    ("GET", "/reviews/{item_id}"): ADMIN_AND_REVIEWER,
    ("POST", "/reviews/{item_id}/decision"): ADMIN_AND_REVIEWER,
    ("POST", "/reviews/{item_id}/draft"): ADMIN_AND_REVIEWER,
    ("GET", "/audit"): ADMIN_AND_AUDITOR,
}
PROTECTED = [(route, roles) for route, roles in EXPECTED.items() if roles is not None]


def fill_in(path: str, values: dict[str, str]) -> str:
    for name, value in values.items():
        path = path.replace(name, value)
    return path


def test_every_route_declares_the_roles_in_the_api_document(settings: Settings) -> None:
    found: dict[tuple[str, str], frozenset[Role] | None] = {}
    for route in iter_route_contexts(create_app(settings).routes):
        if isinstance(route.original_route, APIRoute):
            access = declared_access(route.dependant)
            for method in route.methods or ():
                key = (method, route.path or "")
                found[key] = access.roles if isinstance(access, Access) else None
                assert isinstance(access, Access | Public)
    assert found == EXPECTED


def test_a_route_without_a_declaration_stops_the_app() -> None:
    app = FastAPI()

    @app.get("/forgotten")
    def forgotten() -> None: ...

    with pytest.raises(RuntimeError, match="/forgotten does not declare"):
        check_every_route(app)


@pytest.mark.parametrize("role", list(Role))
def test_each_role_can_open_only_its_routes(
    alpha: DemoOrganisation,
    signed_in_as: SignInAs,
    factory: SessionFactory,
    superuser: Engine,
    role: Role,
) -> None:
    snapshot_id = add_company(factory, alpha)
    campaign_id = launch(factory, alpha, snapshot_id)
    items = assignments(superuser, campaign_id)
    own_items = {reviewer: str(item_id) for item_id, reviewer in items.values()}
    values = {
        "{user_id}": str(alpha.user_ids[role]),
        "{snapshot_id}": str(snapshot_id),
        "{campaign_id}": str(campaign_id),
        # An auditor never has items. Any item will do, because the role is checked first.
        "{item_id}": own_items.get(role.value, own_items["admin"]),
    }
    client = signed_in_as(alpha, role)
    # Any page of this session has the same form token.
    token = form_token(client, "/password")
    # Signing out comes last, because it ends the session the other checks need.
    for (method, path), roles in sorted(PROTECTED, key=lambda item: item[0][1] == "/logout"):
        address = fill_in(path, values)
        data = {"csrf_token": token} if method == "POST" else None
        if path == "/campaigns/new" and data:
            data["snapshot"] = str(snapshot_id)
        response = client.request(method, address, data=data)
        if role in roles:
            if path.endswith("/draft"):
                # Drafts are off, or this item has nothing to describe.
                assert response.status_code in (409, 503)
                continue
            # 409: the campaign has undecided items, so it can't be closed or exported yet.
            assert response.status_code in (200, 303, 409, 422), (method, path)
        else:
            assert response.status_code == 403, (method, path)


@pytest.mark.parametrize("route", [route for route, _ in PROTECTED])
def test_signed_out_visitors_go_to_sign_in(client: TestClient, route: tuple[str, str]) -> None:
    method, path = route
    token = form_token(client)
    data = {"csrf_token": token} if method == "POST" else None
    response = client.request(method, re.sub(r"\{\w+\}", "1", path), data=data)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


@pytest.mark.parametrize(
    "path",
    [
        "/login",
        "/logout",
        "/password",
        "/snapshots/new",
        "/campaigns/new",
        "/campaigns/1/close",
        "/reviews/1/decision",
        "/reviews/1/draft",
        "/users",
        "/users/1",
    ],
)
@pytest.mark.parametrize("token", [None, "", "0" * 64, "é"])
def test_forms_need_a_valid_token(
    alpha: DemoOrganisation, signed_in_as: SignInAs, path: str, token: str | None
) -> None:
    client = signed_in_as(alpha, Role.ADMIN)
    data = {"other": "value"} if token is None else {"csrf_token": token}
    assert client.post(path, data=data).status_code == 400


def test_a_form_token_from_another_browser_is_refused(settings: Settings) -> None:
    app = create_app(settings)
    with TestClient(app) as one, TestClient(app) as other:
        token = form_token(one)
        form_token(other)
        assert other.post("/login", data={"csrf_token": token}).status_code == 400


def test_oversized_requests_are_refused(client: TestClient) -> None:
    data = {"csrf_token": form_token(client), "email": "a" * 70_000}
    assert client.post("/login", data=data).status_code == 413
