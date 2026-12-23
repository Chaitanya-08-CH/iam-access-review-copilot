"""Runs the rules on a new snapshot, and reads the findings back."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import case, func, insert, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.models import (
    Account,
    Campaign,
    CampaignStatus,
    ConflictRule,
    Decision,
    Finding,
    Grant,
    Identity,
    Outcome,
    ReviewItem,
    Snapshot,
)
from app.rules import RULES, describe
from app.rules.base import (
    AccountData,
    Conflict,
    Facts,
    GrantData,
    Rule,
    RuleName,
    Severity,
    SnapshotData,
)
from app.services.paging import PAGE_SIZE, PagePosition, find_page

_RULE_ORDER = case({name.value: index for index, name in enumerate(RULES)}, value=Finding.rule)


@dataclass(frozen=True)
class ShownFinding:
    rule: Rule
    application: str
    username: str
    person: str | None
    evidence: list[tuple[str, str]]


@dataclass(frozen=True)
class FindingPage:
    findings: Sequence[ShownFinding]
    position: PagePosition


def analyse(db: Session, snapshot: Snapshot, dormant_days: int) -> int:
    """Save what the rules find in the current transaction, and return how many there are."""
    data = _load(db, snapshot, dormant_days)
    values = [
        {
            "organisation_id": snapshot.organisation_id,
            "snapshot_id": snapshot.id,
            "account_id": match.account_id,
            "grant_id": match.grant_id,
            "rule": rule.name.value,
            "severity": rule.severity.value,
            "facts": match.facts,
        }
        for rule in RULES.values()
        for match in rule.find(data)
    ]
    if values:
        db.execute(insert(Finding), values)
    return len(values)


def _load(db: Session, snapshot: Snapshot, dormant_days: int) -> SnapshotData:
    revoked = _earlier_revokes(db, snapshot.taken_on)
    grants: dict[int, list[GrantData]] = defaultdict(list)
    for grant, application, username in db.execute(
        select(Grant, Account.application, Account.username)
        .join(Account, Account.id == Grant.account_id)
        .where(Account.snapshot_id == snapshot.id)
        .order_by(Grant.id)
    ):
        revoked_on = revoked.get((application, username, grant.entitlement))
        grants[grant.account_id].append(
            GrantData(grant.id, grant.entitlement, grant.is_privileged, revoked_on)
        )
    accounts = [
        AccountData(
            id=account.id,
            identity_id=account.identity_id,
            identity_status=status,
            application=account.application,
            is_enabled=account.is_enabled,
            mfa_enabled=account.mfa_enabled,
            created_on=account.created_on,
            last_sign_in_on=account.last_sign_in_on,
            last_sign_in_known=account.last_sign_in_known,
            grants=tuple(grants[account.id]),
        )
        for account, status in db.execute(
            select(Account, Identity.status)
            .outerjoin(Identity, Identity.id == Account.identity_id)
            .where(Account.snapshot_id == snapshot.id)
            .order_by(Account.id)
        )
    ]
    conflicts = [
        Conflict(
            rule.application_a,
            rule.entitlement_a,
            rule.application_b,
            rule.entitlement_b,
            rule.reason,
        )
        for rule in db.scalars(select(ConflictRule).order_by(ConflictRule.id))
    ]
    return SnapshotData(snapshot.taken_on, dormant_days, accounts, conflicts)


def _earlier_revokes(db: Session, taken_on: date) -> dict[tuple[str, str, str], date]:
    """The day each access was last revoked, unless a later campaign decided to keep it.

    Only the day of the export is known, so a campaign that closed on that day counts as earlier.
    """
    next_day = datetime.combine(taken_on + timedelta(days=1), time(), UTC)
    access = (Account.application, Account.username, Grant.entitlement)
    last_decisions = db.execute(
        select(*access, Decision.outcome, Campaign.closed_at)
        .join(ReviewItem, ReviewItem.id == Decision.review_item_id)
        .join(Campaign, Campaign.id == ReviewItem.campaign_id)
        .join(Grant, Grant.id == ReviewItem.grant_id)
        .join(Account, Account.id == Grant.account_id)
        .where(Campaign.status == CampaignStatus.CLOSED.value, Campaign.closed_at < next_day)
        .ext(distinct_on(*access))
        .order_by(*access, Campaign.closed_at.desc(), Decision.id.desc())
    )
    return {
        (application, username, entitlement): closed_at.astimezone(UTC).date()
        for application, username, entitlement, outcome, closed_at in last_decisions
        if outcome == Outcome.REVOKE and closed_at is not None
    }


def group_by_grant(db: Session, snapshot_id: int) -> dict[int, list[tuple[Rule, Facts]]]:
    """What was found about each grant, most serious first.

    A finding about a whole account counts for each of its grants.
    """
    found: dict[int, list[tuple[Rule, Facts]]] = defaultdict(list)
    rows = db.execute(
        select(Grant.id, Finding)
        .join(
            Finding,
            (Finding.account_id == Grant.account_id)
            & or_(Finding.grant_id.is_(None), Finding.grant_id == Grant.id),
        )
        .where(Finding.snapshot_id == snapshot_id)
        .order_by(Grant.id, _RULE_ORDER, Finding.id)
    )
    for grant_id, finding in rows:
        found[grant_id].append((RULES[RuleName(finding.rule)], finding.facts))
    return found


def list_for_grant(db: Session, grant: Grant) -> list[tuple[Rule, list[tuple[str, str]]]]:
    """The findings about one grant, each with its evidence in words."""
    rows = db.scalars(
        select(Finding)
        .where(
            Finding.account_id == grant.account_id,
            or_(Finding.grant_id.is_(None), Finding.grant_id == grant.id),
        )
        .order_by(_RULE_ORDER, Finding.id)
    )
    rules = [(RULES[RuleName(finding.rule)], finding.facts) for finding in rows]
    return [(rule, describe(rule, facts)) for rule, facts in rules]


def count_by_rule(db: Session, snapshot_id: int) -> dict[RuleName, int]:
    """Every rule, including those that found nothing."""
    counted = db.execute(
        select(Finding.rule, func.count())
        .where(Finding.snapshot_id == snapshot_id)
        .group_by(Finding.rule)
    )
    counts = dict.fromkeys(RULES, 0)
    counts.update({RuleName(rule): count for rule, count in counted})
    return counts


def list_findings(
    db: Session, snapshot_id: int, *, severity: Severity | None, rule: RuleName | None, page: int
) -> FindingPage:
    conditions = [Finding.snapshot_id == snapshot_id]
    if severity:
        conditions.append(Finding.severity == severity.value)
    if rule:
        conditions.append(Finding.rule == rule.value)
    total = db.scalar(select(func.count()).select_from(Finding).where(*conditions))
    position = find_page(page, total or 0)
    rows = db.execute(
        select(Finding, Account.application, Account.username, Identity.full_name)
        .join(Account, Account.id == Finding.account_id)
        .outerjoin(Identity, Identity.id == Account.identity_id)
        .where(*conditions)
        .order_by(_RULE_ORDER, Identity.full_name, Account.application, Finding.id)
        .limit(PAGE_SIZE)
        .offset(position.offset)
    )
    findings = []
    for finding, application, username, person in rows:
        found_by = RULES[RuleName(finding.rule)]
        findings.append(
            ShownFinding(found_by, application, username, person, describe(found_by, finding.facts))
        )
    return FindingPage(findings, position)
