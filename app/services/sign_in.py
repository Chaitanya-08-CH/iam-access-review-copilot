"""Signing in and out with an email address and password."""

import logging
from dataclasses import dataclass, field

from sqlalchemy import select, text

from app.db import SessionFactory, organisation_session
from app.errors import AppError, Invalid
from app.models import User
from app.security.passwords import password_matches
from app.security.rate_limit import RateLimiter
from app.services import audit, sessions
from app.services.audit import Action
from app.services.sessions import Viewer
from app.services.users import normalise_email

logger = logging.getLogger("app")

WINDOW_SECONDS = 15 * 60
FAILURES_PER_EMAIL = 5
FAILURES_PER_ADDRESS = 20


class TooManyAttempts(AppError):
    status = 429
    title = "Too many attempts"
    message = "Too many sign-in attempts. Wait 15 minutes and try again."


class WrongCredentials(Invalid):
    # The same words for every cause, so that nobody can test which addresses have accounts.
    message = "The email address or password is wrong."


@dataclass(frozen=True)
class SignInLimits:
    by_email: RateLimiter = field(
        default_factory=lambda: RateLimiter(FAILURES_PER_EMAIL, WINDOW_SECONDS)
    )
    by_address: RateLimiter = field(
        default_factory=lambda: RateLimiter(FAILURES_PER_ADDRESS, WINDOW_SECONDS)
    )


def sign_in(
    factory: SessionFactory, limits: SignInLimits, *, email: str, password: str, address: str
) -> str:
    """Return a new session token, or raise WrongCredentials or TooManyAttempts."""
    # Attempts count before the password check, so parallel guesses can't slip past the limit.
    key = email.strip().lower()
    if not limits.by_address.try_add(address) or not limits.by_email.try_add(key):
        raise TooManyAttempts

    token = _check_and_start_session(factory, normalise_email(email), password)
    limits.by_email.clear(key)
    limits.by_address.take_back(address)
    return token


def _check_and_start_session(factory: SessionFactory, email: str | None, password: str) -> str:
    organisation_id = None
    if email:
        with factory() as db:
            organisation_id = db.scalar(text("SELECT organisation_for_email(:e)"), {"e": email})
    if organisation_id is None:
        password_matches(None, password)
        logger.warning("Failed sign-in for an email address without an account")
        raise WrongCredentials

    with organisation_session(factory, organisation_id) as db:
        user = db.scalars(select(User).where(User.email == email)).one()
        failure = None
        if not password_matches(user.password_hash, password):
            failure = "wrong_password"
        elif not user.is_active:
            failure = "inactive_user"
        audit.record(
            db,
            organisation_id=organisation_id,
            actor_id=None if failure else user.id,
            action=Action.SIGN_IN_FAILED if failure else Action.SIGNED_IN,
            object_type="user",
            object_id=user.id,
            details={"cause": failure} if failure else None,
        )
        token = None if failure else sessions.start_session(db, user)
        db.commit()
    if token is None:
        raise WrongCredentials
    return token


def sign_out(factory: SessionFactory, viewer: Viewer, token: str) -> None:
    with organisation_session(factory, viewer.organisation_id) as db:
        sessions.end_session(db, token)
        audit.record(
            db,
            organisation_id=viewer.organisation_id,
            actor_id=viewer.user_id,
            action=Action.SIGNED_OUT,
            object_type="user",
            object_id=viewer.user_id,
        )
        db.commit()
