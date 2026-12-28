"""A Member submits their own Grade (#145).

The "awaiting confirmation" badge on a pending entry is covered by
`test_e2e_grade_approval.py::test_approve_updates_grade_card_without_reload`.
"""

import pytest
from playwright.sync_api import Page

from tests.e2e_support import BASE_URL, authenticate


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason='"Submit my grade" is only on /members/:id, which refuses Members',
)
def test_member_can_reach_submit_my_grade(page: Page) -> None:
    """Looks on every page in the Member's navigation, so it does not decide
    where the button belongs."""
    page.set_viewport_size({"width": 1280, "height": 900})
    authenticate(page, "member")
    page.goto(BASE_URL)
    links = page.locator('[data-tour^="nav-"]')
    links.first.wait_for()
    paths = [link.get_attribute("href") for link in links.all()]

    found = []
    for path in paths:
        page.goto(f"{BASE_URL}{path}")
        page.wait_for_load_state("networkidle")
        if page.get_by_role("button", name="Submit my grade").is_visible():
            found.append(path)

    assert found, f"no Submit my grade button on any of {paths}"
