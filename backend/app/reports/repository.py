from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Protocol, cast, runtime_checkable

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attendance.db_models import Attendance
from app.grades.repository import SqlGradeRepository
from app.grades.schemas import Grade
from app.members.db_models import Member
from app.members.schemas import MembershipStatus
from app.reports.facts import AttendanceDates, HeldSession, ReportMember
from app.sessions.db_models import SessionInstance


@runtime_checkable
class AbstractReportRepository(Protocol):
    """The facts behind the reports. What they amount to is
    ``app.reports.figures``' business, so nothing here ranks, rounds or
    filters by a rule of a particular report."""

    async def held_sessions(self, date_from: date, date_to: date) -> list[HeldSession]:
        """Held Sessions in range, oldest first."""
        ...

    async def attendance_dates(
        self, date_from: date | None, date_to: date
    ) -> AttendanceDates:
        """When each Member attended a held Session in range; ``date_from``
        None reaches back to the first one. A Member with none is absent from
        the result, and Visitors are not Members, so they never appear."""
        ...

    async def members(self) -> list[ReportMember]:
        """Every Member, whatever their Membership Status."""
        ...


def _held(date_from: date | None, date_to: date) -> ColumnElement[bool]:
    """A held Session in range: one not under Cancellation (GLOSSARY.md)."""
    held = and_(SessionInstance.cancelled.is_(False), SessionInstance.date <= date_to)
    return held if date_from is None else and_(held, SessionInstance.date >= date_from)


class SqlReportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def held_sessions(self, date_from: date, date_to: date) -> list[HeldSession]:
        result = await self._session.execute(
            select(
                SessionInstance.id,
                SessionInstance.date,
                # Each counts its non-NULL rows: an Attendance has a Member or
                # a Visitor's name, never both.
                func.count(Attendance.member_id),
                func.count(Attendance.visitor_name),
            )
            .outerjoin(Attendance, Attendance.session_id == SessionInstance.id)
            .where(_held(date_from, date_to))
            .group_by(SessionInstance.id, SessionInstance.date)
            .order_by(SessionInstance.date)
        )
        return [
            HeldSession(id, date.fromisoformat(day), members, visitors)
            for id, day, members, visitors in result.all()
        ]

    async def attendance_dates(
        self, date_from: date | None, date_to: date
    ) -> AttendanceDates:
        result = await self._session.execute(
            select(Attendance.member_id, SessionInstance.date)
            .join(SessionInstance, SessionInstance.id == Attendance.session_id)
            .where(Attendance.member_id.is_not(None), _held(date_from, date_to))
        )
        dates: dict[str, list[date]] = defaultdict(list)
        for member_id, day in result.all():
            dates[cast(str, member_id)].append(date.fromisoformat(day))
        return dict(dates)

    async def members(self) -> list[ReportMember]:
        members = (await self._session.execute(select(Member))).scalars().all()
        grades = await SqlGradeRepository(self._session).get_current_grades(
            [m.id for m in members]
        )
        return [
            ReportMember(
                id=m.id,
                first_name=m.first_name,
                surname=m.surname,
                display_name=m.display_name,
                email=m.email,
                join_date=date.fromisoformat(m.join_date),
                status=cast(MembershipStatus, m.membership_status),
                grade=Grade(grades[m.id]["grade"]) if m.id in grades else None,
            )
            for m in members
        ]
