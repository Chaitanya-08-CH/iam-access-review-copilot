"""Typed errors raised by services, and the one place that turns errors into pages."""

import logging
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.exceptions import HTTPException

from app.templating import templates

logger = logging.getLogger("app")


class AppError(Exception):
    status = 500
    title = "Something went wrong"
    message = "The problem is on our side. Try again in a moment."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)
        self.message = message or self.message


class NotFound(AppError):
    status = 404
    title = "Page not found"
    message = "Check the address, or go back to the start page."


class Forbidden(AppError):
    status = 403
    title = "You don't have access to this page"
    message = "If you need it, ask an admin to change your role."


class Conflict(AppError):
    status = 409
    title = "This can't be done right now"
    message = "Something changed since you opened the page. Reload it and try again."


class Invalid(AppError):
    status = 422
    title = "Some of the information isn't valid"
    message = "Go back, check what you entered and try again."


def _page(
    request: Request, status: int, title: str, message: str, reference: str | None = None
) -> Response:
    return templates.TemplateResponse(
        request,
        "error.html",
        {"title": title, "message": message, "reference": reference},
        status_code=status,
    )


def _handle_app_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, AppError)  # noqa: S101  # registered for AppError only
    return _page(request, error.status, error.title, error.message)


def _handle_http_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, HTTPException)  # noqa: S101  # registered for HTTPException only
    if error.status_code == NotFound.status:
        response = _page(request, error.status_code, NotFound.title, NotFound.message)
    else:
        response = _page(
            request,
            error.status_code,
            "This request can't be completed",
            "Go back to the start page and try again.",
        )
    response.headers.update(error.headers or {})
    return response


def unexpected_error_page(request: Request, error: Exception) -> Response:
    """Log the error under a reference ID. The page shows only the ID, never the details."""
    reference = secrets.token_hex(4)
    # The query string is left out because it can hold personal data.
    logger.error(
        "Unexpected error %s on %s %s",
        reference,
        request.method,
        request.url.path,
        exc_info=error,
    )
    return _page(request, AppError.status, AppError.title, AppError.message, reference)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(HTTPException, _handle_http_error)
