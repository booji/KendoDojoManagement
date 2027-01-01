"""Where Dojo images are kept, and when one is deleted (#717)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import uuid
from dataclasses import replace
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient, Response

from app.auth.guards import REQUIRE_ADMIN
from app.auth.schemas import AccountClaims
from app.dependencies import get_uow
from app.main import app
from app.settings.dependencies import (
    get_background_store,
    get_dojo_settings_repo,
    get_logo_store,
)
from app.settings.image_store import BACKGROUNDS, LOGOS, ImageRefused, ImageStore
from tests.fake_repositories import (
    InMemoryDojoSettingsRepository,
    RecordingUnitOfWork,
)

_PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


@pytest.fixture
def store(tmp_path: Path) -> ImageStore:
    # A directory that does not exist yet, beside a file that is not its own.
    (tmp_path / "secret.png").write_bytes(b"not ours")
    return replace(BACKGROUNDS, directory=tmp_path / "backgrounds")


def _stored(store: ImageStore) -> list[str]:
    return sorted(p.name for p in store.directory.iterdir())


async def _save(store: ImageStore, filename: str | None = "hall.png") -> str:
    return await store.save("image/png", filename, _PNG)


async def test_a_saved_image_is_at_the_address_returned(store: ImageStore) -> None:
    url = await _save(store, "Hall Photo.PNG")

    [name] = _stored(store)
    assert url == f"/static/backgrounds/{name}"
    assert uuid.UUID(Path(name).stem) and Path(name).suffix == ".png"
    assert (store.directory / name).read_bytes() == _PNG


@pytest.mark.parametrize(
    ("content_type", "filename", "contents", "message"),
    [
        ("text/plain", "a.png", _PNG, "Unsupported file type"),
        ("image/png", "a.svg", _PNG, "Unsupported extension"),
        ("image/png", "a.png", b"<svg/>", "not a supported image"),
        ("image/png", "a.png", _PNG.ljust(5 * 1024 * 1024 + 1), "5 MB or smaller"),
    ],
)
async def test_a_refused_image_is_not_stored(
    store: ImageStore, content_type: str, filename: str, contents: bytes, message: str
) -> None:
    with pytest.raises(ImageRefused, match=message):
        await store.save(content_type, filename, contents)

    assert not store.directory.exists()


async def test_a_discarded_image_is_gone_and_others_stay(store: ImageStore) -> None:
    first, second = await _save(store), await _save(store)

    await store.discard(first)
    await store.discard(first)  # already gone: nothing to do

    assert _stored(store) == [Path(second).name]


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "/static/backgrounds/../secret.png",
        "/static/backgrounds/",
        "/static/backgrounds/hall.png",
        "/static/logos/{name}",
        "https://elsewhere.test/static/backgrounds/{name}",
        "/static/backgrounds/../backgrounds/{name}",
        "/static/backgrounds/{name}\n",
    ],
)
async def test_only_an_address_the_store_made_is_discarded(
    store: ImageStore, url: str | None
) -> None:
    """The background's address is free text that an Admin can set (#717)."""
    name = Path(await _save(store)).name
    (store.directory / "hall.png").write_bytes(b"put there by hand")

    await store.discard(url.format(name=name) if url else url)

    assert _stored(store) == sorted([name, "hall.png"])
    assert (store.directory.parent / "secret.png").exists()


async def test_files_are_not_touched_on_the_event_loop(
    store: ImageStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    threads = []
    for name in ("write_bytes", "unlink"):
        real = getattr(Path, name)

        def record(self, *args, _real=real, **kwargs):
            threads.append(threading.current_thread())
            return _real(self, *args, **kwargs)

        monkeypatch.setattr(Path, name, record)

    await store.discard(await _save(store))

    assert len(threads) == 2
    assert threading.main_thread() not in threads


@pytest.mark.parametrize("use", ["{url}", "{url}?v=2", "https://dojo.test{url}"])
async def test_an_image_still_in_use_is_kept(store: ImageStore, use: str) -> None:
    """However the settings now spell its address."""
    url = await _save(store)

    await store.discard(url, in_use=(None, use.format(url=url)))
    assert _stored(store) == [Path(url).name]

    await store.discard(url, in_use=(None, "/static/backgrounds/another.png"))
    assert _stored(store) == []


async def test_a_half_written_image_is_removed(
    store: ImageStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def disk_full(self: Path, contents: bytes) -> None:
        self.touch()
        raise OSError("No space left on device")

    monkeypatch.setattr(Path, "write_bytes", disk_full)

    with pytest.raises(OSError, match="No space left"):
        await _save(store)

    assert _stored(store) == []


def _directories(**settings: str) -> subprocess.CompletedProcess[str]:
    """Import the stores under these settings, in a process of their own."""
    names = ("STATIC_DIR", "STATIC_BACKGROUNDS_DIR")
    env = {k: v for k, v in os.environ.items() if k not in names} | settings
    script = (
        "from app.settings.image_store import BACKGROUNDS, LOGOS;"
        "print(LOGOS.directory, BACKGROUNDS.directory)"
    )
    return subprocess.run(
        [sys.executable, "-c", script], env=env, capture_output=True, text=True
    )


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({}, "/tmp/static/logos /tmp/static/backgrounds"),
        ({"STATIC_DIR": "/srv/img/logos/"}, "/srv/img/logos /srv/img/backgrounds"),
        (
            {"STATIC_DIR": "/srv/l", "STATIC_BACKGROUNDS_DIR": "/srv/b"},
            "/srv/l /srv/b",
        ),
    ],
    ids=["unset", "logos only", "both"],
)
def test_where_the_images_are_kept(settings: dict[str, str], expected: str) -> None:
    assert _directories(**settings).stdout.strip() == expected


@pytest.mark.parametrize("name", ["STATIC_DIR", "STATIC_BACKGROUNDS_DIR"])
def test_an_empty_directory_setting_stops_startup(name: str) -> None:
    """Falling back to /tmp would lose uploads without a word."""
    result = _directories(**{name: ""})

    assert result.returncode != 0
    assert f"{name} is set but empty" in result.stderr


# --- The routes -------------------------------------------------------------


class _FailsToCommit(RecordingUnitOfWork):
    async def commit(self) -> None:
        raise RuntimeError("the database went away")


@pytest.fixture(params=["logo", "background"])
def image(request, tmp_path: Path):
    """One of the two images: its route, its settings field and its store."""
    repo = InMemoryDojoSettingsRepository()
    stores = {
        "logo": replace(LOGOS, directory=tmp_path / "logos"),
        "background": replace(BACKGROUNDS, directory=tmp_path / "backgrounds"),
    }
    app.dependency_overrides[get_dojo_settings_repo] = lambda: repo
    app.dependency_overrides[get_uow] = RecordingUnitOfWork
    app.dependency_overrides[get_logo_store] = lambda: stores["logo"]
    app.dependency_overrides[get_background_store] = lambda: stores["background"]
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: AccountClaims(
        sub="admin-uuid", email="admin@dojo.test", role="admin"
    )
    field = {"logo": "logo_url", "background": "background_image_url"}[request.param]
    yield f"/settings/{request.param}", field, stores[request.param], repo
    app.dependency_overrides.clear()


async def _request(method: str, path: str, **kwargs) -> Response:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        return await c.request(method, path, **kwargs)


async def _upload(path: str) -> Response:
    return await _request(
        "POST", path, files={"file": ("brand.png", _PNG, "image/png")}
    )


async def test_an_upload_replaces_the_image_before_it(image) -> None:
    path, field, store, repo = image
    await _upload(path)

    second = await _upload(path)

    assert second.status_code == 200
    assert _stored(store) == [Path(second.json()[field]).name]
    assert getattr(await repo.get(), field) == second.json()[field]


async def test_an_upload_that_is_not_saved_leaves_no_file(
    image, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, field, store, repo = image
    in_use = (await _upload(path)).json()[field]

    async def refuse(data: dict) -> None:
        raise RuntimeError("the database refused it")

    monkeypatch.setattr(repo, "update", refuse)
    with pytest.raises(RuntimeError, match="refused it"):
        await _upload(path)

    assert _stored(store) == [Path(in_use).name]


async def test_a_commit_that_fails_deletes_neither_image(image) -> None:
    """A connection can be lost after the database has committed, so either
    image may be the one in use."""
    path, field, store, _ = image
    in_use = (await _upload(path)).json()[field]
    app.dependency_overrides[get_uow] = _FailsToCommit

    with pytest.raises(RuntimeError, match="went away"):
        await _upload(path)

    assert len(_stored(store)) == 2
    assert Path(in_use).name in _stored(store)


async def test_an_old_image_that_cannot_be_deleted_does_not_fail_the_save(
    image, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path, field, _, repo = image
    await _upload(path)

    def refuse(self, missing_ok: bool = False) -> None:
        raise PermissionError("read-only volume")

    monkeypatch.setattr(Path, "unlink", refuse)
    second = await _upload(path)

    assert second.status_code == 200
    assert getattr(await repo.get(), field) == second.json()[field]
    assert "Could not delete" in caplog.text


@pytest.mark.parametrize("image", ["background"], indirect=True)
async def test_removing_the_background_deletes_it_and_other_edits_do_not(image) -> None:
    path, field, store, _ = image
    url = (await _upload(path)).json()[field]

    await _request("PUT", "/settings/dojo", json={"dojo_name": "Renshinkan"})
    await _request("PUT", "/settings/dojo", json={field: url})
    await _request("PUT", "/settings/dojo", json={field: f"{url}?v=2"})
    await _request("PUT", "/settings/dojo", json={field: url})
    assert _stored(store) == [Path(url).name]

    app.dependency_overrides[get_uow] = _FailsToCommit
    with pytest.raises(RuntimeError, match="went away"):
        await _request("PUT", "/settings/dojo", json={field: None})
    assert _stored(store) == [Path(url).name]
    app.dependency_overrides[get_uow] = RecordingUnitOfWork
    await _request("PUT", "/settings/dojo", json={field: url})

    await _request("PUT", "/settings/dojo", json={field: None})
    assert _stored(store) == []


async def test_the_static_mounts_serve_what_the_stores_save() -> None:
    for store in (LOGOS, BACKGROUNDS):
        url = await _save(store)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as c:
                assert (await c.get(url)).content == _PNG
        finally:
            await store.discard(url)
