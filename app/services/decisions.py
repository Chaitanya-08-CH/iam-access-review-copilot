"""A reviewer's own queue, and saving what they decide. Only a person's request gets here."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app.errors import Conflict, Invalid, NotFound
from app.models import Campaign, CampaignStatus, Decision, Identity, Outcome, ReviewItem, User
from app.rules.base import Rule
from app.services import audit, findings
from app.services.audit import Action
from app.services.paging import PAGE_SIZE, PagePosition, find_page
from app.services.review_items import (
    RISKIEST_FIRST,
    CurrentDecision,
    ListedItem,
    is_current,
    read_items,
    select_items,
)

MIN_REASON_LENGTH = 10
MAX_REASON_LENGTH = 500


@dataclass(frozen=True)
class Queue:
    items: Sequence[ListedItem]
    position: PagePosition
    waiting: int
    decided: int


@dataclass(frozen=True)
class ReviewPage:
    listed: ListedItem
    identity: Identity | None
    findings: Sequence[tuple[Rule, list[tuple[str, str]]]]
    history: Sequence[tuple[Decision, str]]  # newest first, each with who decided


def _waiting(reviewer_id: int) -> tuple[ColumnElement[bool], ...]:
    return (
        ReviewItem.reviewer_id == reviewer_id,
        CurrentDecision.id.is_(None),
        Campaign.status == CampaignStatus.OPEN.value,
    )


def get_queue(db: Session, reviewer_id: int, *, show_decided: bool, page: int) -> Queue:
    waiting, decided = db.execute(
        select(
            func.count().filter(CurrentDecision.id.is_(None)),
            func.count().filter(CurrentDecision.id.is_not(None)),
        )
        .select_from(ReviewItem)
        .outerjoin(CurrentDecision, is_current)
        .where(ReviewItem.reviewer_id == reviewer_id)
    ).one()
    position = find_page(page, decided if show_decided else waiting)
    query = select_items().limit(PAGE_SIZE).offset(position.offset)
    if show_decided:
        query = query.where(
            ReviewItem.reviewer_id == reviewer_id, CurrentDecision.id.is_not(None)
        ).order_by(CurrentDecision.id.desc())
    else:
        query = query.where(*_waiting(reviewer_id)).order_by(*RISKIEST_FIRST)
    return Queue(read_items(db, query), position, waiting, decided)


def find_next(db: Session, reviewer_id: int) -> int | None:
    """The riskiest item this person still has to decide."""
    found = read_items(
        db, select_items().where(*_waiting(reviewer_id)).order_by(*RISKIEST_FIRST).limit(1)
    )
    return found[0].item.id if found else None


def get_item(db: Session, *, organisation_id: int, reviewer_id: int, item_id: int) -> ListedItem:
    """An item of someone else looks the same as one that doesn't exist."""
    found = read_items(
        db,
        select_items().where(
            ReviewItem.id == item_id,
            ReviewItem.organisation_id == organisation_id,
            ReviewItem.reviewer_id == reviewer_id,
        ),
    )
    if not found:
        raise NotFound
    return found[0]


def get_review(db: Session, *, organisation_id: int, reviewer_id: int, item_id: int) -> ReviewPage:
    listed = get_item(db, organisation_id=organisation_id, reviewer_id=reviewer_id, item_id=item_id)
    history = db.execute(
        select(Decision, User.display_name)
        .join(User, User.id == Decision.decided_by)
        .where(Decision.review_item_id == item_id)
        .order_by(Decision.id.desc())
    )
    owner = listed.account.identity_id
    return ReviewPage(
        listed=listed,
        identity=db.get(Identity, owner) if owner is not None else None,
        findings=findings.list_for_grant(db, listed.grant),
        history=[(decision, name) for decision, name in history],
    )


def save_decision(
    db: Session,
    *,
    organisation_id: int,
    reviewer_id: int,
    item_id: int,
    outcome: str,
    reason: str,
    used_ai_draft: bool = False,
) -> None:
    # Locked first, so that the campaign can't close between the check and the save.
    audit.lock_organisation(db, organisation_id)
    listed = get_item(db, organisation_id=organisation_id, reviewer_id=reviewer_id, item_id=item_id)
    if not listed.campaign.is_open:
        raise Conflict("This campaign is closed, so its decisions can't change any more.")
    chosen, clean_reason = _check_form(outcome, reason, is_flagged=listed.is_flagged)
    current = listed.decision
    if current and (current.outcome, current.reason) == (chosen.value, clean_reason):
        return  # sent twice
    decision = Decision(
        organisation_id=organisation_id,
        review_item_id=item_id,
        outcome=chosen.value,
        reason=clean_reason,
        used_ai_draft=used_ai_draft and clean_reason is not None,
        decided_by=reviewer_id,
        decided_at=datetime.now(UTC),
    )
    db.add(decision)
    audit.record(
        db,
        organisation_id=organisation_id,
        actor_id=reviewer_id,
        action=Action.DECISION_SAVED,
        object_type="review_item",
        object_id=item_id,
        details={"campaign": listed.campaign.id, "outcome": chosen.value},
    )
    db.commit()


def _check_form(outcome: str, reason: str, *, is_flagged: bool) -> tuple[Outcome, str | None]:
    fields: dict[str, str] = {}
    chosen = Outcome(outcome) if outcome in Outcome else None
    if chosen is None:
        fields["outcome"] = "Choose keep or revoke."
    # Browsers send line breaks as two characters, but count them as one.
    text = reason.replace("\r\n", "\n").strip()
    length = f"{MIN_REASON_LENGTH} to {MAX_REASON_LENGTH} characters"
    if not text:
        if chosen is Outcome.REVOKE:
            fields["reason"] = f"Give a reason of {length} for revoking."
        elif is_flagged:
            fields["reason"] = f"This access is flagged. Give a reason of {length}."
    elif not MIN_REASON_LENGTH <= len(text) <= MAX_REASON_LENGTH:
        fields["reason"] = f"Use {length}. This has {len(text)}."
    elif not text.replace("\n", "").replace("\t", "").isprintable():
        fields["reason"] = "Remove the special characters that can't be displayed."
    if fields or chosen is None:
        raise Invalid(fields=fields)
    return chosen, text or None
