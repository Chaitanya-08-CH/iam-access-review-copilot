"""The two cookies the app uses. Neither can be read by scripts."""

import secrets

from fastapi import Request
from fastapi.responses import Response

from app.config import Settings


def _name(settings: Settings, name: str) -> str:
    # Browsers accept a __Host- cookie only over HTTPS and only from this exact host.
    return f"__Host-{name}" if settings.cookie_secure else name


def _set(response: Response, settings: Settings, name: str, value: str) -> None:
    response.set_cookie(
        _name(settings, name),
        value,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )


def session_token(request: Request) -> str | None:
    return request.cookies.get(_name(request.app.state.settings, "session"))


def set_session_token(response: Response, settings: Settings, token: str) -> None:
    _set(response, settings, "session", token)
    response.delete_cookie(
        _name(settings, "form"), secure=settings.cookie_secure, httponly=True, samesite="lax"
    )


def clear_session_token(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        _name(settings, "session"), secure=settings.cookie_secure, httponly=True, samesite="lax"
    )


def form_seed(request: Request) -> str | None:
    """A random value that ties a form to a browser that has not signed in yet."""
    seed: str | None = getattr(request.state, "form_seed", None)
    return seed or request.cookies.get(_name(request.app.state.settings, "form"))


def ensure_form_seed(request: Request) -> str:
    seed = form_seed(request) or secrets.token_urlsafe(32)
    request.state.form_seed = seed
    return seed


def set_form_seed(response: Response, settings: Settings, seed: str) -> None:
    _set(response, settings, "form", seed)
