import re
from dataclasses import dataclass
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import SessionFactory
from app.models import Role
from tests.campaigns import REASON, add_company, assignments, close, decide_all, launch
from tests.conftest import DemoOrganisation, SignInAs, form_token


@dataclass(frozen=True)
class Running:
    """A campaign, and the browser of the reviewer in it."""

    client: TestClient
    campaign_id: int
    items: dict[str, tuple[int, str]]

    def address(self, access: str) -> str:
        return f"/reviews/{self.items[access][0]}"

    def decide(self, access: str, outcome: str, reason: str = "") -> tuple[int, str]:
        form = {
            "csrf_token": form_token(self.client, "/password"),
            "outcome": outcome,
            "reason": reason,
        }
        response = self.client.post(f"{self.address(access)}/decision", data=form)
        return response.status_code, response.headers.get("location", response.text)


@pytest.fixture
def running(
    alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine, signed_in_as: SignInAs
) -> Running:
    campaign_id = launch(factory, alpha, add_company(factory, alpha))
    items = assignments(superuser, campaign_id)
    return Running(signed_in_as(alpha, Role.REVIEWER), campaign_id, items)


def test_the_queue_shows_only_own_items_riskiest_first(running: Running) -> None:
    assert running.client.get("/").headers["location"] == "/reviews"
    page = running.client.get("/reviews").text
    order = [int(found) for found in re.findall(r'href="/reviews/(\d+)"', page)]
    assert order == [
        running.items[access][0]
        for access in ("omar: Read", "mona: Administer", "mona: Read", "mona: Write")
    ]
    assert "Waiting (4)" in page
    assert "Una Usher" not in page


def test_an_item_of_someone_else_is_not_found(running: Running) -> None:
    assert running.client.get(running.address("una: Read")).status_code == 404
    assert running.decide("una: Read", "keep")[0] == 404
    assert running.client.get("/reviews/99999").status_code == 404


def test_the_page_shows_the_evidence_and_preselects_nothing(running: Running) -> None:
    page = running.client.get(running.address("omar: Read")).text
    assert "Leaver with an active account" in page
    assert "<dt>Person&#39;s status:</dt> <dd>Terminated</dd>" in page
    assert "Suggested by the checks: <strong>revoke</strong>" in page
    assert "This person has left the company" in page
    assert " checked" not in page
    assert "No check flagged this access." in running.client.get(running.address("mona: Read")).text


@pytest.mark.parametrize(
    ("access", "outcome", "reason", "message"),
    [
        ("mona: Read", "revoke", "", "Give a reason of 10 to 500"),
        ("mona: Read", "revoke", "123456789", "This has 9."),
        ("mona: Read", "revoke", "   123456789   ", "This has 9."),
        ("mona: Read", "keep", "x" * 501, "This has 501."),
        ("mona: Read", "keep", "Has a \x00 inside", "special characters"),
        ("omar: Read", "keep", "", "This access is flagged"),
        ("mona: Read", "", "", "Choose keep or revoke"),
        ("mona: Read", "delete", "", "Choose keep or revoke"),
    ],
)
def test_wrong_decisions_are_refused_and_the_text_is_kept(
    running: Running, superuser: Engine, access: str, outcome: str, reason: str, message: str
) -> None:
    status, page = running.decide(access, outcome, reason)
    assert status == 422
    assert message in page
    assert reason.strip() in page
    with superuser.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM decisions")) == 0


@pytest.mark.parametrize(
    ("access", "outcome", "reason"),
    [
        ("mona: Read", "keep", ""),  # not flagged, so no reason is needed
        ("mona: Administer", "keep", ""),  # privileged, but not flagged
        ("mona: Read", "revoke", "1234567890"),
        ("mona: Read", "revoke", "x" * 500),
        ("mona: Read", "revoke", "\r\n".join(["x" * 249, "x" * 250])),  # 500 with the line break
        ("omar: Read", "keep", "Zoë needs it, see ticket 7."),
    ],
)
def test_right_decisions_are_saved(
    running: Running, superuser: Engine, access: str, outcome: str, reason: str
) -> None:
    status, address = running.decide(access, outcome, reason)
    assert status == 303
    assert re.fullmatch(r"/reviews/\d+\?saved=1#title", address)
    with superuser.connect() as connection:
        [row] = connection.execute(
            text("SELECT review_item_id, outcome, reason, used_ai_draft FROM decisions")
        )
    saved_reason = reason.replace("\r\n", "\n") or None
    assert tuple(row) == (running.items[access][0], outcome, saved_reason, False)


def test_saving_opens_the_next_item_until_none_is_left(running: Running) -> None:
    order = ["omar: Read", "mona: Administer", "mona: Read", "mona: Write"]
    for access, following in pairwise(order):
        address = running.decide(access, "keep", REASON)[1]
        assert address == f"{running.address(following)}?saved=1#title"
    assert running.decide(order[-1], "keep")[1] == "/reviews?saved=1#title"
    page = running.client.get("/reviews?saved=1").text
    assert "Nothing waiting for you." in page
    assert "Decision saved." in page
    assert "Decided (4)" in page
    assert page.count('href="/reviews/') == 0
    assert running.client.get("/reviews?status=decided").text.count('href="/reviews/') == 4


def test_a_changed_decision_keeps_the_earlier_one(running: Running, superuser: Engine) -> None:
    running.decide("omar: Read", "keep", "Needs it for the handover.")
    running.decide("omar: Read", "revoke", "The handover is done now.")
    running.decide("omar: Read", "revoke", "The handover is done now.")  # sent twice
    page = running.client.get(running.address("omar: Read")).text
    history = page.split("History")[1]
    assert history.index("The handover is done") < history.index("Needs it for the handover")
    assert re.search(r'value="revoke" required checked', page)
    with superuser.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM decisions")) == 2
        events = connection.scalars(
            text("SELECT details FROM audit_events WHERE action = 'decision_saved' ORDER BY id")
        ).all()
    # The reason stays out of the audit log, which can never be cleaned.
    assert events == [
        {"campaign": running.campaign_id, "outcome": "keep"},
        {"campaign": running.campaign_id, "outcome": "revoke"},
    ]


def test_nothing_changes_after_closing(
    running: Running, alpha: DemoOrganisation, factory: SessionFactory, superuser: Engine
) -> None:
    decide_all(factory, alpha, running.campaign_id)
    close(factory, alpha, running.campaign_id)
    status, page = running.decide("omar: Read", "revoke", REASON)
    assert status == 409
    assert "This campaign is closed" in page
    page = running.client.get(running.address("omar: Read")).text
    assert "the decision is final" in page
    assert "Save decision" not in page
    with superuser.connect() as connection:
        assert set(connection.scalars(text("SELECT outcome FROM decisions"))) == {"keep"}


def test_the_reason_is_escaped(running: Running) -> None:
    running.decide("omar: Read", "keep", "</textarea><script>alert(1)</script>")
    page = running.client.get(running.address("omar: Read")).text
    assert "<script>alert" not in page


def test_decisions_are_append_only(
    alpha: DemoOrganisation, factory: SessionFactory, alpha_db: Session
) -> None:
    decide_all(factory, alpha, launch(factory, alpha, add_company(factory, alpha)))
    for statement in ("DELETE FROM decisions", "UPDATE decisions SET outcome = 'keep'"):
        with pytest.raises(DBAPIError, match="append-only"):
            alpha_db.execute(text(statement))
        alpha_db.rollback()
