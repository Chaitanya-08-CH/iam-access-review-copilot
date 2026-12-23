import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.db import SessionFactory, organisation_session
from app.errors import Conflict, Invalid, NotFound
from app.models import Role
from app.services import audit, decisions
from tests.campaigns import (
    TOMORROW,
    add_company,
    assignments,
    close,
    decide_all,
    launch,
    move_closing,
)
from tests.conftest import DemoOrganisation, SignInAs, form_token
from tests.routes.test_findings import add_sample


def send_launch(
    client: TestClient, snapshot_id: int, **changes: str | list[str]
) -> tuple[int, str]:
    form: dict[str, str | list[str]] = {
        "csrf_token": form_token(client, "/campaigns/new"),
        "snapshot": str(snapshot_id),
        "name": "Year end",
        "due_on": TOMORROW,
        "applications": ["CRM"],
        "scope": "all",
    }
    response = client.post("/campaigns/new", data=form | changes)
    return response.status_code, response.headers.get("location", response.text)


def test_items_go_to_the_manager_or_the_fallback_reviewer(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    items = assignments(superuser, launch(factory, alpha, add_company(factory, alpha)))
    assert {access: role for access, (_, role) in items.items()} == {
        "rae: Read": "admin",  # their manager
        "mona: Read": "reviewer",  # the emails match in any case
        "mona: Administer": "reviewer",
        "mona: Write": "reviewer",
        "omar: Read": "reviewer",
        "una: Read": "admin",  # the manager has no user account
        "vic: Read": "admin",  # the manager is an auditor, who can't decide
        "robot: Read": "admin",  # nobody owns it
    }


def test_a_deactivated_manager_gets_nothing(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    with superuser.begin() as connection:
        connection.execute(text("UPDATE users SET is_active = false WHERE role = 'reviewer'"))
    items = assignments(superuser, launch(factory, alpha, add_company(factory, alpha)))
    assert {role for _, role in items.values()} == {"admin"}


def test_nobody_reviews_their_own_access(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    snapshot_id = add_company(factory, alpha)
    with superuser.begin() as connection:
        # Rae becomes their own manager, so only the fallback reviewer is left.
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text("UPDATE identities SET manager_employee_id = 'E1' WHERE employee_id = 'E1'")
        )
    with pytest.raises(Invalid) as caught:
        launch(factory, alpha, snapshot_id, fallback=Role.REVIEWER)
    assert "review their own access" in caught.value.fields["fallback_reviewer"]
    with superuser.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM campaigns")) == 0

    items = assignments(superuser, launch(factory, alpha, snapshot_id))
    assert items["rae: Read"][1] == "admin"


def test_the_scope_and_applications_limit_the_items(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    snapshot_id = add_company(factory, alpha)
    flagged = launch(factory, alpha, snapshot_id, scope="flagged_and_privileged")
    assert assignments(superuser, flagged).keys() == {
        "omar: Read",
        "robot: Read",
        "mona: Administer",
    }
    wiki = launch(factory, alpha, snapshot_id, name="Wiki", applications=("Wiki",))
    assert assignments(superuser, wiki).keys() == {"mona: Write"}
    with pytest.raises(Invalid) as caught:
        launch(
            factory,
            alpha,
            snapshot_id,
            name="Empty",
            applications=("Wiki",),
            scope="flagged_and_privileged",
        )
    assert "nothing to review" in caught.value.fields["applications"]


def test_flagged_items_get_a_suggestion_and_a_standard_text(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    items = assignments(superuser, launch(factory, alpha, add_company(factory, alpha)))
    with superuser.connect() as connection:
        advice = {
            item_id: (suggestion, draft)
            for item_id, suggestion, draft in connection.execute(
                text("SELECT id, suggestion, template_draft FROM review_items")
            )
        }
    assert advice[items["omar: Read"][0]] == (
        "revoke",
        "This person has left the company, so they no longer need this access.",
    )
    assert advice[items["robot: Read"][0]][0] == "revoke"
    assert advice[items["mona: Administer"][0]] == (None, None)


def test_an_admin_launches_from_the_page(
    alpha: DemoOrganisation, factory: SessionFactory, signed_in_as: SignInAs
) -> None:
    client = signed_in_as(alpha, Role.ADMIN)
    assert "Import a snapshot</a> first" in client.get("/campaigns/new").text
    assert "There are none yet" in client.get("/campaigns").text
    snapshot_id = add_company(factory, alpha)
    fallback = str(alpha.user_ids[Role.ADMIN])
    status, address = send_launch(client, snapshot_id, fallback_reviewer=fallback)
    assert status == 303
    page = client.get(address).text
    assert "0 of 7 decided" in page
    assert "You can close this campaign when every item has a decision." in page
    assert f'<a href="{address}">Year end</a>' in client.get("/campaigns").text
    assert "Campaign launched" in client.get("/audit").text

    status, page = send_launch(client, snapshot_id, fallback_reviewer=fallback)
    assert status == 422
    assert "Another campaign already has this name." in page


def test_a_wrong_form_shows_every_problem_and_keeps_what_was_typed(
    alpha: DemoOrganisation, factory: SessionFactory, signed_in_as: SignInAs
) -> None:
    snapshot_id = add_company(factory, alpha)
    client = signed_in_as(alpha, Role.ADMIN)
    status, page = send_launch(
        client,
        snapshot_id,
        name=" ",
        due_on="2020-01-01",
        applications=["CRM", "<b>Other</b>"],
        scope="everything",
        # Auditors can't decide, so they can't be the fallback reviewer.
        fallback_reviewer=str(alpha.user_ids[Role.AUDITOR]),
    )
    assert status == 422
    for message in (
        "Enter a name of up to 100",
        "Enter a due date",
        "Choose at least one application",
        "Choose what to review",
        "Choose a fallback reviewer.",
    ):
        assert message in page
    assert 'value="2020-01-01"' in page
    assert "<b>Other" not in page


def test_closing_needs_every_decision_and_happens_once(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine, signed_in_as: SignInAs
) -> None:
    campaign_id = launch(factory, alpha, add_company(factory, alpha))
    client = signed_in_as(alpha, Role.ADMIN)
    form = {"csrf_token": form_token(client, "/campaigns/new")}
    address = f"/campaigns/{campaign_id}"
    response = client.post(f"{address}/close", data=form)
    assert response.status_code == 409
    assert "still has no decision" in response.text

    items = assignments(superuser, campaign_id)
    decide_all(factory, alpha, campaign_id, frozenset({items["omar: Read"][0]}))
    assert "Close this campaign?" in client.get(address).text
    assert client.post(f"{address}/close", data=form).status_code == 303
    page = client.get(address).text
    assert "8 of 8 decided" in page
    assert "1 to revoke, 7 to keep" in page
    assert "Close this campaign?" not in page
    assert client.post(f"{address}/close", data=form).status_code == 409
    with organisation_session(factory, alpha.id) as db:
        assert audit.verify(db).is_intact
    with superuser.connect() as connection:
        details = connection.scalar(
            text("SELECT details FROM audit_events WHERE action = 'campaign_closed'")
        )
    assert details == {"kept": 7, "revoked": 1}


def test_an_auditor_sees_results_but_no_close_button(
    alpha: DemoOrganisation, factory: SessionFactory, signed_in_as: SignInAs
) -> None:
    campaign_id = launch(factory, alpha, add_company(factory, alpha))
    decide_all(factory, alpha, campaign_id)
    page = signed_in_as(alpha, Role.AUDITOR).get(f"/campaigns/{campaign_id}").text
    assert "Checked with the team lead." in page
    assert "Close campaign" not in page


def test_campaigns_stay_in_their_organisation(
    alpha: DemoOrganisation,
    beta: DemoOrganisation,
    factory: SessionFactory,
    signed_in_as: SignInAs,
    superuser: Engine,
) -> None:
    alpha_snapshot = add_company(factory, alpha)
    beta_snapshot = add_company(factory, beta)
    campaign_id = launch(factory, beta, beta_snapshot, name="Beta only")
    client = signed_in_as(alpha, Role.ADMIN)
    form = {"csrf_token": form_token(client, "/campaigns/new")}
    assert "Beta only" not in client.get("/campaigns").text
    assert client.get(f"/campaigns/{campaign_id}").status_code == 404
    assert client.post(f"/campaigns/{campaign_id}/close", data=form).status_code == 404
    assert client.get(f"/campaigns/new?snapshot={beta_snapshot}").status_code == 404
    fallback = str(alpha.user_ids[Role.ADMIN])
    assert send_launch(client, beta_snapshot, fallback_reviewer=fallback)[0] == 404
    stranger = str(beta.user_ids[Role.ADMIN])
    assert send_launch(client, alpha_snapshot, fallback_reviewer=stranger)[0] == 422

    item_id = assignments(superuser, campaign_id)["una: Read"][0]
    assert client.get(f"/reviews/{item_id}").status_code == 404
    with organisation_session(factory, alpha.id) as db:
        for table in ("campaigns", "review_items", "decisions"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608


def test_revoked_access_that_is_still_there_is_flagged(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    def flagged(name: str) -> list[tuple[str, str]]:
        snapshot_id = add_company(factory, alpha, name)
        with superuser.connect() as connection:
            rows = connection.execute(
                text("""
                SELECT a.username || ': ' || g.entitlement, f.facts ->> 'revoked_on'
                FROM findings f JOIN grants g ON g.id = f.grant_id
                JOIN accounts a ON a.id = g.account_id
                WHERE f.rule = 'REVOKED_STILL_PRESENT' AND f.snapshot_id = :id
                """),
                {"id": snapshot_id},
            )
            return [(access, day) for access, day in rows]

    first = launch(factory, alpha, add_company(factory, alpha, "First"), applications=("CRM",))
    una = assignments(superuser, first)["una: Read"][0]
    decide_all(factory, alpha, first, frozenset({una}))
    assert flagged("While open") == []
    close(factory, alpha, first)

    # The snapshots are from 1 December. Only the day of an export is known, not the time.
    move_closing(superuser, first, "2026-12-02 00:00+00")
    assert flagged("Closed later") == []
    move_closing(superuser, first, "2026-12-01 23:59+00")
    assert flagged("Closed the same day") == [("una: Read", "2026-12-01")]

    second = launch(
        factory, alpha, add_company(factory, alpha, "Second"), name="Again", applications=("CRM",)
    )
    decide_all(factory, alpha, second)
    close(factory, alpha, second)
    move_closing(superuser, first, "2026-11-01 12:00+00")
    move_closing(superuser, second, "2026-11-20 12:00+00")
    assert flagged("Kept since then") == []
    move_closing(superuser, second, "2026-10-20 12:00+00")
    assert flagged("Kept before") == [("una: Read", "2026-11-01")]


def test_a_large_campaign_is_quick(
    alpha: DemoOrganisation, factory: SessionFactory, signed_in_as: SignInAs, superuser: Engine
) -> None:
    snapshot_id = add_sample(factory, alpha, people=950)
    with superuser.connect() as connection:
        applications = tuple(
            connection.scalars(text("SELECT DISTINCT application FROM accounts")).all()
        )
    start = time.perf_counter()
    campaign_id = launch(factory, alpha, snapshot_id, applications=applications)
    print(f"launching took {time.perf_counter() - start:.2f} s")
    client = signed_in_as(alpha, Role.ADMIN)
    item_id = assignments(superuser, campaign_id).popitem()[1][0]
    with superuser.begin() as connection:
        # Half are decided, so that finding the current decisions is real work.
        connection.execute(
            text("""
            INSERT INTO decisions
              (organisation_id, review_item_id, outcome, reason, decided_by, decided_at)
            SELECT organisation_id, id, 'keep', 'Still needed.', reviewer_id, now()
            FROM review_items WHERE id % 2 = 0
            """)
        )
        connection.execute(
            text("UPDATE review_items SET reviewer_id = :id"), {"id": alpha.user_ids[Role.ADMIN]}
        )
    for address in (
        "/campaigns",
        f"/campaigns/{campaign_id}",
        "/reviews",
        "/reviews?status=decided",
        f"/reviews/{item_id}",
    ):
        client.get(address)
        start = time.perf_counter()
        assert client.get(address).status_code == 200
        milliseconds = (time.perf_counter() - start) * 1000
        print(f"{address} took {milliseconds:.0f} ms")
        assert milliseconds < 500


def test_services_refuse_a_closed_campaign_and_unknown_items(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    campaign_id = launch(factory, alpha, add_company(factory, alpha))
    decide_all(factory, alpha, campaign_id)
    close(factory, alpha, campaign_id)
    with pytest.raises(Conflict, match="closed"):
        decide_all(factory, alpha, campaign_id, frozenset({1}))
    with organisation_session(factory, alpha.id) as db, pytest.raises(NotFound):
        decisions.get_item(
            db, organisation_id=alpha.id, reviewer_id=alpha.user_ids[Role.ADMIN], item_id=99_999
        )
