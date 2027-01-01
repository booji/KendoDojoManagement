"""POST /sessions/{id}/checkin: what each outcome of the check-in rule answers.

The rule itself is in test_check_in.py (#715). Here: the status and body of
each refusal, that the route hands the rule this Session, the live Dojo
Settings and the local time, and that an Admin Override (POST
/sessions/{id}/attendance) is exempt from the window.

In-memory repositories, no database, and a frozen clock.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from freezegun import freeze_time
from httpx import ASGITransport, AsyncClient

from app.attendance.dependencies import get_attendance_repo
from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.main import app
from app.sessions.dependencies import get_session_instance_repo
from app.sessions.repository import SessionInstanceRecord
from app.settings.dependencies import get_dojo_settings_repo
from tests.fake_repositories import (
    InMemoryAttendanceRepository,
    InMemoryDojoSettingsRepository,
    InMemorySessionInstanceRepository,
)

_ADMIN = AccountClaims(sub="admin-uuid", email="admin@dojo.test", role="admin")
_MEMBER = AccountClaims(
    sub="00000000-0000-0000-0000-000000000002",
    email="member@dojo.test",
    role="member",
)
_SOME_MEMBER_UUID = "00000000-0000-0000-0000-000000000099"


def _admin_override():
    return _ADMIN


def _member_override():
    return _MEMBER


# ---------------------------------------------------------------------------
# Stub repositories
# ---------------------------------------------------------------------------


def _split_date_time(dt: datetime) -> tuple[str, str]:
    return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")


class _WindowSessionRepo(InMemorySessionInstanceRepository):
    """The session instance fake, with a seed() that speaks wall-clock times.

    Seeds the single segment whose derived envelope spans [start, end), so
    window enforcement evaluates a record derived the way production derives
    it. Defaults to a session happening right now, comfortably inside any sane
    window.
    """

    def seed(  # type: ignore[override]
        self,
        cancelled: bool = False,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> SessionInstanceRecord:
        now = datetime.now()
        start = start if start is not None else now
        end = end if end is not None else now + timedelta(minutes=60)
        date_str, start_time = _split_date_time(start)
        assert start.date() == end.date(), "test sessions must not cross midnight"

        return super().seed(
            date=date_str,
            cancelled=cancelled,
            segments=[
                {
                    "start_time": start_time,
                    "duration_minutes": round((end - start).total_seconds() / 60),
                    "type_ids": [],
                }
            ],
        )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def frozen_clock():
    """Pin the wall clock to a fixed midday so sessions seeded relative to
    ``datetime.now()`` (e.g. now + 90 min for the too-early cases) never roll
    across midnight. Without this the suite is flaky when run within ~90 min of
    local midnight — the endpoint and the stub both read the same frozen now, so
    the window maths stays deterministic regardless of when the tests run (#208).
    """
    # FastAPI builds the routes on first use, and cannot while freezegun has
    # replaced `date`. Without this the file passes only after another has.
    app.openapi()
    # Local midday, an hour ahead of UTC: a route that read UTC would fail.
    with freeze_time("2026-07-15 11:00:00", tz_offset=1):
        yield


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture()
def session_repo() -> _WindowSessionRepo:
    repo = _WindowSessionRepo()
    app.dependency_overrides[get_session_instance_repo] = lambda: repo
    return repo


@pytest.fixture()
def attendance_repo() -> InMemoryAttendanceRepository:
    repo = InMemoryAttendanceRepository()
    app.dependency_overrides[get_attendance_repo] = lambda: repo
    return repo


@pytest.fixture()
def settings_repo() -> InMemoryDojoSettingsRepository:
    repo = InMemoryDojoSettingsRepository()
    app.dependency_overrides[get_dojo_settings_repo] = lambda: repo
    return repo


async def _post_checkin(session_id: str) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        return await c.post(f"/sessions/{session_id}/checkin")


# ---------------------------------------------------------------------------
# AC4/AC5 — 200 inside the window
# ---------------------------------------------------------------------------


async def test_checkin_inside_window_returns_200(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    """A session happening right now (comfortably inside the default
    60-before/120-after window) allows check-in."""
    now = datetime.now()
    session = session_repo.seed(
        cancelled=False, start=now, end=now + timedelta(minutes=30)
    )
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    response = await _post_checkin(session.id)

    assert response.status_code == 200


# ---------------------------------------------------------------------------
# AC4 — 403 too_early
# ---------------------------------------------------------------------------


async def test_checkin_too_early_returns_403_with_when_it_opens(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    now = datetime.now()
    start = now + timedelta(minutes=90)  # beyond the 60-minute default
    session = session_repo.seed(
        cancelled=False, start=start, end=start + timedelta(minutes=60)
    )
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    response = await _post_checkin(session.id)

    assert response.status_code == 403
    assert response.json() == {
        "detail": {"reason": "too_early", "opens_at": "2026-07-15T12:30:00"}
    }


# ---------------------------------------------------------------------------
# AC4 — 403 closed
# ---------------------------------------------------------------------------


async def test_checkin_closed_returns_403_with_when_it_closed(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    now = datetime.now()
    end = now - timedelta(minutes=150)  # beyond the 120-minute default
    start = end - timedelta(minutes=60)
    session = session_repo.seed(cancelled=False, start=start, end=end)
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    response = await _post_checkin(session.id)

    assert response.status_code == 403
    assert response.json() == {
        "detail": {"reason": "closed", "closes_at": "2026-07-15T11:30:00"}
    }


# ---------------------------------------------------------------------------
# AC6 — Admin mark-attended bypasses the window entirely
# ---------------------------------------------------------------------------


async def test_admin_mark_attended_bypasses_window_when_too_early(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    """POST /sessions/{id}/attendance (admin mark-attended) must succeed even
    for a session far outside the check-in window."""
    now = datetime.now()
    start = now + timedelta(hours=6)  # nowhere near the window
    session = session_repo.seed(
        cancelled=False, start=start, end=start + timedelta(minutes=60)
    )
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(
            f"/sessions/{session.id}/attendance",
            json={"member_id": _SOME_MEMBER_UUID},
        )

    assert response.status_code == 201


async def test_admin_mark_attended_bypasses_window_when_closed(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    """POST /sessions/{id}/attendance (admin mark-attended) must succeed even
    for a session long closed for self check-in."""
    now = datetime.now()
    end = now - timedelta(hours=6)
    start = end - timedelta(minutes=60)
    session = session_repo.seed(cancelled=False, start=start, end=end)
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(
            f"/sessions/{session.id}/attendance",
            json={"member_id": _SOME_MEMBER_UUID},
        )

    assert response.status_code == 201


# ---------------------------------------------------------------------------
# Preserve existing behaviour — 404 / 409 already-checked-in / 409 cancelled
# ---------------------------------------------------------------------------


async def test_checkin_nonexistent_session_still_returns_404(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override
    fake_id = str(uuid.uuid4())

    response = await _post_checkin(fake_id)

    assert response.status_code == 404
    assert response.json() == {"detail": "Session not found"}


async def test_checkin_cancelled_session_still_returns_409_even_inside_window(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    now = datetime.now()
    session = session_repo.seed(
        cancelled=True, start=now, end=now + timedelta(minutes=30)
    )
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    response = await _post_checkin(session.id)

    assert response.status_code == 409
    assert response.json() == {"detail": "Session is cancelled"}


async def test_checkin_already_checked_in_still_returns_409_inside_window(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    now = datetime.now()
    session = session_repo.seed(
        cancelled=False, start=now, end=now + timedelta(minutes=30)
    )
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    first = await _post_checkin(session.id)
    assert first.status_code == 200

    second = await _post_checkin(session.id)
    assert second.status_code == 409
    assert second.json() == {"detail": "Already checked in"}


async def test_a_member_already_checked_in_is_told_so_after_the_window_closes(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    """Inside the window the unique constraint gives the same answer, so only
    here does it show that the route tells the rule about the Attendance."""
    now = datetime.now()
    session = session_repo.seed(start=now, end=now + timedelta(minutes=30))
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override
    assert (await _post_checkin(session.id)).status_code == 200
    await settings_repo.update({"checkin_window_after_minutes": 0})

    with freeze_time("2026-07-15 15:00:00", tz_offset=1):
        response = await _post_checkin(session.id)

    assert response.status_code == 409
    assert response.json() == {"detail": "Already checked in"}


# ---------------------------------------------------------------------------
# The live Dojo Settings reach the rule
# ---------------------------------------------------------------------------


async def test_changing_dojo_default_affects_session_without_override(
    session_repo: _WindowSessionRepo,
    attendance_repo: InMemoryAttendanceRepository,
    settings_repo: InMemoryDojoSettingsRepository,
) -> None:
    """A session with no override is TOO_EARLY under the original 60-minute
    default. Raising the dojo default to 120 (without touching the
    session) must immediately let the same session check in."""
    now = datetime.now()
    start = now + timedelta(minutes=90)
    session = session_repo.seed(
        cancelled=False, start=start, end=start + timedelta(minutes=60)
    )
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    first = await _post_checkin(session.id)
    assert first.status_code == 403
    assert first.json()["detail"]["reason"] == "too_early"

    await settings_repo.update({"checkin_window_before_minutes": 120})

    second = await _post_checkin(session.id)
    assert second.status_code == 200
