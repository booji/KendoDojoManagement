"""The JSON of the Session Type and Session Template routes, whole bodies (#698).

Served from PostgreSQL (db_client), so the bodies come from the real
repositories. Every nullable field is seen both set and null: a response model
that drops or renames a field fails here.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.main import app

_ADMIN = AccountClaims(sub=str(uuid.uuid4()), email="a@dojo.test", role="admin")
_START = date.today() + timedelta(days=1)
_END = (_START + timedelta(weeks=4)).isoformat()
_LATER_END = (_START + timedelta(weeks=6)).isoformat()


@pytest.fixture(autouse=True)
def admin():
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN
    app.dependency_overrides[REQUIRE_MEMBER] = lambda: _ADMIN
    yield
    app.dependency_overrides.clear()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test/api")


async def _add_type(c: AsyncClient) -> dict[str, Any]:
    response = await c.post("/session-types", json={"name": f"Keiko {uuid.uuid4()}"})
    assert response.status_code == 201, response.text
    return response.json()


def _without_segment_ids(body: dict[str, Any]) -> dict[str, Any]:
    """The body less the ids the database assigns, after checking them."""
    segments = [dict(segment) for segment in body["segments"]]
    ids = [str(uuid.UUID(segment.pop("id"))) for segment in segments]
    assert len(set(ids)) == len(segments)
    return {**body, "segments": segments}


async def test_session_type_bodies(db_client) -> None:
    async with _client() as c:
        name = f"Kata {uuid.uuid4()}"
        created = await c.post("/session-types", json={"name": name})
        type_id = created.json()["id"]
        updated = await c.put(f"/session-types/{type_id}", json={"colour": "#ff5733"})
        listed = await c.get("/session-types")
        deleted = await c.delete(f"/session-types/{type_id}")

    assert created.status_code == 201
    assert str(uuid.UUID(type_id)) == type_id
    assert created.json() == {"id": type_id, "name": name, "colour": None}
    coloured = {"id": type_id, "name": name, "colour": "#ff5733"}
    assert updated.json() == coloured
    assert [t for t in listed.json() if t["id"] == type_id] == [coloured]
    assert deleted.json() == coloured


async def test_session_template_bodies_with_every_field_set(db_client) -> None:
    async with _client() as c:
        first, second = (await _add_type(c))["id"], (await _add_type(c))["id"]
        created = await c.post(
            "/sessions/templates",
            json={
                "title": "Weekly Keiko",
                "start_date": _START.isoformat(),
                "end_date": _END,
                "recurrence": "fortnightly",
                "day_of_week": 2,
                "location": "Main Hall",
                "recurrence_days": [0, 3],
                "interval_weeks": 2,
                "info": "Bring a bokken",
                "coach_notes": "Kihon focus",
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
                        "type_ids": [first],
                    },
                ],
            },
        )
        assert created.status_code == 201, created.text
        path = f"/sessions/templates/{created.json()['id']}"
        fetched = await c.get(path)
        patched = await c.patch(path, json={"title": "Keiko", "location": None})
        extended = await c.post(f"{path}/extend", json={"end_date": _LATER_END})
        deleted = await c.delete(path)

    expected = {
        "id": created.json()["id"],
        "title": "Weekly Keiko",
        "start_date": _START.isoformat(),
        "end_date": _END,
        "start_time": "19:00",
        "duration_minutes": 120,
        "recurrence": "fortnightly",
        "day_of_week": 2,
        "location": "Main Hall",
        "recurrence_days": [0, 3],
        "interval_weeks": 2,
        "info": "Bring a bokken",
        "coach_notes": "Kihon focus",
        "is_active": True,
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
    }
    assert _without_segment_ids(created.json()) == expected
    assert fetched.json() == created.json()
    after_patch = {**created.json(), "title": "Keiko", "location": None}
    assert patched.json() == after_patch
    assert extended.json() == {**after_patch, "end_date": _LATER_END}
    assert deleted.json() == {**extended.json(), "is_active": False}


async def test_session_template_body_with_only_required_fields(db_client) -> None:
    async with _client() as c:
        type_id = (await _add_type(c))["id"]
        created = await c.post(
            "/sessions/templates",
            json={
                "title": "Weekly Keiko",
                "start_date": _START.isoformat(),
                "end_date": _END,
                "segments": [
                    {
                        "start_time": "23:30",
                        "duration_minutes": 60,
                        "type_ids": [type_id],
                    }
                ],
            },
        )

    assert created.status_code == 201, created.text
    assert _without_segment_ids(created.json()) == {
        "id": created.json()["id"],
        "title": "Weekly Keiko",
        "start_date": _START.isoformat(),
        "end_date": _END,
        "start_time": "23:30",
        "duration_minutes": 60,
        "recurrence": "weekly",
        "day_of_week": None,
        "location": None,
        "recurrence_days": [],
        "interval_weeks": 1,
        "info": None,
        "coach_notes": None,
        "is_active": True,
        "segments": [
            {
                "start_time": "23:30",
                "duration_minutes": 60,
                "title": None,
                "type_ids": [type_id],
            }
        ],
    }
