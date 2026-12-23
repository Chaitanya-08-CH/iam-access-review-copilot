"""Each rule with a case that triggers it, clean cases, and its boundary."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from app.rules import RULES, describe, read_conflict_rules
from app.rules.advice import suggests_revoke, write_draft
from app.rules.base import AccountData, Conflict, Facts, GrantData, Match, RuleName, SnapshotData

DAY = date(2026, 12, 1)
VIEW = GrantData(1, "View", False)
ADMIN = GrantData(2, "Admin", True)
CLEAN = AccountData(
    id=10,
    identity_id=5,
    identity_status="active",
    application="CRM",
    is_enabled=True,
    mfa_enabled=True,
    created_on=DAY - timedelta(days=500),
    last_sign_in_on=DAY,
    last_sign_in_known=True,
    grants=(VIEW, ADMIN),
)
CONFLICT = Conflict("ERP", "Create", "Bank", "Pay", "Fraud.")


def run(rule: RuleName, *accounts: AccountData, dormant_days: int = 90) -> list[Match]:
    data = SnapshotData(DAY, dormant_days, accounts, [CONFLICT])
    return list(RULES[rule].find(data))


@pytest.mark.parametrize("rule", list(RuleName))
def test_a_clean_account_triggers_nothing(rule: RuleName) -> None:
    assert run(rule, CLEAN) == []


def test_leaver_active() -> None:
    leaver = replace(CLEAN, identity_status="terminated")
    [match] = run(RuleName.LEAVER_ACTIVE, leaver)
    assert (match.account_id, match.grant_id) == (10, None)
    assert run(RuleName.LEAVER_ACTIVE, replace(leaver, is_enabled=False)) == []


def test_priv_no_mfa() -> None:
    risky = replace(CLEAN, mfa_enabled=False)
    [match] = run(RuleName.PRIV_NO_MFA, risky)
    assert (match.account_id, match.grant_id) == (10, ADMIN.id)
    for harmless in (
        replace(risky, is_enabled=False),
        replace(risky, grants=(VIEW,)),
        replace(risky, mfa_enabled=None),
    ):
        assert run(RuleName.PRIV_NO_MFA, harmless) == []


def test_revoked_still_present() -> None:
    back = replace(CLEAN, grants=(VIEW, replace(ADMIN, revoked_on=date(2026, 11, 1))))
    [match] = run(RuleName.REVOKED_STILL_PRESENT, back)
    assert (match.account_id, match.grant_id) == (10, ADMIN.id)
    assert match.facts == {"entitlement": "Admin", "revoked_on": "2026-11-01"}


def test_orphan_account() -> None:
    orphan = replace(CLEAN, identity_id=None, identity_status=None)
    assert len(run(RuleName.ORPHAN_ACCOUNT, orphan)) == 1
    assert run(RuleName.ORPHAN_ACCOUNT, replace(orphan, is_enabled=False)) == []


@pytest.mark.parametrize(
    ("days", "ever_signed_in", "is_found"),
    [(89, True, False), (90, True, True), (90, False, False), (91, False, True)],
)
def test_dormant_access_boundary(days: int, ever_signed_in: bool, is_found: bool) -> None:
    then = DAY - timedelta(days=days)
    account = (
        replace(CLEAN, last_sign_in_on=then)
        if ever_signed_in
        else replace(CLEAN, last_sign_in_on=None, created_on=then)
    )
    found = run(RuleName.DORMANT_ACCESS, account)
    assert bool(found) is is_found
    if found:
        assert found[0].facts["days_unused"] == days


def test_dormant_access_skips_disabled_and_unknown() -> None:
    old = replace(CLEAN, last_sign_in_on=DAY - timedelta(days=400))
    assert run(RuleName.DORMANT_ACCESS, replace(old, is_enabled=False)) == []
    unknown = replace(CLEAN, last_sign_in_on=None, last_sign_in_known=False)
    assert run(RuleName.DORMANT_ACCESS, unknown) == []


def test_dormant_limit_is_a_setting() -> None:
    account = replace(CLEAN, last_sign_in_on=DAY - timedelta(days=30))
    assert len(run(RuleName.DORMANT_ACCESS, account, dormant_days=30)) == 1


def test_sod_conflict_marks_both_sides_across_accounts() -> None:
    erp = replace(CLEAN, id=1, application="ERP", grants=(GrantData(1, "Create", False),))
    bank = replace(CLEAN, id=2, application="Bank", grants=(GrantData(2, "Pay", False),))
    found = run(RuleName.SOD_CONFLICT, erp, bank)
    assert [(match.account_id, match.grant_id) for match in found] == [(1, 1), (2, 2)]
    assert found[0].facts["conflicts_with"] == "Bank: Pay"
    assert found[1].facts["conflicts_with"] == "ERP: Create"


def test_sod_conflict_needs_both_sides_and_one_person() -> None:
    erp = replace(CLEAN, id=1, application="ERP", grants=(GrantData(1, "Create", False),))
    bank = replace(CLEAN, id=2, application="Bank", grants=(GrantData(2, "Pay", False),))
    assert run(RuleName.SOD_CONFLICT, erp) == []
    assert run(RuleName.SOD_CONFLICT, erp, replace(bank, identity_id=6)) == []
    assert run(RuleName.SOD_CONFLICT, erp, replace(bank, application="Other")) == []
    # Two accounts without an owner are not the same person.
    nobody = [replace(item, identity_id=None, identity_status=None) for item in (erp, bank)]
    assert run(RuleName.SOD_CONFLICT, *nobody) == []


@pytest.mark.parametrize("rule", list(RuleName))
def test_every_fact_has_a_label(rule: RuleName) -> None:
    risky = replace(
        CLEAN,
        application="ERP",
        mfa_enabled=False,
        last_sign_in_on=date(2020, 1, 1),
        grants=(replace(ADMIN, revoked_on=DAY), GrantData(3, "Create", False)),
    )
    accounts = [
        replace(risky, identity_status="terminated"),
        replace(risky, identity_id=None, identity_status=None),
        replace(risky, application="Bank", grants=(GrantData(4, "Pay", False),)),
    ]
    found = run(rule, *accounts)
    assert found
    for match in found:
        assert match.facts.keys() == RULES[rule].labels.keys()
        assert len(describe(RULES[rule], match.facts)) == len(match.facts)
        draft = write_draft([(RULES[rule], match.facts)])
        assert draft is not None and "{" not in draft


def test_only_clear_cases_suggest_revoking() -> None:
    assert {name for name, rule in RULES.items() if rule.suggests_revoke} == {
        RuleName.LEAVER_ACTIVE,
        RuleName.ORPHAN_ACCOUNT,
        RuleName.REVOKED_STILL_PRESENT,
        RuleName.DORMANT_ACCESS,
    }
    assert not suggests_revoke([])
    facts: Facts = {}
    unclear = (RULES[RuleName.PRIV_NO_MFA], facts)
    clear = (RULES[RuleName.LEAVER_ACTIVE], facts)
    assert not suggests_revoke([unclear])
    assert suggests_revoke([unclear, clear])


def test_a_draft_never_gets_longer_than_a_reason_may_be() -> None:
    long: Facts = {"conflicts_with": "x" * 400, "reason": "Why."}
    draft = write_draft([(RULES[RuleName.SOD_CONFLICT], long)] * 3)
    assert draft is not None and len(draft) <= 500
    assert write_draft([]) is None


def test_the_conflict_file_is_readable() -> None:
    assert len(read_conflict_rules()) == 5
