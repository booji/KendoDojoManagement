"""The facts the report figures are computed from, read from PostgreSQL (#648).

What a figure makes of them is test_report_figures.py's. Everything runs in
2015, a year no other test seeds.
"""

from __future__ import annotations

import uuid
from datetime import date

from app.attendance.repository import SqlAttendanceRepository
from app.grades.repository import SqlGradeRepository
from app.grades.schemas import Grade
from app.members.repository import SqlMemberRepository
from app.reports.facts import HeldSession, ReportMember
from app.reports.repository import SqlReportRepository
from app.sessions.repository import SqlSessionInstanceRepository

_SEGMENT = {"start_time": "19:00", "duration_minutes": 90, "type_ids": []}
_ADMIN_ID = str(uuid.uuid4())
_FROM, _TO = date(2015, 3, 1), date(2015, 3, 31)


async def _member(db, **overrides) -> str:
    member = await SqlMemberRepository(db).add(
        {
            "email": f"{uuid.uuid4().hex[:8]}@dojo.test",
            "first_name": "Ai",
            "surname": "Sato",
            "join_date": "2015-01-01",
            "membership_status": "active",
            **overrides,
        }
    )
    return member["id"]


async def _session(db, day: str, *members: str, visitors: int = 0) -> str:
    session = await SqlSessionInstanceRepository(db).add(
        {"title": "Keiko", "date": day, "segments": [_SEGMENT]}
    )
    attendance = SqlAttendanceRepository(db)
    for member in members:
        await attendance.admin_mark_attended(session["id"], member, _ADMIN_ID)
    for i in range(visitors):
        await attendance.add_visitor(session["id"], f"Visitor {i}", _ADMIN_ID)
    return session["id"]


async def _cancel(db, session_id: str) -> None:
    await SqlSessionInstanceRepository(db).cancel(session_id)
    db.expire_all()


async def test_held_sessions_carry_their_member_and_visitor_counts(db_client) -> None:
    ai, bo = await _member(db_client), await _member(db_client, first_name="Bo")
    last_day = await _session(db_client, "2015-03-31", ai, bo, visitors=1)
    first_day = await _session(db_client, "2015-03-01")
    await _session(db_client, "2015-02-28", ai)
    await _session(db_client, "2015-04-01", ai)
    await _cancel(db_client, await _session(db_client, "2015-03-10", ai))

    assert await SqlReportRepository(db_client).held_sessions(_FROM, _TO) == [
        HeldSession(first_day, date(2015, 3, 1), members=0, visitors=0),
        HeldSession(last_day, date(2015, 3, 31), members=2, visitors=1),
    ]


async def test_attendance_dates_are_each_member_s_held_sessions_in_range(
    db_client,
) -> None:
    # Joined later: the date is still a fact, whichever figures leave it out.
    ai = await _member(db_client, join_date="2015-03-20")
    bo = await _member(db_client, first_name="Bo", membership_status="archived")
    never = await _member(db_client, first_name="Cy")
    await _session(db_client, "2015-02-28", ai)
    await _session(db_client, "2015-03-01", ai, bo, visitors=1)
    await _session(db_client, "2015-03-31", ai)
    await _session(db_client, "2015-03-31", ai)
    await _session(db_client, "2015-04-01", ai)
    await _cancel(db_client, await _session(db_client, "2015-03-10", ai))
    repo = SqlReportRepository(db_client)

    in_range = await repo.attendance_dates(_FROM, _TO)
    until = await repo.attendance_dates(None, _TO)

    assert {m: sorted(days) for m, days in in_range.items()} == {
        ai: [_FROM, _TO, _TO],
        bo: [_FROM],
    }
    assert sorted(until[ai]) == [date(2015, 2, 28), _FROM, _TO, _TO]
    assert never not in until


async def test_members_carry_their_status_and_confirmed_grade(db_client) -> None:
    ai = await _member(
        db_client, email="ai@facts.test", display_name="Ai-chan", join_date="2015-02-03"
    )
    bo = await _member(
        db_client,
        email="bo@facts.test",
        first_name="Bo",
        membership_status="archived",
    )
    grades = SqlGradeRepository(db_client)
    for grade, day, status in (
        ("IKKYUU", "2015-03-01", "confirmed"),
        ("SHODAN", "2015-06-01", "confirmed"),
        ("NIDAN", "2015-09-01", "pending"),
    ):
        await grades.add_promotion(
            ai, grade, grade.title(), None, f"{day}T00:00:00+00:00", status
        )

    members = {m.id: m for m in await SqlReportRepository(db_client).members()}

    assert members[ai] == ReportMember(
        id=ai,
        first_name="Ai",
        surname="Sato",
        display_name="Ai-chan",
        email="ai@facts.test",
        join_date=date(2015, 2, 3),
        status="active",
        grade=Grade.SHODAN,
    )
    assert members[bo] == ReportMember(
        id=bo,
        first_name="Bo",
        surname="Sato",
        display_name=None,
        email="bo@facts.test",
        join_date=date(2015, 1, 1),
        status="archived",
        grade=None,
    )
