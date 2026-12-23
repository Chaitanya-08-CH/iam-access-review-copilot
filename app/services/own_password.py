"""Lets a signed-in user change their own password."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError, Invalid
from app.models import User
from app.security.passwords import hash_password, password_length_problem, password_matches
from app.security.rate_limit import RateLimiter
from app.services import audit, sessions
from app.services.audit import Action
from app.services.sessions import Viewer


class TooManyPasswordAttempts(AppError):
    status = 429
    title = "Too many attempts"
    message = "The current password was wrong too many times. Wait 15 minutes and try again."


def change_own_password(
    db: Session, limiter: RateLimiter, viewer: Viewer, *, current: str, new: str, repeated: str
) -> str:
    """Save the new password, end every session, and return the token of a new one."""
    fields: dict[str, str] = {}
    length_problem = password_length_problem(new)
    if length_problem:
        fields["new_password"] = length_problem
    elif new == current:
        fields["new_password"] = "Choose a password different from the current one."  # noqa: S105
    elif new != repeated:
        fields["repeated_password"] = "The two new passwords are not the same."  # noqa: S105
    if fields:
        raise Invalid(fields=fields)

    # Someone who finds an unlocked computer must not be able to guess the current password.
    key = str(viewer.user_id)
    if not limiter.try_add(key):
        raise TooManyPasswordAttempts
    user = db.scalars(
        select(User).where(
            User.id == viewer.user_id, User.organisation_id == viewer.organisation_id
        )
    ).one()
    if not password_matches(user.password_hash, current):
        raise Invalid(fields={"current_password": "The current password is wrong."})
    limiter.clear(key)

    user.password_hash = hash_password(new)
    sessions.end_all_sessions(db, user)
    token = sessions.start_session(db, user)
    audit.record(
        db,
        organisation_id=viewer.organisation_id,
        actor_id=viewer.user_id,
        action=Action.PASSWORD_CHANGED,
        object_type="user",
        object_id=viewer.user_id,
    )
    db.commit()
    return token
