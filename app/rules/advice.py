"""The suggestion and the standard reason for one grant. They come only from its findings."""

from collections.abc import Sequence

from app.rules.base import Facts, Rule

MAX_DRAFT_LENGTH = 500  # the same limit as a saved reason


def suggests_revoke(found: Sequence[tuple[Rule, Facts]]) -> bool:
    return any(rule.suggests_revoke for rule, _ in found)


def write_draft(found: Sequence[tuple[Rule, Facts]]) -> str | None:
    """One sentence per finding, most serious first, leaving out what doesn't fit."""
    draft = ""
    for rule, facts in found:
        longer = f"{draft} {rule.draft.format_map(facts)}".strip()
        if len(longer) <= MAX_DRAFT_LENGTH:
            draft = longer
    return draft or None
