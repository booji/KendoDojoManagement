"""Every figure the reports show, computed from plain facts (#648).

Rates, rankings, absences and distributions are worked out here, free of the
database and of HTTP, so a test can state a rule as a table. Which Sessions are
held is the repository's rule, and the week walk is ``streaks``'. Each function
returns the rows its report serves.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date, timedelta

from app.grades.schemas import Grade
from app.members.schemas import MembershipStatus
from app.reports.facts import AttendanceDates, HeldSession, ReportMember
from app.reports.schemas import (
    AbsentMemberRead,
    AttendanceRateRead,
    AttendanceStreakRead,
    GradeCountRead,
    MembersReportRow,
    SessionAttendanceRead,
    SessionHeadcountRead,
)
from app.reports.streaks import longest_streak

# An Absent Member has no Attendance in this many days (GLOSSARY.md).
_ABSENT_AFTER = timedelta(days=14)
# Fewer eligible held Sessions than this and a rate is too thin to rank (#562).
_RANKED_FROM_SESSIONS = 4
_RANKING_LENGTH = 10


def member_rates(
    held: Sequence[HeldSession],
    attended: AttendanceDates,
    members: Iterable[ReportMember],
) -> list[AttendanceRateRead]:
    """Attendance Rate (GLOSSARY.md) for each Member who attended in range, and
    for each active Member who did not (at 0%)."""
    return [
        row
        for member in members
        if (row := _rate(held, attended, member))
        and (row.sessions_attended or member.status == "active")
    ]


def top_attendance_rates(
    held: Sequence[HeldSession],
    attended: AttendanceDates,
    members: Iterable[ReportMember],
    statuses: Sequence[MembershipStatus],
) -> list[AttendanceRateRead]:
    """The highest Attendance Rates among Members with one of these Membership
    Statuses, highest first.

    Only Members with at least 4 eligible held Sessions are ranked, so a
    newcomer with one Session does not top it at 100%.
    """
    ranked = [
        row
        for member in members
        if member.status in statuses
        and (row := _rate(held, attended, member))
        and row.total_sessions >= _RANKED_FROM_SESSIONS
    ]
    # By the exact rate, not the rounded one. On a tie, the rate held over more
    # Sessions ranks higher.
    ranked.sort(
        key=lambda r: (
            -r.sessions_attended / r.total_sessions,
            -r.total_sessions,
            r.display_name or "",
        )
    )
    return ranked[:_RANKING_LENGTH]


def _rate(
    held: Sequence[HeldSession], attended: AttendanceDates, member: ReportMember
) -> AttendanceRateRead | None:
    """One Member's Attendance Rate, or None when no Session was held since
    they joined: left out rather than listed at 0 of 0.

    A trial Session before the join date counts on neither side (#559).
    """
    total = sum(1 for s in held if s.date >= member.join_date)
    if total == 0:
        return None
    count = sum(1 for day in attended.get(member.id, ()) if day >= member.join_date)
    return AttendanceRateRead(
        member_id=member.id,
        display_name=member.name,
        sessions_attended=count,
        total_sessions=total,
        attendance_rate=round(count / total, 4),
    )


def attendance_streaks(
    held: Sequence[HeldSession],
    attended: AttendanceDates,
    members: Iterable[ReportMember],
    statuses: Sequence[MembershipStatus],
    today: date,
) -> list[AttendanceStreakRead]:
    """The longest Attendance Streaks (GLOSSARY.md) from 1 January to today,
    one per Member with one of these Membership Statuses, longest first.
    ``running`` marks an Attendance Streak still unbroken as of today.

    Unlike an Attendance Rate, it counts Attendance from before the join date.
    """
    held_dates = [s.date for s in held]
    streaks = [
        AttendanceStreakRead(
            member_id=member.id,
            display_name=member.name,
            weeks=streak.weeks,
            running=streak.running,
        )
        for member in members
        if member.status in statuses
        and (days := attended.get(member.id))
        and (streak := longest_streak(held_dates, days, today)).weeks
    ]
    streaks.sort(key=lambda s: (-s.weeks, s.display_name or ""))
    return streaks[:_RANKING_LENGTH]


def absent_members(
    attended: AttendanceDates,
    members: Iterable[ReportMember],
    statuses: Sequence[MembershipStatus],
    today: date,
) -> list[AbsentMemberRead]:
    """Absent Members (GLOSSARY.md) with one of these Membership Statuses, as
    of today, longest absent first.

    ``attended`` must reach back to each Member's first Session and stop at
    today: a check-in at a future Session does not end an absence.
    """
    absent = []
    for member in members:
        if member.status not in statuses:
            continue
        last = max(attended.get(member.id, ()), default=None)
        # Never attended: absent from the join date.
        since = last or member.join_date
        if since < today - _ABSENT_AFTER:
            absent.append((since, last, member))
    absent.sort(key=lambda a: (a[0], a[2].surname, a[2].first_name))
    return [
        AbsentMemberRead(
            member_id=member.id,
            display_name=member.name,
            email=member.email,
            last_attended=last.isoformat() if last else None,
            days_absent=(today - since).days,
        )
        for since, last, member in absent
    ]


def grade_distribution(
    members: Iterable[ReportMember], statuses: Sequence[MembershipStatus]
) -> list[GradeCountRead]:
    """How many Members with one of these Membership Statuses hold each Grade,
    today: Mukyū up to the highest Grade held, zeros kept.
    """
    counts = Counter(m.grade or Grade.MUKYUU for m in members if m.status in statuses)
    if not counts:
        return []
    grades = list(Grade)
    highest = max(grades.index(g) for g in counts)
    return [
        GradeCountRead(grade=g, display_name=g.display_name, count=counts[g])
        for g in grades[: highest + 1]
    ]


def attendance_report(held: Iterable[HeldSession]) -> list[SessionAttendanceRead]:
    """Everyone at each held Session, Members and Visitors together."""
    return [
        SessionAttendanceRead(
            session_id=s.id,
            date=s.date.isoformat(),
            headcount=s.members + s.visitors,
        )
        for s in held
    ]


def headcount(held: Iterable[HeldSession]) -> list[SessionHeadcountRead]:
    """Members and Visitors at each held Session.

    Every Member counts whatever their Membership Status today: a past
    Session's headcount does not change with it.
    """
    return [
        SessionHeadcountRead(
            session_id=s.id,
            date=s.date.isoformat(),
            members=s.members,
            visitors=s.visitors,
        )
        for s in held
    ]


def members_report(members: Iterable[ReportMember]) -> list[MembersReportRow]:
    """Every Member with their current Grade, blank without a confirmed one."""
    return [
        MembersReportRow(
            member_id=m.id,
            display_name=m.name,
            join_date=m.join_date.isoformat(),
            current_grade=m.grade.short_name if m.grade else None,
            grade_number=m.grade.number if m.grade else None,
        )
        for m in members
    ]
