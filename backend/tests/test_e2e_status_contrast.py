"""Playwright browser test for the contrast of tinted badges and buttons (#682).

`frontend/src/__tests__/tintContrast.test.ts` calculates every variant from the
tokens. This one measures what Chromium paints on real pages, so it also
catches a class that Tailwind does not generate or that a page overrides.
"""

import uuid
from datetime import date, timedelta

import pytest
import requests
from playwright.sync_api import Locator, Page, expect

from tests.e2e_support import API_URL, BASE_URL, authenticate

AA = 4.5

# Paint each ancestor's background, then the text colour, on a canvas: the
# browser parses and composites its own colours, so no conversion is repeated
# here. Reading the pixel after each step gives the two sRGB values to compare.
_CONTRAST = """
(el) => {
  const ctx = document.createElement("canvas").getContext("2d")
  const paint = (colour) => {
    ctx.fillStyle = colour
    ctx.fillRect(0, 0, 1, 1)
    return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3)
  }
  const luminance = (rgb) => {
    const [r, g, b] = rgb.map((v) => {
      const c = v / 255
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
    })
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const layers = []
  for (let node = el; node; node = node.parentElement)
    layers.unshift(getComputedStyle(node).backgroundColor)
  let behind
  for (const layer of layers) behind = paint(layer)
  const text = paint(getComputedStyle(el).color)
  const [hi, lo] = [luminance(text), luminance(behind)].sort((a, b) => b - a)
  return (hi + 0.05) / (lo + 0.05)
}
"""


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
    ratio = element.evaluate(_CONTRAST)
    assert ratio >= AA, f"{what}: {ratio:.2f}"


def _create_member(admin_token: str, surname: str, status: str) -> str:
    response = requests.post(
        f"{API_URL}/members",
        cookies={"access_token": admin_token},
        json={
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
    response.raise_for_status()
    return response.json()["id"]


def _add_federation_membership(admin_token: str, member_id: str, renewal: date) -> None:
    cookies = {"access_token": admin_token}
    federation = requests.post(
        f"{API_URL}/federations",
        cookies=cookies,
        json={"name": f"Contrast Federation {uuid.uuid4().hex[:8]}"},
    )
    federation.raise_for_status()
    requests.post(
        f"{API_URL}/members/{member_id}/federations",
        cookies=cookies,
        json={
            "federation_id": federation.json()["id"],
            "member_number": f"C-{uuid.uuid4().hex[:6]}",
            "renewal_date": renewal.isoformat(),
        },
    ).raise_for_status()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_status_badges_and_destructive_buttons_are_readable(
    page: Page, theme: str
) -> None:
    page.emulate_media(color_scheme=theme)  # type: ignore[arg-type]
    page.set_viewport_size({"width": 1280, "height": 900})
    admin_token = authenticate(page, "admin")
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
    _assert_readable(delete, "delete button")
    delete.hover()
    _assert_readable(delete, "hovered delete button")
    delete.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("textbox").fill(f"Archived {surname}")
    confirm = dialog.get_by_role("button", name="Confirm delete member permanently")
    expect(confirm).to_be_enabled()
    _assert_readable(confirm, "confirm button")
    confirm.hover()
    _assert_readable(confirm, "hovered confirm button")
