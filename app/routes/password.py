"""The page where people change their own password."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse, Response

from app.errors import Invalid
from app.security import cookies
from app.security.access import Everyone
from app.security.passwords import MIN_PASSWORD_LENGTH
from app.services.own_password import TooManyPasswordAttempts, change_own_password
from app.templating import templates

router = APIRouter()


def _page(
    request: Request,
    *,
    errors: dict[str, str] | None = None,
    blocked: str = "",
    changed: bool = False,
    status: int = 200,
) -> Response:
    return templates.TemplateResponse(
        request,
        "password.html",
        {
            "errors": errors or {},
            "blocked": blocked,
            "changed": changed,
            "minimum_length": MIN_PASSWORD_LENGTH,
        },
        status_code=status,
    )


@router.get("/password")
def show_password_form(request: Request, signed_in: Everyone, changed: str = "") -> Response:
    return _page(request, changed=changed == "yes")


@router.post("/password")
def change_password(
    request: Request,
    signed_in: Everyone,
    current_password: Annotated[str, Form()] = "",
    new_password: Annotated[str, Form()] = "",
    repeated_password: Annotated[str, Form()] = "",
) -> Response:
    state = request.app.state
    try:
        token = change_own_password(
            signed_in.db,
            state.password_limiter,
            signed_in.viewer,
            current=current_password,
            new=new_password,
            repeated=repeated_password,
        )
    except Invalid as error:
        return _page(request, errors=error.fields, status=error.status)
    except TooManyPasswordAttempts as error:
        return _page(request, blocked=error.message, status=error.status)
    response = RedirectResponse("/password?changed=yes", status_code=303)
    cookies.set_session_token(response, state.settings, token)
    return response
