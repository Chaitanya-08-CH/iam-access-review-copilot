import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.rules.base import Facts


class ConflictRule(Base):
    __tablename__ = "sod_rules"

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int] = mapped_column(sa.ForeignKey("organisations.id"))
    application_a: Mapped[str]
    entitlement_a: Mapped[str]
    application_b: Mapped[str]
    entitlement_b: Mapped[str]
    reason: Mapped[str]


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organisation_id", "snapshot_id", "account_id"],
            ["accounts.organisation_id", "accounts.snapshot_id", "accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organisation_id", "account_id", "grant_id"],
            ["grants.organisation_id", "grants.account_id", "grants.id"],
        ),
    )

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    snapshot_id: Mapped[int]
    account_id: Mapped[int]
    grant_id: Mapped[int | None]  # null when it concerns the whole account
    rule: Mapped[str]
    severity: Mapped[str]
    facts: Mapped[Facts] = mapped_column(JSONB)
