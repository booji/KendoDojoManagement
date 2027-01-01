"""How much a caller may send: email length and request size (#730).

Each refusal must come early. One that reads or checks everything first costs
what the limit is there to save.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from httpx import ASGITransport, AsyncClient, Response
from pydantic import TypeAdapter, ValidationError

from app.auth import schemas
from app.auth.guards import REQUIRE_ADMIN
from app.auth.schemas import AccountClaims, LenientEmail
from app.main import app
from app.settings.dependencies import (
    get_background_store,
    get_dojo_settings_repo,
    get_logo_store,
)
from app.settings.image_store import BACKGROUNDS, LOGOS
from tests.fake_repositories import InMemoryDojoSettingsRepository

_MB = 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


# The longest address there is: 254 characters, 64 of them before the @.
_LONGEST = "a" * 64 + "@" + ".".join(["b" * 63] * 2 + ["c" * 56, "test"])


def test_the_longest_possible_email_is_accepted() -> None:
    assert len(_LONGEST) == 254
    assert TypeAdapter(LenientEmail).validate_python(_LONGEST) == _LONGEST


def test_a_longer_email_is_refused_without_being_parsed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def parsed(*args, **kwargs):
        raise AssertionError("parsed an over-long email")

    monkeypatch.setattr(schemas._ev, "validate_email", parsed)

    with pytest.raises(ValidationError, match="at most 254 characters"):
        TypeAdapter(LenientEmail).validate_python("x" + _LONGEST)


class _Body:
    """A chunked request body that counts what the app reads of it."""

    def __init__(self, megabytes: int) -> None:
        self._megabytes = megabytes
        self.read = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self._megabytes):
            self.read += 1
            yield b"a" * _MB


async def _post(path: str, **kwargs) -> Response:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        return await c.post(path, **kwargs)


@pytest.mark.parametrize(
    ("path", "content_type", "most_read"),
    [
        ("/auth/login/passkey/begin", "application/json", 2),
        ("/settings/logo", "multipart/form-data; boundary=x", 3),
        ("/settings/background", "multipart/form-data; boundary=x", 6),
    ],
)
async def test_an_oversized_body_is_refused_before_it_is_read(
    path: str, content_type: str, most_read: int
) -> None:
    body = _Body(megabytes=20)

    response = await _post(path, content=body, headers={"Content-Type": content_type})

    assert response.status_code == 413
    assert body.read <= most_read


@pytest.mark.parametrize(
    "path", ["/auth/login/passkey/begin", "/settings/logo", "/settings/background"]
)
async def test_a_body_that_declares_itself_oversized_is_not_read_at_all(
    path: str,
) -> None:
    """As a browser's does, with a Content-Length."""
    body = _Body(megabytes=20)

    response = await _post(
        path,
        content=body,
        headers={
            "Content-Type": "multipart/form-data; boundary=x",
            "Content-Length": str(20 * _MB),
        },
    )

    assert response.status_code == 413
    assert body.read == 0


@pytest.fixture()
def admin(tmp_path) -> None:
    repo = InMemoryDojoSettingsRepository()
    app.dependency_overrides[get_dojo_settings_repo] = lambda: repo
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: AccountClaims(
        sub="admin-uuid", email="admin@dojo.test", role="admin"
    )
    for get_store, store in (
        (get_logo_store, LOGOS),
        (get_background_store, BACKGROUNDS),
    ):
        temporary = replace(store, directory=tmp_path)
        app.dependency_overrides[get_store] = lambda temporary=temporary: temporary


@pytest.mark.parametrize(
    ("path", "limit", "message"),
    [
        ("/settings/logo", 2 * _MB, "Logo must be 2 MB or smaller"),
        ("/settings/background", 5 * _MB, "Background must be 5 MB or smaller"),
    ],
)
async def test_an_image_may_be_as_large_as_its_own_limit(
    admin, path: str, limit: int, message: str
) -> None:
    async def upload(size: int) -> Response:
        image = _PNG.ljust(size, b"\0")
        return await _post(path, files={"file": ("a.png", image, "image/png")})

    assert (await upload(limit)).status_code == 200
    over = await upload(limit + 1)
    assert (over.status_code, over.json()["detail"]) == (422, message)
