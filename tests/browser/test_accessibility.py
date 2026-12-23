"""Every page in each role: automatic checks, narrow screens, and use without a mouse."""

import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Browser, Page, expect
from sqlalchemy import Engine

from app.db import SessionFactory
from app.models import Role
from tests.browser.conftest import sign_in
from tests.campaigns import add_company, assignments, close, decide_all, launch
from tests.conftest import DemoOrganisation

# axe leaves some WCAG 2.2 rules off, such as the target size, unless they are asked for.
RULES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]


def check(page: Page, name: str) -> None:
    results = Axe().run(page, options={"runOnly": {"type": "tag", "values": RULES}})
    assert results.violations_count == 0, f"{name}: {results.generate_report()}"
    size = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
    assert size[0] <= size[1], f"{name} scrolls sideways"


# 320 px is also what a 1280 px window shows when it is zoomed to 400%.
@pytest.mark.parametrize("width", [1280, 320])
def test_every_page(
    alpha: DemoOrganisation,
    factory: SessionFactory,
    superuser: Engine,
    address: str,
    browser: Browser,
    width: int,
) -> None:
    snapshot = add_company(factory, alpha)
    closed = launch(factory, alpha, snapshot, name="Closed")
    decide_all(factory, alpha, closed)
    close(factory, alpha, closed)
    is_open = launch(factory, alpha, snapshot, name="Open")
    decided = launch(factory, alpha, snapshot, name="Decided", applications=("Wiki",))
    decide_all(factory, alpha, decided)
    open_items = assignments(superuser, is_open)
    closed_items = assignments(superuser, closed)

    shared = ["/password", "/no-such-page", "/campaigns", "/snapshots", f"/snapshots/{snapshot}"]
    shared += [f"/campaigns/{campaign}" for campaign in (is_open, closed)]
    queue = ["/reviews", "/reviews?status=decided"]
    pages = {
        Role.ADMIN: [
            *shared,
            *queue,
            f"/reviews/{open_items['robot: Read'][0]}",
            f"/campaigns/{decided}",
            f"/campaigns/new?snapshot={snapshot}",
            "/snapshots/new",
            "/users",
            "/audit",
        ],
        Role.REVIEWER: [
            "/password",
            *queue,
            f"/reviews/{open_items['omar: Read'][0]}",
            f"/reviews/{closed_items['mona: Read'][0]}",
        ],
        Role.AUDITOR: [*shared, "/audit"],
    }
    for role, paths in pages.items():
        page = sign_in(browser, address, alpha.email(role), width)
        for path in paths:
            page.goto(path)
            check(page, f"{path} as {role}")
        if role is Role.ADMIN:
            page.goto(f"/campaigns/{decided}")
            page.get_by_role("button", name="Close campaign").click()
            check(page, "the question before closing")
            page.goto("/snapshots/new")
            page.locator("form.form").evaluate("form => form.noValidate = true")
            page.get_by_role("button", name="Import").click()
            expect(page.get_by_text("Check the form")).to_be_visible()
            check(page, "a form with mistakes")
        if width == 320:
            page.get_by_role("button", name="Menu").click()
            check(page, "the open menu")

    page = browser.new_context(viewport={"width": width, "height": 800}).new_page()
    page.goto(f"{address}/login")
    check(page, "/login")
    page.get_by_label("Email").fill("nobody@example.com")
    page.get_by_label("Password").fill("not the password")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("alert")).to_be_visible()
    check(page, "a refused sign-in")


def test_a_decision_without_a_mouse(
    alpha: DemoOrganisation, factory: SessionFactory, address: str, browser: Browser
) -> None:
    launch(factory, alpha, add_company(factory, alpha))
    page = sign_in(browser, address, alpha.email(Role.REVIEWER))
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="Skip to content")).to_be_focused()
    page.keyboard.press("Enter")
    tab_to(page, "CRM: Read")
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", level=1, name="CRM: Read")).to_be_visible()
    tab_to(page, "Keep")
    page.keyboard.press("ArrowDown")
    expect(page.get_by_role("radio", name="Revoke")).to_be_checked()
    tab_to(page, "Reason")
    page.keyboard.type("They left the company.")
    tab_to(page, "Save decision")
    page.keyboard.press("Enter")
    expect(page.get_by_text("Decision saved. This is the next one.")).to_be_visible()


def test_a_warning_before_an_idle_session_ends(
    alpha: DemoOrganisation, address: str, browser: Browser
) -> None:
    page = sign_in(browser, address, alpha.email(Role.REVIEWER))
    page.clock.install()
    page.goto("/reviews")
    warning = page.get_by_text("You will be signed out in 5 minutes")
    page.clock.run_for("24:00")
    expect(warning).to_be_hidden()
    page.clock.run_for("02:00")
    expect(warning).to_be_visible()
    check(page, "the warning")
    page.get_by_role("button", name="Stay signed in").click()
    expect(warning).to_be_hidden()
    page.clock.run_for("26:00")
    page.context.clear_cookies()
    page.get_by_role("button", name="Stay signed in").click()
    expect(page.get_by_text("You were signed out.")).to_be_visible()


def tab_to(page: Page, name: str) -> None:
    """Press Tab until the focus is on the control with this text or label."""
    for _ in range(30):
        page.keyboard.press("Tab")
        focused = page.evaluate(
            "(e => (e.labels?.[0] ?? e).textContent.trim())(document.activeElement)"
        )
        if focused == name:
            return
    raise AssertionError(f"Tab never reached {name}")
