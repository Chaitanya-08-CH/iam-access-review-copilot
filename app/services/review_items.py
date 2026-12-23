"""Reading review items with everything a list needs. Used for queues and campaign results."""

from dataclasses import dataclass

from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models import (
    Account,
    Campaign,
    Decision,
    Finding,
    Grant,
    Identity,
    ReviewItem,
    User,
)
from app.rules.base import Severity

# A decision is never changed. A newer one replaces it, so the highest ID is current.
CurrentDecision = aliased(Decision)
_AnyDecision = aliased(Decision)
# Looked up per item through the index. Sorting all decisions first took much longer.
is_current = CurrentDecision.id == (
    select(func.max(_AnyDecision.id))
    .where(_AnyDecision.review_item_id == ReviewItem.id)
    .correlate(ReviewItem)
    .scalar_subquery()
)

about_grant = and_(
    Finding.account_id == Grant.account_id,
    or_(Finding.grant_id.is_(None), Finding.grant_id == Grant.id),
)

_RANKS = {level.value: rank for rank, level in enumerate(Severity)}
severity_rank = (
    select(func.min(case(_RANKS, value=Finding.severity)))
    .where(about_grant)
    .correlate(Grant)
    .scalar_subquery()
)
RISKIEST_FIRST = (
    severity_rank.asc().nulls_last(),
    Grant.is_privileged.desc(),
    Account.application,
    Account.username,
    ReviewItem.id,
)


@dataclass(frozen=True)
class ListedItem:
    item: ReviewItem
    campaign: Campaign
    grant: Grant
    account: Account
    person: str | None
    reviewer: str
    decision: Decision | None
    severity: Severity | None

    @property
    def is_flagged(self) -> bool:
        return self.severity is not None


type ItemQuery = Select[ReviewItem, Campaign, Grant, Account, str, str, Decision, int | None]


def select_items() -> ItemQuery:
    return (
        select(
            ReviewItem,
            Campaign,
            Grant,
            Account,
            Identity.full_name,
            User.display_name,
            CurrentDecision,
            severity_rank,
        )
        .join(Campaign, Campaign.id == ReviewItem.campaign_id)
        .join(Grant, Grant.id == ReviewItem.grant_id)
        .join(Account, Account.id == Grant.account_id)
        .outerjoin(Identity, Identity.id == Account.identity_id)
        .join(User, User.id == ReviewItem.reviewer_id)
        .outerjoin(CurrentDecision, is_current)
    )


def read_items(db: Session, query: ItemQuery) -> list[ListedItem]:
    levels = list(Severity)
    return [
        ListedItem(
            item=item,
            campaign=campaign,
            grant=grant,
            account=account,
            person=person,
            reviewer=reviewer,
            decision=decision,
            severity=None if rank is None else levels[rank],
        )
        for item, campaign, grant, account, person, reviewer, decision, rank in db.execute(query)
    ]
