"""The append-only audit log. Each event's hash covers the event and the hash before it."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, Organisation, User
from app.models.audit import Details
from app.services.paging import PAGE_SIZE, PagePosition, find_page

FIRST_PREVIOUS_HASH = "0" * 64


class Action(StrEnum):
    ORGANISATION_CREATED = "organisation_created"
    SIGNED_IN = "signed_in"
    SIGN_IN_FAILED = "sign_in_failed"
    SIGNED_OUT = "signed_out"
    PASSWORD_CHANGED = "password_changed"  # noqa: S105  # an event name
    SNAPSHOT_IMPORTED = "snapshot_imported"
    CAMPAIGN_LAUNCHED = "campaign_launched"
    CAMPAIGN_CLOSED = "campaign_closed"
    DECISION_SAVED = "decision_saved"
    EVIDENCE_EXPORTED = "evidence_exported"
    USER_CREATED = "user_created"
    USER_CHANGED = "user_changed"


def record(
    db: Session,
    *,
    organisation_id: int,
    actor_id: int | None,
    action: Action,
    object_type: str,
    object_id: int,
    details: Details | None = None,
) -> None:
    """Add an event to the current transaction. The caller commits it with the change itself."""
    lock_organisation(db, organisation_id)
    last = db.scalar(select(AuditEvent).order_by(AuditEvent.sequence.desc()).limit(1))
    event = AuditEvent(
        organisation_id=organisation_id,
        sequence=last.sequence + 1 if last else 1,
        occurred_at=datetime.now(UTC),
        actor_id=actor_id,
        action=action.value,
        object_type=object_type,
        object_id=str(object_id),
        details=details or {},
        previous_hash=last.event_hash if last else FIRST_PREVIOUS_HASH,
    )
    event.event_hash = calculate_hash(event)
    db.add(event)
    db.flush()


def lock_organisation(db: Session, organisation_id: int) -> None:
    """Make other changes in this organisation wait until this transaction ends."""
    db.execute(
        select(Organisation.id)
        .where(Organisation.id == organisation_id)
        .with_for_update(key_share=True)
    )


def hashed_content(event: AuditEvent) -> dict[str, object]:
    """Everything the hash of an event covers."""
    return {
        "organisation_id": event.organisation_id,
        "sequence": event.sequence,
        "occurred_at": event.occurred_at.astimezone(UTC).isoformat(timespec="microseconds"),
        "actor_id": event.actor_id,
        "action": event.action,
        "object_type": event.object_type,
        "object_id": event.object_id,
        "details": event.details,
        "previous_hash": event.previous_hash,
    }


def calculate_hash(event: AuditEvent) -> str:
    encoded = json.dumps(hashed_content(event), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class Verification:
    event_count: int
    broken_at: int | None  # the first sequence number that is missing or was changed

    @property
    def is_intact(self) -> bool:
        return self.broken_at is None


def verify(db: Session) -> Verification:
    previous_hash = FIRST_PREVIOUS_HASH
    count = 0
    query = select(AuditEvent).order_by(AuditEvent.sequence).execution_options(yield_per=500)
    # Closed explicitly, because a broken chain stops the loop before the last row.
    with db.scalars(query) as events:
        for event in events:
            expected_sequence = count + 1
            if (
                event.sequence != expected_sequence
                or event.previous_hash != previous_hash
                or event.event_hash != calculate_hash(event)
            ):
                return Verification(count, broken_at=expected_sequence)
            previous_hash = event.event_hash
            count += 1
    return Verification(count, broken_at=None)


@dataclass(frozen=True)
class Page:
    events: Sequence[tuple[AuditEvent, str | None]]  # each with the name of who did it
    position: PagePosition


def list_events(db: Session, action: Action | None, page: int) -> Page:
    """Newest first. A page past the end shows the last page."""
    count_query = select(func.count()).select_from(AuditEvent)
    query = select(AuditEvent, User.display_name).outerjoin(User, User.id == AuditEvent.actor_id)
    if action:
        count_query = count_query.where(AuditEvent.action == action.value)
        query = query.where(AuditEvent.action == action.value)
    position = find_page(page, db.scalar(count_query) or 0)
    rows = db.execute(
        query.order_by(AuditEvent.sequence.desc()).limit(PAGE_SIZE).offset(position.offset)
    )
    return Page([(event, name) for event, name in rows], position)
