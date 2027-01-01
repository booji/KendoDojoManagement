from datetime import datetime
from typing import Annotated, Literal

import email_validator as _ev
from pydantic import BaseModel, BeforeValidator, Field

# The longest an address can be (RFC 5321).
_MAX_EMAIL_LENGTH = 254


def _validate_email(v: object) -> str:
    if not isinstance(v, str):
        raise ValueError("email must be a string")
    # Before parsing, whose cost grows much faster than the length and holds up
    # every other request meanwhile (#730).
    if len(v) > _MAX_EMAIL_LENGTH:
        raise ValueError(f"email must be at most {_MAX_EMAIL_LENGTH} characters")
    result = _ev.validate_email(v, check_deliverability=False, test_environment=True)
    # `normalized` lowercases only the domain. Every writer and lookup goes
    # through here and compares exactly, so the whole address is folded (#592).
    return result.normalized.lower()


LenientEmail = Annotated[str, BeforeValidator(_validate_email)]


# What an Auth Session is for (#486): signing in, or a recovery token good
# only for enrolling one passkey.
AuthSessionKind = Literal["sign_in", "recovery"]


class AccountClaims(BaseModel):
    sub: str  # Account id
    email: str
    role: Literal["admin", "member"]
    recovery_session: bool = False


class PasskeyBeginRequest(BaseModel):
    email: LenientEmail


class SetupBeginRequest(PasskeyBeginRequest):
    """The first-admin claim names a kendoka, not just an address (#432):
    the claim creates their Member and Account together."""

    first_name: str = Field(..., min_length=1, max_length=100)
    surname: str = Field(..., min_length=1, max_length=100)


class PasskeyCredentialResponse(BaseModel):
    id: str
    rawId: str
    response: dict
    type: str


class PasskeyRegisterCompleteRequest(BaseModel):
    email: LenientEmail
    credential: PasskeyCredentialResponse


class PasskeyAddCompleteRequest(BaseModel):
    """No email: the Account comes from the caller's session (#443)."""

    credential: PasskeyCredentialResponse


class PasskeyLoginCompleteRequest(BaseModel):
    email: LenientEmail
    credential: PasskeyCredentialResponse


class PasskeyRegisterCompleteResponse(AccountClaims):
    show_nudge: bool


class PasskeyRead(BaseModel):
    id: str
    label: str
    aaguid: str | None
    created_at: datetime
    last_used_at: datetime | None


class SecurityStatusRead(BaseModel):
    passkey_count: int


class DetailRead(BaseModel):
    """What a route with nothing else to return says it did."""

    detail: str


# --- Invites (#257) ---------------------------------------------------------


InviteStatus = Literal["pending", "redeemed", "expired", "revoked"]


class InviteCreateRequest(BaseModel):
    email: LenientEmail
    first_name: str = Field(..., min_length=1, max_length=100)
    surname: str = Field(..., min_length=1, max_length=100)


class InviteMintResponse(BaseModel):
    """Returned exactly once, at mint time -- the only place the plaintext
    invite token is ever exposed."""

    id: str
    email: str
    token: str
    link: str
    expires_at: datetime


class InviteListItem(BaseModel):
    id: str
    email: str
    first_name: str
    surname: str
    status: InviteStatus
    issued_by: str | None
    expires_at: datetime
    redeemed_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class InviteStatusRead(BaseModel):
    id: str
    status: InviteStatus


class InviteRedeemBeginRequest(BaseModel):
    token: str = Field(..., min_length=1)


class InviteRedeemCompleteRequest(BaseModel):
    token: str = Field(..., min_length=1)
    credential: PasskeyCredentialResponse


# --- Recovery codes and admin recovery tokens -------------------------------


class RecoveryCodesRead(BaseModel):
    """A new set of codes, in plain text: only their hashes are stored, so
    this is the one time they are shown."""

    codes: list[str]


class RecoveryCodesStatusRead(BaseModel):
    unused_count: int
    has_set: bool


class RecoveryRedeemRead(BaseModel):
    """``access_token`` names a recovery Auth Session, good only for enrolling
    one passkey."""

    access_token: str
    token_type: Literal["bearer"]


class AdminTokenRead(BaseModel):
    """A new admin recovery token, in plain text: only its hash is stored, so
    this is the one time it is shown."""

    token: str
