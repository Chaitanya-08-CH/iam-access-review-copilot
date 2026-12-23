"""Proves that a form was sent from one of our own pages.

The token is a signature over the browser's session cookie, or over a random cookie
before sign-in. Another site can make a browser send the cookie, but can't read it or
work out the signature.
"""

import hashlib
import hmac

from fastapi import Request

from app.errors import BadRequest
from app.security import cookies

FIELD = "csrf_token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def csrf_token(request: Request) -> str:
    binding = cookies.session_token(request) or cookies.form_seed(request)
    if not binding:
        return ""
    key = request.app.state.settings.secret_key.get_secret_value()
    return hmac.new(key.encode(), f"csrf:{binding}".encode(), hashlib.sha256).hexdigest()


async def verify_csrf(request: Request) -> None:
    if request.method in SAFE_METHODS:
        return
    expected = csrf_token(request)
    sent = (await request.form()).get(FIELD)
    if (
        not expected
        or not isinstance(sent, str)
        or not hmac.compare_digest(sent.encode(), expected.encode())
    ):
        raise BadRequest
