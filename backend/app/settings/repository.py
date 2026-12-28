from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings.db_models import DojoSettings


class DojoSettingsRecord(BaseModel):
    """The Dojo settings as the repository hands them back.

    No field has a default here: a mapper that forgets a column must fail, not
    report the default in place of the saved value.
    """

    model_config = ConfigDict(frozen=True)

    # None until the first save.
    id: str | None
    dojo_name: str
    logo_url: str | None
    primary_colour: str
    checkin_window_before_minutes: int
    checkin_window_after_minutes: int
    background_image_url: str | None
    login_show_background: bool
    login_show_logo: bool
    login_show_name: bool
    updated_at: str | None


# The only copy of the defaults. The table has none of its own: when it did,
# the first save stored a different colour from the one shown before it (#690).
DEFAULT_DOJO_SETTINGS = DojoSettingsRecord(
    id=None,
    dojo_name="My Dojo",
    logo_url=None,
    primary_colour="#4F46E5",
    checkin_window_before_minutes=60,
    checkin_window_after_minutes=120,
    background_image_url=None,
    login_show_background=False,
    login_show_logo=True,
    login_show_name=False,
    updated_at=None,
)


class AbstractDojoSettingsRepository(Protocol):
    async def get(self) -> DojoSettingsRecord: ...

    async def update(self, data: dict[str, Any]) -> DojoSettingsRecord: ...


def _to_record(row: DojoSettings) -> DojoSettingsRecord:
    return DojoSettingsRecord(
        id=row.id,
        dojo_name=row.dojo_name,
        logo_url=row.logo_url,
        primary_colour=row.primary_colour,
        checkin_window_before_minutes=row.checkin_window_before_minutes,
        checkin_window_after_minutes=row.checkin_window_after_minutes,
        background_image_url=row.background_image_url,
        login_show_background=row.login_show_background,
        login_show_logo=row.login_show_logo,
        login_show_name=row.login_show_name,
        updated_at=row.updated_at.isoformat(),
    )


class SqlDojoSettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _row(self) -> DojoSettings | None:
        result = await self._session.execute(select(DojoSettings).limit(1))
        return result.scalar_one_or_none()

    async def get(self) -> DojoSettingsRecord:
        row = await self._row()
        return DEFAULT_DOJO_SETTINGS if row is None else _to_record(row)

    async def update(self, data: dict[str, Any]) -> DojoSettingsRecord:
        row = await self._row()
        if row is None:
            defaults = DEFAULT_DOJO_SETTINGS.model_dump(exclude={"id", "updated_at"})
            row = DojoSettings(id=str(uuid.uuid4()), **defaults)
            self._session.add(row)
        # Keys explicitly present in `data` are written even when their value
        # is None (e.g. clearing background_image_url) — only keys absent
        # from `data` are left untouched.
        for key, value in data.items():
            if hasattr(row, key):
                setattr(row, key, value)
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return _to_record(row)
