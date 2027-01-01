"""Where the Dojo's logo and login background are kept (#717).

An ``ImageStore`` decides what it accepts, names the file, and knows both the
directory it is in and the address it is served at. The uploads, the static
mounts and the deletion of a replaced image all go through the same one, so
none of them can disagree about the path.

The directories come from STATIC_DIR and STATIC_BACKGROUNDS_DIR, which
operators' volumes are mounted at (#251).
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import anyio

from app.settings.images import sniff_image_kind

_log = logging.getLogger(__name__)

_ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_MB = 1024 * 1024
# What the multipart wrapping may add to an upload. Generous, so that a file
# just over its limit is still told so, rather than cut off with a bare 413.
_MULTIPART_OVERHEAD_BYTES = 100 * 1024

# The names ``save`` makes: a UUID and an accepted extension.
_OWN_NAME = re.compile(
    r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}("
    + "|".join(map(re.escape, sorted(_ALLOWED_EXT)))
    + ")"
)


class ImageRefused(Exception):
    """Not an image the store accepts. The message is for the Admin."""


@dataclass(frozen=True)
class ImageStore:
    label: str
    directory: Path
    url_path: str
    max_megabytes: int

    @property
    def max_request_bytes(self) -> int:
        """The largest request that can carry an image within the limit."""
        return self.max_megabytes * _MB + _MULTIPART_OVERHEAD_BYTES

    async def save(
        self, content_type: str | None, filename: str | None, contents: bytes
    ) -> str:
        """Store the image and return its address. Raises ImageRefused."""
        name = f"{uuid.uuid4()}{self._extension(content_type, filename, contents)}"

        def write() -> None:
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self.directory / name
            try:
                path.write_bytes(contents)
            except OSError:  # a full disk, say: leave no half of it behind
                path.unlink(missing_ok=True)
                raise

        await anyio.to_thread.run_sync(write)
        return f"{self.url_path}/{name}"

    async def discard(
        self, url: str | None, *, in_use: Iterable[str | None] = ()
    ) -> None:
        """Delete the image at an address ``save`` returned, unless one of the
        addresses ``in_use`` is for the same file, however it is spelled.

        Anything else is left alone: the background's address is free text in
        the settings, and must not choose which file on the server to delete.
        A failure is logged, not raised, because the caller's save has already
        happened.
        """
        directory, _, name = (url or "").rpartition("/")
        if directory != self.url_path or not _OWN_NAME.fullmatch(name):
            return
        if any(name in (used or "").lower() for used in in_use):
            return
        path = self.directory / name
        try:
            await anyio.to_thread.run_sync(lambda: path.unlink(missing_ok=True))
        except OSError:
            _log.warning("Could not delete the unused image %s", path, exc_info=True)

    def _extension(
        self, content_type: str | None, filename: str | None, contents: bytes
    ) -> str:
        """The extension to store the image under, once it has passed."""
        allowed = ", ".join(sorted(_ALLOWED_MIME))
        if content_type not in _ALLOWED_MIME:
            raise ImageRefused(f"Unsupported file type. Allowed: {allowed}")
        extension = os.path.splitext(filename or "")[1].lower() or ".png"
        if extension not in _ALLOWED_EXT:
            raise ImageRefused(
                f"Unsupported extension. Allowed: {', '.join(sorted(_ALLOWED_EXT))}"
            )
        if len(contents) > self.max_megabytes * _MB:
            raise ImageRefused(
                f"{self.label} must be {self.max_megabytes} MB or smaller"
            )
        # The client chose both of the above. Only the bytes are evidence (#240).
        if sniff_image_kind(contents) not in _ALLOWED_MIME:
            raise ImageRefused(
                f"File content is not a supported image. Allowed: {allowed}"
            )
        return extension


def _directory(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    if value is None:
        return default
    if not value:
        # It would be the working directory, whose files the mounts would serve.
        raise RuntimeError(f"{name} is set but empty. Set it to a directory.")
    return Path(value)


_LOGOS_DIR = _directory("STATIC_DIR", Path("/tmp/static/logos"))

LOGOS = ImageStore(
    label="Logo", directory=_LOGOS_DIR, url_path="/static/logos", max_megabytes=2
)
BACKGROUNDS = ImageStore(
    label="Background",
    directory=_directory("STATIC_BACKGROUNDS_DIR", _LOGOS_DIR.parent / "backgrounds"),
    url_path="/static/backgrounds",
    max_megabytes=5,
)
