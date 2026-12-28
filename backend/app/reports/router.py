from __future__ import annotations

import csv
import io
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.auth.guards import REQUIRE_ADMIN
from app.auth.schemas import AccountClaims
from app.core.security_logger import log_admin_event
from app.members.schemas import MembershipStatus
from app.reports import figures
from app.reports.dependencies import get_report_repo
from app.reports.repository import AbstractReportRepository
from app.reports.schemas import (
    AbsentMemberRead,
    AttendanceRateRead,
    AttendanceReportRead,
    AttendanceStreakRead,
    GradeCountRead,
    SessionHeadcountRead,
)
from app.reports.streaks import year_start

router = APIRouter(prefix="/reports", tags=["reports"])

_Admin = Annotated[AccountClaims, Depends(REQUIRE_ADMIN)]
_ReportRepo = Annotated[AbstractReportRepository, Depends(get_report_repo)]

_MAX_RANGE_DAYS = 366


def _validate_date_range(date_from: date, date_to: date) -> None:
    if date_to < date_from:
        raise HTTPException(status_code=422, detail="date_to must be >= date_from")
    if (date_to - date_from).days > _MAX_RANGE_DAYS:
        raise HTTPException(
            status_code=422,
            detail=f"Date range must not exceed {_MAX_RANGE_DAYS} days",
        )


_CSV_INJECTION_CHARS = frozenset("=+-@\t\r")


def _safe_csv(value: object) -> object:
    if isinstance(value, str) and value and value[0] in _CSV_INJECTION_CHARS:
        return "'" + value
    return value


def _sanitize_row(row: BaseModel) -> dict[str, object]:
    return {k: _safe_csv(v) for k, v in row.model_dump().items()}


@router.get("/attendance")
async def attendance_report(
    date_from: date,
    date_to: date,
    claims: _Admin,
    repo: _ReportRepo,
) -> AttendanceReportRead:
    _validate_date_range(date_from, date_to)
    held = await repo.held_sessions(date_from, date_to)
    attended = await repo.attendance_dates(date_from, date_to)
    members = await repo.members()
    return AttendanceReportRead(
        sessions=figures.attendance_report(held),
        member_rates=figures.member_rates(held, attended, members),
    )


@router.get("/grades")
async def grade_distribution(
    claims: _Admin,
    repo: _ReportRepo,
    # Literal-typed, so FastAPI answers 422 for any value that is not a known
    # Membership Status.
    status: Annotated[list[MembershipStatus], Query()] = ["active"],
) -> list[GradeCountRead]:
    return figures.grade_distribution(await repo.members(), status)


@router.get("/headcount")
async def headcount(
    date_from: date,
    date_to: date,
    claims: _Admin,
    repo: _ReportRepo,
) -> list[SessionHeadcountRead]:
    _validate_date_range(date_from, date_to)
    return figures.headcount(await repo.held_sessions(date_from, date_to))


@router.get("/attendance-rates")
async def top_attendance_rates(
    date_from: date,
    date_to: date,
    claims: _Admin,
    repo: _ReportRepo,
    status: Annotated[list[MembershipStatus], Query()] = ["active"],
) -> list[AttendanceRateRead]:
    """Top 10 Attendance Rates over the range, among Members with at least 4
    eligible held Sessions in it."""
    _validate_date_range(date_from, date_to)
    held = await repo.held_sessions(date_from, date_to)
    attended = await repo.attendance_dates(date_from, date_to)
    members = await repo.members()
    return figures.top_attendance_rates(held, attended, members, status)


@router.get("/streaks")
async def attendance_streaks(
    claims: _Admin,
    repo: _ReportRepo,
    status: Annotated[list[MembershipStatus], Query()] = ["active"],
) -> list[AttendanceStreakRead]:
    """Top 10 Attendance Streaks this year. Takes no date range: a streak
    always covers 1 January to today."""
    today = date.today()
    held = await repo.held_sessions(year_start(today), today)
    attended = await repo.attendance_dates(year_start(today), today)
    members = await repo.members()
    return figures.attendance_streaks(held, attended, members, status, today)


@router.get("/absent-members")
async def absent_members(
    claims: _Admin,
    repo: _ReportRepo,
    status: Annotated[list[MembershipStatus], Query()] = ["active"],
) -> list[AbsentMemberRead]:
    today = date.today()
    attended = await repo.attendance_dates(None, today)
    return figures.absent_members(attended, await repo.members(), status, today)


@router.get("/attendance/csv")
async def attendance_csv(
    date_from: date,
    date_to: date,
    claims: _Admin,
    repo: _ReportRepo,
) -> StreamingResponse:
    _validate_date_range(date_from, date_to)
    sessions = figures.attendance_report(await repo.held_sessions(date_from, date_to))
    log_admin_event(
        "report_exported",
        claims.sub,
        report="attendance",
        date_from=date_from.isoformat(),
        date_to=date_to.isoformat(),
    )
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["session_id", "date", "headcount"])
    writer.writeheader()
    writer.writerows(_sanitize_row(r) for r in sessions)
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=attendance.csv"},
    )


@router.get("/members/csv")
async def members_csv(
    claims: _Admin,
    repo: _ReportRepo,
) -> StreamingResponse:
    members = figures.members_report(await repo.members())
    log_admin_event("report_exported", claims.sub, report="members")
    output = io.StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=[
            "member_id",
            "display_name",
            "join_date",
            "current_grade",
            "grade_number",
        ],
    )
    writer.writeheader()
    writer.writerows(_sanitize_row(r) for r in members)
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=members.csv"},
    )
