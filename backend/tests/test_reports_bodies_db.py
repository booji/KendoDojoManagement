"""The whole body of every report, served from PostgreSQL (#695).

The other report tests check one rule at a time. These pin what is sent: every
key and its order for the JSON, every byte for the CSV. Bodies are compared as
text, so 1 and 1.0 differ here though Python calls them equal.

Other tests leave rows in the shared database, so each test looks only at what
it seeds, and the dated reports use 2015, a year no other test seeds.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response

from app.attendance.repository import SqlAttendanceRepository
from app.auth.guards import REQUIRE_ADMIN
from app.auth.schemas import AccountClaims
from app.grades.repository import SqlGradeRepository
from app.main import app
from app.members.repository import SqlMemberRepository
from app.sessions.repository import SqlSessionInstanceRepository

_ADMIN = AccountClaims(sub=str(uuid.uuid4()), email="a@dojo.test", role="admin")
_SEGMENT = {"start_time": "19:00", "duration_minutes": 90, "type_ids": []}
_RANGE = "date_from=2015-03-01&date_to=2015-03-31"
_THURSDAYS = ["2015-03-05", "2015-03-12", "2015-03-19", "2015-03-26"]


@pytest.fixture(autouse=True)
def as_admin(db_client):
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN
    yield
    app.dependency_overrides.clear()


async def _get(path: str) -> Response:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(path)
    assert response.status_code == 200, response.text
    return response


async def _member(db, **overrides: Any) -> str:
    member = await SqlMemberRepository(db).add(
        {
            "email": f"{uuid.uuid4().hex[:8]}@dojo.test",
            "first_name": "Ai",
            "surname": "Sato",
            "join_date": "2014-01-01",
            "membership_status": "active",
            **overrides,
        }
    )
    return member["id"]


async def _session(db, day: str, *members: str, visitors: int = 0) -> str:
    session = await SqlSessionInstanceRepository(db).add(
        {"title": "Keiko", "date": day, "segments": [_SEGMENT]}
    )
    attendance = SqlAttendanceRepository(db)
    for member in members:
        await attendance.admin_mark_attended(session["id"], member, _ADMIN.sub)
    for i in range(visitors):
        await attendance.add_visitor(session["id"], f"Guest {i}", _ADMIN.sub)
    return session["id"]


async def _promote(db, member_id: str, grade: str) -> None:
    await SqlGradeRepository(db).add_promotion(
        member_id, grade, grade.title(), None, "2015-01-15T00:00:00+00:00", "confirmed"
    )


def _of(rows: list[dict], *member_ids: str) -> list[dict]:
    return [r for r in rows if r["member_id"] in member_ids]


async def test_attendance_body(db_client) -> None:
    ai = await _member(db_client)
    bo = await _member(db_client, display_name="Bo")
    first = await _session(db_client, _THURSDAYS[0], ai, bo, visitors=1)
    second = await _session(db_client, _THURSDAYS[1], ai)
    third = await _session(db_client, _THURSDAYS[2], ai)
    db_client.expire_all()

    body = (await _get(f"/reports/attendance?{_RANGE}")).json()

    assert list(body) == ["sessions", "member_rates"]
    assert json.dumps(body["sessions"]) == json.dumps(
        [
            {"session_id": first, "date": "2015-03-05", "headcount": 3},
            {"session_id": second, "date": "2015-03-12", "headcount": 1},
            {"session_id": third, "date": "2015-03-19", "headcount": 1},
        ]
    )
    [ai_rate] = _of(body["member_rates"], ai)
    [bo_rate] = _of(body["member_rates"], bo)
    assert json.dumps([ai_rate, bo_rate]) == json.dumps(
        [
            {
                "member_id": ai,
                "display_name": "Ai Sato",
                "sessions_attended": 3,
                "total_sessions": 3,
                "attendance_rate": 1.0,
            },
            {
                "member_id": bo,
                "display_name": "Bo",
                "sessions_attended": 1,
                "total_sessions": 3,
                "attendance_rate": 0.3333,
            },
        ]
    )


async def test_grades_body(db_client) -> None:
    path = "/reports/grades?status=suspended"
    before = {r["grade"]: r["count"] for r in (await _get(path)).json()}
    member = await _member(db_client, membership_status="suspended")
    await _promote(db_client, member, "GOKYUU")

    rows = (await _get(path)).json()

    assert json.dumps(rows[:3]) == json.dumps(
        [
            {"grade": grade, "display_name": name, "count": before.get(grade, 0) + new}
            for grade, name, new in [
                ("MUKYUU", "Mukyū", 0),
                ("ROKKYUU", "Rokkyū (6-kyu)", 0),
                ("GOKYUU", "Gokyū (5-kyu)", 1),
            ]
        ]
    )


async def test_headcount_body(db_client) -> None:
    member = await _member(db_client)
    first = await _session(db_client, _THURSDAYS[0], member, visitors=2)
    second = await _session(db_client, _THURSDAYS[1])
    db_client.expire_all()

    body = (await _get(f"/reports/headcount?{_RANGE}")).json()

    assert json.dumps(body) == json.dumps(
        [
            {"session_id": first, "date": "2015-03-05", "members": 1, "visitors": 2},
            {"session_id": second, "date": "2015-03-12", "members": 0, "visitors": 0},
        ]
    )


async def test_attendance_rates_body(db_client) -> None:
    member = await _member(db_client)
    for day in _THURSDAYS:
        await _session(db_client, day, member)
    db_client.expire_all()

    body = (await _get(f"/reports/attendance-rates?{_RANGE}")).json()

    assert json.dumps(_of(body, member)) == json.dumps(
        [
            {
                "member_id": member,
                "display_name": "Ai Sato",
                "sessions_attended": 4,
                "total_sessions": 4,
                "attendance_rate": 1.0,
            }
        ]
    )


async def test_streaks_body(db_client) -> None:
    member = await _member(db_client, membership_status="suspended")
    await _session(db_client, date.today().isoformat(), member)
    db_client.expire_all()

    body = (await _get("/reports/streaks?status=suspended")).json()

    assert json.dumps(_of(body, member)) == json.dumps(
        [{"member_id": member, "display_name": "Ai Sato", "weeks": 1, "running": True}]
    )


async def test_absent_members_body(db_client) -> None:
    today = date.today()
    joined = (today - timedelta(days=4000)).isoformat()
    last = (today - timedelta(days=30)).isoformat()
    never = await _member(db_client, join_date=joined, email="never@dojo.test")
    lapsed = await _member(db_client, join_date=joined, email="lapsed@dojo.test")
    await _session(db_client, last, lapsed)
    db_client.expire_all()

    body = (await _get("/reports/absent-members")).json()

    assert json.dumps(_of(body, never, lapsed)) == json.dumps(
        [
            {
                "member_id": never,
                "display_name": "Ai Sato",
                "email": "never@dojo.test",
                "last_attended": None,
                "days_absent": 4000,
            },
            {
                "member_id": lapsed,
                "display_name": "Ai Sato",
                "email": "lapsed@dojo.test",
                "last_attended": last,
                "days_absent": 30,
            },
        ]
    )


async def test_attendance_csv_bytes(db_client) -> None:
    member = await _member(db_client)
    first = await _session(db_client, _THURSDAYS[0], member, visitors=1)
    second = await _session(db_client, _THURSDAYS[1])
    db_client.expire_all()

    response = await _get(f"/reports/attendance/csv?{_RANGE}")

    assert (
        response.content
        == (
            "session_id,date,headcount\r\n"
            f"{first},2015-03-05,2\r\n"
            f"{second},2015-03-12,0\r\n"
        ).encode()
    )


async def test_members_csv_bytes(db_client) -> None:
    """The formula-injection guard quotes text only: a kyu Grade's negative
    number is written as it is."""
    ikkyuu = await _member(db_client, display_name="Sato, Ai")
    await _promote(db_client, ikkyuu, "IKKYUU")
    formula = await _member(db_client, display_name="=1+1")
    db_client.expire_all()

    response = await _get("/reports/members/csv")

    header, *rows = response.content.decode().split("\r\n")
    assert header == "member_id,display_name,join_date,current_grade,grade_number"
    assert rows[-1] == ""
    assert [r for r in rows if r.startswith(ikkyuu)] == [
        f'{ikkyuu},"Sato, Ai",2014-01-01,Ikkyū,-1'
    ]
    assert [r for r in rows if r.startswith(formula)] == [
        f"{formula},'=1+1,2014-01-01,,"
    ]
