"""Recovering an Account: issuing what redeems it, and redeeming it (#712).

Recovery codes and admin recovery tokens both come through here, from the
routes and the CLI alike. This module owns who may have one, how long it
lasts, the lockout, and that it works once. How a secret is generated, hashed
and compared is ``recovery_service``'s.

Nothing here commits, answers a request or logs a security event: the caller
does. RedemptionFailed is the one refusal that leaves something to commit.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from app.auth.account_repository import AbstractAccountRepository
from app.auth.attempt_repository import AbstractAttemptRepository
from app.auth.auth_session_repository import AbstractAuthSessionRepository
from app.auth.auth_sessions import start_auth_session
from app.auth.recovery_repository import (
    AbstractAdminTokenRepository,
    AbstractRecoveryRepository,
    AdminTokenRecord,
    RecoveryCodeRecord,
)
from app.auth.recovery_service import (
    generate_admin_token_plaintext,
    generate_recovery_codes,
    hash_admin_token,
    hash_codes,
    match_secret,
)

_ADMIN_TOKEN_LIFETIME = timedelta(minutes=60)


class CodesAlreadyIssued(Exception):
    """The Account still has an unused recovery code."""


class NoAccount(Exception):
    """The Member has no Account, so there is nothing to recover."""


class MemberBarred(Exception):
    """The Account's Member may not sign in, so redeeming would refuse them
    too (#484) and a token would be a dud."""


class RedemptionRefused(Exception):
    """The email is unknown or barred, or its Account locked out and the secret
    no live admin token. Nothing was written: there is nothing to commit."""


class RedemptionFailed(Exception):
    """The secret was wrong, or used or expired by the time it was checked.

    The failed attempt is written: the caller must commit before it refuses,
    or the lockout never counts it.
    """

    def __init__(self, account_id: str) -> None:
        super().__init__()
        self.account_id = account_id


@dataclass(frozen=True)
class Redeemed:
    account_id: str
    # The recovery Auth Session's, good only for enrolling a passkey.
    token: str = field(repr=False)


class AccountRecovery:
    def __init__(
        self,
        accounts: AbstractAccountRepository,
        codes: AbstractRecoveryRepository,
        admin_tokens: AbstractAdminTokenRepository,
        attempts: AbstractAttemptRepository,
        auth_sessions: AbstractAuthSessionRepository,
    ) -> None:
        self._accounts = accounts
        self._codes = codes
        self._admin_tokens = admin_tokens
        self._attempts = attempts
        self._auth_sessions = auth_sessions

    async def issue_codes(self, account_id: str) -> list[str]:
        """A first set of recovery codes, or the next once all are used."""
        if await self._codes.has_active_set(account_id):
            raise CodesAlreadyIssued
        return await self._new_codes(account_id)

    async def replace_codes(self, account_id: str) -> list[str]:
        """A new set of recovery codes; the unused ones stop working."""
        await self._codes.invalidate_all(account_id)
        return await self._new_codes(account_id)

    async def issue_admin_token(
        self, account_id: str | None, issuer_id: str | None = None
    ) -> str:
        """An admin recovery token for the Account; an older one stops working.

        ``account_id`` None answers for a Member or email with no Account.
        ``issuer_id`` is the Admin's Account, and None for the CLI.
        """
        if account_id is None:
            raise NoAccount
        if not await self._accounts.may_sign_in(account_id):
            raise MemberBarred
        plaintext = generate_admin_token_plaintext()
        token_hash = await hash_admin_token(plaintext)
        await self._admin_tokens.create_admin_token(
            user_id=account_id,
            created_by_id=issuer_id,
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + _ADMIN_TOKEN_LIFETIME,
        )
        return plaintext

    async def redeem(self, email: str, secret: str, ip_address: str) -> Redeemed:
        """Exchange a recovery code or admin recovery token for a recovery
        Auth Session.

        Raises RedemptionFailed for an attempt it recorded, which the caller
        must commit, and RedemptionRefused for one it did not. The caller must
        answer both alike: the difference says whether an Account exists.
        """
        account = await self._accounts.find_by_email(email)
        if account is not None and not await self._accounts.may_sign_in(account.id):
            account = None
        # An unknown or barred email has nothing to check, and a locked-out
        # Account only its live admin tokens -- too long to guess, so nothing a
        # lockout guards (#580) -- but each checks the secret all the same: it
        # costs and answers as a bad one does, so none of them says the email
        # has an Account (#588).
        locked = False
        codes: list[RecoveryCodeRecord] = []
        admin_tokens: list[AdminTokenRecord] = []
        if account is not None:
            locked = await self._attempts.is_locked_out(account.id)
            admin_tokens = await self._admin_tokens.get_live_admin_tokens_for_account(
                account.id
            )
            if not locked:
                codes = await self._codes.get_unused_codes_with_hash(account.id)
        match = await match_secret(secret, codes, admin_tokens)

        if account is None or (locked and match is None):
            raise RedemptionRefused
        # A match another request used up first is by now a used secret, and
        # fails as one.
        if match is None or not await self._use_up(match):
            await self._attempts.log_attempt(account.id, ip_address, success=False)
            raise RedemptionFailed(account.id)
        await self._attempts.log_attempt(account.id, ip_address, success=True)
        token = await start_auth_session(
            self._auth_sessions, account.id, kind="recovery"
        )
        return Redeemed(account_id=account.id, token=token)

    async def _use_up(self, match: RecoveryCodeRecord | AdminTokenRecord) -> bool:
        """False if it was used, or expired, since it was read."""
        if isinstance(match, RecoveryCodeRecord):
            return await self._codes.mark_used(match.id)
        # Expiry was set by this clock, so this clock refuses it too: the
        # repository goes by the database's.
        if match.expires_at <= datetime.now(UTC):
            return False
        return await self._admin_tokens.mark_admin_token_used(match.id)

    async def _new_codes(self, account_id: str) -> list[str]:
        codes = generate_recovery_codes()
        hashes = await hash_codes(codes)
        await self._codes.create_codes(account_id, hashes, str(uuid.uuid4()))
        return codes
