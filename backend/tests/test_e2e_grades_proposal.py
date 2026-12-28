"""A Member submits their own Grade in Settings, and an Admin answers (#145, #707)."""

import re
import uuid

import pytest
from playwright.sync_api import Browser, Locator, Page, expect

from tests.e2e_support import BASE_URL, complete_onboarding, make_token, set_cookie


@pytest.fixture
def admin_page(browser: Browser):
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    token = make_token("admin")
    complete_onboarding(token)
    set_cookie(page, token)
    yield page
    context.close()


def _submit_shodan(page: Page) -> tuple[str, Locator]:
    """Submit Shodan as a new Member. Returns their surname and Grade card."""
    page.set_viewport_size({"width": 1280, "height": 900})
    surname = f"Proposer{uuid.uuid4().hex[:8]}"
    token = make_token("member")
    complete_onboarding(token, first_name="Grade", surname=surname)
    set_cookie(page, token)
    page.goto(f"{BASE_URL}/settings")
    card = page.locator('[data-tour="grade"]')
    expect(card.get_by_text("Mukyū")).to_be_visible(timeout=8000)

    card.get_by_role("button", name="Submit my grade").click()
    dialog = page.get_by_role("dialog", name="Submit my grade")
    dialog.get_by_role("combobox", name="Select grade to propose").click()
    page.get_by_role("option", name="Shodan (1-dan)").click()
    dialog.get_by_label("Date awarded (optional)").fill("2020-05-17")
    dialog.get_by_role("button", name="Submit grade proposal").click()
    expect(dialog).to_be_hidden(timeout=8000)

    card.get_by_role("button", name="Show grade history (1)").click()
    entry = card.get_by_role("listitem")
    expect(entry).to_contain_text("17 May 2020")
    expect(entry.get_by_text("awaiting confirmation")).to_be_visible()
    # Not theirs until an Admin confirms it.
    expect(card.get_by_text("Mukyū")).to_be_visible()
    return surname, card


def _answer(admin_page: Page, surname: str, action: str) -> None:
    """Approve or reject the Member's Grade in the Admin's queue."""
    admin_page.goto(f"{BASE_URL}/admin/settings/grades")
    row = admin_page.get_by_role("row").filter(has_text=surname)
    row.get_by_role("button", name=re.compile(f"^{action}")).click()
    expect(row).to_have_count(0, timeout=8000)


def test_a_submitted_grade_becomes_the_members_once_approved(
    page: Page, admin_page: Page
) -> None:
    surname, card = _submit_shodan(page)

    _answer(admin_page, surname, "Approve")
    page.reload()

    expect(card.get_by_text("Shodan (1-dan)")).to_be_visible(timeout=8000)
    expect(card.get_by_text("Mukyū")).to_have_count(0)
    card.get_by_role("button", name="Show grade history (1)").click()
    expect(card.get_by_role("listitem")).to_have_count(1)
    expect(card.get_by_text("awaiting confirmation")).to_have_count(0)


def test_a_rejected_grade_leaves_the_members_history(
    page: Page, admin_page: Page
) -> None:
    surname, card = _submit_shodan(page)

    _answer(admin_page, surname, "Reject")
    page.reload()

    expect(card.get_by_text("Mukyū")).to_be_visible(timeout=8000)
    expect(card.get_by_role("button", name=re.compile("grade history"))).to_have_count(
        0
    )
