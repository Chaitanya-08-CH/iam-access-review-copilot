from collections.abc import Iterator

from app.rules.base import Match, Rule, RuleName, Severity, SnapshotData


def find(data: SnapshotData) -> Iterator[Match]:
    for account in data.accounts:
        # Unknown MFA is None, which is not the same as off.
        if not account.is_enabled or account.mfa_enabled is not False:
            continue
        for grant in account.grants:
            if grant.is_privileged:
                yield Match(
                    account.id,
                    grant.id,
                    {"entitlement": grant.entitlement, "privileged": True, "mfa_enabled": False},
                )


RULE = Rule(
    name=RuleName.PRIV_NO_MFA,
    title="Privileged access without MFA",
    severity=Severity.CRITICAL,
    explanation="A stolen password is enough to use this powerful access.",
    labels={"entitlement": "Entitlement", "privileged": "Privileged", "mfa_enabled": "MFA on"},
    suggests_revoke=False,
    draft="This is privileged access on an account without MFA.",
    find=find,
)
