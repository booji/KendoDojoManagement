"""The Accounts the passkey ceremonies and account recovery run for (#647,
#712).

Narrow on purpose: only what those and erasure (#711) need.
``accounts.py`` holds the queries the rest of auth uses.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, Self, runtime_checkable

from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.accounts import (
    account_for_email,
    account_for_member,
    delete_account,
    may_sign_in,
)
from app.auth.db_models import Account, PasskeyCredential, RecoveryCode


@dataclass(frozen=True)
class AccountRecord:
    """An Account as it was when read: setting a challenge does not change it."""

    id: str
    member_id: str
    role: Literal["admin", "member"]
    theme: Literal["light", "dark", "system"]
    pending_challenge: str | None
    challenge_issued_at: datetime | None

    @classmethod
    def of(cls, account: Account) -> Self:
        return cls(
            id=account.id,
            member_id=account.member_id,
            role=account.role,
            theme=account.theme,
            pending_challenge=account.pending_challenge,
            challenge_issued_at=account.challenge_issued_at,
        )


@runtime_checkable
class AbstractAccountRepository(Protocol):
    async def find_by_email(self, email: str) -> AccountRecord | None: ...

    async def find_by_member(self, member_id: str) -> AccountRecord | None: ...

    async def create(self, member_id: str) -> AccountRecord:
        """A new Account for the Member, always with the member role: admin is
        granted only when the first-admin claim completes (#432)."""
        ...

    async def may_sign_in(self, account_id: str) -> bool: ...

    async def is_enrolled(self, account_id: str) -> bool:
        """Whether the Account has a passkey or recovery codes."""
        ...

    async def set_challenge(
        self, account_id: str, challenge: str, issued_at: datetime
    ) -> None:
        """Make this the Account's one pending challenge, replacing any other."""
        ...

    async def use_challenge(self, account_id: str, challenge: str) -> bool:
        """Use up the Account's pending challenge. False if ``challenge`` is no
        longer it: another request used it first, or a newer one replaced it."""
        ...

    async def delete(self, account_id: str) -> None:
        """The Account and every credential and Auth Session of it."""
        ...


class SqlAccountRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_email(self, email: str) -> AccountRecord | None:
        account = await account_for_email(self._session, email)
        return AccountRecord.of(account) if account else None

    async def find_by_member(self, member_id: str) -> AccountRecord | None:
        account = await account_for_member(self._session, member_id)
        return AccountRecord.of(account) if account else None

    async def create(self, member_id: str) -> AccountRecord:
        account = Account(member_id=member_id, role="member")
        self._session.add(account)
        await self._session.flush()
        return AccountRecord.of(account)

    async def may_sign_in(self, account_id: str) -> bool:
        return await may_sign_in(self._session, account_id)

    async def is_enrolled(self, account_id: str) -> bool:
        result = await self._session.execute(
            select(
                exists().where(PasskeyCredential.user_id == account_id)
                | exists().where(RecoveryCode.user_id == account_id)
            )
        )
        return result.scalar_one()

    async def set_challenge(
        self, account_id: str, challenge: str, issued_at: datetime
    ) -> None:
        await self._session.execute(
            update(Account)
            .where(Account.id == account_id)
            .values(pending_challenge=challenge, challenge_issued_at=issued_at)
        )

    async def use_challenge(self, account_id: str, challenge: str) -> bool:
        # One conditional UPDATE, so of two requests at once only one matches.
        result = await self._session.execute(
            update(Account)
            .where(Account.id == account_id, Account.pending_challenge == challenge)
            .values(pending_challenge=None)
            .returning(Account.id)
        )
        return result.scalar_one_or_none() is not None

    async def delete(self, account_id: str) -> None:
        await delete_account(self._session, account_id)
