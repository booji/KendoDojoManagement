"""The passkey ceremony module, called directly (#647).

A stub verifier stands in for WebAuthn, so these tests are about what the
module owns: which challenge a response is checked against, when one is too old
or already used, and what is stored. No database.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app import config
from app.auth.passkey_ceremony import CeremonyFailed, PasskeyCeremony
from app.auth.schemas import PasskeyCredentialResponse
from app.auth.webauthn_verifier import VerifiedRegistration
from tests.fake_repositories import (
    InMemoryAccountRepository,
    InMemoryPasskeyRepository,
)

# base64url of b"credential-id"
_CREDENTIAL = PasskeyCredentialResponse(
    id="Y3JlZGVudGlhbC1pZA",
    rawId="Y3JlZGVudGlhbC1pZA",
    response={},
    type="public-key",
)


class StubVerifier:
    """Accepts any response, unless ``refuses``; remembers the challenge."""

    def __init__(self) -> None:
        self.refuses = False
        self.challenges: list[str] = []

    def _check(self, challenge: str) -> None:
        self.challenges.append(challenge)
        if self.refuses:
            raise ValueError("signature does not verify")

    def registration(
        self, credential: PasskeyCredentialResponse, challenge: str
    ) -> VerifiedRegistration:
        self._check(challenge)
        return VerifiedRegistration(
            credential_id=b"credential-id",
            public_key=b"public-key",
            sign_count=0,
            aaguid=None,
        )

    def sign_in(
        self,
        credential: PasskeyCredentialResponse,
        challenge: str,
        public_key: bytes,
        sign_count: int,
    ) -> int:
        self._check(challenge)
        return sign_count + 1


@pytest.fixture()
def accounts() -> InMemoryAccountRepository:
    return InMemoryAccountRepository()


@pytest.fixture()
def passkeys() -> InMemoryPasskeyRepository:
    return InMemoryPasskeyRepository()


@pytest.fixture()
def verifier() -> StubVerifier:
    return StubVerifier()


@pytest.fixture()
def ceremony(accounts, passkeys, verifier) -> PasskeyCeremony:
    return PasskeyCeremony(accounts, passkeys, verifier)


async def test_a_registration_is_checked_against_the_challenge_it_was_issued(
    ceremony, accounts, passkeys, verifier
) -> None:
    account = accounts.seed()
    options = await ceremony.begin_registration(account, "musashi@dojo.test")

    enrolled = await ceremony.complete_registration(
        accounts.get(account.id), _CREDENTIAL
    )

    assert verifier.challenges == [options["publicKey"]["challenge"]]
    [stored] = await passkeys.list_for_user(account.id)
    assert stored["id"] == enrolled.passkey_id
    assert stored["credential_id"] == b"credential-id"
    assert enrolled.is_first


async def _pending(ceremony, accounts, state: str):
    """An Account whose challenge is missing, expired or already used."""
    account = accounts.seed()
    if state != "missing":
        await ceremony.begin_registration(account, "musashi@dojo.test")
    if state == "expired":
        too_old = timedelta(seconds=config.WEBAUTHN_CHALLENGE_TTL_SECONDS + 1)
        stored = accounts.get(account.id)
        await accounts.set_challenge(
            account.id, stored.pending_challenge, datetime.now(UTC) - too_old
        )
    if state == "replayed":
        await ceremony.complete_registration(accounts.get(account.id), _CREDENTIAL)
    return accounts.get(account.id)


@pytest.mark.parametrize("state", ["missing", "expired", "replayed"])
async def test_a_registration_without_a_live_challenge_is_refused(
    ceremony, accounts, passkeys, verifier, state
) -> None:
    account = await _pending(ceremony, accounts, state)
    before = await passkeys.list_for_user(account.id)
    verifier.challenges.clear()

    with pytest.raises(CeremonyFailed):
        await ceremony.complete_registration(account, _CREDENTIAL)

    assert verifier.challenges == [], "refused before verifying"
    assert await passkeys.list_for_user(account.id) == before


async def test_a_registration_that_does_not_verify_is_refused_and_can_be_retried(
    ceremony, accounts, passkeys, verifier
) -> None:
    account = accounts.seed()
    await ceremony.begin_registration(account, "musashi@dojo.test")
    verifier.refuses = True

    with pytest.raises(CeremonyFailed) as failure:
        await ceremony.complete_registration(accounts.get(account.id), _CREDENTIAL)
    assert str(failure.value) == ""
    assert await passkeys.list_for_user(account.id) == []

    verifier.refuses = False
    await ceremony.complete_registration(accounts.get(account.id), _CREDENTIAL)


async def test_only_the_first_passkey_is_reported_as_the_first(
    ceremony, accounts, passkeys
) -> None:
    account = accounts.seed()
    passkeys.seed(user_id=account.id, credential_id=b"another")
    await ceremony.begin_registration(account, "musashi@dojo.test")

    enrolled = await ceremony.complete_registration(
        accounts.get(account.id), _CREDENTIAL
    )

    assert not enrolled.is_first


async def test_a_sign_in_is_checked_against_its_challenge_and_recorded(
    ceremony, accounts, passkeys, verifier
) -> None:
    account = accounts.seed()
    passkey = passkeys.seed(user_id=account.id, sign_count=4)
    options = await ceremony.begin_sign_in(account)

    used = await ceremony.complete_sign_in(accounts.get(account.id), _CREDENTIAL)

    assert used == passkey["id"]
    assert verifier.challenges == [options["publicKey"]["challenge"]]
    stored = await passkeys.get(passkey["id"])
    assert stored["sign_count"] == 5
    assert stored["last_used_at"] is not None


@pytest.mark.parametrize("state", ["missing", "expired", "replayed"])
async def test_a_sign_in_without_a_live_challenge_is_refused(
    ceremony, accounts, passkeys, verifier, state
) -> None:
    account = await _pending(ceremony, accounts, state)
    passkey = passkeys.seed(user_id=account.id, credential_id=b"credential-id")
    verifier.challenges.clear()

    with pytest.raises(CeremonyFailed):
        await ceremony.complete_sign_in(account, _CREDENTIAL)

    assert verifier.challenges == [], "refused before verifying"
    assert await passkeys.get(passkey["id"]) == passkey


async def test_a_sign_in_that_does_not_verify_is_refused_and_not_recorded(
    ceremony, accounts, passkeys, verifier
) -> None:
    account = accounts.seed()
    passkey = passkeys.seed(user_id=account.id)
    await ceremony.begin_sign_in(account)
    verifier.refuses = True

    with pytest.raises(CeremonyFailed):
        await ceremony.complete_sign_in(accounts.get(account.id), _CREDENTIAL)

    assert await passkeys.get(passkey["id"]) == passkey


async def test_another_accounts_passkey_does_not_sign_in(
    ceremony, accounts, passkeys
) -> None:
    account = accounts.seed()
    passkeys.seed(user_id=accounts.seed("kojiro@dojo.test").id)
    await ceremony.begin_sign_in(account)

    with pytest.raises(CeremonyFailed):
        await ceremony.complete_sign_in(accounts.get(account.id), _CREDENTIAL)


async def test_an_unknown_email_costs_the_lookup_a_known_one_does(
    ceremony, passkeys, monkeypatch
) -> None:
    """No Account still means one credential lookup, so the missing query does
    not tell a caller the email is unknown (#587)."""
    lookups: list[bytes] = []
    find = passkeys.find_credential

    async def counted(user_id: str, credential_id: bytes):
        lookups.append(credential_id)
        return await find(user_id, credential_id)

    monkeypatch.setattr(passkeys, "find_credential", counted)

    with pytest.raises(CeremonyFailed):
        await ceremony.complete_sign_in(None, _CREDENTIAL)

    assert lookups == [b"credential-id"]


async def test_a_malformed_credential_id_is_refused(ceremony, accounts) -> None:
    malformed = _CREDENTIAL.model_copy(update={"id": "\u00e9"})
    with pytest.raises(CeremonyFailed):
        await ceremony.complete_sign_in(accounts.seed(), malformed)


async def test_an_unknown_account_begins_like_a_known_one(ceremony, accounts) -> None:
    """The decoys: the same shape, and nothing stored to complete against."""
    account = accounts.seed()
    known = await ceremony.begin_sign_in(account)
    unknown = await ceremony.begin_sign_in(None)
    assert known["publicKey"].keys() == unknown["publicKey"].keys()

    usable = await ceremony.begin_invite("token", account, "musashi@dojo.test")
    unusable = await ceremony.begin_invite("token", None, "")
    assert usable["publicKey"].keys() == unusable["publicKey"].keys()
    assert (
        accounts.get(account.id).pending_challenge == usable["publicKey"]["challenge"]
    )


async def test_a_challenge_read_by_two_requests_at_once_signs_in_only_one(
    ceremony, accounts, passkeys
) -> None:
    """Both read the Account while the challenge was live, so only using it up
    can tell them apart."""
    account = accounts.seed()
    await passkeys.add(
        {
            "user_id": account.id,
            "credential_id": b"credential-id",
            "public_key": b"public-key",
            "sign_count": 0,
        }
    )
    await ceremony.begin_sign_in(account)
    as_both_read_it = accounts.get(account.id)

    await ceremony.complete_sign_in(as_both_read_it, _CREDENTIAL)
    with pytest.raises(CeremonyFailed):
        await ceremony.complete_sign_in(as_both_read_it, _CREDENTIAL)


async def test_a_challenge_read_by_two_requests_at_once_enrols_only_one(
    ceremony, accounts, passkeys
) -> None:
    account = accounts.seed()
    await ceremony.begin_registration(account, "musashi@dojo.test")
    as_both_read_it = accounts.get(account.id)

    await ceremony.complete_registration(as_both_read_it, _CREDENTIAL)
    with pytest.raises(CeremonyFailed):
        await ceremony.complete_registration(as_both_read_it, _CREDENTIAL)

    assert await passkeys.count_for_user(account.id) == 1
