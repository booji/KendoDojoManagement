"""Erasing a Member (#229): admin-only, irreversible, for GDPR.

The route's guard and status codes run over in-memory repositories; what
erasure deletes, scrubs and keeps runs on PostgreSQL. The rules on who may be
erased are in `test_member_lifecycle.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance.db_models import Attendance
from app.auth.account_repository import SqlAccountRepository
from app.auth.db_models import (
    Account,
    AdminRecoveryToken,
    AuthSession,
    Invite,
    PasskeyCredential,
    RecoveryAttempt,
    RecoveryCode,
)
from app.auth.dependencies import get_passkey_ceremony
from app.auth.guards import REQUIRE_ADMIN
from app.auth.passkey_ceremony import PasskeyCeremony
from app.auth.passkey_repository import SqlPasskeyRepository
from app.auth.schemas import AccountClaims
from app.db.base import Base
from app.federations.db_models import Federation
from app.grades.db_models import GradeHistory
from app.main import app
from app.member_federations.db_models import MemberFederation
from app.members.db_models import Member
from app.members.repository import MemberRecord
from app.sessions.db_models import SessionInstance
from tests.account_support import seed_account, seed_member
from tests.fake_repositories import InMemoryMemberRepository, RecordingUnitOfWork
from tests.test_passkey_ceremony import StubVerifier


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


_MEMBER_ID = "11111111-1111-1111-1111-111111111111"


def _member(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": _MEMBER_ID,
        "email": "taro@dojo.test",
        "first_name": "Taro",
        "surname": "Yamada",
        "display_name": "Taro Y",
        "dob": "1990-01-01",
        "join_date": "2020-01-01",
        "membership_status": "archived",
        "is_coach": False,
        "is_first_aider": False,
        "emergency_contact_name": "Hanako Yamada",
        "emergency_contact_phone": "+447700900000",
        "user_id": "user-1",
    }
    base.update(overrides)
    return base


# ===========================================================================
# Endpoint guard tests — stub-based, no DB (Tier 1)
# ===========================================================================


_MEMBER_CLAIMS = AccountClaims(
    sub="member-uuid-self", email="self@dojo.test", role="member"
)
_ADMIN_CLAIMS = AccountClaims(sub="admin-1", email="admin@dojo.test", role="admin")


def _override_member_repo(records: dict[str, dict[str, Any]]) -> None:
    from app.members.dependencies import get_member_repo

    repo = InMemoryMemberRepository(list(records.values()))
    app.dependency_overrides[get_member_repo] = lambda: repo


async def test_erase_as_non_admin_returns_403() -> None:
    from tests.auth_support import sign_in

    _override_member_repo({_MEMBER_ID: _member()})
    token = sign_in(_MEMBER_CLAIMS)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(
            f"/members/{_MEMBER_ID}/erase", cookies={"access_token": token}
        )
    assert response.status_code == 403


async def test_erase_unauthenticated_returns_401() -> None:
    _override_member_repo({_MEMBER_ID: _member()})
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(f"/members/{_MEMBER_ID}/erase")
    assert response.status_code == 401


async def test_erase_member_not_archived_returns_409() -> None:
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN_CLAIMS
    _override_member_repo(
        {_MEMBER_ID: _member(membership_status="active", user_id="someone-else")}
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(f"/members/{_MEMBER_ID}/erase")
    assert response.status_code == 409
    assert "archived" in response.json()["detail"].lower()


async def test_erase_self_returns_409() -> None:
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN_CLAIMS
    _override_member_repo(
        {_MEMBER_ID: _member(membership_status="archived", user_id=_ADMIN_CLAIMS.sub)}
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(f"/members/{_MEMBER_ID}/erase")
    assert response.status_code == 409
    detail = response.json()["detail"].lower()
    assert "self" in detail or "yourself" in detail


async def test_erase_missing_member_returns_404() -> None:
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN_CLAIMS
    _override_member_repo({})
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post("/members/99999999-9999-9999-9999-999999999999/erase")
    assert response.status_code == 404


class _VanishingMemberRepository(InMemoryMemberRepository):
    """The member is found, then deleted by someone else before the scrub."""

    async def update(self, member_id: str, data: dict[str, Any]) -> MemberRecord | None:
        return None


async def test_erase_of_a_member_gone_before_the_scrub_returns_404() -> None:
    from app.dependencies import get_uow
    from app.members.dependencies import get_member_repo

    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN_CLAIMS
    repo = _VanishingMemberRepository([_member(user_id=None)])
    app.dependency_overrides[get_member_repo] = lambda: repo
    uow = RecordingUnitOfWork()
    app.dependency_overrides[get_uow] = lambda: uow
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(f"/members/{_MEMBER_ID}/erase")
    assert response.status_code == 404
    # No commit: the grade and federation deletes before the scrub roll back.
    assert uow.commits == 0


# ===========================================================================
# Integration test — real Postgres (Tier 2)
#
# ===========================================================================


class _DbSessionUnitOfWork:
    """Adapts a raw AsyncSession (already inside a test savepoint) to the
    AbstractUnitOfWork protocol, without ending the surrounding transaction.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @property
    def session(self) -> AsyncSession:
        return self._session

    async def commit(self) -> None:
        await self._session.flush()

    async def rollback(self) -> None:
        await self._session.rollback()

    async def __aenter__(self) -> _DbSessionUnitOfWork:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None


@pytest.mark.parametrize("membership_status", ["archived", "suspended"])
async def test_an_admin_barred_from_signing_in_does_not_count_as_one(
    db_session: AsyncSession, membership_status: str
) -> None:
    """The last-admin guard counts admins who can still sign in (#484)."""
    from app.members.admin_directory import SqlAdminDirectory

    directory = SqlAdminDirectory(db_session)
    before = await directory.count_admins()
    barred = await seed_account(
        db_session,
        f"barred-{uuid.uuid4()}@dojo.test",
        role="admin",
        membership_status=membership_status,
    )

    assert await directory.is_admin(barred) is False
    assert await directory.count_admins() == before


async def _tables_naming(session: AsyncSession, value: str) -> set[str]:
    """The tables with a row that holds ``value`` in any column."""
    found = set()
    for table in Base.metadata.tables:
        hit = await session.execute(
            text(f"SELECT 1 FROM {table} t WHERE t::text LIKE :value LIMIT 1"),
            {"value": f"%{value}%"},
        )
        if hit.first():
            found.add(table)
    return found


def _tables_referencing_a_member() -> set[str]:
    """Every table with a foreign key to `members` or `accounts`."""
    return {
        name
        for name, table in Base.metadata.tables.items()
        if {fk.column.table.name for fk in table.foreign_keys} & {"members", "accounts"}
    }


async def test_erase_leaves_nothing_that_names_the_member(
    db_client: AsyncSession,
) -> None:
    """A row in every table that can name a Member, then erase: only the
    anonymised Member and their Attendance remain.

    A new table with a foreign key to a Member or an Account fails this test
    until it is seeded here, and so until erasure covers it.
    """
    # Unique, so a row another test committed cannot match.
    surname, contact = f"Yamada{uuid.uuid4().hex}", f"Hanako{uuid.uuid4().hex}"
    phone, number = uuid.uuid4().hex, f"MN-{uuid.uuid4().hex}"
    email = f"{surname.lower()}@dojo.test"
    member_id = await seed_member(
        db_client,
        email,
        first_name="Taro",
        surname=surname,
        display_name=f"Taro {surname}",
        dob="1990-01-01",
        membership_status="archived",
        emergency_contact_name=contact,
        emergency_contact_phone=phone,
    )
    account_id = await seed_account(db_client, email)
    actor_id = await seed_account(
        db_client, f"actor-{uuid.uuid4()}@dojo.test", role="admin"
    )
    passkey_id, federation_id, session_id = (str(uuid.uuid4()) for _ in range(3))
    now = datetime.now(UTC)
    for model, values in [
        (
            PasskeyCredential,
            {
                "id": passkey_id,
                "user_id": account_id,
                "credential_id": uuid.uuid4().bytes,
                "public_key": b"public-key-bytes",
            },
        ),
        (RecoveryCode, {"user_id": account_id, "code_hash": "h", "set_id": "s"}),
        (
            RecoveryAttempt,
            {"user_id": account_id, "ip_address": "127.0.0.1", "success": False},
        ),
        (
            AdminRecoveryToken,
            {
                "user_id": account_id,
                "created_by_id": actor_id,
                "token_hash": "h",
                "expires_at": now + timedelta(days=1),
            },
        ),
        (
            AuthSession,
            {
                "token_hash": uuid.uuid4().hex,
                "account_id": account_id,
                "passkey_id": passkey_id,
                "created_at": now,
                "expires_at": now + timedelta(hours=1),
            },
        ),
        (
            Invite,
            {
                "email": email,
                "first_name": "Taro",
                "surname": surname,
                "token_hash": uuid.uuid4().hex,
                "expires_at": now,
                "redeemed_at": now,
                "member_id": member_id,
            },
        ),
        (
            GradeHistory,
            {
                "member_id": member_id,
                "grade": "1-kyu",
                "display_name": "1-kyū",
                "promoted_at": "2020-01-01",
                "status": "confirmed",
            },
        ),
        (Federation, {"id": federation_id, "name": f"Federation {uuid.uuid4()}"}),
        (
            MemberFederation,
            {
                "member_id": member_id,
                "federation_id": federation_id,
                "member_number": number,
            },
        ),
        (
            SessionInstance,
            {"id": session_id, "title": "Keiko", "date": "2024-01-01"},
        ),
        (
            Attendance,
            {
                "session_id": session_id,
                "member_id": member_id,
                "checked_in_at": "2024-01-01T18:00:00",
                "recorded_by": actor_id,
            },
        ),
    ]:
        await db_client.execute(insert(model).values(**values))
    named = await _tables_naming(db_client, member_id) | await _tables_naming(
        db_client, account_id
    )
    assert _tables_referencing_a_member() <= named, "seed the missing tables above"

    app.dependency_overrides[REQUIRE_ADMIN] = lambda: AccountClaims(
        sub=actor_id, email="actor@dojo.test", role="admin"
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(f"/members/{member_id}/erase")

    assert response.status_code == 200, response.text
    assert await _tables_naming(db_client, member_id) == {"members", "attendance"}
    assert await _tables_naming(db_client, account_id) == set()
    for personal in (surname, email, contact, phone, number):
        assert await _tables_naming(db_client, personal) == set(), personal
    member = (
        await db_client.execute(
            select(Member)
            .where(Member.id == member_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (member.first_name, member.surname, member.dob) == (
        "Deleted",
        "member",
        None,
    )
    # The Admin who erased them is untouched.
    assert "accounts" in await _tables_naming(db_client, actor_id)


async def test_erase_succeeds_when_the_members_account_issued_an_admin_recovery_token(
    db_session: AsyncSession,
) -> None:
    """The token outlives its issuer, for the Account it was issued to (#570)."""
    from app.dependencies import get_uow
    from app.members.dependencies import get_member_repo
    from app.members.repository import SqlMemberRepository

    actor_id = await seed_account(
        db_session, f"actor-{uuid.uuid4()}@dojo.test", role="admin"
    )
    issuer_email = f"issuer-{uuid.uuid4()}@dojo.test"
    issuer_id = await seed_account(
        db_session, issuer_email, role="admin", membership_status="archived"
    )
    member_id = (
        await db_session.execute(
            text("SELECT member_id FROM accounts WHERE id = :id"), {"id": issuer_id}
        )
    ).scalar_one()
    token_id = str(uuid.uuid4())
    await db_session.execute(
        text(
            "INSERT INTO admin_recovery_tokens "
            "(id, user_id, created_by_id, token_hash, expires_at, created_at) "
            "VALUES (:id, :user_id, :created_by_id, 'hash', "
            "now() + interval '1 day', now())"
        ),
        {"id": token_id, "user_id": actor_id, "created_by_id": issuer_id},
    )
    await db_session.flush()

    app.dependency_overrides[get_uow] = lambda: _DbSessionUnitOfWork(db_session)
    app.dependency_overrides[get_member_repo] = lambda: SqlMemberRepository(db_session)
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: AccountClaims(
        sub=actor_id, email="actor@dojo.test", role="admin"
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(f"/members/{member_id}/erase")

    assert response.status_code == 200, response.text
    token = (
        (
            await db_session.execute(
                text(
                    "SELECT user_id, created_by_id FROM admin_recovery_tokens "
                    "WHERE id = :id"
                ),
                {"id": token_id},
            )
        )
        .mappings()
        .one()
    )
    assert str(token["user_id"]) == actor_id
    assert token["created_by_id"] is None


async def _seed_invite(
    session: AsyncSession, email: str, *, redeemed: bool = False, **values: Any
) -> str:
    invite_id = str(uuid.uuid4())
    await session.execute(
        insert(Invite).values(
            id=invite_id,
            email=email,
            first_name="Taro",
            surname="Yamada",
            token_hash=uuid.uuid4().hex,
            expires_at=datetime.now(UTC) + timedelta(days=1),
            redeemed_at=datetime.now(UTC) if redeemed else None,
            **values,
        )
    )
    return invite_id


async def _member_of(session: AsyncSession, account_id: str) -> str:
    return (
        await session.execute(select(Account.member_id).where(Account.id == account_id))
    ).scalar_one()


async def _erase_and_list_invites(member_id: str) -> set[str]:
    """Erase the Member, then the ids of the Invites an Admin still sees."""
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: AccountClaims(
        sub=str(uuid.uuid4()), email="actor@dojo.test", role="admin"
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.post(f"/members/{member_id}/erase")
        assert response.status_code == 200, response.text
        invites = await c.get("/auth/admin/invites")
    return {invite["id"] for invite in invites.json()}


async def test_erase_deletes_the_invite_the_member_redeemed(
    db_client: AsyncSession,
) -> None:
    """An Invite holds the Member's name and email (#711)."""
    email = f"taro-{uuid.uuid4()}@dojo.test"
    account_id = await seed_account(db_client, email, membership_status="archived")
    invite_id = await _seed_invite(db_client, email, redeemed=True)

    remaining = await _erase_and_list_invites(await _member_of(db_client, account_id))

    assert invite_id not in remaining


async def test_erase_deletes_a_redeemed_invite_after_an_admin_changed_the_email(
    db_client: AsyncSession,
) -> None:
    """Redeeming links the Invite to the Member, so erasure finds it when its
    email no longer matches theirs (#711)."""
    actor_id = await seed_account(
        db_client, f"actor-{uuid.uuid4()}@dojo.test", role="admin"
    )
    app.dependency_overrides[get_passkey_ceremony] = lambda: PasskeyCeremony(
        SqlAccountRepository(db_client), SqlPasskeyRepository(db_client), StubVerifier()
    )
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: AccountClaims(
        sub=actor_id, email="actor@dojo.test", role="admin"
    )
    old_email = f"old-{uuid.uuid4()}@dojo.test"
    member_id = await seed_member(db_client, old_email)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        minted = (
            await c.post(
                "/auth/admin/invites",
                json={"email": old_email, "first_name": "Taro", "surname": "Yamada"},
            )
        ).json()
        await c.post("/auth/invites/redeem/begin", json={"token": minted["token"]})
        redeemed = await c.post(
            "/auth/invites/redeem/complete",
            json={
                "token": minted["token"],
                "credential": {
                    "id": "ZmFrZQ",
                    "rawId": "ZmFrZQ",
                    "response": {},
                    "type": "public-key",
                },
            },
        )
        assert redeemed.status_code == 201, redeemed.text
        changed = await c.put(
            f"/members/{member_id}",
            json={
                "email": f"new-{uuid.uuid4()}@dojo.test",
                "membership_status": "archived",
            },
        )
        assert changed.status_code == 200, changed.text

    assert minted["id"] not in await _erase_and_list_invites(member_id)


async def test_erase_deletes_unredeemed_invites_to_the_members_current_email(
    db_client: AsyncSession,
) -> None:
    email = f"taro-{uuid.uuid4()}@dojo.test"
    member_id = await seed_member(db_client, email, membership_status="archived")
    pending = await _seed_invite(db_client, email)
    revoked = await _seed_invite(db_client, email, revoked_at=datetime.now(UTC))

    assert not {pending, revoked} & await _erase_and_list_invites(member_id)


async def test_erase_keeps_other_peoples_invites(db_client: AsyncSession) -> None:
    """Another Member's, and any the erased Member issued as an Admin."""
    email = f"former-admin-{uuid.uuid4()}@dojo.test"
    account_id = await seed_account(
        db_client, email, role="admin", membership_status="archived"
    )
    other_email = f"hana-{uuid.uuid4()}@dojo.test"
    other_id = await seed_member(db_client, other_email)
    redeemed = await _seed_invite(
        db_client, other_email, redeemed=True, member_id=other_id
    )
    issued = await _seed_invite(
        db_client, f"ken-{uuid.uuid4()}@dojo.test", issued_by=account_id
    )

    remaining = await _erase_and_list_invites(await _member_of(db_client, account_id))

    assert {redeemed, issued} <= remaining


async def test_list_search_tolerates_erased_member_with_null_email(
    db_session: AsyncSession,
) -> None:
    """Regression: erasure nulls email/first_name/surname, so the repository's
    search filter must not blow up (AttributeError -> 500) on None values.
    """
    from app.members.repository import SqlMemberRepository

    erased_id = str(uuid.uuid4())
    await db_session.execute(
        text(
            "INSERT INTO members (id, email, first_name, surname, join_date, "
            "membership_status, is_coach, is_first_aider) "
            "VALUES (:id, NULL, 'Deleted', 'member', '2020-01-01', 'archived', "
            "false, false)"
        ),
        {"id": erased_id},
    )
    await db_session.flush()

    repo = SqlMemberRepository(db_session)
    # A search that would previously call None.lower() on the null email.
    results = await repo.list(status="archived", search="anything")
    assert all(r.id != erased_id for r in results)  # no match, but no crash
    # And a search that DOES match the tombstone name still works.
    matched = await repo.list(status="archived", search="deleted")
    assert any(r.id == erased_id for r in matched)
