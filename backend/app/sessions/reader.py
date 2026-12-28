"""The Session read path: a Session as its caller sees it (#646)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date

from app.attendance.repository import (
    AbstractAttendanceRepository,
    AttendanceFiguresRecord,
)
from app.sessions.repository import (
    AbstractSessionInstanceRepository,
    SegmentRecord,
    SessionInstanceRecord,
)
from app.sessions.schemas import (
    MemberSessionInstanceRead,
    SegmentRead,
    SessionInstanceRead,
)

SessionRead = SessionInstanceRead | MemberSessionInstanceRead


@dataclass(frozen=True)
class SessionCaller:
    """Who is reading. ``member_id`` is their Member id, not their Account id:
    Attendance is keyed by Member (#340). An Account with no Member record has
    None, and is never checked in."""

    is_admin: bool
    member_id: str | None


def checkin_link(session_id: str) -> str:
    """The one check-in link a session has (#191).

    Tokenless, stable and public: it drives POST /sessions/{id}/checkin, which
    authenticates the member and enforces the check-in window, so the link
    itself grants nothing on its own.
    """
    origin = os.getenv("PUBLIC_ORIGIN") or os.getenv(
        "WEBAUTHN_ORIGIN", "http://localhost:5173"
    )
    return f"{origin.rstrip('/')}/checkin/session/{session_id}"


def segment_read(record: SegmentRecord) -> SegmentRead:
    return SegmentRead(
        id=record.id,
        start_time=record.start_time,
        duration_minutes=record.duration_minutes,
        title=record.title,
        type_ids=record.type_ids,
    )


def member_read(
    record: SessionInstanceRecord, figures: AttendanceFiguresRecord
) -> MemberSessionInstanceRead:
    return MemberSessionInstanceRead(
        id=record.id,
        title=record.title,
        date=record.date,
        start_time=record.start_time,
        duration_minutes=record.duration_minutes,
        template_id=record.template_id,
        cancelled=record.cancelled,
        location=record.location,
        info=record.info,
        checkin_link=checkin_link(record.id),
        checkin_window_before_minutes=record.checkin_window_before_minutes,
        checkin_window_after_minutes=record.checkin_window_after_minutes,
        attendance_count=figures.attendance_count,
        is_checked_in=figures.is_checked_in,
        segments=[segment_read(s) for s in record.segments],
    )


def admin_read(
    record: SessionInstanceRecord, figures: AttendanceFiguresRecord
) -> SessionInstanceRead:
    """The member's fields plus the admin-only ones, each named here (#619)."""
    return SessionInstanceRead(
        **dict(member_read(record, figures)), coach_notes=record.coach_notes
    )


class SessionReader:
    """Sessions as one caller sees them: their audience's read model, with the
    Attendance figures and check-in link filled in, lists earliest first.

    Who sees a Cancellation:

    - ``in_window``: an Admin does, a Member does not.
    - ``upcoming``: nobody does. The repository query leaves them out, for the
      calendar feed too.
    - ``get``: everybody does. A Member who opens an old link should see the
      "Cancelled" badge rather than a 404 that explains nothing.
    """

    def __init__(
        self,
        sessions: AbstractSessionInstanceRepository,
        attendance: AbstractAttendanceRepository,
    ) -> None:
        self._sessions = sessions
        self._attendance = attendance

    async def in_window(
        self, caller: SessionCaller, from_date: date, to_date: date
    ) -> list[SessionRead]:
        records = await self._sessions.list_in_range(from_date, to_date)
        if not caller.is_admin:
            records = [r for r in records if not r.cancelled]
        return await self._read(caller, records)

    async def upcoming(self, caller: SessionCaller) -> list[SessionRead]:
        return await self._read(caller, await self._sessions.list_upcoming())

    async def get(self, caller: SessionCaller, session_id: str) -> SessionRead | None:
        record = await self._sessions.get(session_id)
        if record is None:
            return None
        [read] = await self._read(caller, [record])
        return read

    async def _read(
        self, caller: SessionCaller, records: list[SessionInstanceRecord]
    ) -> list[SessionRead]:
        read = admin_read if caller.is_admin else member_read
        # One call for every Session, never one per Session (#339).
        figures = await self._attendance.summary_for_sessions(
            [r.id for r in records], caller.member_id
        )
        reads = [read(r, figures[r.id]) for r in records]
        # The repositories return storage order, and the calendar and Sessions
        # page group in arrival order (#644).
        return sorted(reads, key=lambda s: (s.date, s.start_time))
