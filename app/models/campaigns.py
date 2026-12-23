from datetime import date, datetime
from enum import StrEnum

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Scope(StrEnum):
    FLAGGED_AND_PRIVILEGED = "flagged_and_privileged"
    ALL = "all"


class CampaignStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class Outcome(StrEnum):
    KEEP = "keep"
    REVOKE = "revoke"


def _belongs_to(table: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organisation_id", column], [f"{table}.organisation_id", f"{table}.id"]
    )


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        _belongs_to("snapshots", "snapshot_id"),
        _belongs_to("users", "fallback_reviewer_id"),
        _belongs_to("users", "created_by"),
        _belongs_to("users", "closed_by"),
    )

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    snapshot_id: Mapped[int]
    name: Mapped[str]
    applications: Mapped[list[str]] = mapped_column(JSONB)
    scope: Mapped[str]
    fallback_reviewer_id: Mapped[int]
    due_on: Mapped[date]
    status: Mapped[str]
    created_by: Mapped[int]
    created_at: Mapped[datetime]
    closed_by: Mapped[int | None]
    closed_at: Mapped[datetime | None]

    @property
    def is_open(self) -> bool:
        return self.status == CampaignStatus.OPEN


class ReviewItem(Base):
    __tablename__ = "review_items"
    __table_args__ = (
        _belongs_to("campaigns", "campaign_id"),
        _belongs_to("grants", "grant_id"),
        _belongs_to("users", "reviewer_id"),
    )

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    campaign_id: Mapped[int]
    grant_id: Mapped[int]
    reviewer_id: Mapped[int]
    suggestion: Mapped[str | None]
    template_draft: Mapped[str | None]


class Decision(Base):
    __tablename__ = "decisions"
    __table_args__ = (
        _belongs_to("review_items", "review_item_id"),
        _belongs_to("users", "decided_by"),
    )

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    review_item_id: Mapped[int]
    outcome: Mapped[str]
    reason: Mapped[str | None]
    used_ai_draft: Mapped[bool] = mapped_column(default=False)
    decided_by: Mapped[int]
    decided_at: Mapped[datetime]
