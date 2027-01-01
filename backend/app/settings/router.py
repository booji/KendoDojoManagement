from __future__ import annotations

import os
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import field_validator

from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.core.partial_update import PartialUpdate
from app.core.security_logger import changed_fields, log_admin_event
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.settings.branding import project_branding
from app.settings.dependencies import (
    get_background_store,
    get_dojo_settings_repo,
    get_logo_store,
)
from app.settings.image_store import BACKGROUNDS, LOGOS, ImageRefused, ImageStore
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
_LogoStore = Annotated[ImageStore, Depends(get_logo_store)]
_BackgroundStore = Annotated[ImageStore, Depends(get_background_store)]
_Image = Annotated[UploadFile, File()]

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


_MAX_CHECKIN_WINDOW_MINUTES = 1440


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


def _image_urls(record: DojoSettingsRecord) -> tuple[str | None, str | None]:
    return record.logo_url, record.background_image_url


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
    backgrounds: _BackgroundStore,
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
    if "background_image_url" in changed:
        await backgrounds.discard(
            before.background_image_url, in_use=_image_urls(settings)
        )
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


async def _replace_image(
    store: ImageStore,
    field: Literal["logo_url", "background_image_url"],
    file: UploadFile,
    admin_id: str,
    repo: AbstractDojoSettingsRepository,
    uow: AbstractUnitOfWork,
) -> str:
    """Save the upload as the Dojo's image and return its address.

    A file cannot be rolled back, so each image is deleted only once it is
    certain to be unused. After a failed commit neither is: the connection can
    be lost after the database has committed. A stray file costs less than a
    missing logo.
    """
    try:
        url = await store.save(file.content_type, file.filename, await file.read())
    except ImageRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    try:
        before = await repo.get()
        settings = await repo.update({field: url})
    except Exception:
        await store.discard(url)
        raise
    await uow.commit()
    log_admin_event("dojo_settings_updated", admin_id, changed_fields=[field])
    await store.discard(getattr(before, field), in_use=_image_urls(settings))
    return url


@router.post("/logo", max_body_size=LOGOS.max_request_bytes)
async def upload_logo(
    claims: _Admin, repo: _SettingsRepo, uow: _UoW, store: _LogoStore, file: _Image
) -> LogoRead:
    """Admin-only — upload a dojo logo image."""
    return LogoRead(
        logo_url=await _replace_image(store, "logo_url", file, claims.sub, repo, uow)
    )


@router.post("/background", max_body_size=BACKGROUNDS.max_request_bytes)
async def upload_background(
    claims: _Admin,
    repo: _SettingsRepo,
    uow: _UoW,
    store: _BackgroundStore,
    file: _Image,
) -> BackgroundRead:
    """Admin-only — upload a login-screen background image."""
    return BackgroundRead(
        background_image_url=await _replace_image(
            store, "background_image_url", file, claims.sub, repo, uow
        )
    )
