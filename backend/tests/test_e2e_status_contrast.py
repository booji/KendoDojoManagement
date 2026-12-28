"""Playwright browser tests for the contrast of status badges and buttons (#682).

`frontend/src/__tests__/tintContrast.test.ts` calculates every variant from the
tokens. This one measures what Chromium paints on real pages, so it also
catches a class that Tailwind does not generate or that a page overrides.
"""

import uuid
from datetime import date, timedelta

import pytest
import requests
from playwright.sync_api import Locator, Page, expect

from tests.e2e_support import (
    API_URL,
    BASE_URL,
    authenticate,
    list_with,
    text_contrast,
)

AA = 4.5


def _settle(element: Locator) -> None:
    """Wait out the colour transitions of a hover or theme change. A new one can
    replace one that is running, which rejects its promise, so look again."""
    element.evaluate("""
        async (el) => {
          while (el.getAnimations().length > 0)
            await Promise.allSettled(el.getAnimations().map((a) => a.finished))
        }
        """)


def _assert_readable(element: Locator, what: str) -> None:
    expect(element).to_be_visible()
    _settle(element)
    ratio = text_contrast(element)
    assert ratio >= AA, f"{what}: {ratio:.2f}"


def _assert_readable_on_hover(element: Locator, what: str) -> None:
    _assert_readable(element, what)
    element.hover()
    _assert_readable(element, f"hovered {what}")


def _open_as_admin(page: Page, theme: str) -> str:
    page.emulate_media(color_scheme=theme)  # type: ignore[arg-type]
    page.set_viewport_size({"width": 1280, "height": 900})
    return authenticate(page, "admin")


def _post(admin_token: str, path: str, body: dict) -> dict:
    response = requests.post(
        f"{API_URL}{path}", cookies={"access_token": admin_token}, json=body
    )
    response.raise_for_status()
    return response.json()


def _create_member(admin_token: str, surname: str, status: str) -> str:
    member = _post(
        admin_token,
        "/members",
        {
            "email": f"contrast-{uuid.uuid4().hex[:8]}@dojo.test",
            "first_name": status.capitalize(),
            "surname": surname,
            "dob": "1990-01-01",
            "join_date": "2024-01-01",
            "membership_status": status,
            "is_coach": False,
            "is_first_aider": False,
        },
    )
    return member["id"]


def _create_session(admin_token: str, title: str) -> dict:
    session_type = _post(admin_token, "/session-types", {"name": title})
    return _post(
        admin_token,
        "/sessions",
        {
            "title": title,
            "date": "2099-09-24",
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 60,
                    "type_ids": [session_type["id"]],
                }
            ],
        },
    )


def _add_federation_membership(admin_token: str, member_id: str, renewal: date) -> None:
    federation = _post(
        admin_token,
        "/federations",
        {"name": f"Contrast Federation {uuid.uuid4().hex[:8]}"},
    )
    _post(
        admin_token,
        f"/members/{member_id}/federations",
        {
            "federation_id": federation["id"],
            "member_number": f"C-{uuid.uuid4().hex[:6]}",
            "renewal_date": renewal.isoformat(),
        },
    )


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_status_badges_and_destructive_buttons_are_readable(
    page: Page, theme: str
) -> None:
    admin_token = _open_as_admin(page, theme)
    surname = f"Contrast{uuid.uuid4().hex[:8]}"
    ids = {
        status: _create_member(admin_token, surname, status)
        for status in ("active", "suspended", "archived")
    }
    today = date.today()
    _add_federation_membership(admin_token, ids["suspended"], today - timedelta(days=1))
    _add_federation_membership(admin_token, ids["suspended"], today + timedelta(days=5))

    # On the page background, in a table row at rest and hovered.
    page.goto(f"{BASE_URL}/members")
    page.get_by_placeholder("Search").fill(surname)
    for status in ("active", "suspended"):
        row = (
            page.get_by_role("row")
            .filter(has_text=surname)
            .filter(has_text=status.capitalize())
        )
        badge = row.get_by_label(f"Membership status: {status}")
        _assert_readable(badge, f"{status} in a row")
        row.hover()
        _settle(row)
        _assert_readable(badge, f"{status} in a hovered row")

    # On a card.
    page.goto(f"{BASE_URL}/members/{ids['suspended']}")
    for label in ("Expired", "Expiring soon"):
        _assert_readable(page.get_by_text(label, exact=True), label)

    # The destructive button, on the page and in a dialog, at rest and hovered.
    page.goto(f"{BASE_URL}/members/{ids['archived']}")
    delete = page.get_by_role("button", name=f"Delete Archived {surname} permanently")
    _assert_readable_on_hover(delete, "delete button")
    delete.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("textbox").fill(f"Archived {surname}")
    confirm = dialog.get_by_role("button", name="Confirm delete member permanently")
    expect(confirm).to_be_enabled()
    _assert_readable_on_hover(confirm, "confirm button")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_faded_row_keeps_its_badge_readable(page: Page, theme: str) -> None:
    admin_token = _open_as_admin(page, theme)
    name = f"Faded {uuid.uuid4().hex[:8]}"
    session = _create_session(admin_token, name)
    federation = _post(admin_token, "/federations", {"name": name})
    list_with(page, "/sessions", session["id"], cancelled=True)
    requests.delete(
        f"{API_URL}/federations/{federation['id']}",
        cookies={"access_token": admin_token},
    ).raise_for_status()

    for path, label in (
        ("/sessions", "Cancelled"),
        ("/admin/settings/federations", "Inactive"),
    ):
        page.goto(f"{BASE_URL}{path}")
        row = page.get_by_role("row").filter(has_text=name)
        badge = row.get_by_text(label, exact=True)
        _assert_readable(badge, f"{label} badge")
        row.hover()
        _settle(row)
        _assert_readable(badge, f"{label} badge in a hovered row")
        # The row itself still reads as faded beside its badge.
        assert text_contrast(row) < text_contrast(badge) / 2


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_calendar_error_banner_is_readable(page: Page, theme: str) -> None:
    _open_as_admin(page, theme)
    page.route(
        "**/api/session-types",
        lambda route: route.fulfill(status=500, json={"detail": "Calendar is down"}),
    )
    page.goto(BASE_URL)
    _assert_readable(page.get_by_text("Calendar is down"), "calendar error banner")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_remove_segment_is_readable(page: Page, theme: str) -> None:
    _open_as_admin(page, theme)
    page.goto(f"{BASE_URL}/sessions")
    page.get_by_role("button", name="Create Session").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Add segment").click()
    remove = dialog.get_by_role("button", name="Remove segment").first
    _assert_readable_on_hover(remove, "remove segment button")


def _open_session_card(page: Page, title: str) -> Locator:
    """The Session's card, which stands in for the table on a phone."""
    page.set_viewport_size({"width": 375, "height": 812})
    page.goto(f"{BASE_URL}/sessions")
    return page.locator('[data-slot="card"]').filter(has_text=title)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_remove_attendance_is_readable(page: Page, theme: str) -> None:
    admin_token = _open_as_admin(page, theme)
    name = f"Attended {uuid.uuid4().hex[:8]}"
    session = _create_session(admin_token, name)
    member_id = _create_member(admin_token, name, "active")
    _post(
        admin_token, f"/sessions/{session['id']}/attendance", {"member_id": member_id}
    )

    card = _open_session_card(page, name)
    card.get_by_role("button", name="Attendance", exact=True).click()
    remove = card.get_by_role("button", name="Remove attendance for")
    _assert_readable_on_hover(remove, "remove attendance button")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_cancelled_session_card_is_faded_but_readable(page: Page, theme: str) -> None:
    admin_token = _open_as_admin(page, theme)
    name = f"Cancelled card {uuid.uuid4().hex[:8]}"
    session = _create_session(admin_token, name)
    list_with(page, "/sessions", session["id"], cancelled=True)

    card = _open_session_card(page, name)
    title = card.get_by_text(name, exact=True)
    badge = card.get_by_text("Cancelled", exact=True)
    _assert_readable(title, "cancelled title")
    _assert_readable(badge, "Cancelled badge")
    # The Session itself still reads as faded beside its badge.
    assert text_contrast(title) < text_contrast(badge) / 2
