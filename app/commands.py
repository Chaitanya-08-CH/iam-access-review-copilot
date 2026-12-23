"""Commands for whoever runs the installation. Usage: python -m app.commands --help"""

import argparse
import sys
from pathlib import Path

from sqlalchemy import text

from app.config import get_settings
from app.db import SessionFactory, build_engine, build_session_factory, organisation_session
from app.errors import AppError, Invalid
from app.models import Role
from app.security.passwords import generate_password
from app.services.imports import SnapshotFiles
from app.services.organisations import create_organisation
from app.services.snapshots import import_snapshot
from app.services.users import create_user

DEMO_ORGANISATIONS = {"Northwind Demo": "northwind.example", "Contoso Demo": "contoso.example"}
DEMO_USERS = {Role.REVIEWER: "Riley Reviewer", Role.AUDITOR: "Avery Auditor"}

SAMPLES = Path(__file__).parent / "static" / "samples"
SAMPLE_DOMAIN = "northwind.example"
SAMPLE_TAKEN_ON = "2026-12-01"


def seed_demo(factory: SessionFactory, *, dormant_days: int, if_empty: bool = False) -> None:
    with factory() as db:
        if db.scalar(text("SELECT installation_has_users()")):
            if if_empty:
                print("The demo users already exist. Use `make reset` to start again.")
                return
            raise Invalid("This database already has users, so no demo data was added.")
    for organisation, domain in DEMO_ORGANISATIONS.items():
        print(f"\n{organisation}")
        password = generate_password()
        organisation_id = create_organisation(
            factory,
            name=organisation,
            admin_email=f"admin@{domain}",
            admin_name="Alex Admin",
            admin_password=password,
        )
        print(f"  admin@{domain}  {password}")
        for role, name in DEMO_USERS.items():
            password = generate_password()
            with organisation_session(factory, organisation_id) as db:
                create_user(
                    db,
                    organisation_id=organisation_id,
                    actor_id=None,
                    email=f"{role.value}@{domain}",
                    display_name=name,
                    role=role.value,
                    password=password,
                )
            print(f"  {role.value}@{domain}  {password}")
        add_sample_snapshot(factory, organisation_id, domain, dormant_days)
    print("\nThese passwords are shown only once.")


def add_sample_snapshot(
    factory: SessionFactory, organisation_id: int, domain: str, dormant_days: int
) -> None:
    def read(name: str) -> bytes:
        # The same people get the organisation's own email addresses, so they match its users.
        return (SAMPLES / name).read_bytes().replace(SAMPLE_DOMAIN.encode(), domain.encode())

    with organisation_session(factory, organisation_id) as db:
        import_snapshot(
            db,
            organisation_id=organisation_id,
            actor_id=None,
            name="Sample data",
            taken_on=SAMPLE_TAKEN_ON,
            files=SnapshotFiles(read("identities.csv"), read("accounts.csv"), read("grants.csv")),
            dormant_days=dormant_days,
        )


def create_organisation_with_admin(
    factory: SessionFactory, name: str, admin_email: str, admin_name: str
) -> None:
    password = generate_password()
    create_organisation(
        factory,
        name=name,
        admin_email=admin_email,
        admin_name=admin_name,
        admin_password=password,
    )
    print(f"Created {name}. Sign in as {admin_email} with this password, shown only once:")
    print(password)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.commands")
    commands = parser.add_subparsers(dest="command", required=True)
    seed = commands.add_parser("seed-demo", help="add two demo organisations to an empty database")
    seed.add_argument(
        "--if-empty", action="store_true", help="do nothing, without an error, if users exist"
    )
    create = commands.add_parser("create-organisation", help="add an organisation and its admin")
    create.add_argument("--name", required=True)
    create.add_argument("--admin-email", required=True)
    create.add_argument("--admin-name", required=True)
    arguments = parser.parse_args()

    settings = get_settings()
    engine = build_engine(settings.database_url.get_secret_value())
    factory = build_session_factory(engine)
    try:
        if arguments.command == "seed-demo":
            seed_demo(factory, dormant_days=settings.dormant_days, if_empty=arguments.if_empty)
        else:
            create_organisation_with_admin(
                factory, arguments.name, arguments.admin_email, arguments.admin_name
            )
    except AppError as error:
        fields = getattr(error, "fields", {})
        print("\n".join(fields.values()) or error.message, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
