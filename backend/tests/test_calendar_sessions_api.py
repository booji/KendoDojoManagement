"""
Backend unit tests for issue #55 — Calendar view API.

Tests that GET /sessions?from=&to= returns sessions in the requested date range
with the correct shape. Order and Cancellations: test_session_reader.py.

Uses StubRepository pattern — NO real DB.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.guards import REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.main import app
from app.sessions.dependencies import (
    get_session_instance_repo,
    get_session_template_repo,
    get_session_type_repo,
)
from app.sessions.repository import SessionInstanceRecord
from tests.fake_repositories import (
    InMemorySessionInstanceRepository,
    InMemorySessionTemplateRepository,
    InMemorySessionTypeRepository,
)

# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

_MEMBER = AccountClaims(sub="member-uuid", email="member@dojo.test", role="member")


def _member_override():
    return _MEMBER


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture()
def type_repo() -> InMemorySessionTypeRepository:
    repo = InMemorySessionTypeRepository()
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


# ---------------------------------------------------------------------------
# Helper: seed a session instance
# ---------------------------------------------------------------------------

_TYPE_ID = str(uuid.uuid4())


async def _seed_session(
    repo: InMemorySessionInstanceRepository,
    session_date: str,
) -> SessionInstanceRecord:
    data: dict[str, Any] = {
        "title": "Keiko",
        "date": session_date,
        "segments": [
            {
                "start_time": "19:00",
                "duration_minutes": 90,
                "type_ids": [_TYPE_ID],
            }
        ],
    }
    return await repo.add(data)


# ---------------------------------------------------------------------------
# AC9 — GET /sessions?from=&to= returns sessions in range with correct shape
# ---------------------------------------------------------------------------


async def test_range_query_returns_sessions_within_date_range(
    type_repo, template_repo, instance_repo
) -> None:
    """Sessions within the requested range are returned; outside-range sessions are not."""
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    inside = await _seed_session(instance_repo, "2099-06-15")
    await _seed_session(instance_repo, "2099-05-01")  # before range
    await _seed_session(instance_repo, "2099-07-01")  # after range

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/sessions", params={"from": "2099-06-01", "to": "2099-06-30"}
        )

    assert response.status_code == 200
    sessions = response.json()
    ids = [s["id"] for s in sessions]
    assert inside.id in ids
    # outside-range sessions must not appear
    assert all("2099-06-01" <= s["date"] <= "2099-06-30" for s in sessions), (
        f"Some sessions outside range: {[s['date'] for s in sessions]}"
    )


async def test_range_query_response_has_required_fields(
    type_repo, template_repo, instance_repo
) -> None:
    """Each session in the range response has id, date, start_time, duration_minutes,
    cancelled, and segments fields."""
    app.dependency_overrides[REQUIRE_MEMBER] = _member_override

    await _seed_session(instance_repo, "2099-06-10")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/sessions", params={"from": "2099-06-01", "to": "2099-06-30"}
        )

    assert response.status_code == 200
    sessions = response.json()
    assert len(sessions) >= 1
    for s in sessions:
        assert "id" in s, f"Missing 'id' in {s}"
        assert "date" in s, f"Missing 'date' in {s}"
        assert "start_time" in s, f"Missing 'start_time' in {s}"
        assert "duration_minutes" in s, f"Missing 'duration_minutes' in {s}"
        assert "cancelled" in s, f"Missing 'cancelled' in {s}"
        assert "segments" in s, f"Missing 'segments' in {s}"


async def test_range_query_unauthenticated_returns_401(
    type_repo, template_repo, instance_repo
) -> None:
    """Unauthenticated requests to GET /sessions?from=&to= return 401."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/sessions", params={"from": "2099-06-01", "to": "2099-06-30"}
        )

    assert response.status_code == 401
