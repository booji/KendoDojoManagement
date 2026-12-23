"""Running a passkey ceremony for an Account, begin to complete (#647).

Every flow that enrols or uses a passkey comes through here: adding one,
signing in, redeeming an invite and the first-admin claim. Each keeps only its
own rule for who may; this module owns the challenge and the stored passkey.
How a begin response looks, decoys included, is ``webauthn_ceremony``'s.

Nothing here commits: the caller does, with whatever else belongs in the same
transaction. On CeremonyFailed it must roll back instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app import config
from app.auth.aaguid import label_from_aaguid
from app.auth.account_repository import AbstractAccountRepository, AccountRecord
from app.auth.passkey_repository import AbstractPasskeyRepository
from app.auth.schemas import PasskeyCredentialResponse
from app.auth.webauthn_ceremony import (
    Ceremony,
    Subject,
    decode_challenge,
    invite_begin,
    login_begin,
    register_begin,
)
from app.auth.webauthn_verifier import WebAuthnVerifier

# The user_id an unknown email's credential lookup asks for: no Account has it,
# so the lookup costs what a known email's does and finds nothing (#587).
_NO_ACCOUNT = "00000000-0000-0000-0000-000000000000"


class CeremonyFailed(Exception):
    """The response was not accepted. Carries no reason, on purpose: which
    check failed tells a caller whether an Account exists (#239)."""


@dataclass(frozen=True)
class Enrolled:
    passkey_id: str
    is_first: bool


def _live_challenge(account: AccountRecord) -> str:
    """The challenge the Account was issued, unless it was used or is too old.
    A failed attempt leaves it live, so the browser can try again."""
    if not account.pending_challenge or not account.challenge_issued_at:
        raise CeremonyFailed
    age = datetime.now(UTC) - account.challenge_issued_at.replace(tzinfo=UTC)
    if age > timedelta(seconds=config.WEBAUTHN_CHALLENGE_TTL_SECONDS):
        raise CeremonyFailed
    return account.pending_challenge


class PasskeyCeremony:
    def __init__(
        self,
        accounts: AbstractAccountRepository,
        passkeys: AbstractPasskeyRepository,
        verifier: WebAuthnVerifier,
    ) -> None:
        self._accounts = accounts
        self._passkeys = passkeys
        self._verifier = verifier

    async def begin_registration(self, account: AccountRecord, name: str) -> dict:
        """Creation options for the browser. ``name`` labels the passkey in the
        authenticator's account picker."""
        return await self._issue(account, register_begin(Subject(account.id, name)))

    async def begin_invite(
        self, token: str, account: AccountRecord | None, name: str
    ) -> dict:
        """Creation options for an invitee; ``account`` None answers for an
        unusable token, with a decoy nothing can complete."""
        subject = Subject(account.id, name) if account else None
        ceremony = invite_begin(token, subject)
        return await self._issue(account, ceremony) if account else ceremony.response

    async def begin_sign_in(self, account: AccountRecord | None) -> dict:
        """Request options for the browser; ``account`` None answers for an
        unknown email, identically."""
        ceremony = login_begin()
        return await self._issue(account, ceremony) if account else ceremony.response

    async def complete_registration(
        self, account: AccountRecord, credential: PasskeyCredentialResponse
    ) -> Enrolled:
        """Store the new passkey. Trusts that the caller may add one to
        ``account``."""
        challenge = _live_challenge(account)
        try:
            verified = self._verifier.registration(credential, challenge)
        except Exception as exc:
            raise CeremonyFailed from exc
        await self._use_up(account, challenge)
        is_first = await self._passkeys.count_for_user(account.id) == 0
        passkey = await self._passkeys.add(
            {
                "user_id": account.id,
                "credential_id": verified.credential_id,
                "public_key": verified.public_key,
                "sign_count": verified.sign_count,
                "aaguid": verified.aaguid,
                "label": label_from_aaguid(verified.aaguid),
            }
        )
        return Enrolled(passkey_id=passkey["id"], is_first=is_first)

    async def complete_sign_in(
        self, account: AccountRecord | None, credential: PasskeyCredentialResponse
    ) -> str:
        """The id of the passkey that signed in, its use recorded.

        Takes None for an unknown email rather than leaving the caller to
        refuse it: known and unknown must do the same work until a registered
        passkey matches (#587), so the lookup runs for both. Proves possession
        only; whether the Member may sign in is the caller's to check, and only
        after this (#484).
        """
        try:
            credential_id = decode_challenge(credential.id)
        except ValueError as exc:  # binascii.Error, and non-ASCII input
            raise CeremonyFailed from exc
        passkey = await self._passkeys.find_credential(
            account.id if account else _NO_ACCOUNT, credential_id
        )
        if account is None or passkey is None:
            raise CeremonyFailed
        challenge = _live_challenge(account)
        try:
            sign_count = self._verifier.sign_in(
                credential, challenge, passkey["public_key"], passkey["sign_count"]
            )
        except Exception as exc:
            raise CeremonyFailed from exc
        # The passkey's row before the Account's, as erasure takes them: the
        # other order can deadlock with it. A refusal below undoes this, since
        # the caller rolls back.
        await self._passkeys.record_use(passkey["id"], sign_count, datetime.now(UTC))
        await self._use_up(account, challenge)
        return passkey["id"]

    async def _use_up(self, account: AccountRecord, challenge: str) -> None:
        """After verifying, so a failed attempt can be retried; refuses when a
        simultaneous request got here first."""
        if not await self._accounts.use_challenge(account.id, challenge):
            raise CeremonyFailed

    async def _issue(self, account: AccountRecord, ceremony: Ceremony) -> dict:
        await self._accounts.set_challenge(
            account.id, ceremony.challenge, datetime.now(UTC)
        )
        return ceremony.response
