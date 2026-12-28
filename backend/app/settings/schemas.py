from __future__ import annotations

from pydantic import BaseModel


class DojoSettingsRead(BaseModel):
    dojo_name: str
    logo_url: str | None
    primary_colour: str
    checkin_window_before_minutes: int
    checkin_window_after_minutes: int
    background_image_url: str | None
    login_show_background: bool
    login_show_logo: bool
    login_show_name: bool


class BrandingRead(BaseModel):
    """What the sign-in page shows, to anyone. A field is null when its toggle
    hides it."""

    dojo_name: str | None
    logo_url: str | None
    background_image_url: str | None
    primary_colour: str


class VersionRead(BaseModel):
    version: str


class LogoRead(BaseModel):
    logo_url: str


class BackgroundRead(BaseModel):
    background_image_url: str
