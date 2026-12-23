"""The rules that flag risky access, most serious first."""

import csv
from pathlib import Path

from app.rules import (
    dormant_access,
    leaver_active,
    orphan_account,
    priv_no_mfa,
    revoked_still_present,
    sod_conflict,
)
from app.rules.base import Conflict, Facts, Rule, RuleName

RULES: dict[RuleName, Rule] = {
    module.RULE.name: module.RULE
    for module in (
        leaver_active,
        priv_no_mfa,
        sod_conflict,
        orphan_account,
        revoked_still_present,
        dormant_access,
    )
}

CONFLICT_RULES_FILE = Path(__file__).parent / "conflict_rules.csv"


def read_conflict_rules() -> list[Conflict]:
    """The conflicts that every new organisation starts with."""
    with CONFLICT_RULES_FILE.open(newline="", encoding="utf-8") as file:
        return [Conflict(**row) for row in csv.DictReader(file)]


def describe(rule: Rule, facts: Facts) -> list[tuple[str, str]]:
    """The evidence as labels and values, in the order the rule gives them."""
    return [(label, _in_words(facts[key])) for key, label in rule.labels.items()]


def _in_words(value: str | int | bool) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    text = str(value)
    return text[:1].upper() + text[1:]
