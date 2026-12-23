from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Snapshot(Base):
    __tablename__ = "snapshots"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organisation_id", "imported_by"], ["users.organisation_id", "users.id"]
        ),
    )

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    name: Mapped[str]
    source: Mapped[str]
    taken_on: Mapped[date]
    imported_by: Mapped[int | None]
    imported_at: Mapped[datetime]


class Identity(Base):
    __tablename__ = "identities"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organisation_id", "snapshot_id"], ["snapshots.organisation_id", "snapshots.id"]
        ),
    )

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    snapshot_id: Mapped[int]
    employee_id: Mapped[str]
    full_name: Mapped[str]
    email: Mapped[str]
    department: Mapped[str]
    status: Mapped[str]
    manager_employee_id: Mapped[str | None]


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organisation_id", "snapshot_id"], ["snapshots.organisation_id", "snapshots.id"]
        ),
        sa.ForeignKeyConstraint(
            ["organisation_id", "snapshot_id", "identity_id"],
            ["identities.organisation_id", "identities.snapshot_id", "identities.id"],
        ),
    )

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    snapshot_id: Mapped[int]
    identity_id: Mapped[int | None]  # null means no person matches this account
    application: Mapped[str]
    username: Mapped[str]
    is_enabled: Mapped[bool]
    mfa_enabled: Mapped[bool | None]  # null means the system gave no data
    created_on: Mapped[date]
    last_sign_in_on: Mapped[date | None]  # null means never, if last_sign_in_known
    last_sign_in_known: Mapped[bool]


class Grant(Base):
    __tablename__ = "grants"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organisation_id", "account_id"], ["accounts.organisation_id", "accounts.id"]
        ),
    )

    id: Mapped[int] = mapped_column(sa.Identity(always=True), primary_key=True)
    organisation_id: Mapped[int]
    account_id: Mapped[int]
    entitlement: Mapped[str]
    is_privileged: Mapped[bool]
