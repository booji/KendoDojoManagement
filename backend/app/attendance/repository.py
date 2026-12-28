from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict
from sqlalchemy import false, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance.db_models import Attendance
from app.members.db_models import Member
from app.members.schemas import member_name
from app.sessions.db_models import SessionInstance


class AttendanceRecord(BaseModel):
    """One attendee of a Session: a Member, or a Visitor with only a name."""

    model_config = ConfigDict(frozen=True)

    id: str
    session_id: str
    member_id: str | None
    visitor_name: str | None
    checked_in_at: str
    recorded_by: str


class NamedAttendanceRecord(AttendanceRecord):
    """With the Member's name as shown, None for a Visitor."""

    display_name: str | None


class MemberAttendanceRecord(AttendanceRecord):
    """With the Session it was at, for a Member's Attendance history."""

    session_title: str
    session_date: str


class AttendanceFiguresRecord(BaseModel):
    """A Session's Attendance as one caller sees it."""

    model_config = ConfigDict(frozen=True)

    attendance_count: int
    is_checked_in: bool


@runtime_checkable
class AbstractAttendanceRepository(Protocol):
    async def check_in(
        self, session_id: str, member_id: str, recorded_by: str
    ) -> AttendanceRecord: ...

    async def list_for_session(
        self, session_id: str
    ) -> list[NamedAttendanceRecord]: ...

    async def get_by_session_member(
        self, session_id: str, member_id: str
    ) -> AttendanceRecord | None: ...

    async def admin_mark_attended(
        self, session_id: str, member_id: str, recorded_by: str
    ) -> NamedAttendanceRecord: ...

    async def remove_attendance(self, session_id: str, member_id: str) -> bool: ...

    async def add_visitor(
        self, session_id: str, visitor_name: str, recorded_by: str
    ) -> AttendanceRecord: ...

    async def list_for_member(self, member_id: str) -> list[MemberAttendanceRecord]: ...

    async def summary_for_sessions(
        self, session_ids: list[str], member_id: str | None
    ) -> dict[str, AttendanceFiguresRecord]: ...


def _to_record(row: Attendance) -> AttendanceRecord:
    return AttendanceRecord(
        id=row.id,
        session_id=row.session_id,
        member_id=row.member_id,
        visitor_name=row.visitor_name,
        checked_in_at=row.checked_in_at,
        recorded_by=row.recorded_by,
    )


def _to_named_record(
    row: Attendance,
    display_name: str | None,
    first_name: str | None,
    surname: str | None,
) -> NamedAttendanceRecord:
    return NamedAttendanceRecord(
        **_to_record(row).model_dump(),
        display_name=member_name(display_name, first_name, surname),
    )


class SqlAttendanceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def check_in(
        self, session_id: str, member_id: str, recorded_by: str
    ) -> AttendanceRecord:
        obj = Attendance(
            session_id=session_id,
            member_id=member_id,
            checked_in_at=datetime.now(UTC).isoformat(),
            recorded_by=recorded_by,
        )
        self._session.add(obj)
        await self._session.flush()
        return _to_record(obj)

    async def list_for_session(self, session_id: str) -> list[NamedAttendanceRecord]:
        result = await self._session.execute(
            select(Attendance, Member.display_name, Member.first_name, Member.surname)
            .outerjoin(Member, Attendance.member_id == Member.id)
            .where(Attendance.session_id == session_id)
        )
        return [
            _to_named_record(
                row.Attendance, row.display_name, row.first_name, row.surname
            )
            for row in result.all()
        ]

    async def get_by_session_member(
        self, session_id: str, member_id: str
    ) -> AttendanceRecord | None:
        result = await self._session.execute(
            select(Attendance).where(
                Attendance.session_id == session_id,
                Attendance.member_id == member_id,
            )
        )
        obj = result.scalar_one_or_none()
        return _to_record(obj) if obj else None

    async def admin_mark_attended(
        self, session_id: str, member_id: str, recorded_by: str
    ) -> NamedAttendanceRecord:
        obj = Attendance(
            session_id=session_id,
            member_id=member_id,
            visitor_name=None,
            checked_in_at=datetime.now(UTC).isoformat(),
            recorded_by=recorded_by,
        )
        self._session.add(obj)
        await self._session.flush()
        result = await self._session.execute(
            select(Attendance, Member.display_name, Member.first_name, Member.surname)
            .outerjoin(Member, Attendance.member_id == Member.id)
            .where(Attendance.id == obj.id)
        )
        row = result.one()
        return _to_named_record(
            row.Attendance, row.display_name, row.first_name, row.surname
        )

    async def remove_attendance(self, session_id: str, member_id: str) -> bool:
        result = await self._session.execute(
            select(Attendance).where(
                Attendance.session_id == session_id,
                Attendance.member_id == member_id,
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            return False
        await self._session.delete(obj)
        await self._session.flush()
        return True

    async def add_visitor(
        self, session_id: str, visitor_name: str, recorded_by: str
    ) -> AttendanceRecord:
        obj = Attendance(
            session_id=session_id,
            member_id=None,
            visitor_name=visitor_name,
            checked_in_at=datetime.now(UTC).isoformat(),
            recorded_by=recorded_by,
        )
        self._session.add(obj)
        await self._session.flush()
        return _to_record(obj)

    async def list_for_member(self, member_id: str) -> list[MemberAttendanceRecord]:
        result = await self._session.execute(
            select(Attendance, SessionInstance.title, SessionInstance.date)
            .join(SessionInstance, Attendance.session_id == SessionInstance.id)
            .where(Attendance.member_id == member_id)
            .order_by(SessionInstance.date.desc(), Attendance.checked_in_at.desc())
        )
        return [
            MemberAttendanceRecord(
                **_to_record(row.Attendance).model_dump(),
                session_title=row.title,
                session_date=row.date,
            )
            for row in result.all()
        ]

    async def summary_for_sessions(
        self, session_ids: list[str], member_id: str | None
    ) -> dict[str, AttendanceFiguresRecord]:
        """Attendance count, and whether member_id is among the attendees, for
        every requested session -- in one query.

        Deliberately no join against Member: a count needs no display name, and
        the caller (GET /sessions) wants two numbers per session, not rows.

        member_id is a Member id however the attendance was recorded (#340), so
        plain equality answers "am I checked in" for an admin-marked member as
        well as a self check-in. A caller with no member record (member_id
        None) is never checked in -- comparing against NULL would instead
        match every visitor row, which has a NULL member_id.
        """
        if not session_ids:
            return {}

        result = await self._session.execute(
            select(
                Attendance.session_id,
                func.count().label("attendance_count"),
                func.count()
                .filter(
                    false() if member_id is None else Attendance.member_id == member_id
                )
                .label("own_records"),
            )
            .where(Attendance.session_id.in_(session_ids))
            .group_by(Attendance.session_id)
        )
        found = {
            row.session_id: AttendanceFiguresRecord(
                attendance_count=row.attendance_count,
                is_checked_in=row.own_records > 0,
            )
            for row in result.all()
        }
        nobody = AttendanceFiguresRecord(attendance_count=0, is_checked_in=False)
        return {session_id: found.get(session_id, nobody) for session_id in session_ids}
