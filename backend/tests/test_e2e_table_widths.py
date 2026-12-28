"""Row actions stay in view in the Admin and Sessions tables (#684, #704).

The tables were wider than their frame at common widths, which hid the last
column until you scrolled sideways. jsdom has no layout, so only a browser can
tell. The sidebar takes 256px from 768px up, which makes 768px the tightest.
"""

import re
import uuid

import pytest
import requests
from playwright.sync_api import Locator, Page, expect

from tests.e2e_support import (
    API_URL,
    BASE_URL,
    authenticate,
    complete_onboarding,
    deactivate_federation,
    list_with,
    make_token,
)

_WIDTHS = [768, 800, 1024, 1280]

# Words wrap by themselves; one long word (a URL, a compound name) does not.
_LONG = "Combined Regional Championship Preparation " + "Donaudampfschiff" * 3


def _post(token: str, path: str, body: dict) -> dict:
    response = requests.post(
        f"{API_URL}{path}", cookies={"access_token": token}, json=body
    )
    response.raise_for_status()
    return response.json()


def _open(page: Page, width: int, path: str) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{BASE_URL}{path}")
    page.wait_for_load_state("networkidle")
    expect(page.locator('[data-slot="sidebar"][data-state="expanded"]')).to_be_visible()


def _expect_inside_table_frame(control: Locator) -> None:
    """The control needs no sideways scroll, and nor does any other row's."""
    expect(control).to_be_visible()
    overflow = control.evaluate(
        """el => {
            const frame = el.closest('[data-slot="table-container"]')
            return {
                table: frame.scrollWidth - frame.clientWidth,
                control: el.getBoundingClientRect().right
                    - frame.getBoundingClientRect().right,
                page: document.documentElement.scrollWidth - window.innerWidth,
            }
        }"""
    )
    assert max(overflow.values()) <= 0, overflow


def _create_long_session(token: str) -> tuple[dict, dict]:
    """A Session with long text in every field, and its Session Type."""
    session_type = _post(token, "/session-types", {"name": f"{_LONG} {uuid.uuid4()}"})
    session = _post(
        token,
        "/sessions",
        {
            "title": f"{_LONG} {uuid.uuid4().hex}",
            "date": "2099-09-23",
            "location": _LONG,
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 120,
                    "type_ids": [session_type["id"]],
                }
            ],
        },
    )
    return session, session_type


@pytest.mark.parametrize("role", ["admin", "member"])
@pytest.mark.parametrize("width", _WIDTHS)
def test_check_in_needs_no_sideways_scroll(page: Page, width: int, role: str) -> None:
    admin_token = make_token("admin")
    session, _ = _create_long_session(admin_token)
    cancelled, _ = _create_long_session(admin_token)
    list_with(page, "/sessions", cancelled["id"], cancelled=True)
    authenticate(page, role)

    _open(page, width, "/sessions")
    badge = (
        page.get_by_role("row")
        .filter(has_text=cancelled["title"])
        .get_by_text("Cancelled", exact=True)
    )
    _expect_inside_table_frame(badge)

    row = page.get_by_role("row").filter(has_text=session["title"])
    check_in = row.get_by_role("button", name="Check in to this session")
    _expect_inside_table_frame(check_in)

    # Check-in is not open yet, so this shows the error, the widest state.
    check_in.click()
    expect(row.get_by_role("alert")).to_be_visible()
    _expect_inside_table_frame(check_in)


def test_session_page_shows_what_the_table_hides(page: Page) -> None:
    """At 768px the table leaves out Location, Type, Duration and Attendees, so
    the Session's own page has each of them, uncut."""
    token = authenticate(page, "admin")
    session, session_type = _create_long_session(token)

    _open(page, 768, f"/sessions/{session['id']}")
    card = page.locator('[data-slot="card"]').first
    for text in (session["location"], session_type["name"], "120 min"):
        value = card.get_by_text(text, exact=True)
        expect(value).to_be_visible()
        clipped = value.evaluate(
            """el => {
                const text = document.createRange()
                text.selectNodeContents(el)
                const card = el.closest('[data-slot="card"]')
                return text.getBoundingClientRect().right
                    - card.getBoundingClientRect().right
            }"""
        )
        assert clipped <= 0, f"{text!r} runs {clipped}px past the card"

    page.get_by_role("button", name="Attendance (0)").click()
    expect(page.get_by_text("No attendees yet.")).to_be_in_viewport()


def _create_long_federation(token: str) -> dict:
    return _post(
        token,
        "/federations",
        {
            "name": f"{_LONG} {uuid.uuid4().hex}",
            "abbreviation": "ABBREVIATION" * 4,
            "website": f"https://{'long-domain-name' * 3}.example.org",
            "type": "Special Status",
            "continental_grouping": "Oceania",
        },
    )


@pytest.mark.parametrize("width", _WIDTHS)
def test_federation_edit_needs_no_sideways_scroll(page: Page, width: int) -> None:
    token = authenticate(page, "admin")
    active = _create_long_federation(token)
    inactive = _create_long_federation(token)
    deactivate_federation(token, inactive["id"])

    _open(page, width, "/admin/settings/federations")
    row = page.get_by_role("row").filter(has_text=inactive["name"])
    expect(row.get_by_text("Inactive", exact=True)).to_be_visible()
    for federation in (active, inactive):
        edit = page.get_by_role("button", name=f"Edit {federation['name']}")
        _expect_inside_table_frame(edit)


def test_federation_edit_dialog_has_the_pin_the_table_hides(page: Page) -> None:
    token = authenticate(page, "admin")
    federation = _create_long_federation(token)

    _open(page, 768, "/admin/settings/federations")
    row = page.get_by_role("row").filter(has_text=federation["name"])
    expect(row.get_by_role("button", name="Pin federation")).to_be_hidden()

    row.get_by_role("button", name=f"Edit {federation['name']}").click()
    pinned = page.get_by_role("dialog").get_by_role("switch", name="Pinned")
    expect(pinned).to_be_in_viewport()
    pinned.click()
    expect(pinned).to_be_checked()


# As the page writes it in the browser's locale: "12/28/2026, 5:30:00 PM".
_EXPIRY = re.compile(r"\d+/\d+/\d{4}, \d+:\d\d:\d\d")


def _create_long_invite(token: str) -> dict:
    return _post(
        token,
        "/auth/admin/invites",
        {
            "email": f"{uuid.uuid4().hex}{'x' * 30}@{'long-domain-name' * 3}.test",
            "first_name": "Donaudampfschiff" * 3,
            "surname": _LONG,
        },
    )


@pytest.mark.parametrize("width", _WIDTHS)
def test_invite_revoke_needs_no_sideways_scroll(page: Page, width: int) -> None:
    invite = _create_long_invite(authenticate(page, "admin"))
    # Never answered, so the button keeps its widest label, "Revoking…".
    page.route("**/api/auth/admin/invites/*/revoke", lambda route: None)

    _open(page, width, "/admin/settings/invites")
    row = page.get_by_role("row").filter(has_text=invite["email"])
    # No other page lists an invite, so each value shows here, once.
    for text in (invite["email"], "Pending", _EXPIRY):
        _expect_inside_table_frame(row.get_by_text(text).filter(visible=True))
    _expect_inside_table_frame(row.get_by_role("button", name="Revoke"))

    row.get_by_role("button", name="Revoke").click()
    _expect_inside_table_frame(row.get_by_role("button", name="Revoking…"))


@pytest.mark.parametrize("width", [640, *_WIDTHS])
def test_invite_form_fits_its_card(page: Page, width: int) -> None:
    """Three inputs and a button in one row need more than Admin Settings has at
    768px: the button was cut off and the inputs were a few characters wide."""
    authenticate(page, "admin")
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{BASE_URL}/admin/settings/invites")

    submit = page.get_by_test_id("invite-submit")
    expect(submit).to_be_visible()
    for control in (
        page.get_by_label("First name"),
        page.get_by_label("Surname"),
        page.get_by_label("Email"),
        submit,
    ):
        size = control.evaluate(
            """el => {
                const box = el.getBoundingClientRect()
                const form = el.closest("form").getBoundingClientRect()
                return { width: box.width, past: box.right - form.right }
            }"""
        )
        assert size["past"] <= 0.5, size
        assert control == submit or size["width"] >= 150, size


def _propose_grade(first_name: str, surname: str) -> dict:
    """A pending Grade proposal from a new Member with this name."""
    token = make_token("member")
    member = complete_onboarding(token, first_name=first_name, surname=surname)
    return _post(token, f"/members/{member['id']}/grades/propose", {"grade": "ROKKYUU"})


@pytest.mark.parametrize("width", _WIDTHS)
def test_grade_review_needs_no_sideways_scroll(page: Page, width: int) -> None:
    admin_token = authenticate(page, "admin")
    surname = f"{_LONG} {uuid.uuid4().hex}"
    entry = _propose_grade("Donaudampfschiff" * 3, surname)
    # The server's own Grade names are all short.
    list_with(page, "/grades/pending", entry["id"], display_name=_LONG)

    _open(page, width, "/admin/settings/grades")
    row = page.get_by_role("row").filter(has_text=surname)
    reject = row.get_by_role("button", name="Reject")
    approve = row.get_by_role("button", name="Approve")
    # Under "Member" there is no column header to say what each value is.
    in_columns = width >= 1024
    grade = "" if in_columns else "Proposed grade: "
    date = "" if in_columns else "Proposed date: "
    for text in (
        re.compile(f"^{grade}{_LONG}$"),
        re.compile(rf"^{date}\d+ \w{{3}} \d{{4}}$"),
    ):
        _expect_inside_table_frame(row.get_by_text(text).filter(visible=True))
    _expect_inside_table_frame(reject)
    _expect_inside_table_frame(approve)

    # Already rejected elsewhere, so this shows the error, the widest state.
    requests.delete(
        f"{API_URL}/members/{entry['member_id']}/grades/{entry['id']}",
        cookies={"access_token": admin_token},
    ).raise_for_status()
    approve.click()
    expect(row.get_by_role("alert")).to_be_visible()
    _expect_inside_table_frame(approve)
