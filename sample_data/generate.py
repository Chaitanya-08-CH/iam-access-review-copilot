"""Makes up a company with a known number of access problems.

    python -m sample_data.generate

Everything is invented. The same seed always gives the same files. Each planted problem
belongs to its own person or account and breaks exactly one rule, so the findings can be
compared with truth.json one by one. Near misses, such as 89 days without a sign-in, are
there to catch rules that are too eager.
"""

import csv
import io
import json
import random
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
SAMPLES = HERE.parent / "app" / "static" / "samples"
TRUTH = HERE / "truth.json"

DOMAIN = "northwind.example"
TAKEN_ON = date(2026, 12, 1)
DORMANT_DAYS = 90
PEOPLE = 320
SEED = 2026

FIRST_NAMES = [
    "Ada",
    "Amir",
    "Ana",
    "Bella",
    "Ben",
    "Carla",
    "Chen",
    "Dana",
    "Diego",
    "Elena",
    "Emeka",
    "Farah",
    "Felix",
    "Grace",
    "Hana",
    "Hugo",
    "Ines",
    "Ivan",
    "Jamal",
    "Jonas",
    "Kavya",
    "Kim",
    "Lara",
    "Leo",
    "Lucia",
    "Mei",
    "Milo",
    "Nadia",
    "Noah",
    "Olga",
    "Omar",
    "Priya",
    "Quinn",
    "Rosa",
    "Sam",
    "Sofia",
    "Tariq",
    "Tess",
    "Uma",
    "Victor",
    "Wren",
    "Yara",
    "Yusuf",
    "Zoe",
]
LAST_NAMES = [
    "Abbott",
    "Alvarez",
    "Banerjee",
    "Becker",
    "Bianchi",
    "Brooks",
    "Castro",
    "Cohen",
    "Dubois",
    "Eriksen",
    "Fischer",
    "Garcia",
    "Haddad",
    "Hansen",
    "Ito",
    "Jensen",
    "Kaya",
    "Khan",
    "Kowalski",
    "Larsen",
    "Lopez",
    "Mensah",
    "Moreau",
    "Murphy",
    "Nakamura",
    "Novak",
    "Okafor",
    "Olsen",
    "Patel",
    "Petrov",
    "Reyes",
    "Rossi",
    "Santos",
    "Schmidt",
    "Silva",
    "Singh",
    "Tanaka",
    "Torres",
    "Vega",
    "Weber",
    "Wright",
    "Yilmaz",
    "Zhang",
]

WORKSPACE = [("Workspace", "Member"), ("Workspace", "Shared drives"), ("Travel", "Book travel")]

type Entitlement = tuple[str, str]  # application and entitlement

# What people in each department normally have. The lists for one department are alternatives,
# and none of them breaks a rule in conflict_rules.csv.
DEPARTMENTS: dict[str, list[list[Entitlement]]] = {
    "Finance": [
        [("Finance ERP", "View ledger"), ("Finance ERP", "Create supplier")],
        [("Finance ERP", "View ledger"), ("Finance ERP", "Approve payment")],
        [("Finance ERP", "View ledger"), ("Finance ERP", "Post journal")],
    ],
    "Engineering": [
        [
            ("Source Control", "Read code"),
            ("Source Control", "Write code"),
            ("Cloud Console", "View resources"),
        ],
        [
            ("Source Control", "Read code"),
            ("Source Control", "Write code"),
            ("Data Warehouse", "Query data"),
        ],
    ],
    "Operations": [
        [
            ("Source Control", "Read code"),
            ("Cloud Console", "View resources"),
            ("Cloud Console", "Deploy"),
        ],
    ],
    "Human Resources": [
        [("HR System", "View employee"), ("HR System", "Edit employee")],
        [("HR System", "View employee"), ("HR System", "Run payroll")],
    ],
    "Sales": [
        [("CRM", "View customers"), ("CRM", "Edit customers")],
        [("CRM", "View customers"), ("Data Warehouse", "Query data")],
    ],
    "Support": [
        [("CRM", "View customers"), ("Support Desk", "Answer tickets")],
        [("Support Desk", "Answer tickets"), ("Support Desk", "Refund customer")],
    ],
}

PRIVILEGED: list[Entitlement] = [
    ("Finance ERP", "ERP admin"),
    ("Cloud Console", "Cloud admin"),
    ("Source Control", "Organisation owner"),
    ("HR System", "HR admin"),
    ("Data Warehouse", "Warehouse admin"),
]

# The demo users from app/commands.py, so that they are managers and employees here too.
DEMO_PEOPLE = [
    ("Alex Admin", "admin", "Operations"),
    ("Riley Reviewer", "reviewer", "Finance"),
    ("Avery Auditor", "auditor", "Human Resources"),
]


@dataclass
class Account:
    application: str
    username: str
    employee_id: str
    enabled: bool
    mfa: bool | None
    created_on: date
    last_sign_in: date | str  # a date, "never", or "" for unknown
    grants: list[tuple[str, bool]] = field(default_factory=list)  # entitlement, privileged


@dataclass
class Person:
    employee_id: str
    name: str
    email: str
    department: str
    manager_id: str
    status: str = "active"
    accounts: dict[str, Account] = field(default_factory=dict)


@dataclass(frozen=True)
class Company:
    people: list[Person]
    unowned: list[Account]
    planted: list[dict[str, object]]

    @property
    def accounts(self) -> list[Account]:
        owned = [account for person in self.people for account in person.accounts.values()]
        return owned + self.unowned


class Generator:
    def __init__(self, people: int, seed: int) -> None:
        self._random = random.Random(seed)
        self._people = [self._person(number) for number in range(people)]
        self._unowned: list[Account] = []
        self._planted: list[dict[str, object]] = []
        # Planted cases use up ordinary employees from the end, so managers stay clean.
        self._available = list(self._people)

    def build(self) -> Company:
        self._plant_problems()
        self._plant_near_misses()
        return Company(self._people, self._unowned, self._planted)

    # Ordinary people

    def _person(self, number: int) -> Person:
        employee_id = f"E{number + 1:04}"
        names = list(DEPARTMENTS)
        if number < len(DEMO_PEOPLE):
            name, mailbox, department = DEMO_PEOPLE[number]
        else:
            first, last = self._random.choice(FIRST_NAMES), self._random.choice(LAST_NAMES)
            name, mailbox = f"{first} {last}", f"{first}.{last}.{number + 1}".lower()
            department = names[number % len(names)]
        person = Person(employee_id, name, f"{mailbox}@{DOMAIN}", department, "")
        for application, entitlement in WORKSPACE + self._random.choice(DEPARTMENTS[department]):
            self._grant(person, application, entitlement)
        return person

    def _account(self, application: str, username: str, employee_id: str) -> Account:
        return Account(
            application=application,
            username=username,
            employee_id=employee_id,
            enabled=True,
            mfa=True,
            created_on=self._days_ago(200, 1500),
            last_sign_in=self._days_ago(0, 60),
        )

    def _days_ago(self, fewest: int, most: int) -> date:
        return TAKEN_ON - timedelta(days=self._random.randint(fewest, most))

    def _grant(
        self, person: Person, application: str, entitlement: str, privileged: bool = False
    ) -> Account:
        if application not in person.accounts:
            username = person.email.split("@")[0]
            person.accounts[application] = self._account(application, username, person.employee_id)
        account = person.accounts[application]
        account.grants.append((entitlement, privileged))
        return account

    def assign_managers(self) -> None:
        """The first person in each department manages the rest, and reports to the first of all."""
        heads: dict[str, Person] = {}
        for person in self._people:
            head = heads.setdefault(person.department, person)
            person.manager_id = (self._people[0] if head is person else head).employee_id
        self._people[0].manager_id = ""
        head_ids = {head.employee_id for head in heads.values()}
        demo_ids = {person.employee_id for person in self._people[: len(DEMO_PEOPLE)]}
        self._available = [
            person for person in self._people if person.employee_id not in head_ids | demo_ids
        ]

    # Problems, each on its own person or account

    def _take(self, department: str | None = None) -> Person:
        for index in range(len(self._available) - 1, -1, -1):
            if department in (None, self._available[index].department):
                return self._available.pop(index)
        raise ValueError("There are too few people for the planted cases")

    def _plant(
        self, rule: str, accounts: Iterable[Account], grants: Iterable[tuple[Account, str]] = ()
    ) -> None:
        self._planted.append(
            {
                "rule": rule,
                "accounts": [[account.application, account.username] for account in accounts],
                "grants": [
                    [account.application, account.username, entitlement]
                    for account, entitlement in grants
                ],
            }
        )

    def _plant_problems(self) -> None:
        self.assign_managers()
        for _ in range(6):
            person = self._take()
            self._leave(person)
            account = person.accounts["Workspace"]
            account.enabled = True
            self._plant("LEAVER_ACTIVE", [account])

        for application, entitlement in PRIVILEGED:
            person = self._take()
            account = self._grant(person, application, entitlement, privileged=True)
            account.mfa = False
            self._plant("PRIV_NO_MFA", [account], [(account, entitlement)])

        with (HERE / "conflict_rules.csv").open(newline="", encoding="utf-8") as file:
            for rule in csv.DictReader(file):
                self._plant_conflict(
                    (rule["application_a"], rule["entitlement_a"]),
                    (rule["application_b"], rule["entitlement_b"]),
                )

        for name in ("backup", "build", "old-intern", "report", "test-user"):
            account = self._account("Data Warehouse", f"svc.{name}", "")
            account.grants.append(("Query data", False))
            self._unowned.append(account)
            self._plant("ORPHAN_ACCOUNT", [account])

        for _ in range(3):
            account = self._take().accounts["Travel"]
            self._plant("REVOKED_STILL_PRESENT", [account], [(account, "Book travel")])

        for days in (DORMANT_DAYS, DORMANT_DAYS + 1, 120, 200, 365):
            account = self._take().accounts["Travel"]
            account.created_on = TAKEN_ON - timedelta(days=900)
            account.last_sign_in = TAKEN_ON - timedelta(days=days)
            self._plant("DORMANT_ACCESS", [account])
        for days in (DORMANT_DAYS + 1, 180, 400):
            account = self._take().accounts["Travel"]
            account.created_on = TAKEN_ON - timedelta(days=days)
            account.last_sign_in = "never"
            self._plant("DORMANT_ACCESS", [account])

    def _plant_conflict(self, first: Entitlement, second: Entitlement) -> None:
        person = self._take()
        # Start from the basics, so that no second conflict appears by accident.
        person.accounts = {
            name: account
            for name, account in person.accounts.items()
            if name in ("Workspace", "Travel")
        }
        one, two = self._grant(person, *first), self._grant(person, *second)
        accounts = [one] if one is two else [one, two]
        self._plant("SOD_CONFLICT", accounts, [(one, first[1]), (two, second[1])])

    # Situations that look like problems but aren't

    def _leave(self, person: Person) -> None:
        person.status = "terminated"
        for account in person.accounts.values():
            account.enabled = False

    def _plant_near_misses(self) -> None:
        for _ in range(4):
            self._leave(self._take())  # left, and every account is disabled

        account = self._grant(self._take(), "Cloud Console", "Cloud admin", privileged=True)
        account.mfa, account.enabled = False, False
        account = self._grant(self._take(), "Cloud Console", "Cloud admin", privileged=True)
        account.mfa = None
        for _ in range(4):
            self._grant(self._take(), "Cloud Console", "Cloud admin", privileged=True)
        self._take().accounts["Travel"].mfa = False  # no MFA, but nothing privileged

        account = self._account("Data Warehouse", "svc.retired", "E9999")
        account.enabled = False
        account.grants.append(("Query data", False))
        self._unowned.append(account)

        account = self._take().accounts["Travel"]
        account.last_sign_in = TAKEN_ON - timedelta(days=DORMANT_DAYS - 1)
        account = self._take().accounts["Travel"]
        account.created_on = TAKEN_ON - timedelta(days=DORMANT_DAYS)
        account.last_sign_in = "never"
        account = self._take().accounts["Travel"]
        account.last_sign_in, account.enabled = TAKEN_ON - timedelta(days=300), False
        for _ in range(3):
            self._take().accounts["Travel"].last_sign_in = ""


def generate(people: int = PEOPLE, seed: int = SEED) -> Company:
    return Generator(people, seed).build()


def _csv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return output.getvalue()


def _boolean(value: bool | None) -> str:
    return "" if value is None else str(value).lower()


def as_files(company: Company) -> dict[str, str]:
    """The three import files, in the format described in API.md."""
    accounts = company.accounts
    return {
        "identities.csv": _csv(
            ("employee_id", "full_name", "email", "department", "status", "manager_employee_id"),
            (
                (p.employee_id, p.name, p.email, p.department, p.status, p.manager_id)
                for p in company.people
            ),
        ),
        "accounts.csv": _csv(
            (
                "application",
                "username",
                "employee_id",
                "enabled",
                "mfa_enabled",
                "created_on",
                "last_sign_in_on",
            ),
            (
                (
                    a.application,
                    a.username,
                    a.employee_id,
                    _boolean(a.enabled),
                    _boolean(a.mfa),
                    a.created_on,
                    a.last_sign_in,
                )
                for a in accounts
            ),
        ),
        "grants.csv": _csv(
            ("application", "username", "entitlement", "privileged"),
            (
                (a.application, a.username, entitlement, _boolean(privileged))
                for a in accounts
                for entitlement, privileged in a.grants
            ),
        ),
    }


def as_truth(company: Company) -> str:
    content = {
        "taken_on": TAKEN_ON.isoformat(),
        "dormant_days": DORMANT_DAYS,
        "findings": company.planted,
    }
    return json.dumps(content, indent=2) + "\n"


def main() -> None:
    company = generate()
    SAMPLES.mkdir(parents=True, exist_ok=True)
    files = as_files(company)
    for name, content in files.items():
        (SAMPLES / name).write_text(content, encoding="utf-8")
    TRUTH.write_text(as_truth(company), encoding="utf-8")
    grants = files["grants.csv"].count("\n") - 1
    print(f"{len(company.people)} people, {grants} grants, {len(company.planted)} planted problems")


if __name__ == "__main__":
    main()
