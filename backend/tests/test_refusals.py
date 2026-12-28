"""A refusal is the user's mistake; a record that fails validation is ours.

Pydantic's ``ValidationError`` is a ``ValueError``, so a route that caught
``ValueError`` around a repository call told the client that a mapping bug was
a duplicate name or a bad date, and quoted the record at them (#688).

Runs against PostgreSQL (db_client), so the refusals are the SQL repositories'.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from pydantic import BaseModel

from app.auth.guards import REQUIRE_ADMIN
from app.auth.schemas import AccountClaims
from app.grades.repository import SqlGradeRepository
from app.main import app
from app.members.repository import SqlMemberRepository
from app.sessions.repository import SqlSessionTemplateRepository

_ADMIN = AccountClaims(sub=str(uuid.uuid4()), email="a@dojo.test", role="admin")
_START = date.today() + timedelta(days=1)
_END = _START + timedelta(weeks=4)


@pytest.fixture(autouse=True)
def admin():
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN
    yield
    app.dependency_overrides.clear()


async def _call(method: str, path: str, body: Any = None) -> Response:
    # raise_app_exceptions=False: an unhandled error is a 500, as a client sees it.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test/api") as c:
        return await c.request(method, path, json=body)


def _new_member() -> dict[str, Any]:
    return {
        "email": f"{uuid.uuid4().hex}@dojo.test",
        "first_name": "Ai",
        "surname": "Sato",
        "join_date": "2026-01-01",
    }


async def _template(db, **overrides: Any) -> str:
    template = await SqlSessionTemplateRepository(db).add(
        {
            "title": "Keiko",
            "start_date": _START.isoformat(),
            "end_date": _END.isoformat(),
            "segments": [
                {"start_time": "19:00", "duration_minutes": 60, "type_ids": []}
            ],
            **overrides,
        }
    )
    return f"/sessions/templates/{template.id}"


async def _promotion(db, status: str) -> str:
    member = await SqlMemberRepository(db).add(_new_member())
    promotion = await SqlGradeRepository(db).add_promotion(
        member.id, "SHODAN", "Shodan (1-dan)", None, "2026-01-15T00:00:00+00:00", status
    )
    return f"/members/{member.id}/grades/{promotion.id}"


# --- Refused, with the reason ----------------------------------------------


async def test_a_member_email_already_in_use(db_client) -> None:
    member = _new_member()
    await _call("POST", "/members", member)

    refused = await _call("POST", "/members", member)

    assert refused.status_code == 409
    assert refused.json() == {
        "detail": f"Member with email '{member['email']}' already exists"
    }


async def test_a_session_type_name_already_in_use(db_client) -> None:
    name = f"Kata {uuid.uuid4()}"
    await _call("POST", "/session-types", {"name": name})

    refused = await _call("POST", "/session-types", {"name": name})

    assert refused.status_code == 409
    assert refused.json() == {"detail": f"Session type '{name}' already exists"}


@pytest.mark.parametrize(
    ("method", "action", "body"),
    [
        ("POST", "/generate", {"horizon": _END.isoformat()}),
        ("PATCH", "", {"title": "Renamed"}),
        ("POST", "/extend", {"end_date": _END.isoformat()}),
    ],
)
async def test_a_change_to_a_cancelled_series(db_client, method, action, body) -> None:
    template = await _template(db_client, is_active=False)

    refused = await _call(method, template + action, body)

    assert refused.status_code == 422
    assert refused.json() == {"detail": "a cancelled series cannot be changed"}


@pytest.mark.parametrize(
    ("new_end", "reason"),
    [
        (_START, "end_date must not be earlier than the template's current end_date"),
        (
            date.today() + timedelta(days=365),
            "end_date must not be more than 6 months from today",
        ),
    ],
)
async def test_a_series_extended_out_of_bounds(db_client, new_end, reason) -> None:
    template = await _template(db_client)

    refused = await _call(
        "POST", f"{template}/extend", {"end_date": new_end.isoformat()}
    )

    assert refused.status_code == 422
    assert refused.json() == {"detail": reason}


@pytest.mark.parametrize(
    ("action", "field"), [("generate", "horizon"), ("extend", "end_date")]
)
async def test_a_malformed_date(db_client, action, field) -> None:
    template = await _template(db_client)

    refused = await _call("POST", f"{template}/{action}", {field: "tomorrow"})

    assert refused.status_code == 422
    assert refused.json() == {"detail": "Invalid isoformat string: 'tomorrow'"}


@pytest.mark.parametrize(
    ("method", "action", "reason"),
    [
        ("POST", "/approve", "Entry is not pending"),
        ("DELETE", "", "Only pending entries may be deleted"),
    ],
)
async def test_a_confirmed_promotion(db_client, method, action, reason) -> None:
    promotion = await _promotion(db_client, "confirmed")

    refused = await _call(method, promotion + action)

    assert refused.status_code == 409
    assert refused.json() == {"detail": reason}


# --- Not a refusal: the record itself is broken ----------------------------


@pytest.fixture
def break_mapper(monkeypatch):
    """Make one repository's mapper build a record that fails validation."""

    class _Record(BaseModel):
        id: str

    def _break(mapper: str) -> None:
        monkeypatch.setattr(mapper, lambda *_: _Record.model_validate({}))

    return _break


async def test_a_broken_member_record_is_a_server_error(
    db_client, break_mapper
) -> None:
    break_mapper("app.members.repository._to_record")

    response = await _call("POST", "/members", _new_member())

    assert response.status_code == 500


async def test_a_broken_session_type_record_is_a_server_error(
    db_client, break_mapper
) -> None:
    break_mapper("app.sessions.repository._type_to_record")

    response = await _call("POST", "/session-types", {"name": f"Kata {uuid.uuid4()}"})

    assert response.status_code == 500


@pytest.mark.parametrize(
    ("method", "action", "body"),
    [
        ("POST", "/generate", {"horizon": _END.isoformat()}),
        ("PATCH", "", {"title": "Renamed"}),
        ("POST", "/extend", {"end_date": _END.isoformat()}),
    ],
)
async def test_a_broken_template_record_is_a_server_error(
    db_client, break_mapper, method, action, body
) -> None:
    template = await _template(db_client)
    break_mapper("app.sessions.repository._template_to_record")

    response = await _call(method, template + action, body)

    assert response.status_code == 500


async def test_a_broken_promotion_record_is_a_server_error(
    db_client, break_mapper
) -> None:
    promotion = await _promotion(db_client, "pending")
    break_mapper("app.grades.repository._to_record")

    response = await _call("POST", f"{promotion}/approve")

    assert response.status_code == 500
