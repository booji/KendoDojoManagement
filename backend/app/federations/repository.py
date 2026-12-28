from __future__ import annotations

import builtins
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict
from sqlalchemy import asc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.federations.db_models import Federation


class FederationRecord(BaseModel):
    """A Federation as the repository hands it back.

    `source` and `source_key` stay behind: only the FIK sync uses them, and it
    works on the rows (app.federations.fik_catalogue).
    """

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    abbreviation: str | None
    iso_code: str | None
    website: str | None
    continental_grouping: str | None
    type: str | None
    is_pinned: bool
    is_active: bool


@runtime_checkable
class AbstractFederationRepository(Protocol):
    async def get(self, federation_id: str) -> FederationRecord | None: ...

    async def add(self, data: dict[str, Any]) -> FederationRecord: ...

    async def update(
        self, federation_id: str, data: dict[str, Any]
    ) -> FederationRecord | None: ...

    async def deactivate(self, federation_id: str) -> FederationRecord | None: ...

    async def list(
        self,
        type: str | None = None,
        continental_grouping: str | None = None,
        search: str | None = None,
        include_inactive: bool = False,
    ) -> builtins.list[FederationRecord]: ...


def _to_record(row: Federation) -> FederationRecord:
    return FederationRecord(
        id=row.id,
        name=row.name,
        abbreviation=row.abbreviation,
        iso_code=row.iso_code,
        website=row.website,
        continental_grouping=row.continental_grouping,
        type=row.type,
        is_pinned=row.is_pinned,
        is_active=row.is_active,
    )


class SqlFederationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, federation_id: str) -> FederationRecord | None:
        result = await self._session.execute(
            select(Federation).where(Federation.id == federation_id)
        )
        obj = result.scalar_one_or_none()
        return _to_record(obj) if obj else None

    async def add(self, data: dict[str, Any]) -> FederationRecord:
        obj = Federation(**data)
        self._session.add(obj)
        await self._session.flush()
        return _to_record(obj)

    async def update(
        self, federation_id: str, data: dict[str, Any]
    ) -> FederationRecord | None:
        result = await self._session.execute(
            select(Federation).where(Federation.id == federation_id)
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        for key, value in data.items():
            if hasattr(obj, key):
                setattr(obj, key, value)
        await self._session.flush()
        return _to_record(obj)

    async def deactivate(self, federation_id: str) -> FederationRecord | None:
        result = await self._session.execute(
            select(Federation).where(Federation.id == federation_id)
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        obj.is_active = False
        await self._session.flush()
        return _to_record(obj)

    async def list(
        self,
        type: str | None = None,
        continental_grouping: str | None = None,
        search: str | None = None,
        include_inactive: bool = False,
    ) -> builtins.list[FederationRecord]:
        stmt = select(Federation)
        if not include_inactive:
            stmt = stmt.where(Federation.is_active.is_(True))
        if type is not None:
            stmt = stmt.where(Federation.type == type)
        if continental_grouping is not None:
            stmt = stmt.where(Federation.continental_grouping == continental_grouping)
        stmt = stmt.order_by(Federation.is_pinned.desc(), asc(Federation.name))
        result = await self._session.execute(stmt)
        rows = [_to_record(r) for r in result.scalars().all()]
        if search is not None:
            term = search.lower()
            rows = [
                r
                for r in rows
                if r.name.lower().startswith(term)
                or (r.abbreviation or "").lower().startswith(term)
            ]
        return rows
