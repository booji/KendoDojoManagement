from __future__ import annotations

import os
import re
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import field_validator

from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.core.partial_update import PartialUpdate
from app.core.security_logger import changed_fields, log_admin_event
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.settings.branding import project_branding
from app.settings.dependencies import get_dojo_settings_repo
from app.settings.images import sniff_image_kind
from app.settings.repository import (
    AbstractDojoSettingsRepository,
    DojoSettingsRecord,
)
from app.settings.schemas import (
    BackgroundRead,
    BrandingRead,
    DojoSettingsRead,
    LogoRead,
    VersionRead,
)

router = APIRouter(prefix="/settings", tags=["settings"])

_SettingsRepo = Annotated[
    AbstractDojoSettingsRepository, Depends(get_dojo_settings_repo)
]
_UoW = Annotated[AbstractUnitOfWork, Depends(get_uow)]
_Admin = Annotated[AccountClaims, Depends(REQUIRE_ADMIN)]
_Member = Annotated[AccountClaims, Depends(REQUIRE_MEMBER)]

_STATIC_DIR = os.environ.get("STATIC_DIR", "/tmp/static/logos")
_STATIC_BACKGROUNDS_DIR = os.environ.get(
    "STATIC_BACKGROUNDS_DIR",
    os.path.join(os.path.dirname(_STATIC_DIR.rstrip("/")), "backgrounds"),
)
_ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_MAX_LOGO_BYTES = 2 * 1024 * 1024  # 2 MB
_MAX_BACKGROUND_BYTES = 5 * 1024 * 1024  # 5 MB
# What the multipart wrapping may add to an upload. Generous, so that a file
# just over its limit is still told so, rather than cut off with a bare 413.
_MULTIPART_OVERHEAD_BYTES = 100 * 1024
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


_MAX_CHECKIN_WINDOW_MINUTES = 1440


def _reject_if_not_an_image(contents: bytes) -> None:
    """Raise 422 unless `contents` really is one of the accepted image formats.

    `content_type` and the filename are checked separately, but both are
    client-supplied. This is the only check that looks at the bytes.
    """
    sniffed = sniff_image_kind(contents)
    if sniffed not in _ALLOWED_MIME:
        allowed = ", ".join(sorted(_ALLOWED_MIME))
        raise HTTPException(
            status_code=422,
            detail=f"File content is not a supported image. Allowed: {allowed}",
        )


class DojoSettingsUpdate(PartialUpdate):
    not_null = frozenset(
        {
            "dojo_name",
            "primary_colour",
            "checkin_window_before_minutes",
            "checkin_window_after_minutes",
            "login_show_background",
            "login_show_logo",
            "login_show_name",
        }
    )

    dojo_name: str | None = None
    primary_colour: str | None = None
    checkin_window_before_minutes: int | None = None
    checkin_window_after_minutes: int | None = None
    background_image_url: str | None = None
    login_show_background: bool | None = None
    login_show_logo: bool | None = None
    login_show_name: bool | None = None

    @field_validator("dojo_name")
    @classmethod
    def name_max_length(cls, v: str | None) -> str | None:
        if v is not None and len(v) > 255:
            raise ValueError("dojo_name must be 255 characters or fewer")
        return v

    @field_validator("primary_colour")
    @classmethod
    def colour_format(cls, v: str | None) -> str | None:
        if v is not None and not _HEX_RE.match(v):
            raise ValueError("primary_colour must be a 6-digit hex string e.g. #1D4ED8")
        return v

    @field_validator("checkin_window_before_minutes", "checkin_window_after_minutes")
    @classmethod
    def checkin_window_minutes_range(cls, v: int | None) -> int | None:
        if v is not None and not (0 <= v <= _MAX_CHECKIN_WINDOW_MINUTES):
            raise ValueError(
                f"must be between 0 and {_MAX_CHECKIN_WINDOW_MINUTES} minutes"
            )
        return v


def _to_response(record: DojoSettingsRecord) -> DojoSettingsRead:
    return DojoSettingsRead(
        dojo_name=record.dojo_name,
        logo_url=record.logo_url,
        primary_colour=record.primary_colour,
        checkin_window_before_minutes=record.checkin_window_before_minutes,
        checkin_window_after_minutes=record.checkin_window_after_minutes,
        background_image_url=record.background_image_url,
        login_show_background=record.login_show_background,
        login_show_logo=record.login_show_logo,
        login_show_name=record.login_show_name,
    )


@router.get("/dojo")
async def get_dojo_settings(claims: _Member, repo: _SettingsRepo) -> DojoSettingsRead:
    """Authenticated endpoint — returns dojo name, logo URL, and primary colour."""
    settings = await repo.get()
    return _to_response(settings)


@router.put("/dojo")
async def update_dojo_settings(
    payload: DojoSettingsUpdate,
    claims: _Admin,
    repo: _SettingsRepo,
    uow: _UoW,
) -> DojoSettingsRead:
    """Admin-only — update dojo name and/or primary colour."""
    # Any valid hex is admissible: the frontend treats primary_colour as a brand
    # *hue* and derives per-theme AA-legible --primary shades from it (issue
    # #223), so the colour itself no longer has to clear contrast against a
    # single background. Format is still enforced by the field validator.
    data = payload.changes()
    before = await repo.get()
    settings = await repo.update(data)
    # Before the commit: a write that commits always gets its event.
    changed = changed_fields(before.model_dump(), settings.model_dump(), data)
    await uow.commit()
    log_admin_event("dojo_settings_updated", claims.sub, changed_fields=changed)
    return _to_response(settings)


@router.get("/version")
async def get_version(claims: _Admin) -> VersionRead:
    """The Version this server is running: the release image's exact tag from
    KENDO_VERSION, or `dev` for any other build (#556).

    Admin-only: the exact Version would help an attacker pick known holes.
    """
    return VersionRead(version=os.environ.get("KENDO_VERSION") or "dev")


@router.get("/branding")
async def get_branding(repo: _SettingsRepo) -> BrandingRead:
    """Public, unauthenticated — returns the gated login-screen branding view."""
    settings = await repo.get()
    return project_branding(settings)


@router.post("/logo", max_body_size=_MAX_LOGO_BYTES + _MULTIPART_OVERHEAD_BYTES)
async def upload_logo(
    claims: _Admin,
    repo: _SettingsRepo,
    uow: _UoW,
    file: UploadFile = File(...),
) -> LogoRead:
    """Admin-only — upload a dojo logo image."""
    # Validate MIME type
    if file.content_type not in _ALLOWED_MIME:
        allowed = ", ".join(sorted(_ALLOWED_MIME))
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported file type. Allowed: {allowed}",
        )
    ext = os.path.splitext(file.filename or "logo.png")[1].lower() or ".png"
    if ext not in _ALLOWED_EXT:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported extension. Allowed: {', '.join(sorted(_ALLOWED_EXT))}",
        )
    # Read and enforce size limit
    contents = await file.read()
    if len(contents) > _MAX_LOGO_BYTES:
        raise HTTPException(status_code=422, detail="Logo must be 2 MB or smaller")
    _reject_if_not_an_image(contents)

    os.makedirs(_STATIC_DIR, exist_ok=True)
    filename = f"{uuid.uuid4()}{ext}"
    dest = os.path.join(_STATIC_DIR, filename)
    with open(dest, "wb") as fh:
        fh.write(contents)
    logo_url = f"/static/logos/{filename}"
    await repo.update({"logo_url": logo_url})
    await uow.commit()
    log_admin_event("dojo_settings_updated", claims.sub, changed_fields=["logo_url"])
    return LogoRead(logo_url=logo_url)


@router.post(
    "/background", max_body_size=_MAX_BACKGROUND_BYTES + _MULTIPART_OVERHEAD_BYTES
)
async def upload_background(
    claims: _Admin,
    repo: _SettingsRepo,
    uow: _UoW,
    file: UploadFile = File(...),
) -> BackgroundRead:
    """Admin-only — upload a login-screen background image."""
    if file.content_type not in _ALLOWED_MIME:
        allowed = ", ".join(sorted(_ALLOWED_MIME))
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported file type. Allowed: {allowed}",
        )
    ext = os.path.splitext(file.filename or "background.png")[1].lower() or ".png"
    if ext not in _ALLOWED_EXT:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported extension. Allowed: {', '.join(sorted(_ALLOWED_EXT))}",
        )
    contents = await file.read()
    if len(contents) > _MAX_BACKGROUND_BYTES:
        raise HTTPException(
            status_code=422, detail="Background must be 5 MB or smaller"
        )
    _reject_if_not_an_image(contents)

    os.makedirs(_STATIC_BACKGROUNDS_DIR, exist_ok=True)
    filename = f"{uuid.uuid4()}{ext}"
    dest = os.path.join(_STATIC_BACKGROUNDS_DIR, filename)
    with open(dest, "wb") as fh:
        fh.write(contents)
    background_image_url = f"/static/backgrounds/{filename}"
    await repo.update({"background_image_url": background_image_url})
    await uow.commit()
    log_admin_event(
        "dojo_settings_updated", claims.sub, changed_fields=["background_image_url"]
    )
    return BackgroundRead(background_image_url=background_image_url)
