"""Server-side sessions. The database holds only a hash of the browser's token."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.db import SessionFactory, organisation_session
from app.models import Organisation, Role, User, UserSession

IDLE_LIMIT = timedelta(minutes=30)
TOTAL_LIMIT = timedelta(hours=8)
# Saving the time of every request would mean a write per page, so it is saved once a minute.
SAVE_ACTIVITY_AFTER = timedelta(minutes=1)


@dataclass(frozen=True)
class Viewer:
    """The signed-in user, as it is on this request."""

    user_id: int
    organisation_id: int
    organisation_name: str
    display_name: str
    role: Role


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user: User) -> str:
    """Add a session to the current transaction and return the token for the cookie."""
    now = datetime.now(UTC)
    db.execute(delete(UserSession).where(UserSession.expires_at <= now))
    token = secrets.token_urlsafe(32)
    db.add(
        UserSession(
            token_hash=_hash(token),
            organisation_id=user.organisation_id,
            user_id=user.id,
            created_at=now,
            last_seen_at=now,
            expires_at=now + TOTAL_LIMIT,
        )
    )
    return token


def end_session(db: Session, token: str) -> None:
    db.execute(delete(UserSession).where(UserSession.token_hash == _hash(token)))


def end_all_sessions(db: Session, user: User) -> None:
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))


def find_viewer(factory: SessionFactory, token: str) -> Viewer | None:
    token_hash = _hash(token)
    with factory() as db:
        organisation_id = db.scalar(text("SELECT organisation_for_session(:h)"), {"h": token_hash})
    if organisation_id is None:
        return None

    now = datetime.now(UTC)
    with organisation_session(factory, organisation_id) as db:
        row = db.execute(
            select(UserSession, User, Organisation)
            .join(User, User.id == UserSession.user_id)
            .join(Organisation, Organisation.id == UserSession.organisation_id)
            .where(
                UserSession.token_hash == token_hash,
                UserSession.expires_at > now,
                UserSession.last_seen_at > now - IDLE_LIMIT,
                User.is_active,
            )
        ).one_or_none()
        if row is None:
            return None
        session, user, organisation = row
        if session.last_seen_at <= now - SAVE_ACTIVITY_AFTER:
            session.last_seen_at = now
            db.commit()
        return Viewer(
            user_id=user.id,
            organisation_id=organisation.id,
            organisation_name=organisation.name,
            display_name=user.display_name,
            role=user.role,
        )
