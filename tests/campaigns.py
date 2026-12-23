"""A small company for campaign tests, and helpers to run a campaign on it."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, select, text

from app.db import SessionFactory, organisation_session
from app.models import Outcome, ReviewItem, Role
from app.services import campaigns, decisions
from app.services.imports import SnapshotFiles
from app.services.snapshots import import_snapshot
from tests.conftest import DemoOrganisation

REASON = "Checked with the team lead."
TOMORROW = (datetime.now(UTC).date() + timedelta(days=1)).isoformat()


def company(domain: str) -> SnapshotFiles:
    """The reviewer manages Mona and Omar. Every other case goes to the fallback reviewer."""
    people = f"""employee_id,full_name,email,department,status,manager_employee_id
E1,Rae Reviewer,Reviewer@{domain},Finance,active,E2
E2,Ada Admin,admin@{domain},Operations,active,
E3,Mona Moss,mona@{domain},Finance,active,E1
E4,Omar Oak,omar@{domain},Finance,terminated,E1
E5,Una Usher,una@{domain},Sales,active,E3
E6,Aud Itor,auditor@{domain},Audit,active,E1
E7,Vic Vale,vic@{domain},Sales,active,E6
"""
    accounts = """application,username,employee_id,enabled,mfa_enabled,created_on,last_sign_in_on
CRM,rae,E1,true,true,2025-01-01,2026-11-30
CRM,mona,E3,true,true,2025-01-01,2026-11-30
CRM,omar,E4,true,true,2025-01-01,2026-11-30
CRM,una,E5,true,true,2025-01-01,2026-11-30
CRM,vic,E7,true,true,2025-01-01,2026-11-30
CRM,robot,,true,true,2025-01-01,2026-11-30
Wiki,mona,E3,true,true,2025-01-01,2026-11-30
"""
    grants = """application,username,entitlement,privileged
CRM,rae,Read,false
CRM,mona,Read,false
CRM,mona,Administer,true
CRM,omar,Read,false
CRM,una,Read,false
CRM,vic,Read,false
CRM,robot,Read,false
Wiki,mona,Write,false
"""
    return SnapshotFiles(people.encode(), accounts.encode(), grants.encode())


def add_company(
    factory: SessionFactory, organisation: DemoOrganisation, name: str = "December"
) -> int:
    with organisation_session(factory, organisation.id) as db:
        return import_snapshot(
            db,
            organisation_id=organisation.id,
            actor_id=None,
            name=name,
            taken_on="2026-12-01",
            files=company(organisation.domain),
            dormant_days=90,
        )


def launch(
    factory: SessionFactory,
    organisation: DemoOrganisation,
    snapshot_id: int,
    *,
    name: str = "Review",
    applications: tuple[str, ...] = ("CRM", "Wiki"),
    scope: str = "all",
    fallback: Role = Role.ADMIN,
) -> int:
    with organisation_session(factory, organisation.id) as db:
        return campaigns.launch_campaign(
            db,
            organisation_id=organisation.id,
            actor_id=organisation.user_ids[Role.ADMIN],
            snapshot_id=snapshot_id,
            form=campaigns.LaunchForm(
                name=name,
                due_on=TOMORROW,
                applications=applications,
                scope=scope,
                fallback_reviewer_id=organisation.user_ids[fallback],
            ),
        )


def assignments(superuser: Engine, campaign_id: int) -> dict[str, tuple[int, str]]:
    """Each item as "username: entitlement", with its ID and the role of its reviewer."""
    with superuser.connect() as connection:
        rows = connection.execute(
            text("""
            SELECT a.username || ': ' || g.entitlement, i.id, u.role FROM review_items i
            JOIN grants g ON g.id = i.grant_id JOIN accounts a ON a.id = g.account_id
            JOIN users u ON u.id = i.reviewer_id WHERE i.campaign_id = :id
            """),
            {"id": campaign_id},
        )
        return {access: (item_id, role) for access, item_id, role in rows}


def decide_all(
    factory: SessionFactory,
    organisation: DemoOrganisation,
    campaign_id: int,
    revoke: frozenset[int] = frozenset(),
) -> None:
    """Keep everything, except the items to revoke."""
    with organisation_session(factory, organisation.id) as db:
        items = db.scalars(select(ReviewItem).where(ReviewItem.campaign_id == campaign_id)).all()
        for item in items:
            decisions.save_decision(
                db,
                organisation_id=organisation.id,
                reviewer_id=item.reviewer_id,
                item_id=item.id,
                outcome=Outcome.REVOKE if item.id in revoke else Outcome.KEEP,
                reason=REASON,
            )


def close(factory: SessionFactory, organisation: DemoOrganisation, campaign_id: int) -> None:
    with organisation_session(factory, organisation.id) as db:
        campaigns.close_campaign(
            db,
            organisation_id=organisation.id,
            actor_id=organisation.user_ids[Role.ADMIN],
            campaign_id=campaign_id,
        )


def move_closing(superuser: Engine, campaign_id: int, moment: str) -> None:
    """Pretend that the campaign closed at another time."""
    with superuser.begin() as connection:
        connection.execute(
            text("UPDATE campaigns SET closed_at = :moment WHERE id = :id"),
            {"moment": moment, "id": campaign_id},
        )
