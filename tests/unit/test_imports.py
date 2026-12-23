from datetime import date

import pytest

from app.services.imports import (
    ACCOUNTS,
    GRANTS,
    IDENTITIES,
    MAX_PROBLEMS_KEPT,
    ImportRejected,
    Problem,
    SnapshotFiles,
    SnapshotRows,
    read_files,
)

DAY = date(2026, 12, 1)

PEOPLE = """employee_id,full_name,email,department,status,manager_employee_id
E1,Mona Manager,Mona@Example.com,Finance,active,
E2,"Lee, Junior",lee@example.com,Finance,terminated,E1
"""
LOGINS = """application,username,employee_id,enabled,mfa_enabled,created_on,last_sign_in_on
CRM,mona,E1,true,true,2020-01-31,2026-12-01
CRM,lee,E2,false,false,2026-12-01,never
CRM,robot,E9,true,,2020-01-31,
"""
ACCESS = """application,username,entitlement,privileged
CRM,mona,Admin,true
CRM,mona,View,false
CRM,robot,View,false
"""


def read(people: str = PEOPLE, logins: str = LOGINS, access: str = ACCESS) -> SnapshotRows:
    return read_files(SnapshotFiles(people.encode(), logins.encode(), access.encode()), DAY)


def problems(people: str = PEOPLE, logins: str = LOGINS, access: str = ACCESS) -> list[Problem]:
    with pytest.raises(ImportRejected) as error:
        read(people, logins, access)
    return error.value.problems


def test_good_files() -> None:
    rows = read()
    assert rows.identities[0].email == "mona@example.com"
    assert rows.identities[0].manager_employee_id is None
    assert rows.identities[1].full_name == "Lee, Junior"
    assert [grant.is_privileged for grant in rows.grants] == [True, False, False]


def test_never_unknown_and_orphaned_are_different_things() -> None:
    mona, lee, robot = read().accounts
    assert (mona.last_sign_in_on, mona.last_sign_in_known) == (DAY, True)
    assert (lee.last_sign_in_on, lee.last_sign_in_known) == (None, True)
    assert (robot.last_sign_in_on, robot.last_sign_in_known) == (None, False)
    assert (mona.mfa_enabled, lee.mfa_enabled, robot.mfa_enabled) == (True, False, None)
    assert (mona.employee_id, robot.employee_id) == ("E1", None)


def test_excel_files_and_other_column_orders_work() -> None:
    lines = [line.split(",") for line in ACCESS.splitlines()]
    turned = "\r\n".join(",".join(reversed(line)) for line in lines)
    rows = read(people="\ufeff" + PEOPLE.replace("\n", "\r\n"), access=turned + "\r\n\r\n")
    assert rows == read()


@pytest.mark.parametrize(
    ("old", "new", "row", "column", "message"),
    [
        ("E2,", ",", 3, "employee_id", "Is empty."),
        ("E2,", "E1,", 3, "employee_id", "already in the file"),
        ('"Lee, Junior"', " ", 3, "full_name", "Is empty."),
        ('"Lee, Junior"', "x" * 201, 3, "full_name", "longer than 200"),
        ('"Lee, Junior"', "Lee\x07", 3, "full_name", "hidden character"),
        ("lee@example.com", "lee", 3, "email", "not an email address"),
        ("terminated", "Active", 3, "status", "Must be active or terminated"),
        ("terminated,E1", "terminated,E7", 3, "manager_employee_id", "No identity has"),
        ("terminated,E1", "terminated", 3, "", "Has 5 values instead of 6"),
        ("employee_id,full", "id,full", 1, "", "The first row must be: employee_id"),
        ('"Lee, Junior"', '"Lee', 3, "", "missing quotation mark"),
    ],
)
def test_bad_identities(old: str, new: str, row: int, column: str, message: str) -> None:
    [problem] = problems(people=PEOPLE.replace(old, new, 1))
    assert (problem.file, problem.row, problem.column) == (IDENTITIES, row, column)
    assert message in problem.message


@pytest.mark.parametrize(
    ("old", "new", "row", "column", "message"),
    [
        ("lee,E2", "mona,E2", 3, "username", "already in the file"),
        ("true,,2020", ",,2020", 4, "enabled", "Is empty."),
        ("true,,2020", "yes,,2020", 4, "enabled", "Must be true or false."),
        ("true,,2020", "true,no,2020", 4, "mfa_enabled", "Must be true or false."),
        ("2026-12-01,never", "2026-12-02,never", 3, "created_on", "later than the snapshot"),
        ("2026-12-01,never", "20261201,never", 3, "created_on", "Must be a date"),
        ("2026-12-01,never", "2026-02-30,never", 3, "created_on", "Must be a date"),
        ("2026-12-01,never", ",never", 3, "created_on", "Is empty."),
        ("2020-01-31,2026-12-01", "2020-01-31,2027-01-01", 2, "last_sign_in_on", "later than"),
        ("2020-01-31,2026-12-01", "2020-01-31,Never", 2, "last_sign_in_on", "Must be a date"),
    ],
)
def test_bad_accounts(old: str, new: str, row: int, column: str, message: str) -> None:
    found = problems(logins=LOGINS.replace(old, new, 1))
    assert len(found) == 1
    assert (found[0].file, found[0].row, found[0].column) == (ACCOUNTS, row, column)
    assert message in found[0].message


@pytest.mark.parametrize(
    ("old", "new", "row", "column", "message"),
    [
        ("mona,View", "mona,Admin", 3, "entitlement", "already in the file"),
        ("robot,", "nobody,", 4, "username", "no such account"),
        ("View,false\nCRM,robot", "View,\nCRM,robot", 3, "privileged", "Is empty."),
    ],
)
def test_bad_grants(old: str, new: str, row: int, column: str, message: str) -> None:
    [problem] = problems(access=ACCESS.replace(old, new, 1))
    assert (problem.file, problem.row, problem.column) == (GRANTS, row, column)
    assert message in problem.message


def test_an_empty_username_is_reported_once() -> None:
    [problem] = problems(access=ACCESS.replace("robot", ""))
    assert (problem.row, problem.message) == (4, "Is empty.")


def test_problems_are_listed_in_the_order_of_the_rows() -> None:
    found = problems(
        access=ACCESS.replace("mona,Admin", "ghost,Admin").replace("View,false", "View,")
    )
    assert [problem.row for problem in found] == sorted(problem.row or 0 for problem in found)
    assert len(found) == 3


def test_problems_from_all_files_are_reported_together() -> None:
    found = problems(
        PEOPLE.replace("lee@example.com", "lee"),
        LOGINS.replace("CRM,lee", ",lee"),
        ACCESS.replace("Admin,true", "Admin,1"),
    )
    assert {problem.file for problem in found} == {IDENTITIES, ACCOUNTS, GRANTS}


@pytest.mark.parametrize("content", [b"", b"employee_id\n", "é".encode("latin-1"), b"\x00\x01"])
def test_files_that_are_not_what_they_should_be(content: bytes) -> None:
    with pytest.raises(ImportRejected):
        read_files(SnapshotFiles(content, LOGINS.encode(), ACCESS.encode()), DAY)


def test_a_file_with_only_a_header_is_refused() -> None:
    found = problems(access=ACCESS.splitlines()[0])
    assert [problem.message for problem in found] == ["Has no rows below the first one."]


def test_a_very_bad_file_reports_a_limited_number_of_problems_and_the_total() -> None:
    bad = ACCESS.splitlines()[0] + "\n" + "CRM,nobody,View,false\n" * 1000
    with pytest.raises(ImportRejected) as error:
        read(access=bad)
    assert len(error.value.problems) == MAX_PROBLEMS_KEPT
    assert error.value.total > 1000
