from __future__ import annotations

from pydantic import BaseModel

from app.grades.schemas import Grade


class SessionAttendanceRead(BaseModel):
    """Also a row of the attendance CSV, which names these columns."""

    session_id: str
    date: str
    headcount: int


class AttendanceRateRead(BaseModel):
    member_id: str
    display_name: str | None
    sessions_attended: int
    total_sessions: int
    attendance_rate: float


class AttendanceReportRead(BaseModel):
    sessions: list[SessionAttendanceRead]
    member_rates: list[AttendanceRateRead]


class GradeCountRead(BaseModel):
    grade: Grade
    display_name: str
    count: int


class SessionHeadcountRead(BaseModel):
    session_id: str
    date: str
    members: int
    visitors: int


class AttendanceStreakRead(BaseModel):
    member_id: str
    display_name: str | None
    weeks: int
    running: bool


class AbsentMemberRead(BaseModel):
    member_id: str
    display_name: str | None
    email: str | None
    # None when they have never attended.
    last_attended: str | None
    days_absent: int


class MembersReportRow(BaseModel):
    """A row of the members CSV. No route sends it as JSON (#571)."""

    member_id: str
    display_name: str | None
    join_date: str
    current_grade: str | None
    grade_number: int | None
