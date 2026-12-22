"""Checking what an authenticator answered (#647).

The one place `webauthn.verify_*` is called, so no flow can leave out user
verification. `tests/test_webauthn_ceremony_conventions.py` fails if another
appears.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import webauthn

from app import config
from app.auth.schemas import PasskeyCredentialResponse
from app.auth.webauthn_ceremony import (
    decode_challenge,
    to_authentication_credential,
    to_registration_credential,
)


@dataclass(frozen=True)
class VerifiedRegistration:
    credential_id: bytes
    public_key: bytes
    sign_count: int
    aaguid: str | None


@runtime_checkable
class WebAuthnVerifier(Protocol):
    """Both methods take the challenge as `Account.pending_challenge` stores
    it, and raise, whatever the exception, when the response does not verify."""

    def registration(
        self, credential: PasskeyCredentialResponse, challenge: str
    ) -> VerifiedRegistration: ...

    def sign_in(
        self,
        credential: PasskeyCredentialResponse,
        challenge: str,
        public_key: bytes,
        sign_count: int,
    ) -> int:
        """The passkey's new sign count."""
        ...


class PyWebAuthnVerifier:
    # `require_user_verification=True` in both: enforce, do not merely request.
    # py_webauthn defaults it to False and only checks authenticator-data's uv
    # bit when it is True, so without it the userVerification="required" that
    # begin advertises is decorative: a caller driving the API directly could
    # enrol or use a credential that performed no user verification at all.

    def registration(
        self, credential: PasskeyCredentialResponse, challenge: str
    ) -> VerifiedRegistration:
        verified = webauthn.verify_registration_response(
            credential=to_registration_credential(credential),
            expected_challenge=decode_challenge(challenge),
            expected_rp_id=config.WEBAUTHN_RP_ID,
            expected_origin=config.WEBAUTHN_ORIGIN,
            require_user_verification=True,
        )
        return VerifiedRegistration(
            credential_id=verified.credential_id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            aaguid=str(verified.aaguid) if verified.aaguid is not None else None,
        )

    def sign_in(
        self,
        credential: PasskeyCredentialResponse,
        challenge: str,
        public_key: bytes,
        sign_count: int,
    ) -> int:
        return webauthn.verify_authentication_response(
            credential=to_authentication_credential(credential),
            expected_challenge=decode_challenge(challenge),
            expected_rp_id=config.WEBAUTHN_RP_ID,
            expected_origin=config.WEBAUTHN_ORIGIN,
            credential_public_key=public_key,
            credential_current_sign_count=sign_count,
            require_user_verification=True,
        ).new_sign_count
