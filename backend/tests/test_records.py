"""What every repository record shares: it is frozen, and keeps what it holds
out of logs (#688)."""

from __future__ import annotations

import importlib
import pkgutil
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel, ValidationError

import app
from app.auth.auth_session_repository import NewAuthSession
from app.auth.invite_repository import InviteRecord
from app.auth.passkey_repository import PasskeyRecord
from app.auth.recovery_repository import AdminTokenRecord, RecoveryCodeRecord
from app.core.record import Record

_NOW = datetime.now(UTC)
_SECRET = "do-not-print-me"


def _models_in_repositories() -> list[type[BaseModel]]:
    modules = [
        importlib.import_module(info.name)
        for info in pkgutil.walk_packages(app.__path__, "app.")
        if info.name.endswith("repository")
    ]
    return [
        value
        for module in modules
        for value in vars(module).values()
        if isinstance(value, type)
        and issubclass(value, BaseModel)
        and value.__module__ == module.__name__
    ]


def test_every_model_a_repository_declares_is_a_record() -> None:
    models = _models_in_repositories()

    assert NewAuthSession in models
    assert [m.__name__ for m in models if not issubclass(m, Record)] == []


def test_a_record_cannot_be_changed() -> None:
    class _Thing(Record):
        name: str

    with pytest.raises(ValidationError, match="frozen"):
        _Thing(name="Ai").name = "Bo"


def test_a_validation_error_names_the_field_but_not_its_value() -> None:
    with pytest.raises(ValidationError) as error:
        NewAuthSession.model_validate({"token_hash": [_SECRET]})

    assert "token_hash" in str(error.value)
    assert _SECRET not in str(error.value)


@pytest.mark.parametrize(
    "record",
    [
        NewAuthSession(
            token_hash=_SECRET,
            account_id="a",
            passkey_id=None,
            kind="sign_in",
            created_at=_NOW,
            expires_at=_NOW,
        ),
        InviteRecord(
            id="i",
            email="ai@dojo.test",
            first_name="Ai",
            surname="Sato",
            token_hash=_SECRET,
            expires_at=_NOW,
            issued_by=None,
            member_id=None,
            redeemed_at=None,
            revoked_at=None,
            created_at=_NOW,
        ),
        RecoveryCodeRecord(
            id="r",
            user_id="a",
            code_hash=_SECRET,
            set_id="s",
            used_at=None,
            created_at=_NOW,
        ),
        AdminTokenRecord(
            id="t",
            user_id="a",
            created_by_id=None,
            token_hash=_SECRET,
            expires_at=_NOW,
            used_at=None,
            created_at=_NOW,
        ),
        PasskeyRecord(
            id="p",
            user_id="a",
            credential_id=b"credential",
            public_key=_SECRET.encode(),
            sign_count=0,
            label="Phone",
            aaguid=None,
            created_at=_NOW,
            last_used_at=None,
        ),
    ],
    ids=lambda record: type(record).__name__,
)
def test_a_printed_record_leaves_its_secret_out(record: Record) -> None:
    assert _SECRET not in repr(record)
    assert _SECRET not in str(record)
