"""Unit / integration tests for issue #37 — Multi-passkey management.

Uses StubRepository pattern — NO real DB. Dependencies are overridden via
app.dependency_overrides to inject in-memory stubs.

Acceptance criteria exercised here:
  1. PasskeyCredential model fields: label, aaguid, created_at, last_used_at
  2. GET /auth/passkeys returns caller's passkeys (no public_key)
  3. PATCH /auth/passkeys/{id} updates label; 404 if not owned by caller
  4. DELETE /auth/passkeys/{id} removes passkey; 400 if last passkey
  5. Passkey registration auto-detects label from AAGUID
  7. JWT_EXPIRE_MINUTES default is 480
  8. Unit: list returns only caller's passkeys; label update persists;
     delete of last passkey returns 400; delete of non-owner returns 404
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.db_models import PasskeyCredential
from app.auth.guards import REQUIRE_MEMBER
from app.auth.passkey_repository import PasskeyRecord
from app.auth.schemas import AccountClaims
from app.main import app
from tests.account_support import seed_account
from tests.fake_repositories import InMemoryPasskeyRepository, RecordingUnitOfWork

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_USER_A = AccountClaims(sub="user-a-uuid", email="usera@dojo.test", role="member")
_USER_B = AccountClaims(sub="user-b-uuid", email="userb@dojo.test", role="member")


def _user_a_override():
    return _USER_A


def _user_b_override():
    return _USER_B


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


class StubRecoveryRepo:
    """Minimal stub for AbstractRecoveryRepository — returns no recovery codes."""

    def __init__(self, unused_count: int = 0) -> None:
        self._unused_count = unused_count

    async def count_unused(self, user_id: str) -> int:  # noqa: ARG002
        return self._unused_count

    async def create_codes(self, user_id: str, hashed_codes: list, set_id: str) -> list:  # noqa: ARG002
        return []

    async def has_active_set(self, user_id: str) -> bool:  # noqa: ARG002
        return False

    async def invalidate_all(self, user_id: str) -> None:  # noqa: ARG002
        return

    async def get_all_for_user(self, user_id: str) -> list:  # noqa: ARG002
        return []

    async def get_unused_codes_with_hash(self, user_id: str) -> list:  # noqa: ARG002
        return []

    async def mark_used(self, code_id: str) -> bool:  # noqa: ARG002
        return True


@pytest.fixture()
def passkey_repo() -> InMemoryPasskeyRepository:
    from app.auth.dependencies import (  # red: does not exist yet
        get_passkey_repo,
        get_recovery_repo,
    )

    repo = InMemoryPasskeyRepository()
    recovery_repo = StubRecoveryRepo()
    app.dependency_overrides[get_passkey_repo] = lambda: repo
    app.dependency_overrides[get_recovery_repo] = lambda: recovery_repo
    return repo


# ---------------------------------------------------------------------------
# AC1 — Model fields: label, aaguid, created_at, last_used_at
# ---------------------------------------------------------------------------


def test_passkey_credential_model_has_label_field() -> None:
    """PasskeyCredential must have a label column."""
    from app.auth.db_models import PasskeyCredential

    assert hasattr(PasskeyCredential, "label"), (
        "PasskeyCredential.label is missing — add it to the model"
    )


def test_passkey_credential_model_has_aaguid_field() -> None:
    """PasskeyCredential must have an aaguid column (nullable)."""
    from app.auth.db_models import PasskeyCredential

    assert hasattr(PasskeyCredential, "aaguid"), (
        "PasskeyCredential.aaguid is missing — add it to the model"
    )


def test_passkey_credential_model_has_created_at_field() -> None:
    """PasskeyCredential must have a created_at column."""
    from app.auth.db_models import PasskeyCredential

    assert hasattr(PasskeyCredential, "created_at"), (
        "PasskeyCredential.created_at is missing — add it to the model"
    )


def test_passkey_credential_model_has_last_used_at_field() -> None:
    """PasskeyCredential must have a last_used_at column (nullable)."""
    from app.auth.db_models import PasskeyCredential

    assert hasattr(PasskeyCredential, "last_used_at"), (
        "PasskeyCredential.last_used_at is missing — add it to the model"
    )


# ---------------------------------------------------------------------------
# AC7 — JWT_EXPIRE_MINUTES default is 480
# ---------------------------------------------------------------------------


def test_jwt_expire_minutes_default_is_480(monkeypatch) -> None:
    """JWT_EXPIRE_MINUTES must default to 480 (8 hours) when env var is absent."""
    import importlib

    monkeypatch.delenv("JWT_EXPIRE_MINUTES", raising=False)

    import app.config as cfg

    importlib.reload(cfg)
    assert cfg.JWT_EXPIRE_MINUTES == 480, (
        f"Expected JWT_EXPIRE_MINUTES=480, got {cfg.JWT_EXPIRE_MINUTES}"
    )


# ---------------------------------------------------------------------------
# AC2 — GET /auth/passkeys — list caller's passkeys
# ---------------------------------------------------------------------------


async def test_list_passkeys_returns_caller_passkeys_only(passkey_repo) -> None:
    """GET /auth/passkeys returns only passkeys belonging to the authenticated user."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override

    passkey_repo.seed(user_id=_USER_A.sub, label="Laptop Touch ID")
    passkey_repo.seed(user_id=_USER_A.sub, label="Phone Face ID")
    passkey_repo.seed(user_id=_USER_B.sub, label="Other user key")  # must NOT appear

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/auth/passkeys")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    labels = {item["label"] for item in body}
    assert labels == {"Laptop Touch ID", "Phone Face ID"}


async def test_list_passkeys_response_fields(passkey_repo) -> None:
    """GET /auth/passkeys items include id, label, aaguid, created_at, last_used_at."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override

    passkey_repo.seed(
        user_id=_USER_A.sub,
        label="Security Key",
        aaguid="aaguid-value",
        last_used_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/auth/passkeys")

    assert response.status_code == 200
    item = response.json()[0]
    assert "id" in item
    assert "label" in item
    assert "aaguid" in item
    assert "created_at" in item
    assert "last_used_at" in item


async def test_list_passkeys_never_returns_public_key(passkey_repo) -> None:
    """GET /auth/passkeys must never include public_key in the response."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    passkey_repo.seed(user_id=_USER_A.sub)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/auth/passkeys")

    assert response.status_code == 200
    for item in response.json():
        assert "public_key" not in item


async def test_passkey_response_json(db_client) -> None:
    """The whole body of the list, the rename and the security status, from the
    SQL repository: dates as they are sent, and nothing of the credential."""
    account_id = await seed_account(db_client, "json@dojo.test")
    used = PasskeyCredential(
        id="11111111-1111-4111-8111-111111111111",
        user_id=account_id,
        credential_id=b"used",
        public_key=b"key",
        sign_count=3,
        label="Phone",
        aaguid="6028b017-b1d4-4c02-b4b3-afcdafc96bb2",
        created_at=datetime(2026, 1, 2, 3, 4, 5, 678901, tzinfo=UTC),
        last_used_at=datetime(2026, 2, 3, 4, 5, 6, tzinfo=UTC),
    )
    unused = PasskeyCredential(
        id="22222222-2222-4222-8222-222222222222",
        user_id=account_id,
        credential_id=b"unused",
        public_key=b"key",
        label="Laptop",
        created_at=datetime(2026, 1, 3, tzinfo=UTC),
    )
    db_client.add_all([used, unused])
    await db_client.flush()
    # So that the rows are read back from PostgreSQL, not from memory.
    db_client.expunge_all()
    app.dependency_overrides[REQUIRE_MEMBER] = lambda: AccountClaims(
        sub=account_id, email="json@dojo.test", role="member"
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        listed = await c.get("/auth/passkeys")
        renamed = await c.patch(
            "/auth/passkeys/11111111-1111-4111-8111-111111111111",
            json={"label": "Old phone"},
        )
        security = await c.get("/auth/security-status")

    phone = {
        "id": "11111111-1111-4111-8111-111111111111",
        "label": "Phone",
        "aaguid": "6028b017-b1d4-4c02-b4b3-afcdafc96bb2",
        "created_at": "2026-01-02T03:04:05.678901Z",
        "last_used_at": "2026-02-03T04:05:06Z",
    }
    laptop = {
        "id": "22222222-2222-4222-8222-222222222222",
        "label": "Laptop",
        "aaguid": None,
        "created_at": "2026-01-03T00:00:00Z",
        "last_used_at": None,
    }
    assert sorted(listed.json(), key=lambda p: p["id"]) == [phone, laptop]
    assert renamed.json() == {**phone, "label": "Old phone"}
    assert security.json() == {"passkey_count": 2}


async def test_list_passkeys_requires_authentication() -> None:
    """GET /auth/passkeys returns 401 when no token is provided."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/auth/passkeys")
    assert response.status_code == 401


async def test_list_passkeys_empty_for_new_user(passkey_repo) -> None:
    """GET /auth/passkeys returns an empty list when user has no passkeys."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/auth/passkeys")

    assert response.status_code == 200
    assert response.json() == []


# ---------------------------------------------------------------------------
# AC3 — PATCH /auth/passkeys/{id} — rename label
# ---------------------------------------------------------------------------


async def test_patch_passkey_label_succeeds(passkey_repo) -> None:
    """PATCH /auth/passkeys/{id} updates the label and returns the updated record."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    record = passkey_repo.seed(user_id=_USER_A.sub, label="Old Label")
    pk_id = record.id

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.patch(f"/auth/passkeys/{pk_id}", json={"label": "New Label"})

    assert response.status_code == 200
    assert response.json()["label"] == "New Label"


async def test_patch_passkey_label_is_persisted(passkey_repo) -> None:
    """After PATCH, a subsequent GET /auth/passkeys reflects the new label."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    record = passkey_repo.seed(user_id=_USER_A.sub, label="Original")
    pk_id = record.id

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        await c.patch(f"/auth/passkeys/{pk_id}", json={"label": "Renamed"})
        list_resp = await c.get("/auth/passkeys")

    assert list_resp.status_code == 200
    labels = [item["label"] for item in list_resp.json()]
    assert "Renamed" in labels
    assert "Original" not in labels


async def test_patch_passkey_returns_404_for_non_owner(passkey_repo) -> None:
    """PATCH /auth/passkeys/{id} returns 404 when the passkey belongs to a different user."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    record = passkey_repo.seed(user_id=_USER_B.sub, label="User B Key")  # owned by B
    pk_id = record.id

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.patch(
            f"/auth/passkeys/{pk_id}", json={"label": "Stolen Label"}
        )

    assert response.status_code == 404


async def test_patch_passkey_returns_404_for_unknown_id(passkey_repo) -> None:
    """PATCH /auth/passkeys/{id} returns 404 when the passkey id does not exist."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    random_id = str(uuid.uuid4())

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.patch(f"/auth/passkeys/{random_id}", json={"label": "Ghost"})

    assert response.status_code == 404


class _VanishingPasskeyRepo(InMemoryPasskeyRepository):
    """The passkey is found, then deleted by someone else before the rename."""

    async def update_label(
        self, passkey_id: str, user_id: str, label: str
    ) -> PasskeyRecord | None:
        return None


async def test_patch_passkey_gone_before_the_rename_returns_404() -> None:
    from app.auth.dependencies import get_passkey_repo
    from app.dependencies import get_uow

    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    repo = _VanishingPasskeyRepo()
    pk_id = repo.seed(user_id=_USER_A.sub).id
    app.dependency_overrides[get_passkey_repo] = lambda: repo
    uow = RecordingUnitOfWork()
    app.dependency_overrides[get_uow] = lambda: uow

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.patch(f"/auth/passkeys/{pk_id}", json={"label": "New"})

    assert response.status_code == 404
    assert uow.commits == 0


async def test_patch_passkey_requires_authentication() -> None:
    """PATCH /auth/passkeys/{id} returns 401 when no token is provided."""
    random_id = str(uuid.uuid4())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.patch(f"/auth/passkeys/{random_id}", json={"label": "X"})
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# AC4 — DELETE /auth/passkeys/{id} — remove passkey
# ---------------------------------------------------------------------------


async def test_delete_passkey_succeeds(passkey_repo) -> None:
    """DELETE /auth/passkeys/{id} removes the passkey when caller has more than one."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    record1 = passkey_repo.seed(user_id=_USER_A.sub, label="Keep")
    record2 = passkey_repo.seed(user_id=_USER_A.sub, label="Delete Me")
    pk_id = record2.id

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.delete(f"/auth/passkeys/{pk_id}")

    assert response.status_code == 204

    remaining = await passkey_repo.list_for_user(_USER_A.sub)
    assert len(remaining) == 1
    assert remaining[0].id == record1.id


async def test_delete_last_passkey_returns_400(passkey_repo) -> None:
    """DELETE /auth/passkeys/{id} returns 400 when it is the caller's only passkey."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    record = passkey_repo.seed(user_id=_USER_A.sub, label="Only Key")
    pk_id = record.id

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.delete(f"/auth/passkeys/{pk_id}")

    assert response.status_code == 400


async def test_delete_passkey_returns_404_for_non_owner(passkey_repo) -> None:
    """DELETE /auth/passkeys/{id} returns 404 when passkey belongs to another user."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    record = passkey_repo.seed(user_id=_USER_B.sub, label="User B Key")
    pk_id = record.id

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.delete(f"/auth/passkeys/{pk_id}")

    assert response.status_code == 404


async def test_delete_passkey_returns_404_for_unknown_id(passkey_repo) -> None:
    """DELETE /auth/passkeys/{id} returns 404 when the passkey id does not exist."""
    app.dependency_overrides[REQUIRE_MEMBER] = _user_a_override
    random_id = str(uuid.uuid4())

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.delete(f"/auth/passkeys/{random_id}")

    assert response.status_code == 404


async def test_delete_passkey_requires_authentication() -> None:
    """DELETE /auth/passkeys/{id} returns 401 when no token is provided."""
    random_id = str(uuid.uuid4())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.delete(f"/auth/passkeys/{random_id}")
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# AC5 — Passkey registration auto-detects label from AAGUID
# ---------------------------------------------------------------------------


def test_label_from_aaguid_returns_known_authenticator_name() -> None:
    """label_from_aaguid maps known AAGUIDs to human-readable names."""
    from app.auth.aaguid import label_from_aaguid  # red: does not exist yet

    # Windows Hello AAGUID (well-known)
    result = label_from_aaguid("6028b017-b1d4-4c02-b4b3-afcdafc96bb2")
    assert isinstance(result, str)
    assert len(result) > 0
    assert result != "6028b017-b1d4-4c02-b4b3-afcdafc96bb2"


def test_label_from_aaguid_returns_fallback_for_unknown() -> None:
    """label_from_aaguid returns a generic fallback for unrecognised AAGUIDs."""
    from app.auth.aaguid import label_from_aaguid  # red: does not exist yet

    result = label_from_aaguid("00000000-0000-0000-0000-000000000000")
    assert isinstance(result, str)
    assert len(result) > 0


def test_label_from_aaguid_returns_fallback_for_none() -> None:
    """label_from_aaguid handles None gracefully and returns a fallback."""
    from app.auth.aaguid import label_from_aaguid  # red: does not exist yet

    result = label_from_aaguid(None)
    assert isinstance(result, str)
    assert len(result) > 0
