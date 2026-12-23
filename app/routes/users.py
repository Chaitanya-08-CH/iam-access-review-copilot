"""User management."""

from typing import Annotated

from fastapi import APIRouter, Form, Path, Request
from fastapi.responses import RedirectResponse, Response

from app.errors import Invalid
from app.models import Role
from app.security.access import AdminOnly, SignedIn
from app.security.passwords import MIN_PASSWORD_LENGTH
from app.services import users as service
from app.templating import templates

router = APIRouter()

# The largest ID the database can hold. Anything above it can't exist.
MAX_ID = 2**63 - 1


def _page(
    request: Request,
    signed_in: SignedIn,
    typed: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
) -> Response:
    return templates.TemplateResponse(
        request,
        "users.html",
        {
            "users": service.list_users(signed_in.db),
            "roles": list(Role),
            "minimum_length": MIN_PASSWORD_LENGTH,
            "typed": typed or {},
            "errors": errors or {},
        },
        status_code=Invalid.status if errors else 200,
    )


@router.get("/users")
def show_users(request: Request, signed_in: AdminOnly) -> Response:
    return _page(request, signed_in)


@router.post("/users")
def create_user(
    request: Request,
    signed_in: AdminOnly,
    email: Annotated[str, Form()] = "",
    display_name: Annotated[str, Form()] = "",
    role: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
) -> Response:
    try:
        service.create_user(
            signed_in.db,
            organisation_id=signed_in.viewer.organisation_id,
            actor_id=signed_in.viewer.user_id,
            email=email,
            display_name=display_name,
            role=role,
            password=password,
        )
    except Invalid as error:
        # The password is the one value that is never sent back to the browser.
        typed = {"email": email, "display_name": display_name, "role": role}
        return _page(request, signed_in, typed, error.fields)
    return RedirectResponse("/users", status_code=303)


@router.post("/users/{user_id}")
def change_user(
    signed_in: AdminOnly,
    user_id: Annotated[int, Path(le=MAX_ID)],
    role: Annotated[str, Form()] = "",
    status: Annotated[str, Form()] = "",
) -> Response:
    if status not in ("active", "inactive"):
        raise Invalid("Choose a status.")
    service.change_user(
        signed_in.db,
        organisation_id=signed_in.viewer.organisation_id,
        actor_id=signed_in.viewer.user_id,
        user_id=user_id,
        role=role,
        is_active=status == "active",
    )
    # Someone who changed their own role may no longer be allowed to see the user list.
    own_account = user_id == signed_in.viewer.user_id
    return RedirectResponse("/" if own_account else "/users", status_code=303)
