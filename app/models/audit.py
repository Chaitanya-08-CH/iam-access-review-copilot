from datetime import datetime

from sqlalchemy import ForeignKeyConstraint, Identity
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# Whole numbers, text, booleans and null come back from jsonb exactly as they were stored.
# Decimals might not, and that would break the hash.
type Details = dict[str, str | int | bool | None]


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organisation_id", "actor_id"], ["users.organisation_id", "users.id"]
        ),
    )

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    sequence: Mapped[int]
    occurred_at: Mapped[datetime]
    actor_id: Mapped[int | None]
    action: Mapped[str]
    object_type: Mapped[str]
    object_id: Mapped[str]
    details: Mapped[Details] = mapped_column(JSONB)
    previous_hash: Mapped[str]
    event_hash: Mapped[str]
