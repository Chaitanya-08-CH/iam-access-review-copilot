"""Creating and changing users inside one organisation."""

import re
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import Conflict, Invalid, NotFound
from app.models import Role, User
from app.models.audit import Details
from app.security.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, hash_password
from app.services import audit, sessions
from app.services.audit import Action

MAX_NAME_LENGTH = 100
MAX_EMAIL_LENGTH = 254
EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(\.[a-z0-9-]+)+")


def normalise_email(value: str) -> str | None:
    """Return the address in the form it is stored in, or None if it isn't one."""
    email = value.strip().lower()
    return email if len(email) <= MAX_EMAIL_LENGTH and EMAIL.fullmatch(email) else None


def parse_role(value: str) -> Role | None:
    return Role(value) if value in Role else None


def list_users(db: Session) -> Sequence[User]:
    return db.scalars(select(User).order_by(User.display_name, User.id)).all()


def build_user(
    *, organisation_id: int, email: str, display_name: str, role: str, password: str
) -> User:
    """Check every value first, so that the form can show all the problems at once."""
    fields: dict[str, str] = {}
    clean_email = normalise_email(email)
    clean_name = display_name.strip()
    clean_role = parse_role(role)
    if not clean_email:
        fields["email"] = "Enter an email address, such as name@example.com."
    if not clean_name or len(clean_name) > MAX_NAME_LENGTH or not clean_name.isprintable():
        fields["display_name"] = f"Enter a name of up to {MAX_NAME_LENGTH} characters."
    if not clean_role:
        fields["role"] = "Choose a role."
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        fields["password"] = (
            f"Use {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters for the password."
        )
    if fields or not clean_email or not clean_role:
        raise Invalid(fields=fields)
    return User(
        organisation_id=organisation_id,
        email=clean_email,
        display_name=clean_name,
        password_hash=hash_password(password),
        role=clean_role,
        is_active=True,
        created_at=datetime.now(UTC),
    )


def create_user(
    db: Session,
    *,
    organisation_id: int,
    actor_id: int | None,
    email: str,
    display_name: str,
    role: str,
    password: str,
) -> User:
    user = build_user(
        organisation_id=organisation_id,
        email=email,
        display_name=display_name,
        role=role,
        password=password,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        # It may belong to another organisation, so this doesn't say that an account exists.
        raise Invalid(fields={"email": "This email address can't be used."}) from error
    audit.record(
        db,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action=Action.USER_CREATED,
        object_type="user",
        object_id=user.id,
        details={"role": user.role.value},
    )
    db.commit()
    return user


def change_user(
    db: Session, *, organisation_id: int, actor_id: int, user_id: int, role: str, is_active: bool
) -> None:
    new_role = parse_role(role)
    if not new_role:
        raise Invalid("Choose a role.")
    # Locked first, so that two admins can't remove each other at the same moment.
    audit.lock_organisation(db, organisation_id)
    user = db.scalar(
        select(User).where(User.id == user_id, User.organisation_id == organisation_id)
    )
    if user is None:
        raise NotFound
    if (user.role, user.is_active) == (new_role, is_active):
        return
    stays_admin = new_role is Role.ADMIN and is_active
    if _is_last_active_admin(db, user) and not stays_admin:
        raise Conflict("This is the last active admin. Make someone else an admin first.")

    details: Details = {
        "old_role": user.role.value,
        "new_role": new_role.value,
        "was_active": user.is_active,
        "is_active": is_active,
    }
    user.role = new_role
    user.is_active = is_active
    if not is_active:
        sessions.end_all_sessions(db, user)
    audit.record(
        db,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action=Action.USER_CHANGED,
        object_type="user",
        object_id=user.id,
        details=details,
    )
    db.commit()


def _is_last_active_admin(db: Session, user: User) -> bool:
    if user.role is not Role.ADMIN or not user.is_active:
        return False
    admins = select(func.count()).where(User.role == Role.ADMIN, User.is_active)
    return db.scalar(admins) == 1
