"""The main journey in a real browser: import, launch, review, close."""

import os
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from playwright.sync_api import Browser, Page, expect, sync_playwright

from app.config import Settings
from app.db import SessionFactory
from app.main import create_app
from app.models import Role
from tests.campaigns import TOMORROW, company
from tests.conftest import PASSWORD, DemoOrganisation


@pytest.fixture
def address(settings: Settings) -> Iterator[str]:
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host="127.0.0.1", port=0, log_level="warning")
    )
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "the app did not start"
            time.sleep(0.05)
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join()


@pytest.fixture
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        # Set BROWSER_PATH to use a Chromium that is already installed.
        started = playwright.chromium.launch(executable_path=os.environ.get("BROWSER_PATH"))
        yield started
        started.close()


def sign_in(browser: Browser, address: str, email: str) -> Page:
    page = browser.new_context(base_url=address).new_page()
    page.goto("/login")
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    return page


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
