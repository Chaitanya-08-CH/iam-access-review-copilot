"""Splitting long lists into pages of fifty rows."""

from dataclasses import dataclass

PAGE_SIZE = 50
MAX_PAGE_DIGITS = 9


@dataclass(frozen=True)
class PagePosition:
    number: int
    last_number: int

    @property
    def offset(self) -> int:
        return (self.number - 1) * PAGE_SIZE


def find_page(requested: int, row_count: int) -> PagePosition:
    """A page past the end becomes the last page."""
    last_number = max(1, -(-row_count // PAGE_SIZE))
    return PagePosition(min(max(requested, 1), last_number), last_number)


def parse_page(value: str) -> int:
    """Unknown values become the first page, so an old link still opens."""
    is_valid = value.isascii() and value.isdecimal() and len(value) <= MAX_PAGE_DIGITS
    return int(value) if is_valid else 1
