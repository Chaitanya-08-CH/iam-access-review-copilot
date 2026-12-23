"""Reads the three import files and checks every row. Nothing here touches the database.

All problems are collected, so that someone can fix a file in one go. The formats are
described in API.md.
"""

import csv
import io
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date

from app.errors import Invalid
from app.services.users import normalise_email

MAX_TEXT_LENGTH = 200
# One wrong column can break every row, and nobody reads thousands of messages.
MAX_PROBLEMS_KEPT = 200

IDENTITIES = "identities.csv"
ACCOUNTS = "accounts.csv"
GRANTS = "grants.csv"

COLUMNS = {
    IDENTITIES: (
        "employee_id",
        "full_name",
        "email",
        "department",
        "status",
        "manager_employee_id",
    ),
    ACCOUNTS: (
        "application",
        "username",
        "employee_id",
        "enabled",
        "mfa_enabled",
        "created_on",
        "last_sign_in_on",
    ),
    GRANTS: ("application", "username", "entitlement", "privileged"),
}

DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


@dataclass(frozen=True)
class Problem:
    file: str
    row: int | None  # the line in the file, or None when it concerns the whole file
    column: str
    message: str


class ImportRejected(Invalid):
    message = "Nothing was imported. Fix these problems and import the files again."

    def __init__(self, problems: list[Problem], total: int) -> None:
        super().__init__()
        self.problems = problems
        self.total = total


@dataclass(frozen=True)
class IdentityRow:
    employee_id: str
    full_name: str
    email: str
    department: str
    status: str
    manager_employee_id: str | None


@dataclass(frozen=True)
class AccountRow:
    application: str
    username: str
    employee_id: str | None  # None when no identity matches
    is_enabled: bool
    mfa_enabled: bool | None
    created_on: date
    last_sign_in_on: date | None
    last_sign_in_known: bool


@dataclass(frozen=True)
class GrantRow:
    application: str
    username: str
    entitlement: str
    is_privileged: bool


@dataclass(frozen=True)
class SnapshotFiles:
    identities: bytes
    accounts: bytes
    grants: bytes


@dataclass(frozen=True)
class SnapshotRows:
    identities: list[IdentityRow]
    accounts: list[AccountRow]
    grants: list[GrantRow]


@dataclass
class _Problems:
    kept: list[Problem] = field(default_factory=list)
    total: int = 0

    def add(self, file: str, row: int | None, column: str, message: str) -> None:
        self.total += 1
        if len(self.kept) < MAX_PROBLEMS_KEPT:
            self.kept.append(Problem(file, row, column, message))


class _Row:
    """One line of a file. Reading a bad value reports it and returns a stand-in."""

    def __init__(self, file: str, number: int, values: dict[str, str], problems: _Problems) -> None:
        self._file = file
        self._number = number
        self._values = values
        self._problems = problems
        self.is_valid = True

    def reject(self, column: str, message: str) -> None:
        self.is_valid = False
        self._problems.add(self._file, self._number, column, message)

    def optional_text(self, column: str) -> str | None:
        value = self._values[column].strip()
        if len(value) > MAX_TEXT_LENGTH:
            self.reject(column, f"Is longer than {MAX_TEXT_LENGTH} characters.")
        elif not value.isprintable():
            self.reject(column, "Contains a line break or another hidden character.")
        return value or None

    def text(self, column: str) -> str:
        value = self.optional_text(column)
        if value is None:
            self.reject(column, "Is empty.")
        return value or ""

    def optional_boolean(self, column: str) -> bool | None:
        value = self._values[column].strip()
        if value not in ("true", "false", ""):
            self.reject(column, "Must be true or false.")
        return None if value == "" else value == "true"

    def boolean(self, column: str) -> bool:
        value = self.optional_boolean(column)
        if value is None:
            self.reject(column, "Is empty.")
        return bool(value)

    def date_up_to(self, column: str, latest: date) -> date:
        value = self._values[column].strip()
        parsed = parse_date(value)
        if not value:
            self.reject(column, "Is empty.")
        elif parsed is None:
            self.reject(column, "Must be a date such as 2026-01-31.")
        elif parsed > latest:
            self.reject(column, "Is later than the snapshot date.")
        return parsed or latest

    def is_exactly(self, column: str, value: str) -> bool:
        return self._values[column].strip() == value


def parse_date(value: str) -> date | None:
    if not DATE.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def read_files(files: SnapshotFiles, taken_on: date) -> SnapshotRows:
    """Return the checked rows, or raise ImportRejected with every problem."""
    problems = _Problems()
    identities = _read(IDENTITIES, files.identities, problems, _identity)
    accounts = _read(ACCOUNTS, files.accounts, problems, lambda row: _account(row, taken_on))
    grants = _read(GRANTS, files.grants, problems, _grant)

    # References are compared with every line that was read, including lines with other
    # problems. Otherwise one bad account would also be reported once for each of its grants.
    employee_ids = _check_unique(
        identities, "employee_id", lambda item: item.employee_id, "This employee ID"
    )
    account_keys = _check_unique(
        accounts,
        "username",
        lambda item: (item.application, item.username),
        "This application and username",
    )
    _check_unique(
        grants,
        "entitlement",
        lambda item: (item.application, item.username, item.entitlement),
        "This grant",
    )
    for row, identity in identities:
        manager = identity.manager_employee_id
        if manager is not None and manager not in employee_ids:
            row.reject("manager_employee_id", "No identity has this employee ID.")
    for row, grant in grants:
        if not grant.application or not grant.username:
            continue  # already reported as empty
        if (grant.application, grant.username) not in account_keys:
            row.reject("username", "accounts.csv has no such account in this application.")

    if problems.total:
        in_file_order = sorted(
            problems.kept, key=lambda problem: (list(COLUMNS).index(problem.file), problem.row or 0)
        )
        raise ImportRejected(in_file_order, problems.total)
    return SnapshotRows(
        [item for _, item in identities],
        [
            # An ID without an identity is not a mistake. It marks the account as orphaned.
            item if item.employee_id in employee_ids else replace(item, employee_id=None)
            for _, item in accounts
        ],
        [item for _, item in grants],
    )


def _read[T](
    file: str, content: bytes, problems: _Problems, build: Callable[[_Row], T]
) -> list[tuple[_Row, T]]:
    return [(row, build(row)) for row in _rows(file, content, problems)]


def _rows(file: str, content: bytes, problems: _Problems) -> Iterator[_Row]:
    try:
        # Excel starts its UTF-8 files with a marker, which "utf-8-sig" removes.
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        problems.add(file, None, "", "Is not a UTF-8 text file. Save it as CSV UTF-8.")
        return
    expected = COLUMNS[file]
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = [name.strip() for name in next(reader, [])]
        if sorted(header) != sorted(expected):
            problems.add(file, 1, "", f"The first row must be: {', '.join(expected)}")
            return
        is_empty = True
        for values in reader:
            if not values:
                continue
            is_empty = False
            if len(values) != len(header):
                problems.add(
                    file,
                    reader.line_num,
                    "",
                    f"Has {len(values)} values instead of {len(header)}.",
                )
                continue
            yield _Row(file, reader.line_num, dict(zip(header, values, strict=True)), problems)
        if is_empty:
            problems.add(file, None, "", "Has no rows below the first one.")
    except csv.Error:
        problems.add(
            file, reader.line_num, "", "Can't be read as CSV. Look for a missing quotation mark."
        )


def _check_unique[T, K](
    items: list[tuple[_Row, T]], column: str, key: Callable[[T], K], subject: str
) -> set[K]:
    seen: set[K] = set()
    for row, item in items:
        value = key(item)
        if value in seen and row.is_valid:
            row.reject(column, f"{subject} is already in the file.")
        seen.add(value)
    return seen


def _identity(row: _Row) -> IdentityRow:
    email = row.text("email")
    clean_email = normalise_email(email)
    if email and clean_email is None:
        row.reject("email", "Is not an email address.")
    status = row.text("status")
    if status and status not in ("active", "terminated"):
        row.reject("status", "Must be active or terminated.")
    return IdentityRow(
        employee_id=row.text("employee_id"),
        full_name=row.text("full_name"),
        email=clean_email or "",
        department=row.text("department"),
        status=status,
        manager_employee_id=row.optional_text("manager_employee_id"),
    )


def _account(row: _Row, taken_on: date) -> AccountRow:
    known = not row.is_exactly("last_sign_in_on", "")
    signed_in = known and not row.is_exactly("last_sign_in_on", "never")
    return AccountRow(
        application=row.text("application"),
        username=row.text("username"),
        employee_id=row.optional_text("employee_id"),
        is_enabled=row.boolean("enabled"),
        mfa_enabled=row.optional_boolean("mfa_enabled"),
        created_on=row.date_up_to("created_on", taken_on),
        last_sign_in_on=row.date_up_to("last_sign_in_on", taken_on) if signed_in else None,
        last_sign_in_known=known,
    )


def _grant(row: _Row) -> GrantRow:
    return GrantRow(
        application=row.text("application"),
        username=row.text("username"),
        entitlement=row.text("entitlement"),
        is_privileged=row.boolean("privileged"),
    )
