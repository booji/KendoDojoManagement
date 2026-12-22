"""
attendance_count and is_checked_in on the Session read routes (#83).

The figures themselves are tested in test_session_reader.py. This file proves
the routes hand the reader the attendance and the caller's Member id.

NO real DB: the shared in-memory fakes stand in for the repositories.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.attendance.dependencies import (
    get_attendance_repo,
)
from app.auth.guards import REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.main import app
from app.members.dependencies import get_current_member_id
from app.sessions.dependencies import (
    get_session_instance_repo,
    get_session_template_repo,
    get_session_type_repo,
)
from app.sessions.schemas import SessionInstanceRead
from tests.auth_support import sign_in
from tests.fake_repositories import (
    InMemoryAttendanceRepository,
    InMemorySessionInstanceRepository,
    InMemorySessionTemplateRepository,
    InMemorySessionTypeRepository,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_MEMBER = AccountClaims(sub="member-uuid", email="member@dojo.test", role="member")
# The Member record id behind _MEMBER's user. Attendance is keyed by Member id
# (#340), so it must differ from the Account id in the token for these tests to
# tell the two apart.
_MEMBER_ID = "member-record-uuid"


def _member_override():
    return _MEMBER


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def current_member_id() -> str:
    """_MEMBER's user resolves to their Member record; attendance is keyed by
    Member id (#340)."""
    app.dependency_overrides[get_current_member_id] = lambda: _MEMBER_ID
    return _MEMBER_ID


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture()
def type_repo() -> InMemorySessionTypeRepository:
    repo = InMemorySessionTypeRepository([{"name": "General Training"}])
    app.dependency_overrides[get_session_type_repo] = lambda: repo
    return repo


@pytest.fixture()
def template_repo() -> InMemorySessionTemplateRepository:
    repo = InMemorySessionTemplateRepository()
    app.dependency_overrides[get_session_template_repo] = lambda: repo
    return repo


@pytest.fixture()
def instance_repo() -> InMemorySessionInstanceRepository:
    repo = InMemorySessionInstanceRepository()
    app.dependency_overrides[get_session_instance_repo] = lambda: repo
    return repo


@pytest.fixture()
def attendance_repo() -> InMemoryAttendanceRepository:
    repo = InMemoryAttendanceRepository()
    app.dependency_overrides[get_attendance_repo] = lambda: repo
    return repo


# ---------------------------------------------------------------------------
# Tests for model fields
# ---------------------------------------------------------------------------


def test_session_instance_read_has_attendance_count_field() -> None:
    """SessionInstanceRead must have an attendance_count field defaulting to 0."""
    instance = SessionInstanceRead(
        id=str(uuid.uuid4()),
        title="Test Session",
        date="2099-01-01",
        start_time="19:00",
        duration_minutes=90,
        segments=[
            {
                "start_time": "19:00",
                "duration_minutes": 90,
                "type_ids": [str(uuid.uuid4())],
            }
        ],
    )
    assert instance.attendance_count == 0


def test_session_instance_read_has_is_checked_in_field() -> None:
    """SessionInstanceRead must have an is_checked_in field defaulting to False."""
    instance = SessionInstanceRead(
        id=str(uuid.uuid4()),
        title="Test Session",
        date="2099-01-01",
        start_time="19:00",
        duration_minutes=90,
        segments=[
            {
                "start_time": "19:00",
                "duration_minutes": 90,
                "type_ids": [str(uuid.uuid4())],
            }
        ],
    )
    assert instance.is_checked_in is False


# ---------------------------------------------------------------------------
# Tests for GET /sessions endpoint
# ---------------------------------------------------------------------------


async def test_list_sessions_includes_is_checked_in_for_member(
    type_repo, template_repo, instance_repo, attendance_repo
) -> None:
    """GET /sessions returns is_checked_in=true where the current member has checked in."""
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    type_id = (await type_repo.list())[0]["id"]

    # Seed two future sessions
    checked_in_session = await instance_repo.add(
        {
            "title": "Keiko",
            "date": "2099-04-01",
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 90,
                    "type_ids": [type_id],
                }
            ],
        }
    )
    not_checked_in_session = await instance_repo.add(
        {
            "title": "Keiko",
            "date": "2099-04-08",
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 90,
                    "type_ids": [type_id],
                }
            ],
        }
    )

    # Check in the member only to the first session
    await attendance_repo.check_in(checked_in_session["id"], _MEMBER_ID, _MEMBER_ID)

    token = sign_in(_MEMBER)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions", cookies={"access_token": token})
        detail = await c.get(
            f"/sessions/{checked_in_session['id']}", cookies={"access_token": token}
        )

    assert response.status_code == 200
    sessions = response.json()
    by_id = {s["id"]: s for s in sessions}

    assert by_id[checked_in_session["id"]]["is_checked_in"] is True
    assert by_id[not_checked_in_session["id"]]["is_checked_in"] is False
    assert by_id[checked_in_session["id"]]["attendance_count"] == 1
    # The detail once always said 0 and false (#646).
    assert detail.json() == by_id[checked_in_session["id"]]
