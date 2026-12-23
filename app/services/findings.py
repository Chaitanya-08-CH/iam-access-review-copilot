"""Runs the rules on a new snapshot, and reads the findings back."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import case, func, insert, select
from sqlalchemy.orm import Session

from app.models import Account, ConflictRule, Finding, Grant, Identity, Snapshot
from app.rules import RULES, describe
from app.rules.base import AccountData, Conflict, GrantData, Rule, RuleName, Severity, SnapshotData
from app.services.paging import PAGE_SIZE, PagePosition, find_page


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
    grants: dict[int, list[GrantData]] = defaultdict(list)
    for grant_id, account_id, entitlement, is_privileged in db.execute(
        select(Grant.id, Grant.account_id, Grant.entitlement, Grant.is_privileged)
        .join(Account, Account.id == Grant.account_id)
        .where(Account.snapshot_id == snapshot.id)
        .order_by(Grant.id)
    ):
        grants[account_id].append(GrantData(grant_id, entitlement, is_privileged))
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
    rule_order = case({name.value: index for index, name in enumerate(RULES)}, value=Finding.rule)
    rows = db.execute(
        select(Finding, Account.application, Account.username, Identity.full_name)
        .join(Account, Account.id == Finding.account_id)
        .outerjoin(Identity, Identity.id == Account.identity_id)
        .where(*conditions)
        .order_by(rule_order, Identity.full_name, Account.application, Finding.id)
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
