import uuid
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, Field, field_validator

from app import config
from app.auth.account_repository import AbstractAccountRepository, AccountRecord
from app.auth.accounts import (
    account_for_email,
    account_for_member,
    may_sign_in,
    sign_in_email,
)
from app.auth.attempt_repository import AbstractAttemptRepository
from app.auth.auth_session_repository import (
    AbstractAuthSessionRepository,
)
from app.auth.auth_sessions import (
    end_auth_session,
    end_every_auth_session,
    start_auth_session,
)
from app.auth.db_models import Account
from app.auth.dependencies import (
    get_account_repo,
    get_admin_token_repo,
    get_attempt_repo,
    get_auth_session_repo,
    get_invite_repo,
    get_passkey_ceremony,
    get_passkey_repo,
    get_recovery_repo,
)
from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER, require_passkey_enrolment
from app.auth.invite_repository import AbstractInviteRepository
from app.auth.invite_service import (
    invite_redeem_begin,
    invite_redeem_complete,
    invite_status,
    mint_invite,
)
from app.auth.member_directory import member_directory_for
from app.auth.passkey_ceremony import PasskeyCeremony
from app.auth.passkey_repository import AbstractPasskeyRepository, PasskeyRecord
from app.auth.passkey_service import (
    MembershipBarred,
    add_passkey_begin,
    add_passkey_complete,
    login_passkey_begin,
    login_passkey_complete,
    refuse_registration,
)
from app.auth.rate_limiter import (
    PER_IP_LIMIT,
    limiter,
)
from app.auth.recovery_repository import (
    AbstractAdminTokenRepository,
    AbstractRecoveryRepository,
    AdminTokenRecord,
    RecoveryCodeRecord,
)
from app.auth.recovery_service import (
    MAX_SECRET_BYTES,
    admin_token_expiry,
    generate_admin_token_plaintext,
    generate_recovery_codes,
    hash_admin_token,
    hash_codes,
    is_admin_token_valid,
    match_secret,
)
from app.auth.schemas import (
    AccountClaims,
    AdminTokenRead,
    DetailRead,
    InviteCreateRequest,
    InviteListItem,
    InviteMintResponse,
    InviteRedeemBeginRequest,
    InviteRedeemCompleteRequest,
    InviteStatusRead,
    LenientEmail,
    PasskeyAddCompleteRequest,
    PasskeyBeginRequest,
    PasskeyLoginCompleteRequest,
    PasskeyRead,
    PasskeyRegisterCompleteRequest,
    PasskeyRegisterCompleteResponse,
    RecoveryCodesRead,
    RecoveryCodesStatusRead,
    RecoveryRedeemRead,
    SecurityStatusRead,
)
from app.auth.session_cookie import (
    clear_session_cookie,
    set_session_cookie,
    set_theme_cookie,
)
from app.core.request_ip import client_ip
from app.core.security_logger import log_security_event
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow

router = APIRouter(prefix="/auth", tags=["auth"])

_Accounts = Annotated[AbstractAccountRepository, Depends(get_account_repo)]
_Ceremony = Annotated[PasskeyCeremony, Depends(get_passkey_ceremony)]


@router.post("/logout", status_code=200)
async def logout(
    response: Response,
    repo: Annotated[AbstractAuthSessionRepository, Depends(get_auth_session_repo)],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
    access_token: Annotated[str | None, Cookie()] = None,
) -> DetailRead:
    if access_token is not None:
        await end_auth_session(repo, access_token)
        await uow.commit()
    clear_session_cookie(response)
    return DetailRead(detail="logged out")


@router.post("/sign-out-everywhere", status_code=200)
async def sign_out_everywhere(
    response: Response,
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    auth_sessions: Annotated[
        AbstractAuthSessionRepository, Depends(get_auth_session_repo)
    ],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> DetailRead:
    await end_every_auth_session(auth_sessions, claims.sub)
    await uow.commit()
    log_security_event("sign_out_everywhere", "success", user_id=claims.sub)
    clear_session_cookie(response)
    return DetailRead(detail="signed out everywhere")


@router.get("/me", response_model=AccountClaims)
async def me(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
) -> AccountClaims:
    return claims


@router.get("/admin-only", response_model=AccountClaims)
async def admin_only(
    claims: Annotated[AccountClaims, Depends(REQUIRE_ADMIN)],
) -> AccountClaims:
    return claims


@router.post("/register/passkey/complete", status_code=201)
@limiter.limit(PER_IP_LIMIT)
async def passkey_register_complete(
    request: Request,
    payload: PasskeyRegisterCompleteRequest,
) -> PasskeyRegisterCompleteResponse:
    """A decoy: Members join by invite only (#472).

    A submitted email was all that identified the caller, so anyone who knew a
    never-enrolled Member's address could become that Account's only passkey.
    Every request now gets the generic 401 the ceremony always gave for a bad
    credential, so the route answers as it did before for anyone probing it.

    Its begin is removed (404) rather than kept as a decoy too, though that
    shows a prober the pair is half-gone. A decoy begin hands the browser real
    creation options, so it would mint a passkey nobody could ever use, and for
    a known Member's email it would overwrite their pending sign-in challenge.
    #472 allows either; a visible 404 costs less than those.
    """
    refuse_registration()


async def _enrolment_email(account: Account, uow: AbstractUnitOfWork) -> str:
    email = await sign_in_email(uow.session, account.id)
    if email is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return email


# Adding a passkey to the caller's own Account (#443). Unlike the ceremony
# above, the Account comes from the session or recovery token, never from a
# submitted email.
@router.post("/passkeys/register/begin")
@limiter.limit(PER_IP_LIMIT)
async def passkey_add_begin(
    request: Request,
    account: Annotated[Account, Depends(require_passkey_enrolment)],
    ceremony: _Ceremony,
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> dict:
    email = await _enrolment_email(account, uow)
    options = await add_passkey_begin(AccountRecord.of(account), email, ceremony)
    await uow.commit()
    return options


@router.post("/passkeys/register/complete", status_code=201)
@limiter.limit(PER_IP_LIMIT)
async def passkey_add_complete(
    request: Request,
    payload: PasskeyAddCompleteRequest,
    account: Annotated[Account, Depends(require_passkey_enrolment)],
    ceremony: _Ceremony,
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
    auth_sessions: Annotated[
        AbstractAuthSessionRepository, Depends(get_auth_session_repo)
    ],
    authorization: Annotated[str | None, Header()] = None,
) -> PasskeyRegisterCompleteResponse:
    if authorization is not None and authorization.startswith("Bearer "):
        # Single use (#486): the recovery Auth Session ends with the passkey
        # it enrols. Deleted first, so the enrolment's commit carries both,
        # and a failed ceremony rolls the deletion back for a retry. Of two
        # concurrent enrolments with one token, the second delete waits on
        # the first's row lock and then finds nothing: that one is refused.
        if not await end_auth_session(
            auth_sessions, authorization.removeprefix("Bearer ")
        ):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    email = await _enrolment_email(account, uow)
    enrolled = await add_passkey_complete(
        AccountRecord.of(account), email, payload.credential, ceremony
    )
    await uow.commit()
    log_security_event("passkey_registered", "success", user_id=enrolled.sub)
    return enrolled


@router.get("/security-status")
async def security_status(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    repo: Annotated[AbstractPasskeyRepository, Depends(get_passkey_repo)],
) -> SecurityStatusRead:
    count = await repo.count_for_user(claims.sub)
    return SecurityStatusRead(passkey_count=count)


@router.post("/login/passkey/begin")
@limiter.limit(PER_IP_LIMIT)
async def passkey_login_begin(
    request: Request,
    payload: PasskeyBeginRequest,
    accounts: _Accounts,
    ceremony: _Ceremony,
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> dict:
    options = await login_passkey_begin(payload.email, accounts, ceremony)
    # For an unknown email too, with nothing written: the route cannot tell,
    # and one more shared step leaves less for timing to show.
    await uow.commit()
    return options


@router.post("/login/passkey/complete")
@limiter.limit(PER_IP_LIMIT)
async def passkey_login_complete(
    request: Request,
    payload: PasskeyLoginCompleteRequest,
    response: Response,
    accounts: _Accounts,
    ceremony: _Ceremony,
    auth_sessions: Annotated[
        AbstractAuthSessionRepository, Depends(get_auth_session_repo)
    ],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> DetailRead:
    try:
        signed_in = await login_passkey_complete(
            payload, accounts, ceremony, auth_sessions
        )
        await uow.commit()
    except MembershipBarred as exc:
        # Raising rolls back, which would leave the challenge live to be sent
        # again once the Member is reinstated.
        await uow.commit()
        log_security_event("login_passkey", "failure")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Membership is archived or suspended",
        ) from exc
    except Exception:
        log_security_event("login_passkey", "failure")
        raise
    log_security_event("login_passkey", "success", user_id=signed_in.account.id)
    set_session_cookie(response, signed_in.token)
    # Seed the readable theme cookie at login, not just on the preferences
    # endpoints: on a client that has never seen this user it is the only thing
    # that stops the shell painting the wrong theme and flipping (#324).
    set_theme_cookie(response, signed_in.account.theme)
    return DetailRead(detail="logged in")


class _LabelUpdate(BaseModel):
    label: str = Field(..., min_length=1, max_length=255)


def _passkey_to_response(record: PasskeyRecord) -> PasskeyRead:
    return PasskeyRead(
        id=record.id,
        label=record.label,
        aaguid=record.aaguid,
        created_at=record.created_at,
        last_used_at=record.last_used_at,
    )


@router.get("/passkeys")
async def list_passkeys(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    repo: Annotated[AbstractPasskeyRepository, Depends(get_passkey_repo)],
) -> list[PasskeyRead]:
    records = await repo.list_for_user(claims.sub)
    return [_passkey_to_response(r) for r in records]


@router.patch("/passkeys/{passkey_id}")
async def update_passkey_label(
    passkey_id: uuid.UUID,
    payload: _LabelUpdate,
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    repo: Annotated[AbstractPasskeyRepository, Depends(get_passkey_repo)],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> PasskeyRead:
    record = await repo.get(str(passkey_id))
    if record is None or record.user_id != claims.sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    updated = await repo.update_label(str(passkey_id), claims.sub, payload.label)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    await uow.commit()
    return _passkey_to_response(updated)


@router.delete("/passkeys/{passkey_id}", status_code=204)
async def delete_passkey(
    passkey_id: uuid.UUID,
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    repo: Annotated[AbstractPasskeyRepository, Depends(get_passkey_repo)],
    recovery_repo: Annotated[AbstractRecoveryRepository, Depends(get_recovery_repo)],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> None:
    record = await repo.get(str(passkey_id))
    if record is None or record.user_id != claims.sub:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    count = await repo.count_for_user(claims.sub)
    if count <= 1:
        unused = await recovery_repo.count_unused(claims.sub)
        if unused == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot delete your only passkey without recovery codes",
            )
    # The Auth Sessions this passkey signed in go with it (FK cascade).
    await repo.delete(str(passkey_id), claims.sub)
    await uow.commit()
    log_security_event("passkey_deleted", "success", user_id=claims.sub)


@router.post("/recovery/codes/generate", status_code=200)
async def generate_codes(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    recovery_repo: Annotated[AbstractRecoveryRepository, Depends(get_recovery_repo)],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> RecoveryCodesRead:
    if await recovery_repo.has_active_set(claims.sub):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Recovery codes already exist. Use regenerate to replace them.",
        )
    codes = generate_recovery_codes()
    hashes = await hash_codes(codes)
    set_id = str(uuid.uuid4())
    await recovery_repo.create_codes(claims.sub, hashes, set_id)
    await uow.commit()
    return RecoveryCodesRead(codes=codes)


@router.post("/recovery/codes/regenerate", status_code=200)
async def regenerate_codes(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    recovery_repo: Annotated[AbstractRecoveryRepository, Depends(get_recovery_repo)],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> RecoveryCodesRead:
    await recovery_repo.invalidate_all(claims.sub)
    codes = generate_recovery_codes()
    hashes = await hash_codes(codes)
    set_id = str(uuid.uuid4())
    await recovery_repo.create_codes(claims.sub, hashes, set_id)
    await uow.commit()
    return RecoveryCodesRead(codes=codes)


@router.get("/recovery/codes/status", status_code=200)
async def recovery_codes_status(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    recovery_repo: Annotated[AbstractRecoveryRepository, Depends(get_recovery_repo)],
) -> RecoveryCodesStatusRead:
    unused_count = await recovery_repo.count_unused(claims.sub)
    has_set = await recovery_repo.has_active_set(claims.sub)
    return RecoveryCodesStatusRead(unused_count=unused_count, has_set=has_set)


class _RedeemRequest(BaseModel):
    email: LenientEmail
    code: str = Field(..., min_length=1)

    @field_validator("code")
    @classmethod
    def _fits_bcrypt(cls, code: str) -> str:
        if len(code.encode()) > MAX_SECRET_BYTES:
            raise ValueError(f"code must be at most {MAX_SECRET_BYTES} bytes")
        return code


@router.post("/recovery/redeem", status_code=200)
@limiter.limit(PER_IP_LIMIT)
async def redeem_recovery_code(
    request: Request,
    payload: _RedeemRequest,
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
    recovery_repo: Annotated[AbstractRecoveryRepository, Depends(get_recovery_repo)],
    attempt_repo: Annotated[AbstractAttemptRepository, Depends(get_attempt_repo)],
    admin_token_repo: Annotated[
        AbstractAdminTokenRepository, Depends(get_admin_token_repo)
    ],
    auth_sessions: Annotated[
        AbstractAuthSessionRepository, Depends(get_auth_session_repo)
    ],
) -> RecoveryRedeemRead:
    ip = client_ip(request)

    user = await account_for_email(uow.session, payload.email)
    if user is not None and not await may_sign_in(uow.session, user.id):
        user = None
    # An unknown or barred email has nothing to check, and a locked-out
    # Account only its live admin tokens -- too long to guess, so nothing a
    # lockout guards (#580) -- but each checks the code all the same: it
    # costs and answers as a bad code does, so none of them says the email
    # has an Account (#588).
    locked = user is not None and await attempt_repo.is_locked_out(user.id)
    codes: list[RecoveryCodeRecord] = []
    admin_tokens: list[AdminTokenRecord] = []
    if user is not None:
        admin_tokens = await admin_token_repo.get_live_admin_tokens_for_account(user.id)
    if user is not None and not locked:
        codes = await recovery_repo.get_unused_codes_with_hash(user.id)
    match = await match_secret(payload.code, codes, admin_tokens)

    if user is None or (locked and match is None):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    # No match falls through to the failure branch. So does a match another
    # request used up first: by now it is a used code, and answers as one.
    redeemed = False
    if isinstance(match, RecoveryCodeRecord):
        redeemed = await recovery_repo.mark_used(match.id)
    elif match is not None and is_admin_token_valid(match):
        redeemed = await admin_token_repo.mark_admin_token_used(match.id)
    if not redeemed:
        await attempt_repo.log_attempt(user.id, ip, success=False)
        await uow.commit()
        log_security_event("recovery_redeem", "failure", user_id=user.id)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    await attempt_repo.log_attempt(user.id, ip, success=True)
    token = await start_auth_session(auth_sessions, user.id, kind="recovery")
    await uow.commit()
    log_security_event("recovery_redeem", "success", user_id=user.id)
    return RecoveryRedeemRead(access_token=token, token_type="bearer")


class _AdminTokenRequest(BaseModel):
    # The Member the admin is looking at (#445); the token is for their
    # Account.
    member_id: uuid.UUID


@router.post("/recovery/admin-token", status_code=200)
async def generate_admin_token(
    payload: _AdminTokenRequest,
    claims: Annotated[AccountClaims, Depends(REQUIRE_ADMIN)],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
    admin_token_repo: Annotated[
        AbstractAdminTokenRepository, Depends(get_admin_token_repo)
    ],
) -> AdminTokenRead:
    # A Member who never registered has no Account, and nothing to recover;
    # redemption refuses an archived or suspended one (#484), so a token for
    # it would be a dud.
    user = await account_for_member(uow.session, str(payload.member_id))
    if user is None or not await may_sign_in(uow.session, user.id):
        log_security_event(
            "admin_token_generated",
            "failure",
            user_id=claims.sub,
            detail={"target_member_id": str(payload.member_id)},
        )
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="There is no account to recover for this member",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This member is archived or suspended and cannot sign in, "
                "so a recovery token could not be used"
            ),
        )

    plaintext = generate_admin_token_plaintext()
    token_hash = await hash_admin_token(plaintext)
    expires_at = admin_token_expiry()

    await admin_token_repo.create_admin_token(
        user_id=user.id,
        created_by_id=claims.sub,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    await uow.commit()
    log_security_event(
        "admin_token_generated",
        "success",
        user_id=claims.sub,
        detail={"target_user_id": user.id},
    )
    return AdminTokenRead(token=plaintext)


# ---------------------------------------------------------------------------
# Admin-issued invite tokens (#257)
# ---------------------------------------------------------------------------


@router.post("/admin/invites", status_code=201, response_model=InviteMintResponse)
async def mint_invite_route(
    payload: InviteCreateRequest,
    claims: Annotated[AccountClaims, Depends(REQUIRE_ADMIN)],
    repo: Annotated[AbstractInviteRepository, Depends(get_invite_repo)],
    accounts: _Accounts,
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> InviteMintResponse:
    minted = await mint_invite(payload, claims.sub, repo, accounts, uow)
    await uow.commit()
    log_security_event("invite_minted", "success", user_id=claims.sub)
    return minted


@router.get("/admin/invites", response_model=list[InviteListItem])
async def list_invites_route(
    claims: Annotated[AccountClaims, Depends(REQUIRE_ADMIN)],
    repo: Annotated[AbstractInviteRepository, Depends(get_invite_repo)],
) -> list[InviteListItem]:
    records = await repo.list()
    return [
        InviteListItem(
            id=record.id,
            email=record.email,
            first_name=record.first_name,
            surname=record.surname,
            status=invite_status(record),
            issued_by=record.issued_by,
            expires_at=record.expires_at,
            redeemed_at=record.redeemed_at,
            revoked_at=record.revoked_at,
            created_at=record.created_at,
        )
        for record in records
    ]


@router.post("/admin/invites/{invite_id}/revoke")
async def revoke_invite_route(
    invite_id: uuid.UUID,
    claims: Annotated[AccountClaims, Depends(REQUIRE_ADMIN)],
    repo: Annotated[AbstractInviteRepository, Depends(get_invite_repo)],
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> InviteStatusRead:
    existing = await repo.get(str(invite_id))
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    updated = await repo.mark_revoked(str(invite_id))
    if updated is None:
        # Read again: it may have been redeemed since the read above.
        current = await repo.get(str(invite_id))
        if current is not None and current.redeemed_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Invite has already been redeemed",
            )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    await uow.commit()
    log_security_event("invite_revoked", "success", user_id=claims.sub)
    return InviteStatusRead(id=updated.id, status=invite_status(updated))


@router.post("/invites/redeem/begin")
@limiter.limit(PER_IP_LIMIT)
async def invite_redeem_begin_route(
    request: Request,
    payload: InviteRedeemBeginRequest,
    invites: Annotated[AbstractInviteRepository, Depends(get_invite_repo)],
    accounts: _Accounts,
    ceremony: _Ceremony,
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> dict:
    options = await invite_redeem_begin(payload.token, invites, accounts, ceremony, uow)
    # For an unusable token too, as for an unknown email in sign-in.
    await uow.commit()
    return options


@router.post("/invites/redeem/complete", status_code=201)
@limiter.limit(PER_IP_LIMIT)
async def invite_redeem_complete_route(
    request: Request,
    payload: InviteRedeemCompleteRequest,
    invites: Annotated[AbstractInviteRepository, Depends(get_invite_repo)],
    accounts: _Accounts,
    ceremony: _Ceremony,
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> PasskeyRegisterCompleteResponse:
    redeemed = await invite_redeem_complete(payload, invites, accounts, ceremony)
    await uow.commit()
    log_security_event("invite_redeemed", "success", user_id=redeemed.sub)
    return redeemed


# ---------------------------------------------------------------------------
# Test-only credential-free login
#
# This endpoint mints an admin session cookie for any email with no credential
# whatsoever. It exists so the Playwright suite can get an authenticated
# browser without a WebAuthn ceremony.
#
# It is registered *conditionally* rather than gated inside the handler: if the
# route does not exist in a production build, no env var, config mistake or
# future refactor of the handler body can turn it back into an auth bypass.
# ---------------------------------------------------------------------------

if config.ALLOW_TEST_AUTH:

    class _TestLoginRequest(BaseModel):
        email: LenientEmail
        role: Literal["admin", "member"] = "admin"
        # e2e helpers pick an Account id up front: the first sign-in creates
        # the Account with it, a later one signs that Account in again.
        sub: str | None = None
        first_name: str = "Test"
        surname: str = "User"

    class _TestLoginRead(BaseModel):
        detail: str
        sub: str

    @router.post("/login/test", status_code=200)
    async def test_login(
        payload: _TestLoginRequest,
        response: Response,
        uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
        auth_sessions: Annotated[
            AbstractAuthSessionRepository, Depends(get_auth_session_repo)
        ],
    ) -> _TestLoginRead:
        """Create-or-get a Member and its Account, and sign it in.

        Test builds only. Every Account belongs to a Member (#432), so the
        Member is created too when the email has none.
        """
        user = await account_for_email(uow.session, payload.email)
        if user is None and payload.sub is not None:
            user = await uow.session.get(Account, payload.sub)
        if user is None:
            member_id = await member_directory_for(uow).ensure_member(
                payload.email, payload.first_name, payload.surname
            )
            user = Account(
                id=payload.sub or str(uuid.uuid4()),
                member_id=member_id,
                role=payload.role,
            )
            uow.session.add(user)
            await uow.session.flush()
        token = await start_auth_session(auth_sessions, user.id)
        await uow.commit()
        set_session_cookie(response, token)
        set_theme_cookie(response, user.theme)
        return _TestLoginRead(detail="logged in", sub=user.id)
