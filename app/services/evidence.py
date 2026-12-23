"""The files an auditor or the team that removes access can download from a closed campaign."""

import csv
import hashlib
import io
import json
import zipfile
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.errors import Conflict
from app.models import (
    Account,
    AuditEvent,
    Campaign,
    Decision,
    Finding,
    Grant,
    Identity,
    Outcome,
    ReviewItem,
    User,
)
from app.services import audit
from app.services.audit import Action
from app.services.campaigns import find_campaign
from app.services.review_items import CurrentDecision, is_current

MANIFEST = "manifest.json"
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

ACCESS_COLUMNS = ("person", "employee_id", "application", "username", "entitlement")
REVOCATION_COLUMNS = (*ACCESS_COLUMNS, "reason", "decided_by", "decided_at")
DECISION_COLUMNS = (
    "review_item",
    *ACCESS_COLUMNS,
    "privileged",
    "reviewer",
    "outcome",
    "reason",
    "used_ai_draft",
    "decided_by",
    "decided_at",
    "final",
)
FINDING_COLUMNS = ("rule", "severity", *ACCESS_COLUMNS, "facts")

_ACCESS = (
    Identity.full_name,
    Identity.employee_id,
    Account.application,
    Account.username,
    Grant.entitlement,
)


def export_revocations(
    db: Session, *, organisation_id: int, actor_id: int, campaign_id: int
) -> bytes:
    campaign = _find_closed(db, organisation_id, campaign_id)
    _record_export(db, campaign, actor_id, "revocations")
    content = _revocations(db, campaign)
    db.commit()
    return content


def export_pack(db: Session, *, organisation_id: int, actor_id: int, campaign_id: int) -> bytes:
    """Build the ZIP. Its audit events end with this export, so the pack shows who made it."""
    campaign = _find_closed(db, organisation_id, campaign_id)
    # This also keeps new events out until the pack is complete.
    _record_export(db, campaign, actor_id, "evidence_pack")
    verification = audit.verify(db)
    events = db.scalars(select(AuditEvent).order_by(AuditEvent.sequence)).all()
    files = {
        "decisions.csv": _decisions(db, campaign),
        "findings.csv": _findings(db, campaign),
        "revocations.csv": _revocations(db, campaign),
        "audit_events.jsonl": _audit_lines(events),
    }
    manifest = {
        "campaign": {"id": campaign.id, "name": campaign.name},
        "created_at": _moment(datetime.now(UTC)),
        "files": {name: hashlib.sha256(content).hexdigest() for name, content in files.items()},
        "audit_log": {
            "events": len(events),
            "final_hash": events[-1].event_hash,
            "intact": verification.is_intact,
            "first_problem_at": verification.broken_at,
        },
    }
    files[MANIFEST] = json.dumps(manifest, indent=2, ensure_ascii=False).encode()
    db.commit()
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return pack.getvalue()


def _find_closed(db: Session, organisation_id: int, campaign_id: int) -> Campaign:
    campaign = find_campaign(db, organisation_id, campaign_id)
    if campaign.is_open:
        raise Conflict("Decisions can still change. Close the campaign before you download them.")
    return campaign


def _record_export(db: Session, campaign: Campaign, actor_id: int, kind: str) -> None:
    audit.record(
        db,
        organisation_id=campaign.organisation_id,
        actor_id=actor_id,
        action=Action.EVIDENCE_EXPORTED,
        object_type="campaign",
        object_id=campaign.id,
        details={"file": kind},
    )


def _revocations(db: Session, campaign: Campaign) -> bytes:
    rows = db.execute(
        select(*_ACCESS, CurrentDecision.reason, User.display_name, CurrentDecision.decided_at)
        .select_from(ReviewItem)
        .join(CurrentDecision, is_current)
        .join(Grant, Grant.id == ReviewItem.grant_id)
        .join(Account, Account.id == Grant.account_id)
        .outerjoin(Identity, Identity.id == Account.identity_id)
        .join(User, User.id == CurrentDecision.decided_by)
        .where(
            ReviewItem.campaign_id == campaign.id,
            CurrentDecision.outcome == Outcome.REVOKE.value,
        )
        .order_by(Account.application, Account.username, Grant.entitlement)
    )
    return write_csv(REVOCATION_COLUMNS, rows)


def _decisions(db: Session, campaign: Campaign) -> bytes:
    """Every decision, including those that were changed later."""
    reviewer = aliased(User)
    rows = db.execute(
        select(
            ReviewItem.id,
            *_ACCESS,
            Grant.is_privileged,
            reviewer.display_name,
            Decision.outcome,
            Decision.reason,
            Decision.used_ai_draft,
            User.display_name,
            Decision.decided_at,
            Decision.id == CurrentDecision.id,
        )
        .select_from(ReviewItem)
        .join(Decision, Decision.review_item_id == ReviewItem.id)
        .join(CurrentDecision, is_current)
        .join(Grant, Grant.id == ReviewItem.grant_id)
        .join(Account, Account.id == Grant.account_id)
        .outerjoin(Identity, Identity.id == Account.identity_id)
        .join(reviewer, reviewer.id == ReviewItem.reviewer_id)
        .join(User, User.id == Decision.decided_by)
        .where(ReviewItem.campaign_id == campaign.id)
        .order_by(ReviewItem.id, Decision.id)
    )
    return write_csv(DECISION_COLUMNS, rows)


def _findings(db: Session, campaign: Campaign) -> bytes:
    """Everything the rules found in the campaign's applications."""
    rows = db.execute(
        select(Finding.rule, Finding.severity, *_ACCESS, Finding.facts)
        .join(Account, Account.id == Finding.account_id)
        .outerjoin(Grant, Grant.id == Finding.grant_id)
        .outerjoin(Identity, Identity.id == Account.identity_id)
        .where(
            Finding.snapshot_id == campaign.snapshot_id,
            Account.application.in_(campaign.applications),
        )
        .order_by(Finding.id)
    )
    return write_csv(FINDING_COLUMNS, rows)


def _audit_lines(events: Sequence[AuditEvent]) -> bytes:
    """One event per line, with exactly the values its hash covers, so anyone can recompute it."""
    return "".join(
        json.dumps(
            audit.hashed_content(event) | {"event_hash": event.event_hash}, ensure_ascii=False
        )
        + "\n"
        for event in events
    ).encode()


def write_csv(columns: Sequence[str], rows: Iterable[Sequence[object]]) -> bytes:
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(columns)
    writer.writerows([_cell(value) for value in row] for row in rows)
    # The marker at the start makes Excel read names such as "Zoë" correctly.
    return text.getvalue().encode("utf-8-sig")


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return _moment(value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = str(value)
    # A spreadsheet would run this as a formula. The apostrophe makes it plain text.
    return f"'{text}" if text.startswith(FORMULA_STARTS) else text


def _moment(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds")
