"""What every rule receives and returns. Rules never touch the database."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"


class RuleName(StrEnum):
    LEAVER_ACTIVE = "LEAVER_ACTIVE"
    PRIV_NO_MFA = "PRIV_NO_MFA"
    SOD_CONFLICT = "SOD_CONFLICT"
    ORPHAN_ACCOUNT = "ORPHAN_ACCOUNT"
    REVOKED_STILL_PRESENT = "REVOKED_STILL_PRESENT"
    DORMANT_ACCESS = "DORMANT_ACCESS"


@dataclass(frozen=True)
class GrantData:
    id: int
    entitlement: str
    is_privileged: bool
    revoked_on: date | None = None  # the day an earlier campaign closed with a revoke


@dataclass(frozen=True)
class AccountData:
    id: int
    identity_id: int | None
    identity_status: str | None  # None when the account matches no person
    application: str
    is_enabled: bool
    mfa_enabled: bool | None  # None means unknown
    created_on: date
    last_sign_in_on: date | None  # None means never, if last_sign_in_known
    last_sign_in_known: bool
    grants: tuple[GrantData, ...]


@dataclass(frozen=True)
class Conflict:
    application_a: str
    entitlement_a: str
    application_b: str
    entitlement_b: str
    reason: str


@dataclass(frozen=True)
class SnapshotData:
    taken_on: date
    dormant_days: int
    accounts: Sequence[AccountData]
    conflicts: Sequence[Conflict]


# Facts never name a person. They may later be sent to an AI provider, which must not get names.
type Facts = dict[str, str | int | bool]


@dataclass(frozen=True)
class Match:
    account_id: int
    grant_id: int | None  # None when it concerns the whole account
    facts: Facts


@dataclass(frozen=True)
class Rule:
    name: RuleName
    title: str
    severity: Severity
    explanation: str
    labels: Mapping[str, str]  # for each fact, in the order to show them
    suggests_revoke: bool  # False when the right answer depends on the situation
    draft: str  # a standard reason, filled in with the facts
    find: Callable[[SnapshotData], Iterator[Match]]
