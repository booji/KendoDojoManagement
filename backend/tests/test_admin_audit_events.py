"""Admin writes and exports land in the security event log (#460).

Each event records who (the Admin's user_id), from where (ip_address), and
which object; an edit names the fields it changed, never their values.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.attendance.dependencies import get_attendance_repo
from app.auth.dependencies import get_recovery_repo
from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.dependencies import get_uow
from app.federations.dependencies import get_federation_repo
from app.grades.dependencies import get_grade_repo
from app.main import app
from app.member_federations.dependencies import get_member_federation_repo
from app.members.dependencies import get_member_repo
from app.reports.dependencies import get_report_repo
from app.sessions.dependencies import get_session_instance_repo
from app.settings.dependencies import get_dojo_settings_repo
from tests.dojo_settings_support import default_dojo_settings
from tests.fake_repositories import (
    InMemoryAttendanceRepository,
    InMemoryDojoSettingsRepository,
    InMemoryFederationRepository,
    InMemoryGradeRepository,
    InMemoryMemberFederationRepository,
    InMemoryMemberRepository,
    InMemoryRecoveryRepository,
    InMemoryReportRepository,
    InMemorySessionInstanceRepository,
    RecordingUnitOfWork,
)

_ADMIN = AccountClaims(sub="admin-uuid", email="admin@dojo.test", role="admin")
_IP = "203.0.113.9"

pytestmark = pytest.mark.usefixtures("security_events_to_caplog")


@pytest.fixture(autouse=True)
def as_admin():
    app.dependency_overrides[REQUIRE_ADMIN] = lambda: _ADMIN
    yield
    app.dependency_overrides.clear()


@pytest.fixture()
def member_repo() -> InMemoryMemberRepository:
    repo = InMemoryMemberRepository()
    app.dependency_overrides[get_member_repo] = lambda: repo
    return repo


def _client() -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app, client=(_IP, 4242)),
        base_url="http://test/api",
    )


def _events(caplog: pytest.LogCaptureFixture, event_type: str) -> list[dict[str, Any]]:
    """The logged events of one type, without their (unpredictable) timestamp."""
    return [
        {k: v for k, v in e.items() if k != "timestamp"}
        for e in (
            json.loads(r.getMessage())
            for r in caplog.records
            if r.name == "security_events"
        )
        if e["event_type"] == event_type
    ]


def _member_payload(**overrides: Any) -> dict[str, Any]:
    return {
        "email": "taro@dojo.test",
        "first_name": "Taro",
        "surname": "Yamada",
        "dob": "1990-06-15",
        "join_date": "2024-01-10",
        "membership_status": "active",
        "is_coach": False,
        "is_first_aider": False,
        "emergency_contact_name": "Hanako Yamada",
        "emergency_contact_phone": "+447700900000",
        **overrides,
    }


async def test_member_create_is_logged(member_repo, caplog) -> None:
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            response = await c.post("/members", json=_member_payload())

    assert response.status_code == 201
    assert _events(caplog, "member_created") == [
        {
            "event_type": "member_created",
            "result": "success",
            "user_id": "admin-uuid",
            "ip_address": _IP,
            "detail": {"member_id": response.json()["id"]},
        }
    ]


async def test_member_edit_logs_only_the_names_of_fields_that_changed(
    member_repo, caplog
) -> None:
    """The SPA sends the whole form back; only real changes are named, and
    no value, old or new, reaches the log."""
    member = member_repo.seed(**_member_payload())
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            response = await c.put(
                f"/members/{member.id}",
                json=_member_payload(surname="Suzuki", membership_status="inactive"),
            )

    assert response.status_code == 200
    assert _events(caplog, "member_updated") == [
        {
            "event_type": "member_updated",
            "result": "success",
            "user_id": "admin-uuid",
            "ip_address": _IP,
            "detail": {
                "member_id": member.id,
                "changed_fields": ["membership_status", "surname"],
            },
        }
    ]
    assert "Suzuki" not in caplog.text and "Yamada" not in caplog.text


async def test_member_erasure_is_logged(db_client, member_repo, caplog) -> None:
    # db_client: erasure runs SQL, which must stay on this test's own
    # connection, not the app's pool, or a later test hits a "different loop"
    # error (#291).
    member = member_repo.seed(
        **_member_payload(membership_status="archived"), id=str(uuid.uuid4())
    )
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            response = await c.post(f"/members/{member.id}/erase")

    assert response.status_code == 200
    assert _events(caplog, "member_erased") == [
        {
            "event_type": "member_erased",
            "result": "success",
            "user_id": "admin-uuid",
            "ip_address": _IP,
            "detail": {"member_id": member.id},
        }
    ]


@pytest.fixture()
def settings_repo() -> InMemoryDojoSettingsRepository:
    repo = InMemoryDojoSettingsRepository()
    app.dependency_overrides[get_dojo_settings_repo] = lambda: repo
    return repo


async def test_settings_edit_logs_only_the_names_of_fields_that_changed(
    settings_repo, caplog
) -> None:
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            response = await c.put(
                "/settings/dojo",
                json=default_dojo_settings(
                    dojo_name="Renshinkan", login_show_logo=False
                ),
            )

    assert response.status_code == 200
    assert _events(caplog, "dojo_settings_updated") == [
        {
            "event_type": "dojo_settings_updated",
            "result": "success",
            "user_id": "admin-uuid",
            "ip_address": _IP,
            "detail": {"changed_fields": ["dojo_name", "login_show_logo"]},
        }
    ]
    assert "Renshinkan" not in caplog.text


@pytest.mark.parametrize(
    ("endpoint", "field"),
    [
        ("/settings/logo", "logo_url"),
        ("/settings/background", "background_image_url"),
    ],
)
async def test_branding_upload_is_logged(
    settings_repo, caplog, endpoint: str, field: str
) -> None:
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            response = await c.post(
                endpoint, files={"file": ("brand.png", png, "image/png")}
            )

    assert response.status_code == 200
    assert _events(caplog, "dojo_settings_updated") == [
        {
            "event_type": "dojo_settings_updated",
            "result": "success",
            "user_id": "admin-uuid",
            "ip_address": _IP,
            "detail": {"changed_fields": [field]},
        }
    ]


@pytest.mark.parametrize(
    ("url", "detail"),
    [
        (
            "/reports/attendance/csv?date_from=2026-01-01&date_to=2026-03-31",
            {
                "report": "attendance",
                "date_from": "2026-01-01",
                "date_to": "2026-03-31",
            },
        ),
        ("/reports/members/csv", {"report": "members"}),
    ],
)
async def test_report_export_is_logged(caplog, url: str, detail: dict) -> None:
    app.dependency_overrides[get_report_repo] = InMemoryReportRepository
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            response = await c.get(url)

    assert response.status_code == 200
    assert _events(caplog, "report_exported") == [
        {
            "event_type": "report_exported",
            "result": "success",
            "user_id": "admin-uuid",
            "ip_address": _IP,
            "detail": detail,
        }
    ]


async def test_member_edit_of_a_member_gone_mid_request_is_404_and_not_logged(
    caplog,
) -> None:
    """The Member is read, then deleted before the update lands."""

    class _VanishingRepo(InMemoryMemberRepository):
        async def update(self, member_id, data):
            return None

    repo = _VanishingRepo()
    member = repo.seed(**_member_payload())
    app.dependency_overrides[get_member_repo] = lambda: repo
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            response = await c.put(
                f"/members/{member.id}", json=_member_payload(surname="Suzuki")
            )

    assert response.status_code == 404
    assert _events(caplog, "member_updated") == []


# --- A Member's Grades, Federation Memberships and Attendance (#724) ---------


@dataclass
class _Dojo:
    """One Member, one Session and one federation, in memory."""

    member: str
    session: str
    federation: str
    grades: InMemoryGradeRepository
    memberships: InMemoryMemberFederationRepository
    uow: RecordingUnitOfWork


@pytest.fixture()
def dojo(member_repo) -> _Dojo:
    sessions = InMemorySessionInstanceRepository()
    attendance = InMemoryAttendanceRepository()
    federations = InMemoryFederationRepository()
    built = _Dojo(
        member=member_repo.seed(**_member_payload()).id,
        session=sessions.seed().id,
        federation=federations._insert({"name": "Kendo Federation"}).id,
        grades=InMemoryGradeRepository(),
        memberships=InMemoryMemberFederationRepository(),
        uow=RecordingUnitOfWork(),
    )
    app.dependency_overrides |= {
        get_grade_repo: lambda: built.grades,
        get_member_federation_repo: lambda: built.memberships,
        get_federation_repo: lambda: federations,
        get_session_instance_repo: lambda: sessions,
        get_attendance_repo: lambda: attendance,
        get_uow: lambda: built.uow,
    }
    return built


def _logged(caplog: pytest.LogCaptureFixture) -> list[tuple[str, dict[str, Any]]]:
    events = [
        json.loads(r.getMessage())
        for r in caplog.records
        if r.name == "security_events"
    ]
    for event in events:
        assert event["result"] == "success"
        assert event["user_id"] == "admin-uuid"
        assert event["ip_address"] == _IP
    return [(e["event_type"], e["detail"]) for e in events]


_GRADE = {"grade": "SHODAN", "awarded_at": "2026-01-01T00:00:00Z"}


async def test_grade_writes_are_logged(dojo: _Dojo, caplog) -> None:
    grades = f"/members/{dojo.member}/grades"
    proposed = [
        await dojo.grades.add_promotion(
            member_id=dojo.member,
            grade="IKKYUU",
            display_name="Ikkyū",
            assigned_by=None,
            promoted_at="2025-01-01T00:00:00+00:00",
            status="pending",
        )
        for _ in range(2)
    ]
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            assigned = await c.post(grades, json=_GRADE)
            await c.post(f"{grades}/{proposed[0].id}/approve")
            await c.delete(f"{grades}/{proposed[1].id}")

    assert _logged(caplog) == [
        (event, {"member_id": dojo.member, "grade_entry_id": entry})
        for event, entry in (
            ("grade_assigned", assigned.json()["id"]),
            ("grade_approved", proposed[0].id),
            ("grade_rejected", proposed[1].id),
        )
    ]
    assert "SHODAN" not in caplog.text and "IKKYUU" not in caplog.text


async def test_federation_membership_writes_are_logged(dojo: _Dojo, caplog) -> None:
    path = f"/members/{dojo.member}/federations"
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            added = await c.post(
                path, json={"federation_id": dojo.federation, "member_number": "JP-77"}
            )
            membership = added.json()["id"]
            # The number is sent back unchanged; only the date is an edit.
            await c.put(
                f"{path}/{membership}",
                json={"member_number": "JP-77", "renewal_date": "2027-04-01"},
            )
            await c.delete(f"{path}/{membership}")

    ids = {"member_id": dojo.member, "federation_membership_id": membership}
    assert _logged(caplog) == [
        ("federation_membership_added", ids),
        ("federation_membership_updated", ids | {"changed_fields": ["renewal_date"]}),
        ("federation_membership_removed", ids),
    ]
    assert "JP-77" not in caplog.text and "2027-04-01" not in caplog.text


async def test_an_admin_override_is_logged(dojo: _Dojo, caplog) -> None:
    path = f"/sessions/{dojo.session}"
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            await c.post(f"{path}/attendance", json={"member_id": dojo.member})
            await c.delete(f"{path}/attendance/{dojo.member}")
            visitor = await c.post(f"{path}/visitors", json={"visitor_name": "Jiro"})

    ids = {"session_id": dojo.session, "member_id": dojo.member}
    assert _logged(caplog) == [
        ("attendance_added", ids),
        ("attendance_removed", ids),
        (
            "visitor_added",
            {"session_id": dojo.session, "attendance_id": visitor.json()["id"]},
        ),
    ]
    assert "Jiro" not in caplog.text


_NOBODY = str(uuid.uuid4())


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/members/{nobody}/grades", _GRADE),
        ("POST", "/members/{member}/grades/{nobody}/approve", None),
        ("DELETE", "/members/{member}/grades/{nobody}", None),
        ("PUT", "/members/{member}/federations/{nobody}", {"member_number": "1"}),
        ("DELETE", "/members/{member}/federations/{nobody}", None),
        ("DELETE", "/sessions/{session}/attendance/{nobody}", None),
        ("POST", "/sessions/{nobody}/visitors", {"visitor_name": "Jiro"}),
    ],
)
async def test_a_refused_write_is_not_logged(
    dojo: _Dojo, caplog, method: str, path: str, body: dict | None
) -> None:
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            response = await c.request(
                method,
                path.format(member=dojo.member, session=dojo.session, nobody=_NOBODY),
                json=body,
            )

    assert response.status_code == 404
    assert _logged(caplog) == []


async def test_a_grade_that_is_not_pending_is_refused_and_not_logged(
    dojo: _Dojo, caplog
) -> None:
    grades = f"/members/{dojo.member}/grades"
    async with _client() as c:
        entry = (await c.post(grades, json=_GRADE)).json()["id"]
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="security_events"):
            approve = await c.post(f"{grades}/{entry}/approve")
            reject = await c.delete(f"{grades}/{entry}")

    assert (approve.status_code, reject.status_code) == (409, 409)
    assert _logged(caplog) == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/members/{member}/grades", _GRADE),
        ("POST", "/members/{member}/grades/{grade}/approve", None),
        ("DELETE", "/members/{member}/grades/{grade}", None),
        (
            "POST",
            "/members/{member}/federations",
            {"federation_id": "{federation}", "member_number": "1"},
        ),
        ("PUT", "/members/{member}/federations/{membership}", {"member_number": "2"}),
        ("DELETE", "/members/{member}/federations/{membership}", None),
        ("POST", "/sessions/{session}/attendance", {"member_id": "{member}"}),
        ("DELETE", "/sessions/{session}/attendance/{attendee}", None),
        ("POST", "/sessions/{session}/visitors", {"visitor_name": "Jiro"}),
        ("POST", "/auth/recovery/codes/generate", None),
        ("POST", "/auth/recovery/codes/regenerate", None),
    ],
)
async def test_a_write_that_does_not_commit_is_not_logged(
    dojo: _Dojo, caplog, method: str, path: str, body: dict | None
) -> None:
    attendee = str(uuid.uuid4())
    app.dependency_overrides |= {
        REQUIRE_MEMBER: lambda: _ADMIN,
        get_recovery_repo: InMemoryRecoveryRepository,
    }
    grade = await dojo.grades.add_promotion(
        member_id=dojo.member,
        grade="IKKYUU",
        display_name="Ikkyū",
        assigned_by=None,
        promoted_at="2025-01-01T00:00:00+00:00",
        status="pending",
    )
    membership = await dojo.memberships.add(
        {
            "member_id": dojo.member,
            "federation_id": dojo.federation,
            "member_number": "1",
        }
    )
    async with _client() as c:
        await c.post(
            f"/sessions/{dojo.session}/attendance", json={"member_id": attendee}
        )
    ids = {
        "member": dojo.member,
        "session": dojo.session,
        "federation": dojo.federation,
        "grade": grade.id,
        "membership": membership.id,
        "attendee": attendee,
    }

    async def lost() -> None:
        raise RuntimeError("the database went away")

    dojo.uow.commit = lost  # type: ignore[method-assign]
    caplog.clear()  # the set-up's own
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            with pytest.raises(RuntimeError, match="went away"):
                await c.request(
                    method,
                    path.format(**ids),
                    json=body and {k: v.format(**ids) for k, v in body.items()},
                )

    assert _logged(caplog) == []


async def test_issuing_recovery_codes_is_logged(caplog) -> None:
    """A Member's own act, logged because new codes are a way to keep access."""
    codes = InMemoryRecoveryRepository()
    app.dependency_overrides |= {
        REQUIRE_MEMBER: lambda: _ADMIN,
        get_recovery_repo: lambda: codes,
        get_uow: RecordingUnitOfWork,
    }
    with caplog.at_level(logging.INFO, logger="security_events"):
        async with _client() as c:
            first = await c.post("/auth/recovery/codes/generate")
            refused = await c.post("/auth/recovery/codes/generate")
            second = await c.post("/auth/recovery/codes/regenerate")

    assert refused.status_code == 409
    assert _logged(caplog) == [
        ("recovery_codes_issued", {"replaced": False}),
        ("recovery_codes_issued", {"replaced": True}),
    ]
    for code in first.json()["codes"] + second.json()["codes"]:
        assert code not in caplog.text
