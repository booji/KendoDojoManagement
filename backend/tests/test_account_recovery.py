"""The account recovery module, called directly (#712).

What each attempt to recover an Account comes to, and what issuing a code or
token leaves behind, over in-memory repositories. What only PostgreSQL or the
route can show stays in test_recovery_redemption.py and
test_admin_recovery.py: races, timing, and that a recorded failure survives
the 401.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import bcrypt
import pytest

from app.auth import recovery_service
from app.auth.account_recovery import (
    AccountRecovery,
    CodesAlreadyIssued,
    MemberBarred,
    NoAccount,
    RedemptionFailed,
    RedemptionRefused,
)
from app.auth.auth_sessions import resolve_auth_session
from app.auth.schemas import AccountClaims
from tests.fake_repositories import (
    InMemoryAccountRepository,
    InMemoryAdminTokenRepository,
    InMemoryAttemptRepository,
    InMemoryAuthSessionRepository,
    InMemoryRecoveryRepository,
)

_EMAIL = "musashi@dojo.test"
_SECRET = "abcd-efgh-ijkl"
_IP = "203.0.113.7"


def _hashed(secret: str) -> str:
    return bcrypt.hashpw(secret.encode(), bcrypt.gensalt(4)).decode()


@pytest.fixture(autouse=True)
def cheap_bcrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recovery_service, "BCRYPT_ROUNDS", 4)


@pytest.fixture()
def accounts() -> InMemoryAccountRepository:
    return InMemoryAccountRepository()


@pytest.fixture()
def codes() -> InMemoryRecoveryRepository:
    return InMemoryRecoveryRepository()


@pytest.fixture()
def admin_tokens() -> InMemoryAdminTokenRepository:
    return InMemoryAdminTokenRepository()


@pytest.fixture()
def attempts(admin_tokens) -> InMemoryAttemptRepository:
    return InMemoryAttemptRepository(admin_tokens)


@pytest.fixture()
def auth_sessions() -> InMemoryAuthSessionRepository:
    return InMemoryAuthSessionRepository()


@pytest.fixture()
def recovery(accounts, codes, admin_tokens, attempts, auth_sessions) -> AccountRecovery:
    return AccountRecovery(accounts, codes, admin_tokens, attempts, auth_sessions)


async def test_an_issued_set_is_eight_codes_stored_only_as_hashes(
    recovery, accounts, codes
) -> None:
    account = accounts.seed()

    issued = await recovery.issue_codes(account.id)

    stored = await codes.get_unused_codes_with_hash(account.id)
    assert len(set(issued)) == len(stored) == 8
    assert len({code.set_id for code in stored}) == 1
    assert not {code.code_hash for code in stored} & set(issued)


async def test_a_set_is_not_issued_while_a_code_of_the_last_one_is_unused(
    recovery, accounts, codes
) -> None:
    account = accounts.seed()
    left = codes.seed(user_id=account.id)

    with pytest.raises(CodesAlreadyIssued):
        await recovery.issue_codes(account.id)

    assert await codes.get_all_for_user(account.id) == [left]


async def test_replacing_a_set_uses_up_the_codes_left_in_it(
    recovery, accounts, codes
) -> None:
    account = accounts.seed()
    left = codes.seed(user_id=account.id)

    issued = await recovery.replace_codes(account.id)

    unused = await codes.get_unused_codes_with_hash(account.id)
    assert len(issued) == len(unused) == 8
    assert left.id not in {code.id for code in unused}


@pytest.mark.parametrize("issuer_id", ["an-admin", None], ids=["Admin", "CLI"])
async def test_an_admin_token_is_stored_as_a_hash_that_lasts_an_hour(
    recovery, accounts, admin_tokens, issuer_id
) -> None:
    account = accounts.seed()

    plaintext = await recovery.issue_admin_token(account.id, issuer_id)

    [stored] = admin_tokens.all_for_account(account.id)
    assert plaintext and plaintext not in stored.token_hash
    assert stored.created_by_id == issuer_id
    lifetime = stored.expires_at - datetime.now(UTC)
    assert timedelta(minutes=59) < lifetime <= timedelta(minutes=60)


async def test_an_admin_token_is_refused_without_an_account(recovery) -> None:
    with pytest.raises(NoAccount):
        await recovery.issue_admin_token(None)


async def test_an_admin_token_is_refused_for_a_member_who_may_not_sign_in(
    recovery, accounts, admin_tokens
) -> None:
    account = accounts.seed(may_sign_in=False)

    with pytest.raises(MemberBarred):
        await recovery.issue_admin_token(account.id)

    assert admin_tokens.all_for_account(account.id) == []


async def test_a_recovery_code_buys_a_recovery_auth_session(
    recovery, accounts, codes, attempts, auth_sessions
) -> None:
    account = accounts.seed(_EMAIL)
    auth_sessions.seed_account(
        AccountClaims(sub=account.id, email=_EMAIL, role="member")
    )
    codes.seed(user_id=account.id, code_hash=_hashed("another-code"))
    codes.seed(user_id=account.id, code_hash=_hashed(_SECRET))
    attempts.seed_failures(account.id, 4)

    redeemed = await recovery.redeem(_EMAIL, _SECRET, _IP)

    assert redeemed.account_id == account.id
    claims = await resolve_auth_session(auth_sessions, redeemed.token)
    assert claims is not None and claims.sub == account.id
    assert claims.recovery_session
    [left] = await codes.get_unused_codes_with_hash(account.id)
    assert bcrypt.checkpw(b"another-code", left.code_hash.encode())
    # The success replaces the failures before it.
    logged = [(a.ip_address, a.success) for a in attempts.all_for_account(account.id)]
    assert logged == [(_IP, True)]


@pytest.mark.parametrize("failures", [0, 5], ids=["not locked out", "locked out"])
async def test_an_admin_token_redeems_even_in_a_lockout(
    recovery, accounts, admin_tokens, attempts, failures
) -> None:
    account = accounts.seed(_EMAIL)
    token = await recovery.issue_admin_token(account.id)
    attempts.seed_failures(account.id, failures)

    redeemed = await recovery.redeem(_EMAIL, token, _IP)

    assert redeemed.account_id == account.id
    [stored] = admin_tokens.all_for_account(account.id)
    assert stored.used_at is not None


@pytest.mark.parametrize("failures", [0, 4], ids=["first", "fifth"])
async def test_a_wrong_secret_is_a_recorded_failure(
    recovery, accounts, codes, attempts, failures
) -> None:
    account = accounts.seed(_EMAIL)
    code = codes.seed(user_id=account.id, code_hash=_hashed(_SECRET))
    attempts.seed_failures(account.id, failures)

    with pytest.raises(RedemptionFailed) as failed:
        await recovery.redeem(_EMAIL, "wrong-code-yyyy", _IP)

    assert failed.value.account_id == account.id
    latest = attempts.all_for_account(account.id)[failures:]
    assert [(a.ip_address, a.success) for a in latest] == [(_IP, False)]
    assert await codes.get_unused_codes_with_hash(account.id) == [code]


class _CodesTakenOnceRead(InMemoryRecoveryRepository):
    """Another request uses up every code just after this one reads them."""

    async def get_unused_codes_with_hash(self, user_id):
        unused = await super().get_unused_codes_with_hash(user_id)
        for code in unused:
            await self.mark_used(code.id)
        return unused


class _AdminTokensTakenOnceRead(InMemoryAdminTokenRepository):
    async def get_live_admin_tokens_for_account(self, user_id):
        live = await super().get_live_admin_tokens_for_account(user_id)
        for token in live:
            await self.mark_admin_token_used(token.id)
        return live


@pytest.mark.parametrize("kind", ["code", "admin token"])
async def test_a_secret_another_request_used_first_is_a_recorded_failure(
    accounts, auth_sessions, kind
) -> None:
    codes, admin_tokens = _CodesTakenOnceRead(), _AdminTokensTakenOnceRead()
    attempts = InMemoryAttemptRepository(admin_tokens)
    recovery = AccountRecovery(accounts, codes, admin_tokens, attempts, auth_sessions)
    account = accounts.seed(_EMAIL)
    if kind == "code":
        codes.seed(user_id=account.id, code_hash=_hashed(_SECRET))
    else:
        admin_tokens.seed(user_id=account.id, token_hash=_hashed(_SECRET))

    with pytest.raises(RedemptionFailed):
        await recovery.redeem(_EMAIL, _SECRET, _IP)

    assert [a.success for a in attempts.all_for_account(account.id)] == [False]


class _AdminTokensOnASlowClock(InMemoryAdminTokenRepository):
    """A database whose clock runs behind the app's: it still takes a token the
    app's clock says has expired."""

    async def get_live_admin_tokens_for_account(self, user_id):
        return self.all_for_account(user_id)

    async def mark_admin_token_used(self, token_id):
        return True


async def test_an_admin_token_expired_by_the_apps_clock_is_a_recorded_failure(
    accounts, codes, auth_sessions
) -> None:
    admin_tokens = _AdminTokensOnASlowClock()
    attempts = InMemoryAttemptRepository(admin_tokens)
    recovery = AccountRecovery(accounts, codes, admin_tokens, attempts, auth_sessions)
    account = accounts.seed(_EMAIL)
    now = datetime.now(UTC)
    admin_tokens.seed(
        user_id=account.id,
        token_hash=_hashed(_SECRET),
        created_at=now - timedelta(hours=1),
        expires_at=now - timedelta(seconds=1),
    )

    with pytest.raises(RedemptionFailed):
        await recovery.redeem(_EMAIL, _SECRET, _IP)

    assert [a.success for a in attempts.all_for_account(account.id)] == [False]


@pytest.mark.parametrize("case", ["unknown", "barred", "locked out"])
async def test_a_secret_that_may_not_be_tried_is_refused_and_not_recorded(
    recovery, accounts, codes, attempts, case
) -> None:
    """Even the right code. A lockout is not extended by what it refuses."""
    account = accounts.seed(_EMAIL, may_sign_in=case != "barred")
    code = codes.seed(user_id=account.id, code_hash=_hashed(_SECRET))
    if case == "locked out":
        attempts.seed_failures(account.id, 5)
    before = attempts.all_for_account(account.id)

    with pytest.raises(RedemptionRefused):
        await recovery.redeem(
            "nobody@dojo.test" if case == "unknown" else _EMAIL, _SECRET, _IP
        )

    assert attempts.all_for_account(account.id) == before
    assert await codes.get_unused_codes_with_hash(account.id) == [code]
