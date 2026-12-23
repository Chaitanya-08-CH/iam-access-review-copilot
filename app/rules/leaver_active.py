from collections.abc import Iterator

from app.rules.base import Match, Rule, RuleName, Severity, SnapshotData


def find(data: SnapshotData) -> Iterator[Match]:
    for account in data.accounts:
        if account.identity_status == "terminated" and account.is_enabled:
            yield Match(account.id, None, {"person_status": "terminated", "account_enabled": True})


RULE = Rule(
    name=RuleName.LEAVER_ACTIVE,
    title="Leaver with an active account",
    severity=Severity.CRITICAL,
    explanation="This person has left, but the account still works.",
    labels={"person_status": "Person's status", "account_enabled": "Account enabled"},
    suggests_revoke=True,
    draft="This person has left the company, so they no longer need this access.",
    find=find,
)
