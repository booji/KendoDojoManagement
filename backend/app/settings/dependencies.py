from typing import Annotated

from fastapi import Depends

from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.settings.image_store import BACKGROUNDS, LOGOS, ImageStore
from app.settings.repository import (
    AbstractDojoSettingsRepository,
    SqlDojoSettingsRepository,
)


def get_dojo_settings_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractDojoSettingsRepository:
    return SqlDojoSettingsRepository(uow.session)


def get_logo_store() -> ImageStore:
    return LOGOS


def get_background_store() -> ImageStore:
    return BACKGROUNDS
