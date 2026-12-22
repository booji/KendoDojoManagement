"""Who may enrol a passkey or sign in with one, flow by flow.

The ceremony itself, challenge to stored passkey, is ``passkey_ceremony``'s.
"""

from typing import NoReturn

from fastapi import HTTPException, status

from app.auth.account_repository import AbstractAccountRepository, AccountRecord
from app.auth.auth_session_repository import AbstractAuthSessionRepository
from app.auth.auth_sessions import start_auth_session
from app.auth.member_directory import member_directory_for
from app.auth.passkey_ceremony import CeremonyFailed, Enrolled, PasskeyCeremony
from app.auth.schemas import (
    PasskeyCredentialResponse,
    PasskeyLoginCompleteRequest,
    PasskeyRegisterCompleteRequest,
    PasskeyRegisterCompleteResponse,
    TokenResponse,
)
from app.core.security_logger import log_security_event
from app.db.unit_of_work import AbstractUnitOfWork

# The one generic failure for every passkey flow, invite redemption included:
# it must never say which case occurred, nor differ between flows.
AUTH_FAILED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication failed"
)


def refuse_registration(account_id: str | None = None) -> NoReturn:
    """Refuse a registration with the generic failure. The specific reason is
    never given: a 400 for "no pending challenge", say, is only reachable for
    an Account that exists, which makes it an enumeration oracle. The register
    decoy's whole answer too (#472)."""
    log_security_event("passkey_registered", "failure", user_id=account_id)
    raise AUTH_FAILED


async def register_passkey_begin(
    email: str,
    first_name: str,
    surname: str,
    accounts: AbstractAccountRepository,
    ceremony: PasskeyCeremony,
    uow: AbstractUnitOfWork,
) -> dict:
    """Begin the first-admin claim ceremony (ADR-0003), creating the first
    Admin's Member as well as their Account (#432): there is no sign-in without
    a kendoka, the first Admin included.

    Only the setup router calls this, after checking the pre-provisioned
    SETUP_TOKEN and that the instance is unclaimed. There is no anonymous
    registration: every other Member joins by invite (#472).

    An existing archived or suspended Member is refused here, as complete
    would refuse them, before the browser is asked for a passkey (#484).

    The Account is created as a member: admin is granted when the claim
    *completes* (app/routers/setup.py), never when it begins. A claim begun
    under one address and finished under another leaves the first attempt's
    Member and Account behind with no passkey, and an admin role on that
    leftover would be an admin account for whoever later completed it.
    """
    directory = member_directory_for(uow)
    if await directory.barred_status(email) is not None:
        refuse_registration()
    member_id = await directory.ensure_member(email, first_name, surname, claim=True)
    account = await accounts.find_by_member(member_id) or await accounts.create(
        member_id
    )
    options = await ceremony.begin_registration(account, email)
    await uow.commit()
    return options


async def register_passkey_complete(
    payload: PasskeyRegisterCompleteRequest,
    accounts: AbstractAccountRepository,
    ceremony: PasskeyCeremony,
    uow: AbstractUnitOfWork,
) -> tuple[AccountRecord, Enrolled]:
    """Complete the first-admin claim ceremony begun by register_passkey_begin.
    Same callers, same gate."""
    account = await accounts.find_by_email(payload.email)
    if account is None:
        refuse_registration()

    # Only an Account nobody has enrolled yet: the claim must never hand an
    # Account someone holds to whoever holds the setup token. Adding a passkey to
    # an enrolled Account goes through add_passkey_*, which takes the Account
    # from the session.
    if await accounts.is_enrolled(account.id):
        refuse_registration(account.id)

    # The claim reuses an existing Member with this email. An archived or
    # suspended one would become an Admin who can never sign in, and closing
    # setup behind them would lock the dojo out (#484). Refused before the
    # passkey is stored, so setup stays open.
    if not await accounts.may_sign_in(account.id):
        refuse_registration(account.id)

    return account, await _enrol(account, payload.credential, ceremony, uow)


async def add_passkey_begin(
    account: AccountRecord,
    email: str,
    ceremony: PasskeyCeremony,
    uow: AbstractUnitOfWork,
) -> dict:
    """Begin adding a passkey to an Account the caller has already proved is
    theirs (a session, or a recovery token), never one named by a submitted
    email (#443, #472)."""
    options = await ceremony.begin_registration(account, email)
    await uow.commit()
    return options


async def add_passkey_complete(
    account: AccountRecord,
    email: str,
    credential: PasskeyCredentialResponse,
    ceremony: PasskeyCeremony,
    uow: AbstractUnitOfWork,
) -> PasskeyRegisterCompleteResponse:
    """Complete add_passkey_begin. Trusts, as it does, that the Account is the
    caller's."""
    enrolled = await _enrol(account, credential, ceremony, uow)
    return PasskeyRegisterCompleteResponse(
        sub=account.id,
        email=email,
        role=account.role,
        show_nudge=enrolled.is_first,
    )


async def _enrol(
    account: AccountRecord,
    credential: PasskeyCredentialResponse,
    ceremony: PasskeyCeremony,
    uow: AbstractUnitOfWork,
) -> Enrolled:
    try:
        enrolled = await ceremony.complete_registration(account, credential)
    except CeremonyFailed:
        refuse_registration(account.id)
    await uow.commit()
    log_security_event("passkey_registered", "success", user_id=account.id)
    return enrolled


async def login_passkey_begin(
    email: str,
    accounts: AbstractAccountRepository,
    ceremony: PasskeyCeremony,
    uow: AbstractUnitOfWork,
) -> dict:
    """Begin a sign-in, whether or not `email` is known."""
    account = await accounts.find_by_email(email)
    options = await ceremony.begin_sign_in(account)
    if account is not None:
        await uow.commit()
    return options


async def login_passkey_complete(
    payload: PasskeyLoginCompleteRequest,
    accounts: AbstractAccountRepository,
    ceremony: PasskeyCeremony,
    auth_sessions: AbstractAuthSessionRepository,
    uow: AbstractUnitOfWork,
) -> TokenResponse:
    account = await accounts.find_by_email(payload.email)
    try:
        passkey_id = await ceremony.complete_sign_in(account, payload.credential)
    except CeremonyFailed as exc:
        raise AUTH_FAILED from exc
    assert account is not None  # the ceremony refuses an unknown email

    # Deliberately after the ceremony, not before (#484). Refusing a barred
    # Member before the passkey is checked lets anyone tell "archived or
    # suspended Member" from "unknown email" with one junk credential. Now
    # possession is proven, this tells the caller nothing they could not
    # already infer about their own membership.
    if not await accounts.may_sign_in(account.id):
        await uow.commit()  # the challenge is used up all the same
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Membership is archived or suspended",
        )

    token = await start_auth_session(auth_sessions, account.id, passkey_id)
    await uow.commit()

    log_security_event("login_passkey", "success", user_id=account.id)
    return TokenResponse(access_token=token, theme=account.theme)
