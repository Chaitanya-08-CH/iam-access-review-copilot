"""The one place that turns errors into pages."""

import logging
import secrets
import traceback

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException

from app.errors import AppError, Invalid, NotFound, SignInRequired
from app.templating import templates

logger = logging.getLogger("app")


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


def _handle_validation_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, RequestValidationError)  # noqa: S101  # registered for this type only
    # A malformed ID in the address is the same to a visitor as a record that does not exist.
    kind = NotFound if any(e["loc"][0] == "path" for e in error.errors()) else Invalid
    return _page(request, kind.status, kind.title, kind.message)


def _handle_sign_in_required(request: Request, error: Exception) -> Response:
    return RedirectResponse("/login", status_code=303)


def _describe(error: BaseException) -> str:
    """The traceback, for the log.

    A database repeats the row it refused in its message, and that can be personal data. So
    for a database error only the place and the error code are kept.
    """
    chain: list[BaseException] = []
    step: BaseException | None = error
    while step is not None and step not in chain:
        chain.append(step)
        step = step.__cause__ or step.__context__
    database_error = next((found for found in chain if isinstance(found, DBAPIError)), None)
    if database_error is None:
        return "".join(traceback.format_exception(error))
    code = getattr(database_error.orig, "sqlstate", None)
    kind = type(database_error.orig).__name__
    return "".join(traceback.format_tb(error.__traceback__)) + f"{kind}, SQLSTATE {code}"


def unexpected_error_page(request: Request, error: Exception) -> Response:
    """Log the error under a reference ID. The page shows only the ID, never the details."""
    reference = secrets.token_hex(4)
    # The query string is left out because it can hold personal data.
    logger.error(
        "Unexpected error %s on %s %s\n%s",
        reference,
        request.method,
        request.url.path,
        _describe(error),
    )
    return _page(request, AppError.status, AppError.title, AppError.message, reference)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(HTTPException, _handle_http_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(SignInRequired, _handle_sign_in_required)
