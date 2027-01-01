"""Seeding an Account, a Member or an Invite for DB-backed tests (#432).

Every Account belongs to exactly one Member, and the email it signs in with
is the Member's. A test that needs "a user with this email" therefore needs
both rows; this inserts them, reusing a Member the test already seeded for
that email.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.db_models import Account, Invite
from app.members.db_models import Member


async def seed_member(session: AsyncSession, email: str | None, **fields: Any) -> str:
    """The id of the Member with `email`, inserting one if there is none."""
    if email is not None:
        existing = await session.execute(select(Member.id).where(Member.email == email))
        member_id = existing.scalar_one_or_none()
        if member_id is not None:
            return member_id
    member_id = str(uuid.uuid4())
    await session.execute(
        insert(Member).values(
            id=member_id,
            email=email,
            first_name=fields.pop("first_name", "Test"),
            surname=fields.pop("surname", "User"),
            join_date=fields.pop("join_date", "2026-01-01"),
            membership_status=fields.pop("membership_status", "active"),
            is_coach=fields.pop("is_coach", False),
            is_first_aider=fields.pop("is_first_aider", False),
            **fields,
        )
    )
    return member_id


async def seed_account(
    session: AsyncSession,
    email: str,
    *,
    user_id: str | None = None,
    role: str = "member",
    membership_status: str = "active",
    **user_values: Any,
) -> str:
    """Insert a Member (unless one has `email`) and its Account; the Account id.

    `membership_status` applies only to a Member this inserts.
    """
    member_id = await seed_member(session, email, membership_status=membership_status)
    user_id = user_id or str(uuid.uuid4())
    await session.execute(
        insert(Account).values(
            id=user_id,
            member_id=member_id,
            role=role,
            **user_values,
        )
    )
    return user_id


async def seed_invite(
    session: AsyncSession, email: str, *, token_hash: str | None = None, **values: Any
) -> str:
    """Insert an Invite, pending unless `values` says otherwise; its id."""
    invite_id = str(uuid.uuid4())
    row = {
        "id": invite_id,
        "email": email,
        "first_name": "Test",
        "surname": "Invitee",
        "token_hash": token_hash or uuid.uuid4().hex,
        "expires_at": datetime.now(UTC) + timedelta(hours=24),
        **values,
    }
    await session.execute(insert(Invite).values(**row))
    return invite_id
