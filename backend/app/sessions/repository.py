from __future__ import annotations

import builtins
import json
from collections.abc import Sequence
from datetime import date
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.attendance.db_models import Attendance
from app.sessions.db_models import (
    SessionInstance,
    SessionInstanceSegment,
    SessionInstanceSegmentType,
    SessionTemplate,
    SessionTemplateSegment,
    SessionTemplateSegmentType,
    SessionType,
)
from app.sessions.envelope import TimedSegment, session_time_envelope

# No field of these records has a default: a mapper that forgets a column must
# fail, not report a plausible value.


class SessionTypeNameTaken(Exception):
    """A Session Type already has the name. The message is for the Admin."""


class SessionTypeRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    colour: str | None


class SegmentRecord(BaseModel):
    """One segment, of a Session Template or of a Session: the two tables hold
    the same columns. The records that carry it stay separate (ADR-0005)."""

    model_config = ConfigDict(frozen=True)

    id: str
    start_time: str  # "HH:MM"
    duration_minutes: int
    title: str | None
    type_ids: list[str]


class SessionTemplateRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    start_date: str  # "YYYY-MM-DD"
    end_date: str  # "YYYY-MM-DD"
    # Derived from the segments, not columns.
    start_time: str
    duration_minutes: int
    recurrence: str
    day_of_week: int | None
    location: str | None
    recurrence_days: list[int]
    interval_weeks: int
    info: str | None
    coach_notes: str | None
    is_active: bool
    segments: list[SegmentRecord]


class SessionInstanceRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    date: str  # "YYYY-MM-DD"
    # Derived from the segments, not columns.
    scheduled_at: str  # "YYYY-MM-DDTHH:MM:SS"
    start_time: str
    # For the check-in window; no response includes it. "24:00" or beyond when
    # a segment runs to or past midnight.
    end_time: str
    duration_minutes: int
    location: str | None
    template_id: str | None
    # The slot this Session covers in its template's recurrence (#578).
    original_date: str | None
    edited: bool
    status: str  # "scheduled" or "cancelled"
    cancelled: bool
    info: str | None
    # Admins only (#619).
    coach_notes: str | None
    checkin_window_before_minutes: int | None
    checkin_window_after_minutes: int | None
    segments: list[SegmentRecord]


@runtime_checkable
class AbstractSessionTypeRepository(Protocol):
    async def add(self, name: str) -> SessionTypeRecord: ...

    async def get_by_name(self, name: str) -> SessionTypeRecord | None: ...

    async def get(self, type_id: str) -> SessionTypeRecord | None: ...

    async def list(self) -> builtins.list[SessionTypeRecord]: ...

    async def update(
        self, type_id: str, colour: str | None
    ) -> SessionTypeRecord | None: ...

    async def delete(self, type_id: str) -> SessionTypeRecord | None: ...


@runtime_checkable
class AbstractSessionTemplateRepository(Protocol):
    async def add(self, data: dict[str, Any]) -> SessionTemplateRecord: ...

    async def get(self, template_id: str) -> SessionTemplateRecord | None: ...

    async def list(self) -> builtins.list[SessionTemplateRecord]: ...

    async def update(
        self, template_id: str, data: dict[str, Any]
    ) -> SessionTemplateRecord | None: ...

    async def deactivate(self, template_id: str) -> SessionTemplateRecord | None: ...


@runtime_checkable
class AbstractSessionInstanceRepository(Protocol):
    async def add(self, data: dict[str, Any]) -> SessionInstanceRecord: ...

    async def get(self, instance_id: str) -> SessionInstanceRecord | None: ...

    async def list(self) -> builtins.list[SessionInstanceRecord]: ...

    async def list_upcoming(
        self, as_of: date | None = None
    ) -> builtins.list[SessionInstanceRecord]: ...

    async def list_in_range(
        self, from_date: date, to_date: date
    ) -> builtins.list[SessionInstanceRecord]: ...

    async def cancel(self, instance_id: str) -> SessionInstanceRecord | None:
        """Cancel a Session. A state change, not an edit: it leaves `edited`
        alone, so a reconcile may still drop the Session's slot (#579)."""
        ...

    async def reinstate(self, instance_id: str) -> SessionInstanceRecord | None:
        """Undo a Cancellation. Like cancel, not an edit."""
        ...

    async def update(
        self, instance_id: str, data: dict[str, Any]
    ) -> SessionInstanceRecord | None: ...

    async def delete_unattended(self, instance_id: str) -> SessionInstanceRecord | None:
        """Delete a Session unless it has Attendance. None if it is missing or
        attended: Attendance records training that happened (#578)."""
        ...

    async def cancel_future_for_template(
        self, template_id: str, as_of_date: date
    ) -> builtins.list[SessionInstanceRecord]: ...


def _type_to_record(obj: SessionType) -> SessionTypeRecord:
    return SessionTypeRecord(id=obj.id, name=obj.name, colour=obj.colour)


def _segment_to_record(
    obj: SessionTemplateSegment | SessionInstanceSegment,
) -> SegmentRecord:
    return SegmentRecord(
        id=obj.id,
        start_time=obj.start_time,
        duration_minutes=obj.duration_minutes,
        title=obj.title,
        type_ids=[link.session_type_id for link in obj.type_links],
    )


def _segments_envelope(segments: Sequence[TimedSegment]) -> tuple[str, str]:
    if not segments:
        return "00:00", "00:00"
    return session_time_envelope(segments)


def _recurrence_days(raw: str | None) -> list[int]:
    if raw is None:
        return []
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return []


def _template_to_record(obj: SessionTemplate) -> SessionTemplateRecord:
    segments = [_segment_to_record(s) for s in obj.segments]
    start_time, end_time = _segments_envelope(segments)
    return SessionTemplateRecord(
        id=obj.id,
        title=obj.title,
        start_date=obj.start_date,
        end_date=obj.end_date,
        start_time=start_time,
        duration_minutes=_minutes_between(start_time, end_time),
        recurrence=obj.recurrence,
        day_of_week=obj.day_of_week,
        location=obj.location,
        recurrence_days=_recurrence_days(obj.recurrence_days),
        interval_weeks=obj.interval_weeks,
        info=obj.info,
        coach_notes=obj.coach_notes,
        is_active=obj.is_active,
        segments=segments,
    )


def _instance_to_record(obj: SessionInstance) -> SessionInstanceRecord:
    segments = [_segment_to_record(s) for s in obj.segments]
    start_time, end_time = _segments_envelope(segments)
    return SessionInstanceRecord(
        id=obj.id,
        title=obj.title,
        date=obj.date,
        scheduled_at=f"{obj.date}T{start_time}:00",
        start_time=start_time,
        end_time=end_time,
        duration_minutes=_minutes_between(start_time, end_time),
        location=obj.location,
        template_id=obj.template_id,
        original_date=obj.original_date,
        edited=obj.edited,
        status="cancelled" if obj.cancelled else "scheduled",
        cancelled=obj.cancelled,
        info=obj.info,
        coach_notes=obj.coach_notes,
        checkin_window_before_minutes=obj.checkin_window_before_minutes,
        checkin_window_after_minutes=obj.checkin_window_after_minutes,
        segments=segments,
    )


def _minutes_between(start: str, end: str) -> int:
    sh, sm = (int(p) for p in start.split(":"))
    eh, em = (int(p) for p in end.split(":"))
    return (eh * 60 + em) - (sh * 60 + sm)


def _build_template_segments(
    segments_data: list[dict[str, Any]],
) -> list[SessionTemplateSegment]:
    built = []
    for position, seg in enumerate(segments_data):
        segment = SessionTemplateSegment(
            start_time=seg["start_time"],
            duration_minutes=seg["duration_minutes"],
            title=seg.get("title"),
            position=position,
        )
        segment.type_links = [
            SessionTemplateSegmentType(session_type_id=type_id, position=idx)
            for idx, type_id in enumerate(seg["type_ids"])
        ]
        built.append(segment)
    return built


def _build_instance_segments(
    segments_data: list[dict[str, Any]],
) -> list[SessionInstanceSegment]:
    built = []
    for position, seg in enumerate(segments_data):
        segment = SessionInstanceSegment(
            start_time=seg["start_time"],
            duration_minutes=seg["duration_minutes"],
            title=seg.get("title"),
            position=position,
        )
        segment.type_links = [
            SessionInstanceSegmentType(session_type_id=type_id, position=idx)
            for idx, type_id in enumerate(seg["type_ids"])
        ]
        built.append(segment)
    return built


class SqlSessionTypeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, name: str) -> SessionTypeRecord:
        existing = await self.get_by_name(name)
        if existing:
            raise SessionTypeNameTaken(f"Session type '{name}' already exists")
        obj = SessionType(name=name)
        self._session.add(obj)
        await self._session.flush()
        return _type_to_record(obj)

    async def get_by_name(self, name: str) -> SessionTypeRecord | None:
        result = await self._session.execute(
            select(SessionType).where(SessionType.name == name)
        )
        obj = result.scalar_one_or_none()
        return _type_to_record(obj) if obj else None

    async def get(self, type_id: str) -> SessionTypeRecord | None:
        result = await self._session.execute(
            select(SessionType).where(SessionType.id == type_id)
        )
        obj = result.scalar_one_or_none()
        return _type_to_record(obj) if obj else None

    async def list(self) -> builtins.list[SessionTypeRecord]:
        result = await self._session.execute(select(SessionType))
        return [_type_to_record(row) for row in result.scalars().all()]

    async def update(
        self, type_id: str, colour: str | None
    ) -> SessionTypeRecord | None:
        result = await self._session.execute(
            select(SessionType).where(SessionType.id == type_id)
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        obj.colour = colour
        await self._session.flush()
        return _type_to_record(obj)

    async def delete(self, type_id: str) -> SessionTypeRecord | None:
        result = await self._session.execute(
            select(SessionType).where(SessionType.id == type_id)
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        record = _type_to_record(obj)
        await self._session.delete(obj)
        await self._session.flush()
        return record


class SqlSessionTemplateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, data: dict[str, Any]) -> SessionTemplateRecord:
        serialized = dict(data)
        segments_data = serialized.pop("segments", [])
        if "recurrence_days" in serialized and isinstance(
            serialized["recurrence_days"], list
        ):
            serialized["recurrence_days"] = json.dumps(serialized["recurrence_days"])
        obj = SessionTemplate(**serialized)
        obj.segments = _build_template_segments(segments_data)
        self._session.add(obj)
        await self._session.flush()
        # Re-fetch with segments AND their nested type_links eagerly loaded.
        # refresh(["segments"]) reloads segments but not type_links, so
        # serializing would trigger a lazy load outside the async greenlet
        # (sqlalchemy MissingGreenlet -> 500).
        refreshed = await self.get(obj.id)
        assert refreshed is not None
        return refreshed

    async def get(self, template_id: str) -> SessionTemplateRecord | None:
        result = await self._session.execute(
            select(SessionTemplate)
            .where(SessionTemplate.id == template_id)
            .options(
                selectinload(SessionTemplate.segments).selectinload(
                    SessionTemplateSegment.type_links
                )
            )
        )
        obj = result.scalar_one_or_none()
        return _template_to_record(obj) if obj else None

    async def list(self) -> builtins.list[SessionTemplateRecord]:
        result = await self._session.execute(
            select(SessionTemplate).options(
                selectinload(SessionTemplate.segments).selectinload(
                    SessionTemplateSegment.type_links
                )
            )
        )
        return [_template_to_record(row) for row in result.scalars().all()]

    async def update(
        self, template_id: str, data: dict[str, Any]
    ) -> SessionTemplateRecord | None:
        result = await self._session.execute(
            select(SessionTemplate)
            .where(SessionTemplate.id == template_id)
            .options(
                selectinload(SessionTemplate.segments).selectinload(
                    SessionTemplateSegment.type_links
                )
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        data = dict(data)
        segments_data = data.pop("segments", None)
        if "recurrence_days" in data and isinstance(data["recurrence_days"], list):
            data["recurrence_days"] = json.dumps(data["recurrence_days"])
        for key, value in data.items():
            setattr(obj, key, value)
        if segments_data is not None:
            obj.segments = _build_template_segments(segments_data)
        await self._session.flush()
        # Re-fetch with segments AND their nested type_links eagerly loaded.
        # refresh(["segments"]) reloads segments but not type_links, so
        # serializing would trigger a lazy load outside the async greenlet
        # (sqlalchemy MissingGreenlet -> 500).
        refreshed = await self.get(obj.id)
        assert refreshed is not None
        return refreshed

    async def deactivate(self, template_id: str) -> SessionTemplateRecord | None:
        result = await self._session.execute(
            select(SessionTemplate)
            .where(SessionTemplate.id == template_id)
            .options(
                selectinload(SessionTemplate.segments).selectinload(
                    SessionTemplateSegment.type_links
                )
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        obj.is_active = False
        await self._session.flush()
        return _template_to_record(obj)


class SqlSessionInstanceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, data: dict[str, Any]) -> SessionInstanceRecord:
        serialized = dict(data)
        segments_data = serialized.pop("segments", [])
        obj = SessionInstance(**serialized)
        obj.segments = _build_instance_segments(segments_data)
        self._session.add(obj)
        await self._session.flush()
        # Re-fetch with segments AND their nested type_links eagerly loaded.
        # refresh(["segments"]) reloads segments but not type_links, so
        # serializing would trigger a lazy load outside the async greenlet
        # (sqlalchemy MissingGreenlet -> 500).
        refreshed = await self.get(obj.id)
        assert refreshed is not None
        return refreshed

    async def get(self, instance_id: str) -> SessionInstanceRecord | None:
        result = await self._session.execute(
            select(SessionInstance)
            .where(SessionInstance.id == instance_id)
            .options(
                selectinload(SessionInstance.segments).selectinload(
                    SessionInstanceSegment.type_links
                )
            )
        )
        obj = result.scalar_one_or_none()
        return _instance_to_record(obj) if obj else None

    async def list(self) -> builtins.list[SessionInstanceRecord]:
        result = await self._session.execute(
            select(SessionInstance).options(
                selectinload(SessionInstance.segments).selectinload(
                    SessionInstanceSegment.type_links
                )
            )
        )
        return [_instance_to_record(row) for row in result.scalars().all()]

    async def list_upcoming(
        self, as_of: date | None = None
    ) -> builtins.list[SessionInstanceRecord]:
        today = as_of or date.today()
        result = await self._session.execute(
            select(SessionInstance)
            .where(
                SessionInstance.date >= today,
                SessionInstance.cancelled.is_(False),
            )
            .options(
                selectinload(SessionInstance.segments).selectinload(
                    SessionInstanceSegment.type_links
                )
            )
        )
        return [_instance_to_record(row) for row in result.scalars().all()]

    async def list_in_range(
        self, from_date: date, to_date: date
    ) -> builtins.list[SessionInstanceRecord]:
        # Dates, not ISO strings: the column is a real `date` (#433, #449).
        result = await self._session.execute(
            select(SessionInstance)
            .where(
                SessionInstance.date >= from_date,
                SessionInstance.date <= to_date,
            )
            .options(
                selectinload(SessionInstance.segments).selectinload(
                    SessionInstanceSegment.type_links
                )
            )
        )
        return [_instance_to_record(row) for row in result.scalars().all()]

    async def cancel(self, instance_id: str) -> SessionInstanceRecord | None:
        return await self._set_cancelled(instance_id, True)

    async def reinstate(self, instance_id: str) -> SessionInstanceRecord | None:
        return await self._set_cancelled(instance_id, False)

    async def _set_cancelled(
        self, instance_id: str, cancelled: bool
    ) -> SessionInstanceRecord | None:
        result = await self._session.execute(
            select(SessionInstance)
            .where(SessionInstance.id == instance_id)
            .options(
                selectinload(SessionInstance.segments).selectinload(
                    SessionInstanceSegment.type_links
                )
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        obj.cancelled = cancelled
        await self._session.flush()
        return _instance_to_record(obj)

    async def update(
        self, instance_id: str, data: dict[str, Any]
    ) -> SessionInstanceRecord | None:
        result = await self._session.execute(
            select(SessionInstance)
            .where(SessionInstance.id == instance_id)
            .options(
                selectinload(SessionInstance.segments).selectinload(
                    SessionInstanceSegment.type_links
                )
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        data = dict(data)
        segments_data = data.pop("segments", None)
        for key, value in data.items():
            setattr(obj, key, value)
        if segments_data is not None:
            obj.segments = _build_instance_segments(segments_data)
        obj.edited = True
        await self._session.flush()
        # Re-fetch with segments AND their nested type_links eagerly loaded.
        # refresh(["segments"]) reloads segments but not type_links, so
        # serializing would trigger a lazy load outside the async greenlet
        # (sqlalchemy MissingGreenlet -> 500).
        refreshed = await self.get(obj.id)
        assert refreshed is not None
        return refreshed

    async def delete_unattended(self, instance_id: str) -> SessionInstanceRecord | None:
        if await self._session.scalar(
            select(exists().where(Attendance.session_id == instance_id))
        ):
            return None
        result = await self._session.execute(
            select(SessionInstance)
            .where(SessionInstance.id == instance_id)
            .options(
                selectinload(SessionInstance.segments).selectinload(
                    SessionInstanceSegment.type_links
                )
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return None
        record = _instance_to_record(obj)
        await self._session.delete(obj)
        await self._session.flush()
        return record

    async def cancel_future_for_template(
        self, template_id: str, as_of_date: date
    ) -> builtins.list[SessionInstanceRecord]:
        result = await self._session.execute(
            select(SessionInstance)
            .where(
                SessionInstance.template_id == template_id,
                SessionInstance.date >= as_of_date,
                SessionInstance.cancelled.is_(False),
            )
            .options(
                selectinload(SessionInstance.segments).selectinload(
                    SessionInstanceSegment.type_links
                )
            )
        )
        rows = result.scalars().all()
        for obj in rows:
            obj.cancelled = True
        await self._session.flush()
        return [_instance_to_record(obj) for obj in rows]
