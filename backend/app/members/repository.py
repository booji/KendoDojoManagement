from __future__ import annotations

import builtins
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.db_models import Account
from app.members.db_models import Member
from app.members.schemas import MembershipStatus


class MemberEmailTaken(Exception):
    """Another Member already has the email. The message is for the Admin."""


class MemberRecord(BaseModel):
    """A Member as the repository hands it back, personal data included.

    What each role may see of it is the response model's business. No field has
    a default, so a mapper that forgets a column fails.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    # None once erased.
    email: str | None
    first_name: str
    surname: str
    display_name: str | None
    dob: str | None
    join_date: str
    membership_status: MembershipStatus
    is_coach: bool
    is_first_aider: bool
    emergency_contact_name: str | None
    emergency_contact_phone: str | None
    # The id of the Account that signs in as this Member, if there is one.
    user_id: str | None
    anonymised_at: datetime | None
    anonymised_by: str | None


@runtime_checkable
class AbstractMemberRepository(Protocol):
    async def get(self, member_id: str) -> MemberRecord | None: ...

    async def get_by_email(self, email: str) -> MemberRecord | None: ...

    async def get_by_user_id(self, user_id: str) -> MemberRecord | None: ...

    async def add(self, data: dict[str, Any]) -> MemberRecord: ...

    async def update(
        self, member_id: str, data: dict[str, Any]
    ) -> MemberRecord | None: ...

    async def list(
        self,
        status: str | None = None,
        search: str | None = None,
    ) -> builtins.list[MemberRecord]: ...


def _with_account():
    """Members with the id of the Account that signs in as each, if any.

    The link lives on the Account (accounts.member_id, #432); `user_id` in the
    record is that Account's id, kept under the name every caller
    already reads.
    """
    return select(Member, Account.id).outerjoin(Account, Account.member_id == Member.id)


def _to_record(row: Member, user_id: str | None) -> MemberRecord:
    return MemberRecord(
        id=row.id,
        email=row.email,
        first_name=row.first_name,
        surname=row.surname,
        display_name=row.display_name,
        dob=row.dob,
        join_date=row.join_date,
        membership_status=row.membership_status,
        is_coach=row.is_coach,
        is_first_aider=row.is_first_aider,
        emergency_contact_name=row.emergency_contact_name,
        emergency_contact_phone=row.emergency_contact_phone,
        user_id=user_id,
        anonymised_at=row.anonymised_at,
        anonymised_by=row.anonymised_by,
    )


class SqlMemberRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _one(self, condition: Any) -> MemberRecord | None:
        row = (
            await self._session.execute(_with_account().where(condition))
        ).one_or_none()
        return _to_record(*row) if row else None

    async def get(self, member_id: str) -> MemberRecord | None:
        return await self._one(Member.id == member_id)

    async def get_by_email(self, email: str) -> MemberRecord | None:
        return await self._one(Member.email == email)

    async def get_by_user_id(self, user_id: str) -> MemberRecord | None:
        return await self._one(Account.id == user_id)

    async def add(self, data: dict[str, Any]) -> MemberRecord:
        existing = await self.get_by_email(data["email"])
        if existing:
            raise MemberEmailTaken(
                f"Member with email '{data['email']}' already exists"
            )
        # Convert date objects to ISO strings for storage
        row_data = {**data}
        if hasattr(row_data.get("dob"), "isoformat"):
            row_data["dob"] = row_data["dob"].isoformat()
        if hasattr(row_data.get("join_date"), "isoformat"):
            row_data["join_date"] = row_data["join_date"].isoformat()
        obj = Member(**row_data)
        self._session.add(obj)
        await self._session.flush()
        return _to_record(obj, None)  # a new Member has no Account yet

    async def update(self, member_id: str, data: dict[str, Any]) -> MemberRecord | None:
        result = await self._session.execute(
            select(Member).where(Member.id == member_id)
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        for key, value in data.items():
            if hasattr(obj, key):
                if hasattr(value, "isoformat") and key != "anonymised_at":
                    value = value.isoformat()
                setattr(obj, key, value)
        await self._session.flush()
        return await self.get(member_id)

    async def list(
        self,
        status: str | None = None,
        search: str | None = None,
    ) -> builtins.list[MemberRecord]:
        stmt = _with_account()
        if status is not None:
            stmt = stmt.where(Member.membership_status == status)
        else:
            # Archived members are shelved out of the default roster; they are
            # only returned when explicitly requested via status="archived".
            stmt = stmt.where(Member.membership_status != "archived")
        result = await self._session.execute(stmt)
        rows = [_to_record(*row) for row in result.all()]
        if search is not None:
            term = search.lower()
            rows = [
                r
                for r in rows
                if term in r.first_name.lower()
                or term in r.surname.lower()
                or term in (r.email or "").lower()
            ]
        return rows
