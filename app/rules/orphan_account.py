from collections.abc import Iterator

from app.rules.base import Match, Rule, RuleName, Severity, SnapshotData


def find(data: SnapshotData) -> Iterator[Match]:
    for account in data.accounts:
        if account.identity_id is None and account.is_enabled:
            yield Match(account.id, None, {"matching_person": False, "account_enabled": True})


RULE = Rule(
    name=RuleName.ORPHAN_ACCOUNT,
    title="Account without an owner",
    severity=Severity.HIGH,
    explanation="This account works, but nobody in the company data owns it.",
    labels={"matching_person": "Matches a person", "account_enabled": "Account enabled"},
    suggests_revoke=True,
    draft="Nobody in the company data owns this account.",
    find=find,
)
