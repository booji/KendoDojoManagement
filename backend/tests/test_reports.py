"""
Unit / integration tests for issue #11 — Reports and CSV export.

NO real DB: the router runs over InMemoryReportRepository's facts and the real
figures (#648). Which Sessions are held is the SQL's rule, so Cancellation is
covered in test_reports_attendance_db.py.

Acceptance criteria exercised here:
  1. GET /reports/attendance returns sessions in date range with headcount and member rates
  2. GET /reports/members/csv lists every member with current grade and join
     date; the JSON GET /reports/members is gone (#571)
  3. GET /reports/attendance/csv and GET /reports/members/csv return valid CSV files
  5. Reports are accessible to admins only (401/403 guards)
"""

from __future__ import annotations

import csv
import io

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.guards import REQUIRE_ADMIN
from app.auth.schemas import AccountClaims
from app.grades.schemas import Grade
from app.main import app
from tests.auth_support import sign_in
from tests.fake_repositories import InMemoryReportRepository

# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

_ADMIN = AccountClaims(sub="admin-uuid", email="admin@dojo.test", role="admin")
_MEMBER = AccountClaims(sub="member-uuid", email="member@dojo.test", role="member")


def _admin_override():
    return _ADMIN


def _member_token() -> str:
    return sign_in(_MEMBER)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture()
def report_repo() -> InMemoryReportRepository:
    from app.reports.dependencies import get_report_repo  # noqa: PLC0415

    repo = InMemoryReportRepository()
    app.dependency_overrides[get_report_repo] = lambda: repo
    return repo


# ---------------------------------------------------------------------------
# AC1 — GET /reports/attendance (date range, headcount, member rates)
# ---------------------------------------------------------------------------


async def test_attendance_report_returns_sessions_in_range(
    report_repo: InMemoryReportRepository,
) -> None:
    """Sessions within the date range appear in the report."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    s1 = report_repo.seed_session("2025-01-10", "member-1", "member-2")
    s2 = report_repo.seed_session("2025-01-17", "member-1")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
        )

    assert response.status_code == 200
    body = response.json()
    assert "sessions" in body
    sessions = body["sessions"]
    assert len(sessions) == 2
    session_ids = {s["session_id"] for s in sessions}
    assert s1.id in session_ids
    assert s2.id in session_ids


async def test_attendance_report_excludes_sessions_outside_range(
    report_repo: InMemoryReportRepository,
) -> None:
    """Sessions outside the date range are excluded."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    report_repo.seed_session("2024-12-31")  # before range
    in_range = report_repo.seed_session("2025-01-15")
    report_repo.seed_session("2025-02-01")  # after range

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
        )

    assert response.status_code == 200
    body = response.json()
    sessions = body["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == in_range.id


async def test_attendance_report_includes_headcount(
    report_repo: InMemoryReportRepository,
) -> None:
    """Each session entry has a headcount equal to attendance record count."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    session = report_repo.seed_session("2025-01-10", "member-1", "member-2", "member-3")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
        )

    assert response.status_code == 200
    body = response.json()
    session_entry = next(s for s in body["sessions"] if s["session_id"] == session.id)
    assert session_entry["headcount"] == 3


async def test_attendance_report_includes_member_rates(
    report_repo: InMemoryReportRepository,
) -> None:
    """Response includes per-member attendance rates for the date range."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    m1 = report_repo.seed_member("Alice Kendo")
    m2 = report_repo.seed_member("Bob Kendo")
    m3 = report_repo.seed_member("Chie Kendo")
    # m1 attended both; m2 only the first; m3 neither
    report_repo.seed_session("2025-01-10", m1, m2, visitors=1)
    report_repo.seed_session("2025-01-17", m1)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
        )

    assert response.status_code == 200
    body = response.json()
    assert "member_rates" in body
    rates = {
        r["member_id"]: (
            r["display_name"],
            r["sessions_attended"],
            r["total_sessions"],
            r["attendance_rate"],
        )
        for r in body["member_rates"]
    }
    assert rates == {
        m1.id: ("Alice Kendo", 2, 2, 1.0),
        m2.id: ("Bob Kendo", 1, 2, 0.5),
        m3.id: ("Chie Kendo", 0, 2, 0.0),
    }


async def test_attendance_report_missing_date_params_returns_422(
    report_repo: InMemoryReportRepository,
) -> None:
    """date_from and date_to are required query params."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/reports/attendance")

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# AC2 — the Members report: GET /reports/members/csv only (#571)
# ---------------------------------------------------------------------------


async def test_members_report_json_endpoint_is_gone(
    report_repo: InMemoryReportRepository,
) -> None:
    """The Members tab left /reports (#571); its JSON endpoint went with it."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/reports/members")

    assert response.status_code == 404


async def test_members_csv_lists_every_member_with_current_grade(
    report_repo: InMemoryReportRepository,
) -> None:
    """One row per Member; current_grade is blank for one with no confirmed
    Promotion (test_current_grade.py covers which one is current)."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    graded = report_repo.seed_member("Graded Member", "2022-06-01", Grade.GOKYUU)
    ungraded = report_repo.seed_member("New Member", "2025-01-01")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/reports/members/csv")

    assert response.status_code == 200
    rows = {r["member_id"]: r for r in csv.DictReader(io.StringIO(response.text))}
    assert rows[graded.id]["current_grade"] == "Gokyū"
    assert rows[ungraded.id]["current_grade"] == ""
    assert len(rows) == 2


# ---------------------------------------------------------------------------
# AC3 — CSV endpoints
# ---------------------------------------------------------------------------


async def test_attendance_csv_content_type(
    report_repo: InMemoryReportRepository,
) -> None:
    """GET /reports/attendance/csv returns text/csv content type."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    report_repo.seed_session("2025-01-10")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance/csv",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
        )

    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]


async def test_attendance_csv_has_correct_columns(
    report_repo: InMemoryReportRepository,
) -> None:
    """Attendance CSV has session_id, date, and headcount columns."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    report_repo.seed_session("2025-01-10", "member-1")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance/csv",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
        )

    assert response.status_code == 200
    lines = response.text.strip().splitlines()
    assert len(lines) >= 2  # header + at least one data row
    header = lines[0].lower()
    assert "session_id" in header
    assert "date" in header
    assert "headcount" in header


async def test_members_csv_content_type(
    report_repo: InMemoryReportRepository,
) -> None:
    """GET /reports/members/csv returns text/csv content type."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    report_repo.seed_member("Alice", "2024-01-01")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/reports/members/csv")

    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]


async def test_members_csv_has_correct_columns(
    report_repo: InMemoryReportRepository,
) -> None:
    """Members CSV has member_id, display_name, join_date, and current_grade columns."""
    app.dependency_overrides[REQUIRE_ADMIN] = _admin_override
    report_repo.seed_member("Alice Kendo", "2024-01-01", Grade.SHODAN)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/reports/members/csv")

    assert response.status_code == 200
    lines = response.text.strip().splitlines()
    assert len(lines) >= 2
    header = lines[0].lower()
    assert "member_id" in header
    assert "display_name" in header
    assert "join_date" in header
    assert "current_grade" in header


# ---------------------------------------------------------------------------
# AC5 — Admin-only access
# ---------------------------------------------------------------------------


async def test_attendance_report_unauthenticated_returns_401(
    report_repo: InMemoryReportRepository,
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
        )

    assert response.status_code == 401


async def test_attendance_report_member_returns_403(
    report_repo: InMemoryReportRepository,
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
            cookies={"access_token": _member_token()},
        )

    assert response.status_code == 403


async def test_members_csv_member_returns_403(
    report_repo: InMemoryReportRepository,
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/members/csv",
            cookies={"access_token": _member_token()},
        )

    assert response.status_code == 403


async def test_attendance_csv_unauthenticated_returns_401(
    report_repo: InMemoryReportRepository,
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get(
            "/reports/attendance/csv",
            params={"date_from": "2025-01-01", "date_to": "2025-01-31"},
        )

    assert response.status_code == 401


async def test_members_csv_unauthenticated_returns_401(
    report_repo: InMemoryReportRepository,
) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/reports/members/csv")

    assert response.status_code == 401
