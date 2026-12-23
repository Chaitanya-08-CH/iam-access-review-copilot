"""Saving and reading snapshots. A saved snapshot never changes."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import Invalid, NotFound
from app.models import Account, Grant, Identity, Snapshot, User
from app.services import audit, findings
from app.services.audit import Action
from app.services.imports import SnapshotFiles, SnapshotRows, parse_date, read_files
from app.services.paging import PAGE_SIZE, PagePosition, find_page

MAX_NAME_LENGTH = 100


@dataclass(frozen=True)
class SnapshotSummary:
    snapshot: Snapshot
    imported_by: str | None
    identities: int
    accounts: int
    grants: int
    without_owner: int
    unknown_mfa: int
    unknown_sign_in: int


@dataclass(frozen=True)
class SnapshotPage:
    snapshots: Sequence[tuple[Snapshot, str | None]]  # each with the name of who imported it
    position: PagePosition


def import_snapshot(
    db: Session,
    *,
    organisation_id: int,
    actor_id: int | None,
    name: str,
    taken_on: str,
    files: SnapshotFiles,
    dormant_days: int,
) -> int:
    """Check the files, save them as one snapshot and run the rules on it.

    Either all of this is saved, or nothing.
    """
    clean_name, day = _check_form(name, taken_on)
    rows = read_files(files, day)

    snapshot = Snapshot(
        organisation_id=organisation_id,
        name=clean_name,
        source="csv",
        taken_on=day,
        imported_by=actor_id,
        imported_at=datetime.now(UTC),
    )
    db.add(snapshot)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise Invalid(fields={"name": "Another snapshot already has this name."}) from error
    _save_rows(db, organisation_id, snapshot.id, rows)
    finding_count = findings.analyse(db, snapshot, dormant_days)
    audit.record(
        db,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action=Action.SNAPSHOT_IMPORTED,
        object_type="snapshot",
        object_id=snapshot.id,
        details={
            "source": "csv",
            "identities": len(rows.identities),
            "accounts": len(rows.accounts),
            "grants": len(rows.grants),
            "findings": finding_count,
        },
    )
    db.commit()
    return snapshot.id


def _check_form(name: str, taken_on: str) -> tuple[str, date]:
    fields: dict[str, str] = {}
    clean_name = name.strip()
    if not clean_name or len(clean_name) > MAX_NAME_LENGTH or not clean_name.isprintable():
        fields["name"] = f"Enter a name of up to {MAX_NAME_LENGTH} characters."
    day = parse_date(taken_on)
    # A day ahead of UTC is allowed, because it may already be tomorrow where the user is.
    if day is None or day > datetime.now(UTC).date() + timedelta(days=1):
        fields["taken_on"] = "Enter the day the files were exported. It can't be in the future."
    if fields or day is None:
        raise Invalid(fields=fields)
    return clean_name, day


def _save_rows(db: Session, organisation_id: int, snapshot_id: int, rows: SnapshotRows) -> None:
    shared = {"organisation_id": organisation_id, "snapshot_id": snapshot_id}
    # The IDs come back in the order of the rows, so each one can be matched to its row.
    identity_ids = db.scalars(
        insert(Identity).returning(Identity.id, sort_by_parameter_order=True),
        [shared | row.__dict__ for row in rows.identities],
    ).all()
    id_for_employee = {
        row.employee_id: identity_id
        for row, identity_id in zip(rows.identities, identity_ids, strict=True)
    }
    account_values = [
        shared
        | {name: value for name, value in row.__dict__.items() if name != "employee_id"}
        | {"identity_id": id_for_employee[row.employee_id] if row.employee_id else None}
        for row in rows.accounts
    ]
    account_ids = db.scalars(
        insert(Account).returning(Account.id, sort_by_parameter_order=True), account_values
    ).all()
    id_for_account = {
        (row.application, row.username): account_id
        for row, account_id in zip(rows.accounts, account_ids, strict=True)
    }
    db.execute(
        insert(Grant),
        [
            {
                "organisation_id": organisation_id,
                "account_id": id_for_account[row.application, row.username],
                "entitlement": row.entitlement,
                "is_privileged": row.is_privileged,
            }
            for row in rows.grants
        ],
    )


def list_snapshots(db: Session, page: int) -> SnapshotPage:
    position = find_page(page, db.scalar(select(func.count()).select_from(Snapshot)) or 0)
    rows = db.execute(
        select(Snapshot, User.display_name)
        .outerjoin(User, User.id == Snapshot.imported_by)
        .order_by(Snapshot.taken_on.desc(), Snapshot.id.desc())
        .limit(PAGE_SIZE)
        .offset(position.offset)
    )
    return SnapshotPage([(snapshot, name) for snapshot, name in rows], position)


def get_summary(db: Session, organisation_id: int, snapshot_id: int) -> SnapshotSummary:
    found = db.execute(
        select(Snapshot, User.display_name)
        .outerjoin(User, User.id == Snapshot.imported_by)
        .where(Snapshot.id == snapshot_id, Snapshot.organisation_id == organisation_id)
    ).one_or_none()
    if found is None:
        raise NotFound
    snapshot, imported_by = found
    identities = db.scalar(select(func.count()).where(Identity.snapshot_id == snapshot_id))
    accounts, without_owner, unknown_mfa, unknown_sign_in = db.execute(
        select(
            func.count(),
            func.count().filter(Account.identity_id.is_(None)),
            func.count().filter(Account.mfa_enabled.is_(None)),
            func.count().filter(~Account.last_sign_in_known),
        ).where(Account.snapshot_id == snapshot_id)
    ).one()
    grants = db.scalar(
        select(func.count())
        .select_from(Grant)
        .join(Account, Account.id == Grant.account_id)
        .where(Account.snapshot_id == snapshot_id)
    )
    return SnapshotSummary(
        snapshot=snapshot,
        imported_by=imported_by,
        identities=identities or 0,
        accounts=accounts,
        grants=grants or 0,
        without_owner=without_owner,
        unknown_mfa=unknown_mfa,
        unknown_sign_in=unknown_sign_in,
    )
