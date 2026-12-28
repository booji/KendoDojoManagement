"""Shared helpers for Playwright e2e tests.

Authenticated pages are gated by ``RequireProfile`` (frontend/src/App.tsx): any
profile-required route redirects to ``/onboarding`` unless the *acting* user has
a Member record with first_name, surname and dob. E2e tests authenticate as
synthetic users, so without seeding that profile every navigation lands on
``/onboarding`` and every assertion fails identically ("Locator expected to be
visible"). This module centralises the seeding so a test can put its acting user
past the gate in one call. See issue #221.

It also holds UI-driving helpers shared across e2e files, such as
``select_segment_type``, and the WCAG contrast measurements.
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import os
import uuid
from collections.abc import Coroutine, Iterator
from contextlib import contextmanager
from typing import Any

import requests
from playwright.sync_api import Locator, Page, Route, expect
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.attendance.db_models import Attendance
from app.auth.accounts import delete_account
from app.auth.db_models import Account
from app.auth.schemas import AccountClaims
from app.grades.db_models import GradeHistory
from app.member_federations.db_models import MemberFederation
from app.members.db_models import Member

BASE_URL = "http://localhost:5173"
API_URL = "http://localhost:8000/api"


def login_as(claims: AccountClaims) -> str:
    """Sign in as ``claims`` and return the session cookie value.

    Session cookies are Auth Session ids with a row behind them (#485), so a
    token can no longer be forged: the test-login endpoint creates the Account
    ``claims`` names, with its Member, and signs it in. An Account that
    already exists for the email is signed in as it is.
    """
    r = requests.post(
        f"{API_URL}/auth/login/test",
        json={"email": claims.email, "role": claims.role, "sub": claims.sub},
    )
    r.raise_for_status()
    return r.cookies["access_token"]


def make_token(
    role: str = "admin", *, sub: str | None = None, email: str | None = None
) -> str:
    """Sign in as a new synthetic user and return the session cookie value."""
    claims = AccountClaims(
        sub=sub or str(uuid.uuid4()),
        email=email or f"{role}-{uuid.uuid4().hex[:6]}@dojo.test",
        role=role,  # type: ignore[arg-type]
    )
    return login_as(claims)


async def _member_ids() -> set[str]:
    engine = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            return set((await conn.execute(select(Member.id))).scalars())
    finally:
        await engine.dispose()


async def _remove_members(member_ids: set[str]) -> None:
    """Delete these Members, their Accounts and every row that hangs off them."""
    engine = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
    try:
        async with AsyncSession(engine) as session, session.begin():
            account_ids = list(
                (
                    await session.execute(
                        select(Account.id).where(Account.member_id.in_(member_ids))
                    )
                ).scalars()
            )
            for account_id in account_ids:
                await delete_account(session, account_id)
            for child in (Attendance, GradeHistory, MemberFederation):
                await session.execute(
                    delete(child).where(child.member_id.in_(member_ids))
                )
            await session.execute(delete(Member).where(Member.id.in_(member_ids)))
    finally:
        await engine.dispose()


def _run[T](coro: Coroutine[Any, Any, T]) -> T:
    # Playwright's sync API keeps an event loop running on this thread.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


@contextmanager
def leaves_members_as_found() -> Iterator[None]:
    """Remove every Member created inside the block, with its Account (#568).

    e2e tests write through the live server, which commits for real, so
    nothing else rolls their rows back. conftest wraps each e2e test and
    module in this; tests do not call it themselves.
    """
    before = _run(_member_ids())
    yield
    created = _run(_member_ids()) - before
    if created:
        _run(_remove_members(created))


def set_cookie(page: Page, token: str) -> None:
    """Attach an access-token cookie to the browser context."""
    page.context.add_cookies(
        [
            {
                "name": "access_token",
                "value": token,
                "domain": "localhost",
                "path": "/",
                "httpOnly": True,
                "sameSite": "Strict",
            }
        ]
    )


def complete_onboarding(
    token: str,
    *,
    first_name: str = "Test",
    surname: str = "User",
    dob: str = "1990-01-01",
    **extra: Any,
) -> dict[str, Any]:
    """Ensure the acting user has a complete Member so RequireProfile lets them through.

    Signing in through the test-login endpoint (``login_as``) already made the
    Account and its Member (#432). The name and the date of birth onboarding
    asks for are filled in through the same endpoint the onboarding page posts
    to.

    Non-clobbering: a profile that is already complete is left untouched and
    returned, so callers can seed the same user repeatedly (e.g. mint-token
    twice) without overwriting a name deliberately set elsewhere.
    """
    existing = requests.get(
        f"{API_URL}/accounts/me/member",
        cookies={"access_token": token},
    )
    if existing.status_code == 200 and existing.json().get("dob"):
        return existing.json()

    existing.raise_for_status()

    resp = requests.put(
        f"{API_URL}/accounts/me/member",
        json={"first_name": first_name, "surname": surname, "dob": dob, **extra},
        cookies={"access_token": token},
    )
    resp.raise_for_status()
    return resp.json()


def authenticate(
    page: Page,
    role: str = "admin",
    *,
    with_profile: bool = True,
    **profile: Any,
) -> str:
    """Sign in, set the cookie, and (by default) put the user past the
    onboarding gate. Returns the token so the caller can drive the API too.

    Pass ``with_profile=False`` for the handful of tests that deliberately
    exercise the no-profile / onboarding path.
    """
    token = make_token(role)
    set_cookie(page, token)
    if with_profile:
        complete_onboarding(token, **profile)
    return token


def deactivate_federation(token: str, federation_id: str) -> None:
    """Deactivate the federation as the Admin ``token`` signs in."""
    requests.delete(
        f"{API_URL}/federations/{federation_id}", cookies={"access_token": token}
    ).raise_for_status()


def select_segment_type(page: Page, segment: Locator, type_name: str) -> None:
    """Tick a session type for ``segment`` via its SessionTypeMultiSelect popover.

    The popover is portalled to ``<body>``, so its checkbox is located at page
    level. Escape closes the popover, which then animates out before it
    unmounts; waiting for the checkbox to go means the next call's page-level
    locator can never also match options in this still-closing popover
    (strict-mode violation, #493).
    """
    segment.get_by_role("button", name="Session types").click()
    # exact match: one type name can be a prefix of another ("Kihon" vs
    # "Kihon-Keiko-Ho"), and accessible-name matching is substring by default.
    option = page.get_by_role("checkbox", name=type_name, exact=True)
    option.click()
    page.keyboard.press("Escape")
    expect(option).to_be_hidden()


def list_with(page: Page, path: str, item_id: str, **fields: Any) -> None:
    """Make the list at ``path`` answer the page with ``fields`` set on one item.

    ``GET /sessions`` leaves out cancelled Sessions, so the server alone never
    shows a row in the look the table has for them.
    """

    def patch(route: Route) -> None:
        response = route.fetch()
        items = response.json()
        next(item for item in items if item["id"] == item_id).update(fields)
        route.fulfill(response=response, json=items)

    # The whole URL: Vite also serves a module at /src/api/sessions.ts.
    page.route(f"{BASE_URL}/api{path}*", patch)


# WCAG 2 relative luminance of one pixel, from its sRGB bytes.
_LUMINANCE_JS = """
const luminance = ([r, g, b]) => {
  const linear = (byte) => {
    const c = byte / 255
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
}
"""


def contrast(a: float, b: float) -> float:
    """WCAG contrast ratio of two relative luminances."""
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def pixel_luminances(target: Locator) -> list[list[float]]:
    """Relative luminance of each pixel ``target`` paints, row by row.

    Native controls have no DOM to query, so only the pixels show their colour.
    """
    shot = base64.b64encode(target.screenshot(animations="disabled")).decode()
    return target.page.evaluate(
        "async (png) => {"
        + _LUMINANCE_JS
        + """
            const img = new Image()
            img.src = `data:image/png;base64,${png}`
            await img.decode()
            const canvas = document.createElement("canvas")
            canvas.width = img.width
            canvas.height = img.height
            const ctx = canvas.getContext("2d")
            ctx.drawImage(img, 0, 0)
            const { data } = ctx.getImageData(0, 0, img.width, img.height)
            return Array.from({ length: img.height }, (_, y) =>
                Array.from({ length: img.width }, (_, x) => {
                    const i = (y * img.width + x) * 4
                    return luminance(data.subarray(i, i + 3))
                }))
        }""",
        shot,
    )


def text_contrast(element: Locator) -> float:
    """Contrast of ``element``'s text with what is behind it, as painted now.

    Works outwards from the element on a canvas: each ancestor's background goes
    underneath, then its ``opacity`` fades all painted so far. The browser parses
    and composites its own colours, so no conversion is repeated here.
    """
    text, behind = element.evaluate(
        "(el) => {"
        + _LUMINANCE_JS
        + """
            const ctx = document.createElement("canvas").getContext("2d")
            const fill = (mode, colour) => {
                ctx.globalCompositeOperation = mode
                ctx.fillStyle = colour
                ctx.fillRect(0, 0, 1, 1)
            }
            const painted = (start) => {
                ctx.clearRect(0, 0, 1, 1)
                fill("source-over", start)
                for (let node = el; node; node = node.parentElement) {
                    const { backgroundColor, opacity } = getComputedStyle(node)
                    fill("destination-over", backgroundColor)
                    fill("destination-in", `rgb(0 0 0 / ${opacity})`)
                }
                return luminance(ctx.getImageData(0, 0, 1, 1).data)
            }
            return [painted(getComputedStyle(el).color), painted("transparent")]
        }"""
    )
    return contrast(text, behind)
