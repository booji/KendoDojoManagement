"""The JSON of every Attendance route, whole and served from PostgreSQL (#694).

test_attendance.py covers the rules against an in-memory repository, whose
records prove nothing about what the SQL one returns.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.attendance.dependencies import get_attendance_repo
from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.main import app
from app.members.dependencies import get_current_member_id
from app.members.repository import SqlMemberRepository
from app.sessions.repository import SessionInstanceRecord, SqlSessionInstanceRepository

_ADMIN = AccountClaims(sub=str(uuid.uuid4()), email="a@dojo.test", role="admin")


@pytest.fixture
async def member_id(db_client) -> str:
    member = await SqlMemberRepository(db_client).add(
        {
            "email": f"{uuid.uuid4().hex[:8]}@dojo.test",
            "first_name": "Ai",
            "surname": "Sato",
            "join_date": "2025-01-01",
            "membership_status": "active",
        }
    )
    return member.id


@pytest.fixture
async def session(db_client) -> SessionInstanceRecord:
    """A Session starting now, so its check-in window is open."""
    now = datetime.now()
    segment = {
        "start_time": now.strftime("%H:%M"),
        "duration_minutes": 90,
        "type_ids": [],
    }
    return await SqlSessionInstanceRepository(db_client).add(
        {"title": "Keiko", "date": now.date().isoformat(), "segments": [segment]}
    )


@pytest.fixture(autouse=True)
def caller(member_id: str):
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN
    app.dependency_overrides[REQUIRE_MEMBER] = lambda: _ADMIN
    app.dependency_overrides[get_current_member_id] = lambda: member_id
    # conftest stubs this; every response here must come from the database.
    app.dependency_overrides.pop(get_attendance_repo, None)
    yield
    app.dependency_overrides.clear()


async def _call(method: str, path: str, status: int, body: Any = None) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.request(method, path, json=body)
    assert response.status_code == status, response.text
    return response.json()


def _assigned(record: dict[str, Any]) -> dict[str, Any]:
    """The two values the server chooses, checked for their format."""
    assert str(uuid.UUID(record["id"])) == record["id"]
    assert (
        datetime.fromisoformat(record["checked_in_at"]).isoformat()
        == (record["checked_in_at"])
    )
    assert record["checked_in_at"].endswith("+00:00")
    return {"id": record["id"], "checked_in_at": record["checked_in_at"]}


async def test_check_in_then_history_json(db_client, session, member_id) -> None:
    checked_in = await _call("POST", f"/sessions/{session.id}/checkin", 200)

    expected = {
        **_assigned(checked_in),
        "session_id": session.id,
        "member_id": member_id,
        "visitor_name": None,
        "recorded_by": _ADMIN.sub,
        "display_name": None,
    }
    assert checked_in == expected
    db_client.expire_all()
    assert await _call("GET", f"/members/{member_id}/attendance", 200) == [
        {**expected, "session_title": "Keiko", "session_date": session.date}
    ]


async def test_marked_member_and_visitor_json(db_client, session, member_id) -> None:
    path = f"/sessions/{session.id}"
    marked = await _call("POST", f"{path}/attendance", 201, {"member_id": member_id})
    visitor = await _call("POST", f"{path}/visitors", 201, {"visitor_name": "Bo"})

    assert marked == {
        **_assigned(marked),
        "session_id": session.id,
        "member_id": member_id,
        "visitor_name": None,
        "recorded_by": _ADMIN.sub,
        "display_name": "Ai Sato",
    }
    assert visitor == {
        **_assigned(visitor),
        "session_id": session.id,
        "member_id": None,
        "visitor_name": "Bo",
        "recorded_by": _ADMIN.sub,
        "display_name": None,
    }
    db_client.expire_all()
    listed = await _call("GET", f"{path}/attendance", 200)
    assert sorted(listed, key=lambda r: r["visitor_name"] or "") == [marked, visitor]


async def test_session_json_carries_its_attendance_figures(session, member_id) -> None:
    path = f"/sessions/{session.id}"

    async def figures() -> tuple[int, bool]:
        read = await _call("GET", path, 200)
        return read["attendance_count"], read["is_checked_in"]

    assert await figures() == (0, False)
    await _call("POST", f"{path}/visitors", 201, {"visitor_name": "Bo"})
    assert await figures() == (1, False)
    await _call("POST", f"{path}/checkin", 200)
    assert await figures() == (2, True)
