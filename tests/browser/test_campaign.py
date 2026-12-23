"""The main journey in a real browser: import, launch, review, close."""

import threading

from fastapi import FastAPI
from playwright.sync_api import Browser, expect
from pydantic import BaseModel
from sqlalchemy import Engine

from app.db import SessionFactory
from app.models import Role
from app.services.ai import NoAnswer
from tests.browser.conftest import sign_in
from tests.campaigns import TOMORROW, add_company, assignments, company, launch
from tests.conftest import DemoOrganisation


class SlowProvider:
    """Answers once the test says so, and then has no answer."""

    def __init__(self) -> None:
        self.may_answer = threading.Event()
        self.answers = ["This person has left, but the account can <b>still</b> sign in."]

    def ask[Answer: BaseModel](
        self, instructions: str, data: str, answer_type: type[Answer]
    ) -> Answer:
        self.may_answer.wait(timeout=10)
        if not self.answers:
            raise NoAnswer("no more answers")
        return answer_type.model_validate({"draft": self.answers.pop()})


def test_a_full_campaign(
    alpha: DemoOrganisation, factory: SessionFactory, address: str, browser: Browser
) -> None:
    admin = sign_in(browser, address, alpha.email(Role.ADMIN))
    admin.get_by_role("link", name="Import a snapshot").click()
    admin.get_by_label("Name").fill("December")
    admin.get_by_label("Day the files were exported").fill("2026-12-01")
    for field, content in vars(company(alpha.domain)).items():
        admin.locator(f"#{field}").set_input_files(
            {"name": f"{field}.csv", "mimeType": "text/csv", "buffer": content}
        )
    admin.get_by_role("button", name="Import").click()
    admin.get_by_role("link", name="Launch a campaign").click()
    admin.get_by_label("Name").fill("Year end")
    admin.get_by_label("Due date").fill(TOMORROW)
    admin.get_by_label("Fallback reviewer").select_option(index=1)
    admin.get_by_role("button", name="Launch").click()
    expect(admin.get_by_text("0 of 3 decided")).to_be_visible()

    reviewer = sign_in(browser, address, alpha.email(Role.REVIEWER))
    reviewer.get_by_role("link", name="CRM: Read").click()
    reviewer.get_by_role("radio", name="Revoke").check()
    reviewer.get_by_role("button", name="Use this text").click()
    expect(reviewer.get_by_label("Reason")).to_have_value(
        "This person has left the company, so they no longer need this access."
    )
    expect(reviewer.get_by_text("69 characters", exact=True)).to_be_visible()
    reviewer.get_by_role("button", name="Save decision").click()
    # The next item opens with the focus on its heading, for people who use a screen reader.
    expect(reviewer.get_by_role("heading", name="CRM: Administer")).to_be_focused()
    reviewer.get_by_role("radio", name="Keep").check()
    reviewer.get_by_role("button", name="Save decision").click()
    expect(reviewer.get_by_text("Nothing waiting for you.")).to_be_visible()

    admin.get_by_role("link", name="My reviews").click()
    admin.get_by_role("link", name="CRM: Read").click()
    admin.get_by_role("radio", name="Keep").check()
    admin.get_by_label("Reason").fill("The nightly export uses it.")
    admin.get_by_role("button", name="Save decision").click()
    admin.get_by_role("link", name="Campaigns").click()
    admin.get_by_role("link", name="Year end").click()
    expect(admin.get_by_text("3 of 3 decided")).to_be_visible()
    admin.get_by_role("button", name="Close campaign").click()
    dialog = admin.get_by_role("dialog", name="Close this campaign?")
    expect(dialog.get_by_role("button", name="Go back")).to_be_focused()
    dialog.get_by_role("button", name="Close campaign").click()
    expect(admin.get_by_text("1 to revoke, 2 to keep")).to_be_visible()
    expect(admin.get_by_role("button", name="Close campaign")).to_have_count(0)


def test_an_ai_draft(
    alpha: DemoOrganisation,
    factory: SessionFactory,
    superuser: Engine,
    app: FastAPI,
    address: str,
    browser: Browser,
) -> None:
    provider = SlowProvider()
    app.state.ai_provider = provider
    items = assignments(superuser, launch(factory, alpha, add_company(factory, alpha)))
    page = sign_in(browser, address, alpha.email(Role.REVIEWER))
    page.goto(f"/reviews/{items['omar: Read'][0]}")
    reason = page.get_by_label("Reason")
    reason.fill("Typed by hand.")
    write = page.get_by_role("button", name="Write a draft")
    use = page.get_by_role("button", name="Use this draft")
    expect(use).to_be_hidden()

    write.click()
    expect(page.get_by_text("Writing a draft")).to_be_visible()
    expect(write).to_be_disabled()
    provider.may_answer.set()
    expect(page.get_by_text("can <b>still</b> sign in.")).to_be_visible()
    expect(reason).to_have_value("Typed by hand.")

    use.click()
    expect(reason).to_have_value(
        "Typed by hand.\nThis person has left, but the account can <b>still</b> sign in."
    )
    write.click()
    expect(
        page.get_by_text("Draft not available. The standard text is still here.")
    ).to_be_visible()
    expect(page.get_by_role("button", name="Use this text")).to_be_visible()
    page.get_by_role("radio", name="Revoke").check()
    page.get_by_role("button", name="Save decision").click()
    page.goto(f"/reviews/{items['omar: Read'][0]}")
    expect(page.get_by_text("with an AI draft")).to_be_visible()
