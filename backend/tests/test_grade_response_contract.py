"""The exact JSON of every route that reads a Promotion (#693).

Runs against PostgreSQL (db_client), so the bodies are what the SQL repository
yields and not what a fake was written to say. Whole bodies are compared: a
dropped, added or renamed field fails here.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.db_models import Account
from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.grades.repository import SqlGradeRepository
from app.main import app
from app.members.repository import SqlMemberRepository

_ADMIN = AccountClaims(sub=str(uuid.uuid4()), email="a@dojo.test", role="admin")
_AWARDED = "2026-01-15T00:00:00+00:00"
_PROPOSED = "2026-06-15T10:30:00+00:00"


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


async def test_promotion_json_from_proposal_to_confirmation(db_client) -> None:
    owner = AccountClaims(sub=str(uuid.uuid4()), email="m@dojo.test", role="member")
    member = await SqlMemberRepository(db_client).add(
        {
            "email": f"{uuid.uuid4().hex[:8]}@dojo.test",
            "first_name": "Ai",
            "surname": "Sato",
            "dob": date(2010, 2, 28),
            "join_date": date(2026, 1, 1),
        }
    )
    db_client.add(Account(id=owner.sub, member_id=member["id"], role="member"))
    await db_client.flush()
    member_id = member["id"]
    grades = f"/members/{member_id}/grades"
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN
    app.dependency_overrides[REQUIRE_MEMBER] = lambda: _ADMIN

    shodan = {
        "member_id": member_id,
        "grade": "SHODAN",
        "display_name": "Shodan (1-dan)",
        "assigned_by": _ADMIN.sub,
        "status": "confirmed",
    }
    nidan = {
        "member_id": member_id,
        "grade": "NIDAN",
        "display_name": "Nidan (2-dan)",
        "status": "pending",
    }

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(
            grades, json={"grade": "SHODAN", "awarded_at": _AWARDED}
        )
        assert response.status_code == 201, response.text
        shodan["id"] = response.json()["id"]
        assert response.json() == {**shodan, "awarded_at": _AWARDED}

        app.dependency_overrides[REQUIRE_MEMBER] = lambda: owner
        response = await c.post(
            f"{grades}/propose", json={"grade": "NIDAN", "awarded_at": _PROPOSED}
        )
        assert response.status_code == 201, response.text
        nidan["id"] = response.json()["id"]
        assert response.json() == {
            **nidan,
            "awarded_at": _PROPOSED,
            "assigned_by": None,
        }

        # The owner is not told who assigned a Grade.
        response = await c.get(grades)
        assert response.json() == [
            {
                **{k: v for k, v in shodan.items() if k != "assigned_by"},
                "promoted_at": _AWARDED,
            },
            {**nidan, "promoted_at": _PROPOSED},
        ]

        app.dependency_overrides[REQUIRE_MEMBER] = lambda: _ADMIN
        response = await c.get(grades)
        assert response.json() == [
            {**shodan, "promoted_at": _AWARDED},
            {**nidan, "promoted_at": _PROPOSED},
        ]

        # These two list the whole dojo, and other tests commit Members.
        response = await c.get("/grades/pending")
        assert [e for e in response.json() if e["member_id"] == member_id] == [
            {**nidan, "member_name": "Ai Sato", "promoted_at": _PROPOSED}
        ]

        response = await c.get(f"{grades}/current")
        assert response.json() == {
            "grade": "SHODAN",
            "display_name": "Shodan (1-dan)",
            "awarded_at": _AWARDED,
        }
        response = await c.get("/members")
        assert [
            m["current_grade_name"] for m in response.json() if m["id"] == member_id
        ] == ["Shodan (1-dan)"]

        response = await c.post(f"{grades}/{nidan['id']}/approve")
        assert response.status_code == 200, response.text
        assert response.json() == {
            **nidan,
            "promoted_at": _PROPOSED,
            "assigned_by": _ADMIN.sub,
            "status": "confirmed",
        }


async def test_blank_first_name_does_not_break_the_pending_queue(db_client) -> None:
    """Nothing refuses a blank first name, and one such Member must not hide
    every other Member's pending Promotion behind a 500."""
    member = await SqlMemberRepository(db_client).add(
        {
            "email": f"{uuid.uuid4().hex[:8]}@dojo.test",
            "first_name": "",
            "surname": "Sato",
            "join_date": date(2026, 1, 1),
        }
    )
    await SqlGradeRepository(db_client).add_promotion(
        member["id"], "NIDAN", "Nidan (2-dan)", None, _PROPOSED, "pending"
    )
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/grades/pending")

    assert response.status_code == 200, response.text
    assert [
        e["member_name"] for e in response.json() if e["member_id"] == member["id"]
    ] == ["Sato"]
