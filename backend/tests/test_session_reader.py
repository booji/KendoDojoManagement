"""SessionReader: a Session as its caller sees it (#646).

The reader is called directly over the in-memory repositories. What only HTTP
can show (the guard, the wiring, the serialized keys) stays in the route tests.
"""

from __future__ import annotations

from datetime import date

from app.sessions.reader import SessionCaller, SessionReader
from app.sessions.schemas import MemberSessionInstanceRead, SessionInstanceRead
from tests.fake_repositories import (
    InMemoryAttendanceRepository,
    InMemorySessionInstanceRepository,
)

_ADMIN = SessionCaller(is_admin=True, member_id=None)
_MEMBER = SessionCaller(is_admin=False, member_id="member-1")


def _reader(
    sessions: InMemorySessionInstanceRepository,
    attendance: InMemoryAttendanceRepository | None = None,
) -> SessionReader:
    return SessionReader(sessions, attendance or InMemoryAttendanceRepository())


async def test_get_returns_the_callers_own_read_model() -> None:
    sessions = InMemorySessionInstanceRepository()
    session_id = sessions.seed(coach_notes="Admins only")["id"]
    reader = _reader(sessions)

    as_admin = await reader.get(_ADMIN, session_id)
    as_member = await reader.get(_MEMBER, session_id)

    assert type(as_admin) is SessionInstanceRead
    assert as_admin.coach_notes == "Admins only"
    assert type(as_member) is MemberSessionInstanceRead
    assert "coach_notes" not in as_member.model_dump()


async def test_get_returns_none_for_an_unknown_session() -> None:
    assert await _reader(InMemorySessionInstanceRepository()).get(_ADMIN, "x") is None


async def test_attendance_figures_are_the_callers_and_agree_on_every_read() -> None:
    """The detail once always said 0 and not checked in (#646)."""
    sessions = InMemorySessionInstanceRepository()
    attended = sessions.seed(date="2099-06-10")["id"]
    empty = sessions.seed(date="2099-06-11")["id"]
    attendance = InMemoryAttendanceRepository()
    # Marked by an Admin: it still counts as the Member's own (#340).
    await attendance.admin_mark_attended(attended, "member-1", "admin-account")
    await attendance.add_visitor(attended, "Visitor", "admin-account")
    reader = _reader(sessions, attendance)

    async def figures(caller: SessionCaller) -> list[list[tuple[int, bool]]]:
        day = date(2099, 6, 10)
        reads = [
            await reader.upcoming(caller),
            await reader.in_window(caller, day, date(2099, 6, 11)),
            [await reader.get(caller, attended), await reader.get(caller, empty)],
        ]
        return [[(s.attendance_count, s.is_checked_in) for s in r] for r in reads]

    assert await figures(_MEMBER) == [[(2, True), (0, False)]] * 3
    # No Member record: the Visitor's empty member_id must not match (#340).
    assert await figures(_ADMIN) == [[(2, False), (0, False)]] * 3


async def test_lists_are_earliest_first_whatever_the_storage_order() -> None:
    """By date, then start time (#644)."""
    sessions = InMemorySessionInstanceRepository()
    for title, day, start in (
        ("Third", "2099-06-20", "09:00"),
        ("Second", "2099-06-10", "20:00"),
        ("First", "2099-06-10", "12:00"),
    ):
        segment = {"start_time": start, "duration_minutes": 60, "type_ids": []}
        sessions.seed(title=title, date=day, segments=[segment])
    reader = _reader(sessions)

    window = await reader.in_window(_MEMBER, date(2099, 6, 1), date(2099, 6, 30))
    upcoming = await reader.upcoming(_MEMBER)

    assert [s.title for s in window] == ["First", "Second", "Third"]
    assert [s.title for s in upcoming] == ["First", "Second", "Third"]


async def test_lists_show_a_cancellation_only_in_an_admins_window() -> None:
    sessions = InMemorySessionInstanceRepository()
    held = sessions.seed(date="2099-06-10")["id"]
    cancelled = sessions.seed(date="2099-06-15", cancelled=True)["id"]
    sessions.seed(date="2099-07-01")  # outside the window
    reader = _reader(sessions)
    window = date(2099, 6, 10), date(2099, 6, 15)

    as_admin = await reader.in_window(_ADMIN, *window)
    assert [(s.id, s.cancelled) for s in as_admin] == [(held, False), (cancelled, True)]
    assert [s.id for s in await reader.in_window(_MEMBER, *window)] == [held]
    for caller in (_ADMIN, _MEMBER):
        assert cancelled not in [s.id for s in await reader.upcoming(caller)]


async def test_get_shows_a_member_a_cancelled_session_on_purpose() -> None:
    """An old link must open on the "Cancelled" badge, not a 404 (#646)."""
    sessions = InMemorySessionInstanceRepository()
    session_id = sessions.seed(cancelled=True, coach_notes="Admins only")["id"]

    read = await _reader(sessions).get(_MEMBER, session_id)

    assert type(read) is MemberSessionInstanceRead
    assert read.cancelled is True


async def test_a_list_reads_attendance_in_one_call() -> None:
    """Never one query per Session (#339)."""

    class CountingAttendance(InMemoryAttendanceRepository):
        calls = 0

        async def summary_for_sessions(self, session_ids, member_id):
            self.calls += 1
            return await super().summary_for_sessions(session_ids, member_id)

        async def list_for_session(self, session_id):
            raise AssertionError("read attendance one Session at a time")

    sessions = InMemorySessionInstanceRepository()
    for day in (1, 2, 3):
        sessions.seed(date=f"2099-03-0{day}")
    attendance = CountingAttendance()

    assert len(await _reader(sessions, attendance).upcoming(_MEMBER)) == 3
    assert attendance.calls == 1
