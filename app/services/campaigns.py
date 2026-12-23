"""Launching, following and closing campaigns."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import case, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.errors import Conflict, Invalid, NotFound
from app.models import (
    Account,
    Campaign,
    CampaignStatus,
    Grant,
    Identity,
    Outcome,
    ReviewItem,
    Role,
    Scope,
    Snapshot,
    User,
)
from app.rules.advice import suggests_revoke, write_draft
from app.services import audit, findings
from app.services.audit import Action
from app.services.imports import parse_date
from app.services.paging import PAGE_SIZE, PagePosition, find_page
from app.services.review_items import (
    RISKIEST_FIRST,
    CurrentDecision,
    ListedItem,
    is_current,
    read_items,
    select_items,
)

MAX_NAME_LENGTH = 100
REVIEWER_ROLES = (Role.ADMIN, Role.REVIEWER)


@dataclass(frozen=True)
class LaunchForm:
    """What the admin typed, not checked yet."""

    name: str
    due_on: str
    applications: Sequence[str]
    scope: str
    fallback_reviewer_id: int | None


@dataclass(frozen=True)
class LaunchChoices:
    snapshots: Sequence[Snapshot]
    snapshot: Snapshot | None  # the chosen one, or the newest
    applications: Sequence[str]
    reviewers: Sequence[User]


@dataclass(frozen=True)
class CampaignSummary:
    campaign: Campaign
    snapshot_name: str
    total: int
    kept: int
    revoked: int

    @property
    def decided(self) -> int:
        return self.kept + self.revoked

    @property
    def undecided(self) -> int:
        return self.total - self.decided


@dataclass(frozen=True)
class CampaignPage:
    campaigns: Sequence[CampaignSummary]
    position: PagePosition


@dataclass(frozen=True)
class ReviewerProgress:
    name: str
    total: int
    decided: int


@dataclass(frozen=True)
class CampaignDetails:
    summary: CampaignSummary
    launched_by: str
    closed_by: str | None
    reviewers: Sequence[ReviewerProgress]  # most items left first
    items: Sequence[ListedItem]
    position: PagePosition


def get_launch_choices(db: Session, organisation_id: int, snapshot_id: int | None) -> LaunchChoices:
    snapshots = db.scalars(
        select(Snapshot).order_by(Snapshot.taken_on.desc(), Snapshot.id.desc())
    ).all()
    if snapshot_id is None:
        snapshot = snapshots[0] if snapshots else None
    else:
        snapshot = _get_snapshot(db, organisation_id, snapshot_id)
    return LaunchChoices(
        snapshots=snapshots,
        snapshot=snapshot,
        applications=_list_applications(db, snapshot.id) if snapshot else [],
        reviewers=db.scalars(
            select(User)
            .where(User.is_active, User.role.in_(REVIEWER_ROLES))
            .order_by(User.display_name, User.id)
        ).all(),
    )


def _get_snapshot(db: Session, organisation_id: int, snapshot_id: int) -> Snapshot:
    snapshot = db.scalar(
        select(Snapshot).where(
            Snapshot.id == snapshot_id, Snapshot.organisation_id == organisation_id
        )
    )
    if snapshot is None:
        raise NotFound
    return snapshot


def _list_applications(db: Session, snapshot_id: int) -> Sequence[str]:
    return db.scalars(
        select(Account.application)
        .where(Account.snapshot_id == snapshot_id)
        .distinct()
        .order_by(Account.application)
    ).all()


def launch_campaign(
    db: Session, *, organisation_id: int, actor_id: int, snapshot_id: int, form: LaunchForm
) -> int:
    """Create the campaign and give every item to a reviewer. Nothing is saved on a problem."""
    # Locked first, so that nobody can deactivate a reviewer halfway.
    audit.lock_organisation(db, organisation_id)
    snapshot = _get_snapshot(db, organisation_id, snapshot_id)
    campaign, fallback = _check_form(db, organisation_id, actor_id, snapshot, form)
    db.add(campaign)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise Invalid(fields={"name": "Another campaign already has this name."}) from error
    items = _build_items(db, campaign, fallback)
    if not items:
        db.rollback()
        raise Invalid(
            fields={"applications": "There is nothing to review here. Choose more applications."}
        )
    db.execute(insert(ReviewItem), items)
    audit.record(
        db,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action=Action.CAMPAIGN_LAUNCHED,
        object_type="campaign",
        object_id=campaign.id,
        details={"snapshot": snapshot.id, "scope": campaign.scope, "items": len(items)},
    )
    db.commit()
    return campaign.id


def _check_form(
    db: Session, organisation_id: int, actor_id: int, snapshot: Snapshot, form: LaunchForm
) -> tuple[Campaign, User]:
    fields: dict[str, str] = {}
    name = form.name.strip()
    if not name or len(name) > MAX_NAME_LENGTH or not name.isprintable():
        fields["name"] = f"Enter a name of up to {MAX_NAME_LENGTH} characters."
    due_on = parse_date(form.due_on)
    if due_on is None or due_on < _earliest_today():
        fields["due_on"] = "Enter a due date. It can't be in the past."
    # The order of the snapshot, so the same choice is always stored the same way.
    applications = [
        application
        for application in _list_applications(db, snapshot.id)
        if application in form.applications
    ]
    if not applications or len(applications) != len(set(form.applications)):
        fields["applications"] = "Choose at least one application from this snapshot."
    if form.scope not in Scope:
        fields["scope"] = "Choose what to review."
    fallback = None
    if form.fallback_reviewer_id is not None:
        fallback = db.scalar(
            select(User).where(
                User.id == form.fallback_reviewer_id,
                User.organisation_id == organisation_id,
                User.is_active,
                User.role.in_(REVIEWER_ROLES),
            )
        )
    if fallback is None:
        fields["fallback_reviewer"] = "Choose a fallback reviewer."
    if fields or due_on is None or fallback is None:
        raise Invalid(fields=fields)
    campaign = Campaign(
        organisation_id=organisation_id,
        snapshot_id=snapshot.id,
        name=name,
        applications=applications,
        scope=form.scope,
        fallback_reviewer_id=fallback.id,
        due_on=due_on,
        status=CampaignStatus.OPEN.value,
        created_by=actor_id,
        created_at=datetime.now(UTC),
    )
    return campaign, fallback


def _earliest_today() -> date:
    """It may still be yesterday where the user is."""
    return datetime.now(UTC).date() - timedelta(days=1)


def _build_items(db: Session, campaign: Campaign, fallback: User) -> list[dict[str, object]]:
    found = findings.group_by_grant(db, campaign.snapshot_id)
    manager = aliased(Identity)
    rows = db.execute(
        select(Grant.id, Grant.is_privileged, Identity.email, User)
        .join(Account, Account.id == Grant.account_id)
        .outerjoin(Identity, Identity.id == Account.identity_id)
        .outerjoin(
            manager,
            (manager.snapshot_id == Identity.snapshot_id)
            & (manager.employee_id == Identity.manager_employee_id),
        )
        .outerjoin(
            User,
            (User.email == func.lower(manager.email))
            & User.is_active
            & User.role.in_(REVIEWER_ROLES),
        )
        .where(
            Account.snapshot_id == campaign.snapshot_id,
            Account.application.in_(campaign.applications),
        )
        .order_by(Grant.id)
    )
    items: list[dict[str, object]] = []
    for grant_id, is_privileged, owner_email, manager_user in rows:
        about = found.get(grant_id, [])
        if campaign.scope == Scope.FLAGGED_AND_PRIVILEGED and not (about or is_privileged):
            continue
        items.append(
            {
                "organisation_id": campaign.organisation_id,
                "campaign_id": campaign.id,
                "grant_id": grant_id,
                "reviewer_id": _choose_reviewer(owner_email, manager_user, fallback).id,
                "suggestion": Outcome.REVOKE.value if suggests_revoke(about) else None,
                "template_draft": write_draft(about),
            }
        )
    return items


def _choose_reviewer(owner_email: str | None, manager: User | None, fallback: User) -> User:
    """The manager if possible, otherwise the fallback reviewer. Never the person themselves."""
    owner = owner_email.lower() if owner_email else None
    for reviewer in (manager, fallback):
        if reviewer is not None and reviewer.email != owner:
            return reviewer
    raise Invalid(
        fields={
            "fallback_reviewer": f"{fallback.display_name} would have to review their own access. "
            "Choose someone else."
        }
    )


def list_campaigns(db: Session, page: int) -> CampaignPage:
    position = find_page(page, db.scalar(select(func.count()).select_from(Campaign)) or 0)
    campaigns = db.scalars(
        select(Campaign).order_by(Campaign.id.desc()).limit(PAGE_SIZE).offset(position.offset)
    ).all()
    return CampaignPage(_summarise(db, campaigns), position)


def _summarise(db: Session, campaigns: Sequence[Campaign]) -> list[CampaignSummary]:
    names = {
        snapshot_id: name
        for snapshot_id, name in db.execute(
            select(Snapshot.id, Snapshot.name).where(
                Snapshot.id.in_([campaign.snapshot_id for campaign in campaigns])
            )
        )
    }
    counts = {
        campaign_id: (total, kept, revoked)
        for campaign_id, total, kept, revoked in db.execute(
            select(
                ReviewItem.campaign_id,
                func.count(),
                func.count().filter(CurrentDecision.outcome == Outcome.KEEP.value),
                func.count().filter(CurrentDecision.outcome == Outcome.REVOKE.value),
            )
            .outerjoin(CurrentDecision, is_current)
            .where(ReviewItem.campaign_id.in_([campaign.id for campaign in campaigns]))
            .group_by(ReviewItem.campaign_id)
        )
    }
    return [
        CampaignSummary(campaign, names[campaign.snapshot_id], *counts[campaign.id])
        for campaign in campaigns
    ]


def _get_campaign(db: Session, organisation_id: int, campaign_id: int) -> Campaign:
    campaign = db.scalar(
        select(Campaign).where(
            Campaign.id == campaign_id, Campaign.organisation_id == organisation_id
        )
    )
    if campaign is None:
        raise NotFound
    return campaign


def get_campaign(
    db: Session, *, organisation_id: int, campaign_id: int, page: int
) -> CampaignDetails:
    campaign = _get_campaign(db, organisation_id, campaign_id)
    [summary] = _summarise(db, [campaign])
    position = find_page(page, summary.total)
    # What will be removed matters most, then what is kept, then what is still open.
    outcome_order = case(
        {Outcome.REVOKE.value: 0, Outcome.KEEP.value: 1}, value=CurrentDecision.outcome, else_=2
    )
    items = read_items(
        db,
        select_items()
        .where(ReviewItem.campaign_id == campaign_id)
        .order_by(outcome_order, *RISKIEST_FIRST)
        .limit(PAGE_SIZE)
        .offset(position.offset),
    )
    decided = func.count(CurrentDecision.id)
    reviewers = db.execute(
        select(User.display_name, func.count(), decided)
        .select_from(ReviewItem)
        .join(User, User.id == ReviewItem.reviewer_id)
        .outerjoin(CurrentDecision, is_current)
        .where(ReviewItem.campaign_id == campaign_id)
        .group_by(User.id)
        .order_by((func.count() - decided).desc(), User.display_name)
    )
    people = {
        user_id: name
        for user_id, name in db.execute(
            select(User.id, User.display_name).where(
                User.id.in_([campaign.created_by, campaign.closed_by])
            )
        )
    }
    return CampaignDetails(
        summary=summary,
        launched_by=people[campaign.created_by],
        closed_by=people[campaign.closed_by] if campaign.closed_by is not None else None,
        reviewers=[ReviewerProgress(name, total, done) for name, total, done in reviewers],
        items=items,
        position=position,
    )


def close_campaign(db: Session, *, organisation_id: int, actor_id: int, campaign_id: int) -> None:
    # Locked first, so that no decision can change while the campaign closes.
    audit.lock_organisation(db, organisation_id)
    campaign = _get_campaign(db, organisation_id, campaign_id)
    if not campaign.is_open:
        raise Conflict("This campaign is already closed.")
    [summary] = _summarise(db, [campaign])
    if summary.undecided:
        raise Conflict("Some access still has no decision. Every item needs one before closing.")
    campaign.status = CampaignStatus.CLOSED.value
    campaign.closed_by = actor_id
    campaign.closed_at = datetime.now(UTC)
    audit.record(
        db,
        organisation_id=organisation_id,
        actor_id=actor_id,
        action=Action.CAMPAIGN_CLOSED,
        object_type="campaign",
        object_id=campaign.id,
        details={"kept": summary.kept, "revoked": summary.revoked},
    )
    db.commit()
