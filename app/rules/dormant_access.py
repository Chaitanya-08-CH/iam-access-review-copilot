from collections.abc import Iterator

from app.rules.base import AccountData, Match, Rule, RuleName, Severity, SnapshotData


def find(data: SnapshotData) -> Iterator[Match]:
    for account in data.accounts:
        if not account.is_enabled or not account.last_sign_in_known:
            continue
        # Measured from the day of the export, so the result doesn't depend on the import day.
        days = (data.taken_on - (account.last_sign_in_on or account.created_on)).days
        if _is_dormant(account, days, data.dormant_days):
            last = account.last_sign_in_on
            yield Match(
                account.id,
                None,
                {
                    "last_sign_in": last.isoformat() if last else "never",
                    "created_on": account.created_on.isoformat(),
                    "days_unused": days,
                    "limit_days": data.dormant_days,
                },
            )


def _is_dormant(account: AccountData, days: int, limit: int) -> bool:
    if account.last_sign_in_on is None:
        return days > limit  # a new account gets the full period to be used for the first time
    return days >= limit


RULE = Rule(
    name=RuleName.DORMANT_ACCESS,
    title="Unused account",
    severity=Severity.MEDIUM,
    explanation="Nobody has signed in to this account for a long time.",
    labels={
        "last_sign_in": "Last sign-in",
        "created_on": "Created",
        "days_unused": "Days unused",
        "limit_days": "Limit in days",
    },
    suggests_revoke=True,
    draft="This account has not been used for {days_unused} days.",
    find=find,
)
