"""Sign in and sign out."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse, Response

from app.security import cookies
from app.security.access import Everyone, public
from app.services import sign_in as service
from app.services.sign_in import TooManyAttempts, WrongCredentials
from app.templating import templates

router = APIRouter()


def _form_page(
    request: Request, *, email: str = "", error: str = "", status: int = 200
) -> Response:
    seed = cookies.ensure_form_seed(request)
    response = templates.TemplateResponse(
        request, "login.html", {"email": email, "error": error}, status_code=status
    )
    cookies.set_form_seed(response, request.app.state.settings, seed)
    return response


@router.get("/login", dependencies=[public])
def show_sign_in(request: Request) -> Response:
    return _form_page(request)


@router.post("/login", dependencies=[public])
def sign_in(
    request: Request, email: Annotated[str, Form()] = "", password: Annotated[str, Form()] = ""
) -> Response:
    state = request.app.state
    try:
        token = service.sign_in(
            state.session_factory,
            state.sign_in_limits,
            email=email,
            password=password,
            address=request.client.host if request.client else "",
        )
    except (WrongCredentials, TooManyAttempts) as error:
        return _form_page(request, email=email, error=error.message, status=error.status)
    response = RedirectResponse("/", status_code=303)
    cookies.set_session_token(response, state.settings, token)
    return response


@router.post("/logout")
def sign_out(request: Request, signed_in: Everyone) -> Response:
    token = cookies.session_token(request)
    if token:
        service.sign_out(request.app.state.session_factory, signed_in.viewer, token)
    response = RedirectResponse("/login", status_code=303)
    cookies.clear_session_token(response, request.app.state.settings)
    return response
