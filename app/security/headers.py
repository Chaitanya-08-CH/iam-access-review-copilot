"""Security headers sent with every response."""

from collections.abc import Awaitable, Callable

from fastapi import Request
from fastapi.responses import Response

from app.error_pages import unexpected_error_page

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
        "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}
HTTPS_ONLY = "max-age=31536000"  # one year


async def add_security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # Unexpected errors are caught here so that their page also gets the headers.
    try:
        response = await call_next(request)
    except Exception as error:
        response = unexpected_error_page(request, error)
    for name, value in HEADERS.items():
        response.headers.setdefault(name, value)
    if request.app.state.settings.cookie_secure:
        response.headers["Strict-Transport-Security"] = HTTPS_ONLY
    return response
