from collections.abc import Iterator

from app.rules.base import Match, Rule, RuleName, Severity, SnapshotData


def find(data: SnapshotData) -> Iterator[Match]:
    for account in data.accounts:
        for grant in account.grants:
            if grant.revoked_on is not None:
                yield Match(
                    account.id,
                    grant.id,
                    {"entitlement": grant.entitlement, "revoked_on": grant.revoked_on.isoformat()},
                )


RULE = Rule(
    name=RuleName.REVOKED_STILL_PRESENT,
    title="Revoked but still there",
    severity=Severity.HIGH,
    explanation="An earlier campaign decided to remove this access, but it was not removed.",
    labels={"entitlement": "Entitlement", "revoked_on": "Campaign closed"},
    suggests_revoke=True,
    draft="This access was already revoked in a campaign that closed on {revoked_on}.",
    find=find,
)
