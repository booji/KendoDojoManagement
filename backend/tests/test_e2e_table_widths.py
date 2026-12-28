"""Row actions stay in view in the Sessions and Federations tables (#684).

Both tables were wider than their frame at common widths, which hid the last
column until you scrolled sideways. jsdom has no layout, so only a browser can
tell. The sidebar takes 256px from 768px up, which makes 768px the tightest.
"""

import uuid

import pytest
import requests
from playwright.sync_api import Locator, Page, expect

from tests.e2e_support import API_URL, BASE_URL, authenticate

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


@pytest.mark.parametrize("width", _WIDTHS)
def test_check_in_needs_no_sideways_scroll(page: Page, width: int) -> None:
    token = authenticate(page, "admin")
    session, _ = _create_long_session(token)

    _open(page, width, "/sessions")
    row = page.get_by_role("row").filter(has_text=session["title"])
    check_in = row.get_by_role("button", name="Check in to this session")
    _expect_inside_table_frame(check_in)

    # Check-in is not open yet, so this shows the error, the widest state.
    check_in.click()
    expect(row.get_by_role("alert")).to_be_visible()
    _expect_inside_table_frame(check_in)


def test_session_page_shows_what_the_table_hides(page: Page) -> None:
    """At 768px the table leaves out Location and Type, so neither may be cut
    off on the Session's own page."""
    token = authenticate(page, "admin")
    session, session_type = _create_long_session(token)

    _open(page, 768, f"/sessions/{session['id']}")
    card = page.locator('[data-slot="card"]').first
    for text in (session["location"], session_type["name"]):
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


@pytest.mark.parametrize("width", _WIDTHS)
def test_federation_edit_needs_no_sideways_scroll(page: Page, width: int) -> None:
    token = authenticate(page, "admin")
    federation = _post(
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

    _open(page, width, "/admin/settings/federations")
    edit = page.get_by_role("button", name=f"Edit {federation['name']}")
    _expect_inside_table_frame(edit)
