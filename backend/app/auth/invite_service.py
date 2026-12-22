"""Business logic for admin-issued invite tokens (#257).

Delivery is a copyable invite link only -- no SMTP, no email sending. Token
storage is a deterministic sha256 digest, not a per-row-salted bcrypt hash,
because redemption looks a row up by token alone with no scoping identity
(user/email) known ahead of time.

Redeeming an invite creates the Member row for that email if none exists,
then the Account that belongs to it (#432) -- the same convergence point the
#239 Member gate uses (see app.auth.member_directory.ensure_member). The redemption
endpoints reuse existing mechanisms rather than inventing new ones: an invalid
token (unknown, expired, revoked, or already-redeemed) must be
indistinguishable from a valid one on both response shape and latency, so the
shape comes from app.auth.webauthn_ceremony (#239/#267/#300) and the latency
floor from app.core.middleware (#255).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, NoReturn

from fastapi import HTTPException, status

from app import config
from app.auth.account_repository import AbstractAccountRepository, AccountRecord
from app.auth.invite_repository import AbstractInviteRepository
from app.auth.member_directory import member_directory_for
from app.auth.passkey_ceremony import CeremonyFailed, PasskeyCeremony
from app.auth.passkey_repository import AbstractPasskeyRepository
from app.auth.passkey_service import AUTH_FAILED
from app.auth.schemas import (
    InviteCreateRequest,
    InviteRedeemCompleteRequest,
    PasskeyRegisterCompleteResponse,
)
from app.core.security_logger import log_security_event
from app.db.unit_of_work import AbstractUnitOfWork

# How long a minted invite stays redeemable.
INVITE_EXPIRY_HOURS = 72


def generate_invite_token() -> str:
    return secrets.token_urlsafe(32)


def hash_invite_token(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


def invite_expiry() -> datetime:
    return datetime.now(UTC) + timedelta(hours=INVITE_EXPIRY_HOURS)


def invite_link(token: str) -> str:
    return f"{config.WEBAUTHN_ORIGIN}/invite/{token}"


def invite_status(
    record: dict[str, Any],
) -> Literal["pending", "redeemed", "expired", "revoked"]:
    if record.get("revoked_at") is not None:
        return "revoked"
    if record.get("redeemed_at") is not None:
        return "redeemed"
    expires_at = record["expires_at"]
    if isinstance(expires_at, str):
        expires_at = datetime.fromisoformat(expires_at)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at < datetime.now(UTC):
        return "expired"
    return "pending"


def _is_usable(record: dict[str, Any]) -> bool:
    return invite_status(record) == "pending"


async def mint_invite(
    payload: InviteCreateRequest,
    issued_by: str,
    repo: AbstractInviteRepository,
    accounts: AbstractAccountRepository,
    uow: AbstractUnitOfWork,
) -> dict[str, Any]:
    if await accounts.find_by_email(payload.email) is not None:
        # An invite must never be a way to attach a credential to a live
        # account: the link-holder would gain access and the account's owner
        # would never be told. Admin recovery tokens cover the legitimate
        # "this person needs to get back in" case, with the audit trail and
        # the deliberate admin action that implies.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "An account already exists for that email. Issue an admin "
                "recovery token instead of an invite."
            ),
        )

    membership_status = await member_directory_for(uow).barred_status(payload.email)
    if membership_status is not None:
        # Their Account could never sign in (#484), so the invite would only
        # mint a passkey that is refused at the door.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"That Member is {membership_status}, so they cannot sign in. "
                "Change their Membership Status before inviting them."
            ),
        )

    plaintext = generate_invite_token()
    record = await repo.add(
        {
            "email": payload.email,
            "first_name": payload.first_name,
            "surname": payload.surname,
            "token_hash": hash_invite_token(plaintext),
            "expires_at": invite_expiry(),
            "issued_by": issued_by,
        }
    )
    return {**record, "token": plaintext, "link": invite_link(plaintext)}


async def _create_invited_account(
    record: dict[str, Any],
    accounts: AbstractAccountRepository,
    uow: AbstractUnitOfWork,
) -> AccountRecord | None:
    """Create the invited Member's Account, or None if the email has one or
    its Member may not sign in.

    Either can change between minting and redemption, so refusing at mint
    time is not enough on its own. Returning None here makes the redemption
    path treat it like any other unusable invite, so a barred Member's browser
    is never asked for a passkey that complete would refuse (#484). Otherwise
    the Member is found or created first, because every Account belongs to
    one (#432).
    """
    directory = member_directory_for(uow)
    if await accounts.find_by_email(record["email"]) is not None:
        return None
    if await directory.barred_status(record["email"]) is not None:
        return None
    member_id = await directory.ensure_member(
        record["email"], record["first_name"], record["surname"]
    )
    return await accounts.create(member_id)


async def invite_redeem_begin(
    token: str,
    invites: AbstractInviteRepository,
    accounts: AbstractAccountRepository,
    ceremony: PasskeyCeremony,
    uow: AbstractUnitOfWork,
) -> dict:
    """Begin redemption for `token`, usable or not.

    Every unusable case -- unknown, expired, revoked, already-redeemed, an
    account that appeared for the invited email since minting, or a Member
    archived or suspended since then -- converges on
    no Account, and app.auth.webauthn_ceremony builds the response for
    both outcomes. The real and decoy bodies therefore cannot drift apart;
    see that module for the four shape rules and the three enumeration bugs
    that parity-by-convention produced (#239, #267, #300).

    Latency parity is a separate mechanism: app.core.middleware's
    ConstantTimeAuthMiddleware holds this endpoint to a fixed floor, because
    the real path's extra writes and the unit-of-work commit that follows
    this function are both observable.
    """
    record = await invites.get_by_token_hash(hash_invite_token(token))
    account = None
    if record is not None and _is_usable(record):
        account = await _create_invited_account(record, accounts, uow)
    name = record["email"] if record is not None else ""
    options = await ceremony.begin_invite(token, account, name)
    if account is not None:
        await uow.commit()
    return options


def _refuse(account_id: str | None = None) -> NoReturn:
    log_security_event("invite_redeemed", "failure", user_id=account_id)
    raise AUTH_FAILED


async def invite_redeem_complete(
    payload: InviteRedeemCompleteRequest,
    invites: AbstractInviteRepository,
    accounts: AbstractAccountRepository,
    passkeys: AbstractPasskeyRepository,
    ceremony: PasskeyCeremony,
    uow: AbstractUnitOfWork,
) -> PasskeyRegisterCompleteResponse:
    record = await invites.get_by_token_hash(hash_invite_token(payload.token))
    if record is None or not _is_usable(record):
        _refuse()

    account = await accounts.find_by_email(record["email"])
    if account is None:
        _refuse()

    # An invite may only ever establish the FIRST credential on the account it
    # created. If the account already has a passkey it is somebody's live
    # account, and adding another silently would hand the link-holder access
    # its owner never agreed to.
    if await passkeys.count_for_user(account.id) > 0:
        _refuse(account.id)

    # The Member may have been archived or suspended since minting (#484).
    if not await accounts.may_sign_in(account.id):
        _refuse(account.id)

    try:
        await ceremony.complete_registration(account, payload.credential)
    except CeremonyFailed:
        _refuse(account.id)

    if await invites.mark_redeemed(record["id"]) is None:
        # A concurrent redemption claimed the invite first. The conditional
        # update is the only point at which that is knowable, so refuse here
        # and let the uncommitted passkey roll back with the transaction.
        _refuse(account.id)
    await uow.commit()

    log_security_event("invite_redeemed", "success", user_id=account.id)
    return PasskeyRegisterCompleteResponse(
        sub=account.id,
        email=record["email"],
        role=account.role,
        show_nudge=True,
    )
