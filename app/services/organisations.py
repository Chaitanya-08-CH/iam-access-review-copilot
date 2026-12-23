"""Creating organisations. Only the commands in app/commands.py do this."""

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import SessionFactory, organisation_session
from app.errors import Conflict, Invalid
from app.models import ConflictRule, Organisation, Role
from app.rules import read_conflict_rules
from app.services import audit, users
from app.services.audit import Action


def create_organisation(
    factory: SessionFactory, *, name: str, admin_email: str, admin_name: str, admin_password: str
) -> int:
    """Create an organisation and its first admin together, and return the organisation's ID."""
    clean_name = name.strip()
    if not clean_name or not clean_name.isprintable():
        raise Invalid("Enter a name for the organisation.")
    # The ID is taken first, because the database only accepts a row for the current organisation.
    with factory() as db:
        organisation_id: int | None = db.scalar(
            text("SELECT nextval(pg_get_serial_sequence('organisations', 'id'))")
        )
    if organisation_id is None:
        raise RuntimeError("The database returned no ID")

    with organisation_session(factory, organisation_id) as db:
        db.add(Organisation(id=organisation_id, name=clean_name, created_at=datetime.now(UTC)))
        try:
            db.flush()
        except IntegrityError as error:
            raise Conflict("An organisation with this name already exists.") from error
        audit.record(
            db,
            organisation_id=organisation_id,
            actor_id=None,
            action=Action.ORGANISATION_CREATED,
            object_type="organisation",
            object_id=organisation_id,
        )
        db.add_all(
            ConflictRule(organisation_id=organisation_id, **vars(conflict))
            for conflict in read_conflict_rules()
        )
        users.create_user(
            db,
            organisation_id=organisation_id,
            actor_id=None,
            email=admin_email,
            display_name=admin_name,
            role=Role.ADMIN.value,
            password=admin_password,
        )
    return organisation_id
