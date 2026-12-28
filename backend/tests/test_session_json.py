"""The JSON of the Session routes and the calendar feed, whole bodies (#699).

Served from PostgreSQL (db_client), so the bodies come from the real
repositories. A field that is dropped, renamed or added fails here, for an
Admin and for a Member: only an Admin sees ``coach_notes`` (#619).
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app import config
from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.main import app
from app.members.dependencies import get_current_member_id
from app.sessions.repository import SqlSessionInstanceRepository

_ORIGIN = "https://dojo.test"
_ADMIN = AccountClaims(sub=str(uuid.uuid4()), email="a@dojo.test", role="admin")
_MEMBER = AccountClaims(sub=str(uuid.uuid4()), email="m@dojo.test", role="member")


@pytest.fixture(autouse=True)
def admin(monkeypatch):
    monkeypatch.setenv("PUBLIC_ORIGIN", _ORIGIN)
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN
    app.dependency_overrides[REQUIRE_MEMBER] = lambda: _ADMIN
    app.dependency_overrides[get_current_member_id] = lambda: None
    yield
    app.dependency_overrides.clear()


async def _call(method: str, path: str, status: int = 200, body: Any = None) -> Any:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.request(method, path, json=body)
    assert response.status_code == status, response.text
    return response.json()


async def _add_type(name: str) -> str:
    created = await _call("POST", "/session-types", 201, {"name": name})
    return created["id"]


def _without_segment_ids(body: dict[str, Any]) -> dict[str, Any]:
    """The body less the ids the database assigns, after checking them."""
    segments = [dict(segment) for segment in body["segments"]]
    ids = [str(uuid.UUID(segment.pop("id"))) for segment in segments]
    assert len(set(ids)) == len(segments)
    return {**body, "segments": segments}


async def test_session_bodies_with_every_field_set(db_client) -> None:
    first = await _add_type(f"Kihon {uuid.uuid4()}")
    second = await _add_type(f"Kata {uuid.uuid4()}")
    template = await _call(
        "POST",
        "/sessions/templates",
        201,
        {
            "title": "Series",
            "start_date": "2099-01-05",
            "end_date": "2099-01-06",
            "segments": [
                {"start_time": "19:00", "duration_minutes": 60, "type_ids": [first]}
            ],
        },
    )
    created = await _call(
        "POST",
        "/sessions",
        201,
        {
            "title": "Gasshuku",
            "date": "2099-06-05",
            "template_id": template["id"],
            "location": "Main Hall",
            "info": "Bring a bokken",
            "coach_notes": "Kihon focus",
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 60,
                    "title": "Warm up",
                    "type_ids": [second, first],
                },
                {"start_time": "20:15", "duration_minutes": 45, "type_ids": [first]},
            ],
        },
    )
    path = f"/sessions/{created['id']}"

    assert _without_segment_ids(created) == {
        "id": str(uuid.UUID(created["id"])),
        "title": "Gasshuku",
        "date": "2099-06-05",
        "start_time": "19:00",
        "duration_minutes": 120,
        "template_id": template["id"],
        "cancelled": False,
        "location": "Main Hall",
        "info": "Bring a bokken",
        "checkin_link": f"{_ORIGIN}/checkin/session/{created['id']}",
        "checkin_window_before_minutes": None,
        "checkin_window_after_minutes": None,
        "attendance_count": 0,
        "is_checked_in": False,
        "segments": [
            {
                "start_time": "19:00",
                "duration_minutes": 60,
                "title": "Warm up",
                "type_ids": [second, first],
            },
            {
                "start_time": "20:15",
                "duration_minutes": 45,
                "title": None,
                "type_ids": [first],
            },
        ],
        "coach_notes": "Kihon focus",
    }

    changes = {
        "title": "Keiko",
        "location": None,
        "checkin_window_before_minutes": 15,
        "checkin_window_after_minutes": 0,
    }
    updated = await _call("PUT", path, body=changes)
    assert updated == {**created, **changes}
    cancelled = await _call("POST", f"{path}/cancel")
    assert cancelled == {**updated, "cancelled": True}
    assert await _call("POST", f"{path}/reinstate") == updated

    window = "/sessions?from=2099-06-05&to=2099-06-05"
    assert await _call("GET", path) == updated
    assert await _call("GET", window) == [updated]
    app.dependency_overrides[REQUIRE_MEMBER] = lambda: _MEMBER
    as_member = {k: v for k, v in updated.items() if k != "coach_notes"}
    assert await _call("GET", path) == as_member
    assert await _call("GET", window) == [as_member]


async def test_session_body_with_only_required_fields(db_client) -> None:
    type_id = await _add_type(f"Kihon {uuid.uuid4()}")
    created = await _call(
        "POST",
        "/sessions",
        201,
        {
            "title": "Late Keiko",
            "date": "2099-06-05",
            "segments": [
                {"start_time": "23:30", "duration_minutes": 60, "type_ids": [type_id]}
            ],
        },
    )

    assert _without_segment_ids(created) == {
        "id": created["id"],
        "title": "Late Keiko",
        "date": "2099-06-05",
        "start_time": "23:30",
        "duration_minutes": 60,
        "template_id": None,
        "cancelled": False,
        "location": None,
        "info": None,
        "checkin_link": f"{_ORIGIN}/checkin/session/{created['id']}",
        "checkin_window_before_minutes": None,
        "checkin_window_after_minutes": None,
        "attendance_count": 0,
        "is_checked_in": False,
        "segments": [
            {
                "start_time": "23:30",
                "duration_minutes": 60,
                "title": None,
                "type_ids": [type_id],
            }
        ],
        "coach_notes": None,
    }


async def test_generated_session_bodies(db_client) -> None:
    type_id = await _add_type(f"Kihon {uuid.uuid4()}")
    start = date.today() + timedelta(days=1)
    template = await _call(
        "POST",
        "/sessions/templates",
        201,
        {
            "title": "Weekly Keiko",
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=1)).isoformat(),
            "recurrence_days": [start.weekday()],
            "location": "Main Hall",
            "info": "Bring a bokken",
            "coach_notes": "Kihon focus",
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 60,
                    "title": "Warm up",
                    "type_ids": [type_id],
                }
            ],
        },
    )
    path = f"/sessions/templates/{template['id']}/generate"
    second_week = (start + timedelta(weeks=1)).isoformat()

    [generated] = await _call("POST", path, body={"horizon": second_week})

    assert _without_segment_ids(generated) == {
        "id": str(uuid.UUID(generated["id"])),
        "title": "Weekly Keiko",
        "date": second_week,
        "start_time": "19:00",
        "duration_minutes": 60,
        "template_id": template["id"],
        "cancelled": False,
        "location": "Main Hall",
        "info": "Bring a bokken",
        "checkin_link": f"{_ORIGIN}/checkin/session/{generated['id']}",
        "checkin_window_before_minutes": None,
        "checkin_window_after_minutes": None,
        "attendance_count": 0,
        "is_checked_in": False,
        "segments": [
            {
                "start_time": "19:00",
                "duration_minutes": 60,
                "title": "Warm up",
                "type_ids": [type_id],
            }
        ],
        "coach_notes": "Kihon focus",
    }
    assert await _call("POST", path, body={"horizon": second_week}) == []


async def test_calendar_feed_output(db_client, monkeypatch) -> None:
    """The feed byte for byte, folding included: calendar apps parse all of it."""
    monkeypatch.setattr(config, "TIMEZONE", "Europe/London")
    kihon = await _add_type("Kihon, basics")
    kata = await _add_type("Kata & bokuto")
    full = {
        "id": "00000000-0000-4000-8000-000000000001",
        "title": "Gasshuku; day 1",
        "date": "2099-06-05",
        "location": "Main Hall, Leeds",
        "info": "**Bring** a bokken\n\n- [Map](https://x.test/map)\n- 剣道",
        "coach_notes": "SECRET",
        "segments": [
            {
                "start_time": "19:00",
                "duration_minutes": 60,
                "title": "Warm up",
                "type_ids": [kata, kihon],
            },
            {"start_time": "20:15", "duration_minutes": 45, "type_ids": [kihon]},
        ],
    }
    late = {"start_time": "23:00", "duration_minutes": 90, "type_ids": [kihon]}
    bare = {
        "id": "00000000-0000-4000-8000-000000000002",
        "title": "Late Keiko",
        "date": "2099-12-01",
        "segments": [late],
    }
    cancelled = {**bare, "id": str(uuid.uuid4()), "title": "Off", "cancelled": True}
    repo = SqlSessionInstanceRepository(db_client)
    for data in (full, bare, cancelled):
        await repo.add(data)
    db_client.expire_all()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")

    assert response.headers["content-type"] == "text/calendar; charset=utf-8"
    assert response.text == _FEED.replace("\n", "\r\n")


# Line ends are CRLF in the response. Generated by the code #699 replaced.
_FEED = r"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//KendoDojoManagement//EN
CALSCALE:GREGORIAN
X-WR-CALNAME:My Dojo
NAME:My Dojo
BEGIN:VTIMEZONE
TZID:Europe/London
BEGIN:DAYLIGHT
DTSTART:20990329T010000
TZOFFSETFROM:+0000
TZOFFSETTO:+0100
TZNAME:BST
END:DAYLIGHT
BEGIN:STANDARD
DTSTART:20991025T020000
TZOFFSETFROM:+0100
TZOFFSETTO:+0000
TZNAME:GMT
END:STANDARD
END:VTIMEZONE
BEGIN:VEVENT
UID:00000000-0000-4000-8000-000000000001
SUMMARY:Gasshuku\; day 1
DTSTART;TZID=Europe/London:20990605T190000
DTEND;TZID=Europe/London:20990605T210000
LOCATION:Main Hall\, Leeds
DESCRIPTION:Check in: https://dojo.test/checkin/session/00000000-0000-4000-
 8000-000000000001\n\n19:00-20:00 - Kata & bokuto\, Kihon\, basics - Warm u
 p\n20:15-21:00 - Kihon\, basics\nBring a bokken\n\n• Map (https://x.test
 /map)\n• 剣道
X-ALT-DESC;FMTTYPE=text/html:<html><body><p>Check in: <a href="https://dojo
 .test/checkin/session/00000000-0000-4000-8000-000000000001">https://dojo.t
 est/checkin/session/00000000-0000-4000-8000-000000000001</a></p><p>19:00-2
 0:00 - Kata &amp\; bokuto\, Kihon\, basics - Warm up<br>20:15-21:00 - Kiho
 n\, basics</p><p><strong>Bring</strong> a bokken</p>\n<ul>\n<li><a href="h
 ttps://x.test/map">Map</a></li>\n<li>剣道</li>\n</ul>\n</body></html>
END:VEVENT
BEGIN:VEVENT
UID:00000000-0000-4000-8000-000000000002
SUMMARY:Late Keiko
DTSTART;TZID=Europe/London:20991201T230000
DTEND;TZID=Europe/London:20991202T003000
DESCRIPTION:Check in: https://dojo.test/checkin/session/00000000-0000-4000-
 8000-000000000002\n\n23:00-24:30 - Kihon\, basics
X-ALT-DESC;FMTTYPE=text/html:<html><body><p>Check in: <a href="https://dojo
 .test/checkin/session/00000000-0000-4000-8000-000000000002">https://dojo.t
 est/checkin/session/00000000-0000-4000-8000-000000000002</a></p><p>23:00-2
 4:30 - Kihon\, basics</p></body></html>
END:VEVENT
END:VCALENDAR
"""
