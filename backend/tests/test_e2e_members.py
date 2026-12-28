"""
Playwright browser tests for issue #6 — Member CRUD UI.

Auth pattern: signed in through the test-login endpoint (tests.e2e_support.login_as),
which creates a real Account and its Member; the session cookie is set on the page.
"""

import asyncio
import concurrent.futures
import os
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import asyncpg
import pytest
import requests
from playwright.sync_api import Page, expect

from app.auth.schemas import AccountClaims
from tests.e2e_support import (
    complete_onboarding,
    login_as,
)

BASE_URL = "http://localhost:5173"
API_BASE = "http://localhost:8000/api"


def _make_token(role: str, sub: str | None = None) -> str:
    claims = AccountClaims(
        sub=sub or str(uuid.uuid4()),
        email=f"{role}_{uuid.uuid4().hex[:6]}@dojo.test",
        role=role,  # type: ignore[arg-type]
    )
    token = login_as(claims)
    # Seed the acting user's Member profile so the RequireProfile gate does
    # not bounce every navigation to /onboarding before assertions run (#221).
    complete_onboarding(token)
    return token


def _cookie_dict(token: str) -> dict:
    return {"access_token": token}


def _inject_cookie(page: Page, token: str) -> None:
    page.context.add_cookies(
        [{"name": "access_token", "value": token, "url": BASE_URL}]
    )


def _create_member_via_api(
    admin_token: str, full_name: str, email: str | None = None
) -> str:
    parts = full_name.split(" ", 1)
    r = requests.post(
        f"{API_BASE}/members",
        cookies=_cookie_dict(admin_token),
        json={
            "email": email or f"member-{uuid.uuid4().hex[:8]}@dojo.test",
            "first_name": parts[0],
            "surname": parts[1] if len(parts) > 1 else parts[0],
            "dob": "1990-01-01",
            "join_date": "2024-01-01",
            "membership_status": "active",
            "is_coach": False,
            "is_first_aider": False,
        },
    )
    r.raise_for_status()
    return r.json()["id"]


def _get_member(admin_token: str, member_id: str) -> dict:
    r = requests.get(
        f"{API_BASE}/members/{member_id}", cookies=_cookie_dict(admin_token)
    )
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------------------
# AC3 — Admin can create a member via the UI
# ---------------------------------------------------------------------------


def test_admin_can_create_member_via_ui(page: Page) -> None:
    admin_token = _make_token("admin")
    _inject_cookie(page, admin_token)
    surname = f"Created {uuid.uuid4().hex[:8]}"
    email = f"new_ui_{uuid.uuid4().hex[:8]}@dojo.test"
    page.goto(f"{BASE_URL}/members")
    page.get_by_role("button", name="Add member").click()
    dialog = page.get_by_role("dialog", name="Add Member")
    dialog.get_by_label("First name").fill("Hanako")
    dialog.get_by_label("Surname").fill(surname)
    dialog.get_by_label("Email").fill(email)
    dialog.get_by_label("Date of birth").fill("1985-06-15")
    dialog.get_by_label("Join date").fill("2024-03-01")
    dialog.get_by_role("button", name="Create").click()
    expect(dialog).to_be_hidden(timeout=8000)

    # The page adds the new row itself, so reload to see what the server kept.
    page.reload()
    page.get_by_role("row", name=f"View Hanako {surname}").click()
    expect(page.get_by_role("heading", name=f"Hanako {surname}")).to_be_visible(
        timeout=8000
    )
    saved = _get_member(admin_token, page.url.rsplit("/", 1)[-1])
    assert saved["first_name"] == "Hanako"
    assert saved["surname"] == surname
    assert saved["email"] == email
    assert saved["dob"] == "1985-06-15"
    assert saved["join_date"] == "2024-03-01"
    assert saved["membership_status"] == "active"


# ---------------------------------------------------------------------------
# AC4 — Admin sees full member profile
# ---------------------------------------------------------------------------


def test_admin_sees_full_member_profile(page: Page) -> None:
    admin_token = _make_token("admin")
    email = f"profile_{uuid.uuid4().hex[:8]}@dojo.test"
    member_id = _create_member_via_api(admin_token, "Profile Test Member", email)
    _inject_cookie(page, admin_token)
    page.goto(f"{BASE_URL}/members/{member_id}")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", name="Profile Test Member")).to_be_visible(
        timeout=8000
    )
    expect(page.get_by_text(email)).to_be_visible()


# ---------------------------------------------------------------------------
# #705 — a Member who opens a member page by its address is turned away
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("whose", ["their own", "another Member's"])
def test_member_cannot_open_a_member_page_by_address(page: Page, whose: str) -> None:
    member_token = _make_token("member")
    if whose == "their own":
        member_id = complete_onboarding(member_token)["id"]
    else:
        member_id = _create_member_via_api(_make_token("admin"), "Private Person")
    _inject_cookie(page, member_token)

    page.goto(f"{BASE_URL}/members/{member_id}")

    expect(page).to_have_url(f"{BASE_URL}/", timeout=8000)
    # The home page took its place, rather than a blank screen.
    expect(page.get_by_role("link", name="Sessions").first).to_be_visible()
    expect(page.get_by_role("heading", name=re.compile("Person|User"))).to_have_count(0)


# ---------------------------------------------------------------------------
# AC5 — Admin can update a member field via the UI
# ---------------------------------------------------------------------------


def test_admin_can_update_member_via_ui(page: Page) -> None:
    admin_token = _make_token("admin")
    member_id = _create_member_via_api(admin_token, "Update Before")
    before = _get_member(admin_token, member_id)
    _inject_cookie(page, admin_token)
    page.goto(f"{BASE_URL}/members/{member_id}")
    page.get_by_role("button", name="Edit Update Before").click()
    form = page.get_by_role("form", name="Edit member form")
    form.get_by_label("First name").fill("Updated")
    form.get_by_label("Surname").fill("After")
    form.get_by_role("button", name="Save changes").click()
    expect(form).to_be_hidden(timeout=8000)

    page.reload()
    expect(page.get_by_role("heading", name="Updated After")).to_be_visible(
        timeout=8000
    )
    # The form starts with a blank date of birth: saving it must not clear one.
    after = _get_member(admin_token, member_id)
    assert (after["first_name"], after["surname"]) == ("Updated", "After")
    for field in ("email", "dob", "join_date", "membership_status"):
        assert after[field] == before[field], field


# ---------------------------------------------------------------------------
# AC6 — Admin can change a member's status via the edit form (#228)
# ---------------------------------------------------------------------------


def test_admin_can_change_member_status_via_ui(page: Page) -> None:
    admin_token = _make_token("admin")
    member_id = _create_member_via_api(admin_token, "Status Test")
    _inject_cookie(page, admin_token)
    page.goto(f"{BASE_URL}/members/{member_id}")
    page.get_by_role("button", name="Edit Status Test").click()
    page.get_by_role("combobox", name="Membership status").click()
    page.get_by_role("option", name="Inactive").click()
    form = page.get_by_role("form", name="Edit member form")
    form.get_by_role("button", name="Save changes").click()
    expect(form).to_be_hidden(timeout=8000)

    page.reload()
    expect(page.get_by_label("Membership status: inactive")).to_be_visible(timeout=8000)
    assert _get_member(admin_token, member_id)["membership_status"] == "inactive"


# ---------------------------------------------------------------------------
# AC7 — Member list filter by status
# ---------------------------------------------------------------------------


def test_member_list_filter_by_status(page: Page) -> None:
    admin_token = _make_token("admin")
    suffix = uuid.uuid4().hex[:8]
    full_name = f"Filter Status {suffix}"
    _create_member_via_api(admin_token, full_name)
    _inject_cookie(page, admin_token)
    page.goto(f"{BASE_URL}/members")
    page.wait_for_load_state("networkidle")
    page.get_by_role("combobox").click()
    page.get_by_role("option", name="Active").first.click()
    expect(page.get_by_text(full_name).first).to_be_visible(timeout=8000)
    page.get_by_role("combobox").click()
    page.get_by_role("option", name="Inactive").first.click()
    expect(page.get_by_text(full_name).first).not_to_be_visible(timeout=5000)


# ---------------------------------------------------------------------------
# AC7 — Member list search
# ---------------------------------------------------------------------------


def test_member_list_search_by_name_or_email(page: Page) -> None:
    admin_token = _make_token("admin")
    suffix = uuid.uuid4().hex[:8]
    full_name = f"Searchable {suffix}"
    email = f"searchable_{suffix}@dojo.test"
    _create_member_via_api(admin_token, full_name, email)
    _inject_cookie(page, admin_token)
    page.goto(f"{BASE_URL}/members")
    page.wait_for_load_state("networkidle")
    page.get_by_placeholder("Search").fill(suffix)
    expect(page.get_by_text(full_name).first).to_be_visible(timeout=8000)
    page.get_by_placeholder("Search").clear()
    page.get_by_placeholder("Search").fill(email)
    expect(page.get_by_text(full_name).first).to_be_visible(timeout=5000)


# ---------------------------------------------------------------------------
# #571 — the list shows each Member's current Grade and exports the CSV
# ---------------------------------------------------------------------------


def test_member_list_shows_current_grade_and_downloads_csv(page: Page) -> None:
    admin_token = _make_token("admin")
    suffix = uuid.uuid4().hex[:8]
    full_name = f"Graded {suffix}"
    member_id = _create_member_via_api(admin_token, full_name)
    requests.post(
        f"{API_BASE}/members/{member_id}/grades",
        cookies=_cookie_dict(admin_token),
        json={"grade": "SHODAN"},
    ).raise_for_status()
    _inject_cookie(page, admin_token)
    page.goto(f"{BASE_URL}/members")
    page.get_by_placeholder("Search").fill(suffix)

    table = page.get_by_role("table", name="Members list")
    expect(table.get_by_role("columnheader", name="Current Grade")).to_be_visible()
    expect(table.get_by_role("row", name=f"View {full_name}")).to_contain_text(
        "Shodan (1-dan)", timeout=8000
    )

    with page.expect_download() as download:
        page.get_by_role("button", name="Download members CSV").click()
    assert download.value.suggested_filename == "members.csv"


# ---------------------------------------------------------------------------
# AC8 — Mobile viewport renders member list
# ---------------------------------------------------------------------------


def test_member_list_renders_on_mobile(page: Page) -> None:
    admin_token = _make_token("admin")
    suffix = uuid.uuid4().hex[:8]
    full_name = f"Mobile Test {suffix}"
    _create_member_via_api(admin_token, full_name)
    page.set_viewport_size({"width": 375, "height": 812})
    _inject_cookie(page, admin_token)
    page.goto(f"{BASE_URL}/members")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("button", name=f"View {full_name}")).to_be_visible(
        timeout=8000
    )


# ---------------------------------------------------------------------------
# AC8 — Desktop viewport renders member detail
# ---------------------------------------------------------------------------


def test_member_detail_renders_on_desktop(page: Page) -> None:
    admin_token = _make_token("admin")
    suffix = uuid.uuid4().hex[:8]
    full_name = f"Desktop Test {suffix}"
    member_id = _create_member_via_api(admin_token, full_name)
    page.set_viewport_size({"width": 1280, "height": 800})
    _inject_cookie(page, admin_token)
    page.goto(f"{BASE_URL}/members/{member_id}")
    page.wait_for_load_state("networkidle")
    expect(page.get_by_role("heading", name=full_name)).to_be_visible(timeout=8000)


# ---------------------------------------------------------------------------
# #484 — the last Admin cannot be archived or suspended
# ---------------------------------------------------------------------------


async def _set_role(sql: str, *args: object) -> list[str]:
    db_url = os.environ["DATABASE_URL"].replace(
        "postgresql+asyncpg://", "postgresql://"
    )
    conn = await asyncpg.connect(db_url)
    try:
        return [row["id"] for row in await conn.fetch(sql, *args)]
    finally:
        await conn.close()


def _run(coro):
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro)).result()


@contextmanager
def _sole_admin(account_id: str) -> Iterator[None]:
    """Make `account_id` the only Admin, restoring every other one after.

    The e2e database is shared, and every earlier test left an Admin behind.
    """
    demoted = _run(
        _set_role(
            "UPDATE accounts SET role = 'member' "
            "WHERE role = 'admin' AND id <> $1::uuid RETURNING id",
            account_id,
        )
    )
    try:
        yield
    finally:
        _run(
            _set_role(
                "UPDATE accounts SET role = 'admin' "
                "WHERE id = ANY($1::uuid[]) RETURNING id",
                demoted,
            )
        )


def test_admin_sees_why_the_last_admin_cannot_be_archived(page: Page) -> None:
    admin_token = _make_token("admin")
    cookies = _cookie_dict(admin_token)
    account_id = requests.get(f"{API_BASE}/auth/me", cookies=cookies).json()["sub"]
    member_id = complete_onboarding(admin_token)["id"]
    _inject_cookie(page, admin_token)

    with _sole_admin(account_id):
        page.goto(f"{BASE_URL}/members/{member_id}")
        page.get_by_role("button", name="Edit Test User").click()
        page.get_by_role("combobox", name="Membership status").click()
        page.get_by_role("option", name="Archived").click()
        page.get_by_role("button", name="Save changes").click()

        expect(page.get_by_role("alert")).to_have_text(
            "Cannot archive or suspend the last admin", timeout=8000
        )
