"""Password hashing with Argon2id."""

import secrets
from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher()
# Each check uses 64 MB of memory, so a burst of sign-ins has to wait its turn.
_slots = BoundedSemaphore(4)
_unknown_user_hash = _hasher.hash(secrets.token_hex(32))


def password_length_problem(password: str) -> str | None:
    if MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return None
    return f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters for the password."


def hash_password(password: str) -> str:
    with _slots:
        return _hasher.hash(password)


def password_matches(password_hash: str | None, password: str) -> bool:
    """Check a password. Pass None for an unknown user, so that it takes just as long."""
    if len(password) > MAX_PASSWORD_LENGTH:
        return False
    with _slots:
        try:
            _hasher.verify(password_hash or _unknown_user_hash, password)
        except VerifyMismatchError:
            return False
    return password_hash is not None


def generate_password() -> str:
    return secrets.token_urlsafe(15)
