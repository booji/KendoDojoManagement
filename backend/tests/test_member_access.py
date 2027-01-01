"""Who may act on which Member, for every route about one (#713).

Each route is asked by each kind of caller, over PostgreSQL. Only the Auth
Session is faked (``sign_in``): the guards and ``app.members.access`` are the
real ones, so nothing here passes because an override answered for them.
"""

from __future__ import annotations

import uuid
from typing import NamedTuple

import pytest
from httpx import ASGITransport, AsyncClient, Response

from app.attendance.dependencies import get_attendance_repo
from app.attendance.repository import SqlAttendanceRepository
from app.auth.schemas import AccountClaims
from app.federations.db_models import Federation
from app.grades.repository import SqlGradeRepository
from app.main import app
from app.member_federations.repository import SqlMemberFederationRepository
from app.members.dependencies import get_member_repo
from app.members.repository import SqlMemberRepository
from app.sessions.repository import SqlSessionInstanceRepository
from tests.account_support import seed_account
from tests.auth_support import sign_in
from tests.fake_repositories import InMemoryMemberRepository

_UNAUTHORIZED = (401, "Unauthorized")
_FORBIDDEN = (403, "Forbidden")
_DENIED = (403, "Access denied")
_NOT_FOUND = (404, "Member not found")

# caller -> Member in the path -> the refusal, or None where access is allowed.
# The same table as the decision on #713.
_ADMIN_OR_SELF = {
    ("admin", "own"): None,
    ("admin", "another"): None,
    ("admin", "unknown"): _NOT_FOUND,
    ("member", "own"): None,
    ("member", "another"): _DENIED,
    ("member", "unknown"): _DENIED,
    ("memberless", "another"): _DENIED,
    ("signed out", "own"): _UNAUTHORIZED,
}

_NO_ADMINS = (403, "Admins cannot use the member propose endpoint")
_NOT_YOURS = (403, "You may only propose a grade for your own record")
_SELF_NOT_ADMIN = {
    ("admin", "own"): _NO_ADMINS,
    ("admin", "another"): _NO_ADMINS,
    ("admin", "unknown"): _NO_ADMINS,
    ("member", "own"): None,
    ("member", "another"): _NOT_YOURS,
    ("member", "unknown"): _NOT_YOURS,
    ("memberless", "another"): _NOT_YOURS,
    ("signed out", "own"): _UNAUTHORIZED,
}
_ADMIN_ONLY = {
    ("admin", "own"): None,
    ("admin", "another"): None,
    ("admin", "unknown"): _NOT_FOUND,
    ("member", "own"): _FORBIDDEN,
    ("member", "another"): _FORBIDDEN,
    ("member", "unknown"): _FORBIDDEN,
    ("signed out", "own"): _UNAUTHORIZED,
}
# These look the entry up by Member, and never the Member on its own.
_GRADE_ENTRY = {**_ADMIN_ONLY, ("admin", "unknown"): (404, "Grade entry not found")}
_NO_RECORD = (404, "No member record linked to this account")
_OWN = {
    ("admin", "own"): None,
    ("member", "own"): None,
    ("memberless", "own"): _NO_RECORD,
    ("signed out", "own"): _UNAUTHORIZED,
}

_FEDERATION_ID = str(uuid.uuid4())
_OTHER_FEDERATION_ID = str(uuid.uuid4())
_MEMBERSHIP = {"federation_id": _FEDERATION_ID, "member_number": "1"}
_RENUMBER = {"member_number": "2"}
_GRADE = {"grade": "SHODAN", "awarded_at": "2026-01-01T00:00:00Z"}


class _Route(NamedTuple):
    method: str
    path: str
    access: dict[tuple[str, str], tuple[int, str] | None]
    allowed: int = 200
    body: dict | None = None
    names_member: bool = True


_ROUTES = [
    _Route("GET", "/members/{member_id}", _ADMIN_OR_SELF),
    _Route("GET", "/members/{member_id}/attendance", _ADMIN_OR_SELF),
    _Route("GET", "/members/{member_id}/grades", _ADMIN_OR_SELF),
    _Route(
        "GET", "/members/{member_id}/grades/current", _ADMIN_OR_SELF, names_member=False
    ),
    _Route("POST", "/members/{member_id}/grades/propose", _SELF_NOT_ADMIN, 201, _GRADE),
    _Route("POST", "/members/{member_id}/grades", _ADMIN_ONLY, 201, _GRADE),
    _Route("GET", "/members/{member_id}/federations", _ADMIN_ONLY),
    _Route("POST", "/members/{member_id}/federations", _ADMIN_ONLY, 201, _MEMBERSHIP),
    _Route(
        "PUT", "/members/{member_id}/federations/{mf_id}", _ADMIN_ONLY, 200, _RENUMBER
    ),
    _Route("DELETE", "/members/{member_id}/federations/{mf_id}", _ADMIN_ONLY, 204),
    _Route("PUT", "/members/{member_id}", _ADMIN_ONLY, 200, {"first_name": "Jiro"}),
    # Allowed, then refused for a reason of its own: nobody here is archived.
    _Route("POST", "/members/{member_id}/erase", _ADMIN_ONLY, 409),
    _Route("POST", "/members/{member_id}/grades/{entry_id}/approve", _GRADE_ENTRY),
    _Route("DELETE", "/members/{member_id}/grades/{entry_id}", _GRADE_ENTRY, 204),
    _Route("GET", "/accounts/me/member", _OWN),
    _Route("PUT", "/accounts/me/member", _OWN, 200, {"first_name": "Jiro"}),
    _Route("GET", "/accounts/me/federations", _OWN),
    _Route("POST", "/accounts/me/federations", _OWN, 201, _MEMBERSHIP),
    _Route("PUT", "/accounts/me/federations/{mf_id}", _OWN, 200, _RENUMBER),
    _Route("DELETE", "/accounts/me/federations/{mf_id}", _OWN, 204),
]


@pytest.fixture(autouse=True)
def real_attendance_repo():
    # conftest installs an empty fake, which would answer for any Member.
    app.dependency_overrides.pop(get_attendance_repo, None)
    yield
    app.dependency_overrides.clear()


async def _seed(db, role: str) -> tuple[AccountClaims, str]:
    email = f"{uuid.uuid4().hex[:8]}@dojo.test"
    account_id = await seed_account(db, email, role=role)
    member = await SqlMemberRepository(db).get_by_user_id(account_id)
    return AccountClaims(sub=account_id, email=email, role=role), member.id


def _members_named(response: Response) -> set[str]:
    """Whose data an allowed response holds, so that a route which let the
    right caller in but acted on the wrong Member fails."""
    body = response.json() if response.content else []
    items = body if isinstance(body, list) else [body]
    return {item.get("member_id") or item.get("id") for item in items} - {None}


@pytest.mark.parametrize(
    ("route", "caller", "target"),
    [
        pytest.param(route, *case, id=f"{route.method} {route.path} {'-'.join(case)}")
        for route in _ROUTES
        for case in route.access
    ],
)
async def test_who_may_act_on_which_member(
    db_client, route: _Route, caller: str, target: str
) -> None:
    admin, admin_member = await _seed(db_client, "admin")
    member, member_member = await _seed(db_client, "member")
    _, another = await _seed(db_client, "member")
    memberless = AccountClaims(
        sub=str(uuid.uuid4()), email="none@dojo.test", role="member"
    )
    claims, own = {
        "admin": (admin, admin_member),
        "member": (member, member_member),
        "memberless": (memberless, None),
        "signed out": (None, member_member),
    }[caller]
    member_id = {"own": own, "another": another, "unknown": str(uuid.uuid4())}[target]

    # A Member joins a federation once, so the seeded memberships use another.
    db_client.add(Federation(id=_FEDERATION_ID, name="Kendo Federation"))
    db_client.add(Federation(id=_OTHER_FEDERATION_ID, name="Iaido Federation"))
    await db_client.flush()
    session = await SqlSessionInstanceRepository(db_client).add(
        {
            "title": "Keiko",
            "date": "2026-03-05",
            "segments": [
                {"start_time": "19:00", "duration_minutes": 90, "type_ids": []}
            ],
        }
    )
    entries, memberships = {}, {}
    for a_member in (admin_member, member_member, another):
        await SqlAttendanceRepository(db_client).admin_mark_attended(
            session.id, a_member, admin.sub
        )
        grades = SqlGradeRepository(db_client)
        for grade_status in ("confirmed", "pending"):
            entry = await grades.add_promotion(
                member_id=a_member,
                grade="IKKYUU",
                display_name="Ikkyu",
                assigned_by=None,
                promoted_at="2025-01-01T00:00:00+00:00",
                status=grade_status,
            )
        entries[a_member] = entry.id
        membership = await SqlMemberFederationRepository(db_client).add(
            {
                "federation_id": _OTHER_FEDERATION_ID,
                "member_number": "1",
                "member_id": a_member,
            }
        )
        memberships[a_member] = membership.id

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test/api",
        cookies={"access_token": sign_in(claims)} if claims else None,
    ) as c:
        response = await c.request(
            route.method,
            route.path.format(
                member_id=member_id,
                entry_id=entries.get(member_id, uuid.uuid4()),
                mf_id=memberships.get(member_id, uuid.uuid4()),
            ),
            json=route.body,
        )

    refusal = route.access[caller, target]
    if refusal is None:
        assert response.status_code == route.allowed, response.text
        if route.names_member and route.allowed in (200, 201):
            assert _members_named(response) == {member_id}
    else:
        assert response.status_code == refusal[0], response.text
        assert response.json() == {"detail": refusal[1]}


def test_every_route_about_a_member_is_in_the_table() -> None:
    """A new route under these paths must say here who may call it.

    The preferences are the Account's own, with no Member involved.
    """
    served = {
        (method.upper(), path.removeprefix("/api"))
        for path, operations in app.openapi()["paths"].items()
        if path.startswith(("/api/members/{member_id}", "/api/accounts/me/"))
        and path != "/api/accounts/me/preferences"
        for method in operations
    }

    assert served == {(route.method, route.path) for route in _ROUTES}


class _OnlyTheirOwn(InMemoryMemberRepository):
    async def get(self, member_id: str):
        raise AssertionError("loaded the Member in the path for a non-Admin")


@pytest.mark.parametrize("target", ["own", "another"])
async def test_a_member_only_ever_loads_their_own_record(target: str) -> None:
    claims = AccountClaims(sub=str(uuid.uuid4()), email="a@dojo.test", role="member")
    repo = _OnlyTheirOwn()
    members = {"own": repo.seed(user_id=claims.sub), "another": repo.seed()}
    app.dependency_overrides[get_member_repo] = lambda: repo

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test/api",
        cookies={"access_token": sign_in(claims)},
    ) as c:
        response = await c.get(f"/members/{members[target].id}")

    assert response.status_code == (200 if target == "own" else 403)
