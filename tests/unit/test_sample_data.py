import csv
import json
from collections import Counter

from app import commands
from app.services.imports import SnapshotFiles, read_files
from sample_data import generate as sample

RULES = {
    "LEAVER_ACTIVE": 6,
    "PRIV_NO_MFA": 5,
    "SOD_CONFLICT": 5,
    "ORPHAN_ACCOUNT": 5,
    "REVOKED_STILL_PRESENT": 3,
    "DORMANT_ACCESS": 8,
}


def test_the_files_in_the_repository_are_up_to_date() -> None:
    company = sample.generate()
    for name, content in sample.as_files(company).items():
        assert (sample.SAMPLES / name).read_text(encoding="utf-8") == content
    assert sample.TRUTH.read_text(encoding="utf-8") == sample.as_truth(company)


def test_the_truth_file_has_every_rule_and_no_overlap() -> None:
    truth = json.loads(sample.TRUTH.read_text(encoding="utf-8"))
    assert Counter(finding["rule"] for finding in truth["findings"]) == RULES
    usernames = [{user for _, user in finding["accounts"]} for finding in truth["findings"]]
    assert all(len(names) == 1 for names in usernames)
    assert len(set.union(*usernames)) == sum(RULES.values())


def test_the_files_are_valid_and_hold_the_near_misses() -> None:
    files = sample.as_files(sample.generate())
    rows = read_files(SnapshotFiles(*(files[name].encode() for name in files)), sample.TAKEN_ON)
    assert len(rows.identities) == sample.PEOPLE
    assert sum(account.employee_id is None for account in rows.accounts) == 6
    assert sum(account.mfa_enabled is None for account in rows.accounts) == 1
    assert sum(not account.last_sign_in_known for account in rows.accounts) == 3


def test_only_planted_people_hold_conflicting_access() -> None:
    with (sample.HERE / "conflict_rules.csv").open(newline="", encoding="utf-8") as file:
        pairs = [
            {
                (rule["application_a"], rule["entitlement_a"]),
                (rule["application_b"], rule["entitlement_b"]),
            }
            for rule in csv.DictReader(file)
        ]
    company = sample.generate()
    conflicts = 0
    for person in company.people:
        held = {
            (account.application, entitlement)
            for account in person.accounts.values()
            for entitlement, _ in account.grants
        }
        conflicts += sum(pair <= held for pair in pairs)
    assert conflicts == RULES["SOD_CONFLICT"]


def test_another_seed_gives_other_people() -> None:
    assert sample.as_files(sample.generate(seed=1)) != sample.as_files(sample.generate(seed=2))


def test_the_demo_uses_the_same_day_and_domain() -> None:
    assert sample.TAKEN_ON.isoformat() == commands.SAMPLE_TAKEN_ON
    assert sample.DOMAIN == commands.SAMPLE_DOMAIN
