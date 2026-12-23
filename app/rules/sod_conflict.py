from collections import defaultdict
from collections.abc import Iterator

from app.rules.base import AccountData, GrantData, Match, Rule, RuleName, Severity, SnapshotData

type Held = tuple[AccountData, GrantData]


def find(data: SnapshotData) -> Iterator[Match]:
    """Give each side of a conflict its own finding.

    The two grants can go to different reviewers, and each of them needs to see the conflict.
    """
    held_by_person: dict[int, dict[tuple[str, str], list[Held]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for account in data.accounts:
        if account.identity_id is not None:
            for grant in account.grants:
                key = (account.application, grant.entitlement)
                held_by_person[account.identity_id][key].append((account, grant))

    for held in held_by_person.values():
        for conflict in data.conflicts:
            side_a = (conflict.application_a, conflict.entitlement_a)
            side_b = (conflict.application_b, conflict.entitlement_b)
            if side_a not in held or side_b not in held:
                continue
            for own, other in ((side_a, side_b), (side_b, side_a)):
                for account, grant in held[own]:
                    yield Match(
                        account.id,
                        grant.id,
                        {
                            "entitlement": f"{own[0]}: {own[1]}",
                            "conflicts_with": f"{other[0]}: {other[1]}",
                            "reason": conflict.reason,
                        },
                    )


RULE = Rule(
    name=RuleName.SOD_CONFLICT,
    title="Conflicting access",
    severity=Severity.HIGH,
    explanation=(
        "One person holds two entitlements that different people should hold. "
        "Each of the two is listed."
    ),
    labels={"entitlement": "Entitlement", "conflicts_with": "Conflicts with", "reason": "Why"},
    suggests_revoke=False,
    draft="This access conflicts with {conflicts_with}. {reason}",
    find=find,
)
