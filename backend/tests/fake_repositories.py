"""In-memory fakes for the session, attendance, member, Admin directory, Account,
passkey, Auth Session, Invite, recovery code, admin recovery token,
recovery attempt, grade, Federation Membership and report repository interfaces.

These are *fakes*, not stubs: a working implementation of the whole interface,
not canned answers for the two methods one test happens to call. That
distinction is the point of issue #337.

Seventeen test files used to carry their own ``StubSessionInstanceRepo``, and
only four of them implemented ``list_in_range``. Production code grew branches
to tolerate that -- ``hasattr(repo, "list_in_range")`` and a ``_with_envelope``
fallback in ``app/sessions/router.py`` -- so a partial test double was shaping
the production interface. One complete implementation per interface removes the
reason those branches exist.

``members`` repeated the shape: eleven partial stubs, three of which stored a
``date`` where the implementation stores an ISO string, and two routers
converting before every write to compensate (#348).

Seeding follows Front Door First (Meszaros, *xUnit Test Patterns*): fixture data
enters through the constructor or ``seed(**overrides)``, both of which funnel
into the same private ``_insert`` that ``add()`` uses. Tests never touch
``_store``. A record a test plants is therefore always a shape production could
have produced -- which is exactly the invariant the ``_with_envelope`` fallback
was written to paper over.

Unknown keys are rejected rather than stored, mirroring ``SessionInstance(**data)``
raising on a column that does not exist. A test seeding a field the schema has
never had fails at the seed, not three assertions later.

The record projections below deliberately mirror ``_instance_to_record`` /
``_template_to_record`` / ``_type_to_record`` in ``app/sessions/repository.py``, and
reuse that module's envelope helpers rather than recomputing the derivation, so
there is exactly one definition of a session's displayed time.
"""

from __future__ import annotations

import builtins
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, NamedTuple

# Private imports on purpose: the fake must project a record the same way the
# SQL implementation does, and importing the derivation is the only way to
# guarantee that without a second copy of it drifting.
from sqlalchemy.exc import IntegrityError

from app.attendance.repository import (
    AttendanceFiguresRecord,
    AttendanceRecord,
    MemberAttendanceRecord,
    NamedAttendanceRecord,
)
from app.auth.account_repository import AccountRecord
from app.auth.attempt_repository import FAILURE_WINDOW, locks_recovery
from app.auth.auth_session_repository import AuthSessionRecord, NewAuthSession
from app.auth.invite_repository import InviteRecord
from app.auth.passkey_repository import PasskeyRecord
from app.auth.recovery_repository import AdminTokenRecord, RecoveryCodeRecord
from app.auth.schemas import AuthSessionKind
from app.federations.repository import FederationRecord
from app.grades.repository import (
    AbstractGradeRepository,
    PendingPromotionRecord,
    PromotionNotPending,
    PromotionRecord,
)
from app.grades.schemas import Grade, PromotionStatus
from app.member_federations.repository import MemberFederationRecord
from app.members.db_models import BARRED_FROM_SIGN_IN
from app.members.repository import MemberEmailTaken, MemberRecord
from app.reports.facts import HeldSession, ReportMember
from app.sessions.repository import (
    SegmentRecord,
    SessionInstanceRecord,
    SessionTemplateRecord,
    SessionTypeNameTaken,
    SessionTypeRecord,
    _minutes_between,
    _recurrence_days,
    _segments_envelope,
)
from app.settings.repository import DEFAULT_DOJO_SETTINGS, DojoSettingsRecord

# ---------------------------------------------------------------------------
# Row handling shared by the three session fakes
# ---------------------------------------------------------------------------


def _row(defaults: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Apply column defaults to seeded data, rejecting keys that are not columns."""
    unknown = set(data) - set(defaults)
    if unknown:
        raise TypeError(
            f"unknown column(s) {sorted(unknown)} -- the SQL repository would "
            f"raise here too. Known columns: {sorted(defaults)}"
        )
    return {**defaults, **data}


def _segments(segments_data: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Build stored segments, assigning the ids the database would assign."""
    return [
        {
            "id": seg.get("id") or str(uuid.uuid4()),
            "start_time": seg["start_time"],
            "duration_minutes": seg["duration_minutes"],
            "title": seg.get("title"),
            "type_ids": list(seg.get("type_ids") or []),
        }
        for seg in segments_data or []
    ]


# One segment that yields a valid envelope, so ``seed()`` with no arguments
# produces a record the router can render.
def _default_segments() -> list[dict[str, Any]]:
    return [
        {
            "start_time": "19:00",
            "duration_minutes": 90,
            "title": None,
            "type_ids": [],
        }
    ]


# ---------------------------------------------------------------------------
# Session types
# ---------------------------------------------------------------------------


class InMemorySessionTypeRepository:
    """In-memory implementation of ``AbstractSessionTypeRepository``."""

    _DEFAULTS: dict[str, Any] = {"id": None, "name": None, "colour": None}

    def __init__(self, records: list[dict[str, Any]] | None = None) -> None:
        self._store: dict[str, dict[str, Any]] = {}
        for record in records or []:
            self._insert(record)

    # -- seeding ------------------------------------------------------------

    def seed(self, **overrides: Any) -> SessionTypeRecord:
        return self._insert(overrides)

    def _insert(self, data: dict[str, Any]) -> SessionTypeRecord:
        row = _row(self._DEFAULTS, data)
        if row["name"] is None:
            raise TypeError("a session type needs a name")
        if any(r["name"] == row["name"] for r in self._store.values()):
            raise SessionTypeNameTaken(f"Session type '{row['name']}' already exists")
        row["id"] = row["id"] or str(uuid.uuid4())
        self._store[row["id"]] = row
        return SessionTypeRecord(**row)

    # -- interface ----------------------------------------------------------

    async def add(self, name: str) -> SessionTypeRecord:
        return self._insert({"name": name})

    async def get_by_name(self, name: str) -> SessionTypeRecord | None:
        return next(
            (SessionTypeRecord(**r) for r in self._store.values() if r["name"] == name),
            None,
        )

    async def get(self, type_id: str) -> SessionTypeRecord | None:
        row = self._store.get(type_id)
        return SessionTypeRecord(**row) if row else None

    async def list(self) -> list[SessionTypeRecord]:
        return [SessionTypeRecord(**r) for r in self._store.values()]

    async def update(
        self, type_id: str, colour: str | None
    ) -> SessionTypeRecord | None:
        row = self._store.get(type_id)
        if row is None:
            return None
        row["colour"] = colour
        return SessionTypeRecord(**row)

    async def delete(self, type_id: str) -> SessionTypeRecord | None:
        row = self._store.pop(type_id, None)
        return SessionTypeRecord(**row) if row else None


# ---------------------------------------------------------------------------
# Session templates
# ---------------------------------------------------------------------------


class InMemorySessionTemplateRepository:
    """In-memory implementation of ``AbstractSessionTemplateRepository``."""

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "title": "Template",
        "start_date": None,
        "end_date": None,
        "recurrence": "weekly",
        "day_of_week": None,
        "location": None,
        "recurrence_days": [],
        "interval_weeks": 1,
        "info": None,
        "coach_notes": None,
        "is_active": True,
        "segments": None,
    }

    def __init__(self, records: list[dict[str, Any]] | None = None) -> None:
        self._store: dict[str, dict[str, Any]] = {}
        for record in records or []:
            self._insert(record)

    # -- seeding ------------------------------------------------------------

    def seed(self, **overrides: Any) -> SessionTemplateRecord:
        return self._insert(overrides)

    def _insert(self, data: dict[str, Any]) -> SessionTemplateRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        row["start_date"] = row["start_date"] or date.today().isoformat()
        row["end_date"] = row["end_date"] or date.today().isoformat()
        row["segments"] = _segments(
            row["segments"] if row["segments"] is not None else _default_segments()
        )
        self._store[row["id"]] = row
        return _template_record(row)

    # -- interface ----------------------------------------------------------

    async def add(self, data: dict[str, Any]) -> SessionTemplateRecord:
        return self._insert(data)

    async def get(self, template_id: str) -> SessionTemplateRecord | None:
        row = self._store.get(template_id)
        return _template_record(row) if row else None

    async def list(self) -> list[SessionTemplateRecord]:
        return [_template_record(r) for r in self._store.values()]

    async def update(
        self, template_id: str, data: dict[str, Any]
    ) -> SessionTemplateRecord | None:
        row = self._store.get(template_id)
        if row is None:
            return None
        updates = _row(self._DEFAULTS, data) if data else {}
        for key, value in data.items():
            row[key] = _segments(value) if key == "segments" else updates[key]
        return _template_record(row)

    async def deactivate(self, template_id: str) -> SessionTemplateRecord | None:
        row = self._store.get(template_id)
        if row is None:
            return None
        row["is_active"] = False
        return _template_record(row)


def _template_record(row: dict[str, Any]) -> SessionTemplateRecord:
    """Mirror of ``_template_to_record`` in app/sessions/repository.py."""
    raw_days = row["recurrence_days"]
    segments = [SegmentRecord(**s) for s in row["segments"]]
    start_time, end_time = _segments_envelope(segments)
    return SessionTemplateRecord(
        id=row["id"],
        title=row["title"],
        start_date=row["start_date"],
        end_date=row["end_date"],
        start_time=start_time,
        duration_minutes=_minutes_between(start_time, end_time),
        recurrence=row["recurrence"],
        day_of_week=row["day_of_week"],
        location=row["location"],
        recurrence_days=list(raw_days)
        if isinstance(raw_days, list)
        else _recurrence_days(raw_days),
        interval_weeks=row["interval_weeks"],
        info=row["info"],
        coach_notes=row["coach_notes"],
        is_active=row["is_active"],
        segments=segments,
    )


# ---------------------------------------------------------------------------
# Session instances
# ---------------------------------------------------------------------------


class InMemorySessionInstanceRepository:
    """In-memory implementation of ``AbstractSessionInstanceRepository``."""

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "title": "Session",
        "date": None,
        "template_id": None,
        "original_date": None,
        "edited": False,
        "cancelled": False,
        "location": None,
        "info": None,
        "coach_notes": None,
        "checkin_window_before_minutes": None,
        "checkin_window_after_minutes": None,
        "segments": None,
    }

    def __init__(self, records: list[dict[str, Any]] | None = None) -> None:
        self._store: dict[str, dict[str, Any]] = {}
        for record in records or []:
            self._insert(record)

    # -- seeding ------------------------------------------------------------

    def seed(self, **overrides: Any) -> SessionInstanceRecord:
        return self._insert(overrides)

    def _insert(self, data: dict[str, Any]) -> SessionInstanceRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        row["date"] = row["date"] or date.today().isoformat()
        row["segments"] = _segments(
            row["segments"] if row["segments"] is not None else _default_segments()
        )
        self._store[row["id"]] = row
        return _instance_record(row)

    # -- interface ----------------------------------------------------------

    async def add(self, data: dict[str, Any]) -> SessionInstanceRecord:
        return self._insert(data)

    async def get(self, instance_id: str) -> SessionInstanceRecord | None:
        row = self._store.get(instance_id)
        return _instance_record(row) if row else None

    async def list(self) -> list[SessionInstanceRecord]:
        return [_instance_record(r) for r in self._store.values()]

    async def list_upcoming(
        self, as_of: date | None = None
    ) -> list[SessionInstanceRecord]:
        today = (as_of or date.today()).isoformat()
        return [
            _instance_record(r)
            for r in self._store.values()
            if r["date"] >= today and not r["cancelled"]
        ]

    async def list_in_range(
        self, from_date: date, to_date: date
    ) -> list[SessionInstanceRecord]:
        from_iso, to_iso = from_date.isoformat(), to_date.isoformat()
        return [
            _instance_record(r)
            for r in self._store.values()
            if from_iso <= r["date"] <= to_iso
        ]

    async def cancel(self, instance_id: str) -> SessionInstanceRecord | None:
        return self._set_cancelled(instance_id, True)

    async def reinstate(self, instance_id: str) -> SessionInstanceRecord | None:
        return self._set_cancelled(instance_id, False)

    def _set_cancelled(
        self, instance_id: str, cancelled: bool
    ) -> SessionInstanceRecord | None:
        row = self._store.get(instance_id)
        if row is None:
            return None
        row["cancelled"] = cancelled
        return _instance_record(row)

    async def update(
        self, instance_id: str, data: dict[str, Any]
    ) -> SessionInstanceRecord | None:
        row = self._store.get(instance_id)
        if row is None:
            return None
        updates = _row(self._DEFAULTS, data) if data else {}
        for key, value in data.items():
            row[key] = _segments(value) if key == "segments" else updates[key]
        row["edited"] = True
        return _instance_record(row)

    async def delete_unattended(self, instance_id: str) -> SessionInstanceRecord | None:
        # No Attendance lives here: the in-memory attendance fake is separate.
        row = self._store.pop(instance_id, None)
        return _instance_record(row) if row else None

    async def cancel_future_for_template(
        self, template_id: str, as_of_date: date
    ) -> list[SessionInstanceRecord]:
        as_of = as_of_date.isoformat()
        cancelled = []
        for row in self._store.values():
            if (
                row["template_id"] == template_id
                and row["date"] >= as_of
                and not row["cancelled"]
            ):
                row["cancelled"] = True
                cancelled.append(_instance_record(row))
        return cancelled


def _instance_record(row: dict[str, Any]) -> SessionInstanceRecord:
    """Mirror of ``_instance_to_record`` in app/sessions/repository.py."""
    segments = [SegmentRecord(**s) for s in row["segments"]]
    start_time, end_time = _segments_envelope(segments)
    return SessionInstanceRecord(
        id=row["id"],
        title=row["title"],
        date=row["date"],
        start_time=start_time,
        end_time=end_time,
        duration_minutes=_minutes_between(start_time, end_time),
        location=row["location"],
        template_id=row["template_id"],
        original_date=row["original_date"],
        edited=row["edited"],
        cancelled=row["cancelled"],
        info=row["info"],
        coach_notes=row["coach_notes"],
        checkin_window_before_minutes=row["checkin_window_before_minutes"],
        checkin_window_after_minutes=row["checkin_window_after_minutes"],
        segments=segments,
    )


# ---------------------------------------------------------------------------
# Attendance
# ---------------------------------------------------------------------------


class InMemoryAttendanceRepository:
    """In-memory implementation of ``AbstractAttendanceRepository``.

    ``display_names`` stands in for the outer join the SQL implementation does
    against Member: a mapping of member id to the name that join would resolve.
    Absent an entry, the name comes back None, which is what the SQL path
    returns for an attendance row with no matching Member. It is public and
    mutable so a test can name a member after construction -- that is fixture
    configuration, not a back door into stored records.
    """

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "session_id": None,
        "member_id": None,
        "visitor_name": None,
        "checked_in_at": None,
        "recorded_by": None,
    }

    def __init__(
        self,
        records: list[dict[str, Any]] | None = None,
        display_names: dict[str, str] | None = None,
    ) -> None:
        self._store: list[AttendanceRecord] = []
        self.display_names = dict(display_names or {})
        for record in records or []:
            self._insert(record)

    # -- seeding ------------------------------------------------------------

    def seed(self, **overrides: Any) -> AttendanceRecord:
        return self._insert(overrides)

    def _insert(self, data: dict[str, Any]) -> AttendanceRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        row["checked_in_at"] = row["checked_in_at"] or datetime.now(UTC).isoformat()
        row["recorded_by"] = row["recorded_by"] or str(uuid.uuid4())
        record = AttendanceRecord(**row)
        self._store.append(record)
        return record

    def _named(self, record: AttendanceRecord) -> NamedAttendanceRecord:
        name = self.display_names.get(record.member_id) if record.member_id else None
        return NamedAttendanceRecord(**record.model_dump(), display_name=name)

    # -- interface ----------------------------------------------------------

    def _refuse_duplicate(self, session_id: str, member_id: str) -> None:
        # Mirrors uq_attendance_session_member (#431), as the database says it.
        if any(
            r.session_id == session_id and r.member_id == member_id for r in self._store
        ):
            raise IntegrityError(
                "INSERT INTO attendance",
                {},
                Exception('unique constraint "uq_attendance_session_member"'),
            )

    async def check_in(
        self, session_id: str, member_id: str, recorded_by: str
    ) -> AttendanceRecord:
        self._refuse_duplicate(session_id, member_id)
        return self._insert(
            {
                "session_id": session_id,
                "member_id": member_id,
                "recorded_by": recorded_by,
            }
        )

    async def list_for_session(self, session_id: str) -> list[NamedAttendanceRecord]:
        return [self._named(r) for r in self._store if r.session_id == session_id]

    async def get_by_session_member(
        self, session_id: str, member_id: str
    ) -> AttendanceRecord | None:
        return next(
            (
                r
                for r in self._store
                if r.session_id == session_id and r.member_id == member_id
            ),
            None,
        )

    async def admin_mark_attended(
        self, session_id: str, member_id: str, recorded_by: str
    ) -> NamedAttendanceRecord:
        self._refuse_duplicate(session_id, member_id)
        record = self._insert(
            {
                "session_id": session_id,
                "member_id": member_id,
                "visitor_name": None,
                "recorded_by": recorded_by,
            }
        )
        return self._named(record)

    async def remove_attendance(self, session_id: str, member_id: str) -> bool:
        for index, row in enumerate(self._store):
            if row.session_id == session_id and row.member_id == member_id:
                del self._store[index]
                return True
        return False

    async def add_visitor(
        self, session_id: str, visitor_name: str, recorded_by: str
    ) -> AttendanceRecord:
        return self._insert(
            {
                "session_id": session_id,
                "member_id": None,
                "visitor_name": visitor_name,
                "recorded_by": recorded_by,
            }
        )

    async def list_for_member(self, member_id: str) -> list[MemberAttendanceRecord]:
        # ponytail: stands in for the SQL join against Session with blanks;
        # test_member_attendance_history_db.py covers the real values.
        return [
            MemberAttendanceRecord(**r.model_dump(), session_title="", session_date="")
            for r in self._store
            if r.member_id == member_id
        ]

    async def summary_for_sessions(
        self, session_ids: list[str], member_id: str | None
    ) -> dict[str, AttendanceFiguresRecord]:
        wanted = set(session_ids)
        rows = [r for r in self._store if r.session_id in wanted]
        return {
            session_id: AttendanceFiguresRecord(
                attendance_count=sum(1 for r in rows if r.session_id == session_id),
                # member_id None (a user with no member record) is never
                # checked in -- matching it against a visitor row's NULL
                # member_id is the bug the SQL path guards too (#340).
                is_checked_in=member_id is not None
                and any(
                    r.session_id == session_id and r.member_id == member_id
                    for r in rows
                ),
            )
            for session_id in session_ids
        }


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------

# ``members.dob`` and ``members.join_date`` are ``String(10)`` columns, so
# ``SqlMemberRepository`` writes a ``date`` as its ISO string. Eleven partial
# stubs stored whatever they were handed, and ``members/router.py`` and
# ``accounts/router.py`` each converted before writing to compensate -- production
# shaped by incomplete test doubles, the shape #337 found for sessions. #345
# deleted those guards; the rule lives here now (#348).
_MEMBER_DATE_COLUMNS = ("dob", "join_date")


def _stored_member(data: dict[str, Any]) -> dict[str, Any]:
    """Return ``data`` the way ``SqlMemberRepository`` would store it."""
    stored = dict(data)
    for key in _MEMBER_DATE_COLUMNS:
        value = stored.get(key)
        if hasattr(value, "isoformat"):
            stored[key] = value.isoformat()
    return stored


class InMemoryMemberRepository:
    """In-memory implementation of ``AbstractMemberRepository``."""

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "email": None,
        "first_name": "Member",
        "surname": "Test",
        "display_name": None,
        "dob": None,
        "join_date": None,
        "membership_status": "active",
        "is_coach": False,
        "is_first_aider": False,
        "emergency_contact_name": None,
        "emergency_contact_phone": None,
        "user_id": None,
        "anonymised_at": None,
        "anonymised_by": None,
    }

    def __init__(self, records: list[dict[str, Any]] | None = None) -> None:
        self._store: dict[str, MemberRecord] = {}
        for record in records or []:
            self._insert(record)

    # -- seeding ------------------------------------------------------------

    def seed(self, **overrides: Any) -> MemberRecord:
        return self._insert(overrides)

    def _insert(self, data: dict[str, Any]) -> MemberRecord:
        row = _stored_member(_row(self._DEFAULTS, data))
        row["id"] = row["id"] or str(uuid.uuid4())
        row["join_date"] = row["join_date"] or date.today().isoformat()
        record = MemberRecord(**row)
        self._store[record.id] = record
        return record

    # -- interface ----------------------------------------------------------

    async def get(self, member_id: str) -> MemberRecord | None:
        return self._store.get(member_id)

    async def get_by_email(self, email: str) -> MemberRecord | None:
        # An erased member has a NULL email; Postgres never matches those with
        # ``=``, so neither does this.
        if email is None:
            return None
        return next((r for r in self._store.values() if r.email == email), None)

    async def get_by_user_id(self, user_id: str) -> MemberRecord | None:
        return next((r for r in self._store.values() if r.user_id == user_id), None)

    async def add(self, data: dict[str, Any]) -> MemberRecord:
        if await self.get_by_email(data.get("email")):
            raise MemberEmailTaken(
                f"Member with email '{data['email']}' already exists"
            )
        return self._insert(data)

    async def update(self, member_id: str, data: dict[str, Any]) -> MemberRecord | None:
        record = self._store.get(member_id)
        if record is None:
            return None
        updated = MemberRecord(**_stored_member(_row(record.model_dump(), data)))
        self._store[member_id] = updated
        return updated

    async def list(
        self,
        status: str | None = None,
        search: str | None = None,
    ) -> list[MemberRecord]:
        rows = list(self._store.values())
        if status is not None:
            rows = [r for r in rows if r.membership_status == status]
        else:
            # Archived members are shelved out of the default roster.
            rows = [r for r in rows if r.membership_status != "archived"]
        if search is not None:
            term = search.lower()
            rows = [
                r
                for r in rows
                if term in r.first_name.lower()
                or term in r.surname.lower()
                or term in (r.email or "").lower()
            ]
        return rows


class InMemoryAdminDirectory:
    """In-memory implementation of ``AbstractAdminDirectory``.

    The Members are the repository's, so one a test has barred stops counting
    as an Admin here too, as in SQL.
    """

    def __init__(self, members: InMemoryMemberRepository) -> None:
        self._members = members
        self._admins: set[str] = set()

    def appoint(self, *account_ids: str) -> None:
        self._admins.update(account_ids)

    async def is_admin(self, user_id: str | None) -> bool:
        if user_id is None or user_id not in self._admins:
            return False
        member = await self._members.get_by_user_id(user_id)
        return (
            member is not None and member.membership_status not in BARRED_FROM_SIGN_IN
        )

    async def count_admins(self) -> int:
        return sum([await self.is_admin(account_id) for account_id in self._admins])

    async def any_admin_account(self) -> bool:
        return bool(self._admins)


class InMemoryAuthSessionRepository:
    """In-memory implementation of ``AbstractAuthSessionRepository``.

    ``find`` joins the Account in SQL; here ``seed_account`` stands in for the
    accounts table, so a test can change an Account's role, or whether its
    Member may sign in, under a live Auth Session. ``sign_in`` is the front door: it seeds the
    Account and stores a row built by the same ``new_auth_session`` that
    production sign-in uses.
    """

    def __init__(self) -> None:
        self._store: dict[str, NewAuthSession] = {}
        self._accounts: dict[str, Any] = {}
        self._barred: set[str] = set()

    # -- seeding ------------------------------------------------------------

    def seed_account(self, claims: Any, *, may_sign_in: bool = True) -> None:
        self._accounts[claims.sub] = claims
        if may_sign_in:
            self._barred.discard(claims.sub)
        else:
            self._barred.add(claims.sub)

    def sign_in(
        self,
        claims: Any,
        *,
        passkey_id: str | None = None,
        kind: AuthSessionKind = "sign_in",
        now: datetime | None = None,
    ) -> str:
        """Start an Auth Session for ``claims`` and return its cookie value."""
        from app.auth.auth_sessions import new_auth_session

        self.seed_account(claims)
        value, row = new_auth_session(
            claims.sub, passkey_id, now or datetime.now(UTC), kind=kind
        )
        self._store[row.token_hash] = row
        return value

    # -- interface ----------------------------------------------------------

    async def add(self, row: NewAuthSession) -> None:
        self._store[row.token_hash] = row

    async def find(self, token_hash: str) -> AuthSessionRecord | None:
        row = self._store.get(token_hash)
        account = self._accounts.get(row.account_id) if row else None
        if row is None or account is None:
            return None
        return AuthSessionRecord(
            account_id=row.account_id,
            kind=row.kind,
            created_at=row.created_at,
            expires_at=row.expires_at,
            role=account.role,
            may_sign_in=account.sub not in self._barred,
            email=account.email,
        )

    async def slide(self, token_hash: str, expires_at: datetime) -> None:
        if token_hash in self._store:
            self._store[token_hash] = self._store[token_hash].model_copy(
                update={"expires_at": expires_at}
            )

    async def delete(self, token_hash: str) -> bool:
        return self._store.pop(token_hash, None) is not None

    async def delete_for_account(self, account_id: str) -> None:
        self._store = {
            h: row for h, row in self._store.items() if row.account_id != account_id
        }

    async def delete_expired(self, now: datetime) -> None:
        self._store = {h: row for h, row in self._store.items() if row.expires_at > now}


class InMemoryInviteRepository:
    """In-memory implementation of ``AbstractInviteRepository``."""

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "email": None,
        "first_name": None,
        "surname": None,
        "token_hash": None,
        "expires_at": None,
        "issued_by": None,
        "member_id": None,
        "redeemed_at": None,
        "revoked_at": None,
        "created_at": None,
    }

    def __init__(self) -> None:
        self._store: dict[str, InviteRecord] = {}

    async def add(self, data: dict[str, Any]) -> InviteRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        row["created_at"] = row["created_at"] or datetime.now(UTC)
        self._store[row["id"]] = InviteRecord(**row)
        return self._store[row["id"]]

    async def get(self, invite_id: str) -> InviteRecord | None:
        return self._store.get(invite_id)

    async def get_by_token_hash(self, token_hash: str) -> InviteRecord | None:
        return next(
            (i for i in self._store.values() if i.token_hash == token_hash), None
        )

    async def list(self) -> builtins.list[InviteRecord]:
        return list(self._store.values())

    def _stamp(self, invite: InviteRecord, column: str, **values: Any) -> InviteRecord:
        stamped = invite.model_copy(update={column: datetime.now(UTC), **values})
        self._store[invite.id] = stamped
        return stamped

    async def mark_revoked(self, invite_id: str) -> InviteRecord | None:
        invite = self._store.get(invite_id)
        if invite is None or invite.redeemed_at is not None:
            return None
        return self._stamp(invite, "revoked_at")

    async def mark_redeemed(
        self, invite_id: str, member_id: str
    ) -> InviteRecord | None:
        invite = self._store.get(invite_id)
        if invite is None or invite.redeemed_at or invite.revoked_at:
            return None
        return self._stamp(invite, "redeemed_at", member_id=member_id)

    async def delete_for_member(self, member_id: str, email: str | None) -> None:
        self._store = {
            i: invite
            for i, invite in self._store.items()
            if invite.member_id != member_id and invite.email != email
        }


class InMemoryRecoveryRepository:
    """In-memory implementation of ``AbstractRecoveryRepository``."""

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "user_id": None,
        "code_hash": "bcrypt-hash",
        "set_id": None,
        "used_at": None,
        "created_at": None,
    }

    def __init__(self) -> None:
        self._store: dict[str, RecoveryCodeRecord] = {}

    def seed(self, **overrides: Any) -> RecoveryCodeRecord:
        return self._insert(overrides)

    def _insert(self, data: dict[str, Any]) -> RecoveryCodeRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        row["set_id"] = row["set_id"] or str(uuid.uuid4())
        row["created_at"] = row["created_at"] or datetime.now(UTC)
        self._store[row["id"]] = RecoveryCodeRecord(**row)
        return self._store[row["id"]]

    async def create_codes(
        self, user_id: str, hashed_codes: list[str], set_id: str
    ) -> list[RecoveryCodeRecord]:
        return [
            self._insert({"user_id": user_id, "code_hash": h, "set_id": set_id})
            for h in hashed_codes
        ]

    async def has_active_set(self, user_id: str) -> bool:
        return await self.count_unused(user_id) > 0

    async def invalidate_all(self, user_id: str) -> None:
        for code in await self.get_unused_codes_with_hash(user_id):
            await self.mark_used(code.id)

    async def count_unused(self, user_id: str) -> int:
        return len(await self.get_unused_codes_with_hash(user_id))

    async def get_all_for_user(self, user_id: str) -> list[RecoveryCodeRecord]:
        return [c for c in self._store.values() if c.user_id == user_id]

    async def get_unused_codes_with_hash(
        self, user_id: str
    ) -> list[RecoveryCodeRecord]:
        return [c for c in await self.get_all_for_user(user_id) if c.used_at is None]

    async def mark_used(self, code_id: str) -> bool:
        code = self._store.get(code_id)
        if code is None or code.used_at is not None:
            return False
        self._store[code_id] = code.model_copy(update={"used_at": datetime.now(UTC)})
        return True


class InMemoryAdminTokenRepository:
    """In-memory implementation of ``AbstractAdminTokenRepository``."""

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "user_id": None,
        "created_by_id": None,
        "token_hash": "bcrypt-hash",
        "expires_at": None,
        "used_at": None,
        "created_at": None,
    }

    def __init__(self) -> None:
        self._store: dict[str, AdminTokenRecord] = {}

    # -- seeding ------------------------------------------------------------

    def seed(self, **overrides: Any) -> AdminTokenRecord:
        return self._insert(overrides)

    def _insert(self, data: dict[str, Any]) -> AdminTokenRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        row["created_at"] = row["created_at"] or datetime.now(UTC)
        row["expires_at"] = row["expires_at"] or row["created_at"] + timedelta(hours=1)
        self._store[row["id"]] = AdminTokenRecord(**row)
        return self._store[row["id"]]

    def all_for_account(self, user_id: str) -> list[AdminTokenRecord]:
        """Every token of the Account, live or not, for a test to read back."""
        return [t for t in self._store.values() if t.user_id == user_id]

    @staticmethod
    def _is_live(token: AdminTokenRecord) -> bool:
        return token.used_at is None and token.expires_at > datetime.now(UTC)

    # -- interface ----------------------------------------------------------

    async def create_admin_token(
        self,
        user_id: str,
        created_by_id: str | None,
        token_hash: str,
        expires_at: datetime,
    ) -> AdminTokenRecord:
        for token in await self.get_live_admin_tokens_for_account(user_id):
            self._store[token.id] = token.model_copy(
                update={"expires_at": datetime.now(UTC)}
            )
        return self._insert(
            {
                "user_id": user_id,
                "created_by_id": created_by_id,
                "token_hash": token_hash,
                "expires_at": expires_at,
            }
        )

    async def get_live_admin_tokens_for_account(
        self, user_id: str
    ) -> list[AdminTokenRecord]:
        return [t for t in self.all_for_account(user_id) if self._is_live(t)]

    async def mark_admin_token_used(self, token_id: str) -> bool:
        token = self._store.get(token_id)
        if token is None or not self._is_live(token):
            return False
        self._store[token_id] = token.model_copy(update={"used_at": datetime.now(UTC)})
        return True


class RecoveryAttemptRow(NamedTuple):
    user_id: str
    attempted_at: datetime
    ip_address: str
    success: bool


class InMemoryAttemptRepository:
    """In-memory implementation of ``AbstractAttemptRepository``.

    Takes the admin token fake because issuing a token clears the Account's
    failures, which the SQL implementation reads from that table.
    """

    def __init__(self, admin_tokens: InMemoryAdminTokenRepository) -> None:
        self._admin_tokens = admin_tokens
        self._store: list[RecoveryAttemptRow] = []

    # -- seeding ------------------------------------------------------------

    def seed_failures(
        self, user_id: str, count: int, *, attempted_at: datetime | None = None
    ) -> None:
        at = attempted_at or datetime.now(UTC)
        self._store += [RecoveryAttemptRow(user_id, at, "127.0.0.1", False)] * count

    def all_for_account(self, user_id: str) -> list[RecoveryAttemptRow]:
        """The Account's attempts, oldest first, for a test to read back."""
        return [a for a in self._store if a.user_id == user_id]

    # -- interface ----------------------------------------------------------

    async def is_locked_out(self, user_id: str) -> bool:
        now = datetime.now(UTC)
        since = max(
            [now - FAILURE_WINDOW]
            + [t.created_at for t in self._admin_tokens.all_for_account(user_id)]
        )
        counted = sorted(
            (
                (a.attempted_at, a.success)
                for a in self.all_for_account(user_id)
                if a.attempted_at > since
            ),
            reverse=True,
        )
        return locks_recovery(counted, now)

    async def log_attempt(
        self, user_id: str, ip_address: str, *, success: bool
    ) -> None:
        if success:
            self._store = [a for a in self._store if a.user_id != user_id]
        self._store.append(
            RecoveryAttemptRow(user_id, datetime.now(UTC), ip_address, success)
        )


class InMemoryAccountRepository:
    """In-memory implementation of ``AbstractAccountRepository``.

    ``seed`` takes the email and whether the Member may sign in, which the SQL
    implementation reads from the Member the Account belongs to.
    """

    def __init__(self) -> None:
        self._store: dict[str, AccountRecord] = {}
        self._emails: dict[str, str] = {}
        self._barred: set[str] = set()
        self._enrolled: set[str] = set()

    # -- seeding ------------------------------------------------------------

    def seed(
        self,
        email: str = "musashi@dojo.test",
        *,
        may_sign_in: bool = True,
        enrolled: bool = False,
    ) -> AccountRecord:
        account = self._insert(str(uuid.uuid4()))
        self._emails[email] = account.id
        if not may_sign_in:
            self._barred.add(account.id)
        if enrolled:
            self._enrolled.add(account.id)
        return account

    def _insert(self, member_id: str) -> AccountRecord:
        account = AccountRecord(
            id=str(uuid.uuid4()),
            member_id=member_id,
            role="member",
            theme="system",
            pending_challenge=None,
            challenge_issued_at=None,
        )
        self._store[account.id] = account
        return account

    def get(self, account_id: str) -> AccountRecord:
        """The stored Account as of now, for a test to read back."""
        return self._store[account_id]

    # -- interface ----------------------------------------------------------

    async def find_by_email(self, email: str) -> AccountRecord | None:
        return self._store.get(self._emails.get(email, ""))

    async def find_by_member(self, member_id: str) -> AccountRecord | None:
        return next((a for a in self._store.values() if a.member_id == member_id), None)

    async def create(self, member_id: str) -> AccountRecord:
        return self._insert(member_id)

    async def may_sign_in(self, account_id: str) -> bool:
        return account_id in self._store and account_id not in self._barred

    async def is_enrolled(self, account_id: str) -> bool:
        return account_id in self._enrolled

    async def set_challenge(
        self, account_id: str, challenge: str, issued_at: datetime
    ) -> None:
        self._store[account_id] = replace(
            self._store[account_id],
            pending_challenge=challenge,
            challenge_issued_at=issued_at,
        )

    async def use_challenge(self, account_id: str, challenge: str) -> bool:
        account = self._store[account_id]
        if account.pending_challenge != challenge:
            return False
        self._store[account_id] = replace(account, pending_challenge=None)
        return True

    async def delete(self, account_id: str) -> None:
        self._store.pop(account_id, None)


class InMemoryPasskeyRepository:
    """In-memory implementation of ``AbstractPasskeyRepository``."""

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "user_id": None,
        "credential_id": b"credential-id",
        "public_key": b"public-key",
        "sign_count": 0,
        "label": "Passkey",
        "aaguid": None,
        "created_at": None,
        "last_used_at": None,
    }

    def __init__(self) -> None:
        self._store: dict[str, PasskeyRecord] = {}

    def seed(self, **overrides: Any) -> PasskeyRecord:
        return self._insert(overrides)

    def _insert(self, data: dict[str, Any]) -> PasskeyRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        row["created_at"] = row["created_at"] or datetime.now(UTC)
        record = PasskeyRecord(**row)
        self._store[record.id] = record
        return record

    def _owned(self, passkey_id: str, user_id: str) -> PasskeyRecord | None:
        record = self._store.get(passkey_id)
        return record if record and record.user_id == user_id else None

    async def list_for_user(self, user_id: str) -> list[PasskeyRecord]:
        return [r for r in self._store.values() if r.user_id == user_id]

    async def get(self, passkey_id: str) -> PasskeyRecord | None:
        return self._store.get(passkey_id)

    async def find_credential(
        self, user_id: str, credential_id: bytes
    ) -> PasskeyRecord | None:
        return next(
            (
                r
                for r in self._store.values()
                if r.user_id == user_id and r.credential_id == credential_id
            ),
            None,
        )

    async def add(self, data: dict[str, Any]) -> PasskeyRecord:
        return self._insert(data)

    async def record_use(
        self, passkey_id: str, sign_count: int, used_at: datetime
    ) -> None:
        self._store[passkey_id] = self._store[passkey_id].model_copy(
            update={"sign_count": sign_count, "last_used_at": used_at}
        )

    async def update_label(
        self, passkey_id: str, user_id: str, label: str
    ) -> PasskeyRecord | None:
        record = self._owned(passkey_id, user_id)
        if record is None:
            return None
        self._store[passkey_id] = record.model_copy(update={"label": label})
        return self._store[passkey_id]

    async def delete(self, passkey_id: str, user_id: str) -> bool:
        if self._owned(passkey_id, user_id) is None:
            return False
        del self._store[passkey_id]
        return True

    async def count_for_user(self, user_id: str) -> int:
        return len(await self.list_for_user(user_id))


# ---------------------------------------------------------------------------
# Grades
# ---------------------------------------------------------------------------


class InMemoryGradeRepository(AbstractGradeRepository):
    """In-memory implementation of ``AbstractGradeRepository``.

    ``member_names`` stands in for the members join ``list_pending`` makes:
    member id -> the name it reports.
    """

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "member_id": None,
        "grade": None,
        "display_name": None,
        "promoted_at": None,
        "assigned_by": None,
        "status": "confirmed",
    }

    def __init__(
        self,
        records: list[dict[str, Any]] | None = None,
        member_names: dict[str, str] | None = None,
    ) -> None:
        self._store: list[PromotionRecord] = []
        self._member_names = member_names or {}
        for record in records or []:
            self._insert(record)

    def _insert(self, data: dict[str, Any]) -> PromotionRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        record = PromotionRecord(**row)
        self._store.append(record)
        return record

    def _by_date(self, member_id: str | None = None) -> list[PromotionRecord]:
        return sorted(
            (r for r in self._store if member_id in (None, r.member_id)),
            key=lambda r: r.promoted_at,
        )

    def _find(self, member_id: str, entry_id: str) -> PromotionRecord:
        for row in self._store:
            if row.id == entry_id and row.member_id == member_id:
                return row
        raise KeyError(f"Entry {entry_id} not found")

    async def get_current_grades(
        self, member_ids: list[str]
    ) -> dict[str, PromotionRecord]:
        return {
            r.member_id: r
            for r in self._by_date()
            if r.member_id in member_ids and r.status == "confirmed"
        }

    async def add_promotion(
        self,
        member_id: str,
        grade: str,
        display_name: str,
        assigned_by: str | None,
        promoted_at: str,
        status: PromotionStatus = "confirmed",
    ) -> PromotionRecord:
        return self._insert(
            {
                "member_id": member_id,
                "grade": grade,
                "display_name": display_name,
                "assigned_by": assigned_by,
                "promoted_at": promoted_at,
                "status": status,
            }
        )

    async def get_history(self, member_id: str) -> list[PromotionRecord]:
        return self._by_date(member_id)

    async def approve_entry(
        self, member_id: str, entry_id: str, approved_by: str
    ) -> PromotionRecord:
        row = self._find(member_id, entry_id)
        if row.status != "pending":
            raise PromotionNotPending("Entry is not pending")
        confirmed = row.model_copy(
            update={"status": "confirmed", "assigned_by": approved_by}
        )
        self._store[self._store.index(row)] = confirmed
        return confirmed

    async def delete_entry(self, member_id: str, entry_id: str) -> None:
        row = self._find(member_id, entry_id)
        if row.status != "pending":
            raise PromotionNotPending("Only pending entries may be deleted")
        self._store.remove(row)

    async def delete_for_member(self, member_id: str) -> None:
        self._store = [r for r in self._store if r.member_id != member_id]

    async def list_pending(self) -> list[PendingPromotionRecord]:
        return [
            PendingPromotionRecord(
                **r.model_dump(), member_name=self._member_names[r.member_id]
            )
            for r in self._by_date()
            if r.status == "pending"
        ]


# ---------------------------------------------------------------------------
# Federations
# ---------------------------------------------------------------------------


class InMemoryFederationRepository:
    """Seeded with the fields each Federation starts from."""

    _DEFAULTS: dict[str, Any] = {
        "id": None,
        "name": None,
        "abbreviation": None,
        "iso_code": None,
        "website": None,
        "continental_grouping": None,
        "type": None,
        "is_pinned": False,
        "is_active": True,
    }

    def __init__(self, seed: list[dict[str, Any]] | None = None) -> None:
        self._store: dict[str, FederationRecord] = {}
        for data in seed or []:
            self._insert(data)

    def _insert(self, data: dict[str, Any]) -> FederationRecord:
        row = _row(self._DEFAULTS, data)
        row["id"] = row["id"] or str(uuid.uuid4())
        record = FederationRecord(**row)
        self._store[record.id] = record
        return record

    async def get(self, federation_id: str) -> FederationRecord | None:
        return self._store.get(federation_id)

    async def add(self, data: dict[str, Any]) -> FederationRecord:
        return self._insert(data)

    async def update(
        self, federation_id: str, data: dict[str, Any]
    ) -> FederationRecord | None:
        record = self._store.get(federation_id)
        if record is None:
            return None
        return self._insert({**record.model_dump(), **data})

    async def deactivate(self, federation_id: str) -> FederationRecord | None:
        return await self.update(federation_id, {"is_active": False})

    async def list(
        self,
        type: str | None = None,
        continental_grouping: str | None = None,
        search: str | None = None,
        include_inactive: bool = False,
    ) -> builtins.list[FederationRecord]:
        term = (search or "").lower()
        return sorted(
            (
                r
                for r in self._store.values()
                if (include_inactive or r.is_active)
                and (type is None or r.type == type)
                and (
                    continental_grouping is None
                    or r.continental_grouping == continental_grouping
                )
                and (
                    r.name.lower().startswith(term)
                    or (r.abbreviation or "").lower().startswith(term)
                )
            ),
            key=lambda r: (not r.is_pinned, r.name),
        )


# ---------------------------------------------------------------------------
# Federation Memberships
# ---------------------------------------------------------------------------


class InMemoryMemberFederationRepository:
    """In-memory implementation of ``AbstractMemberFederationRepository``.

    Returns MemberFederationRecord, like the SQL implementation, and settles
    renewal_date to an ISO string the same way it does (#345).
    """

    def __init__(self) -> None:
        self._store: dict[str, MemberFederationRecord] = {}

    async def get(self, membership_id: str) -> MemberFederationRecord | None:
        return self._store.get(membership_id)

    async def get_for_member(self, member_id: str) -> list[MemberFederationRecord]:
        return [r for r in self._store.values() if r.member_id == member_id]

    async def add(self, data: dict[str, Any]) -> MemberFederationRecord:
        new_id = str(uuid.uuid4())
        # The column is nullable: left out, it reads back as None.
        row = {
            "federation_name": "All Japan Kendo Federation",
            "renewal_date": None,
            **_iso_dates(data),
        }
        record = MemberFederationRecord(id=new_id, **row)
        self._store[new_id] = record
        return record

    async def update(
        self, membership_id: str, data: dict[str, Any]
    ) -> MemberFederationRecord | None:
        record = self._store.get(membership_id)
        if record is None:
            return None
        updated = record.model_copy(update=_iso_dates(data))
        self._store[membership_id] = updated
        return updated

    async def remove(self, membership_id: str) -> bool:
        if membership_id not in self._store:
            return False
        del self._store[membership_id]
        return True

    async def delete_for_member(self, member_id: str) -> None:
        self._store = {i: r for i, r in self._store.items() if r.member_id != member_id}


def _iso_dates(data: dict[str, Any]) -> dict[str, Any]:
    """Mirror the SQL repository, which stores a date and reads back a string."""
    renewal = data.get("renewal_date")
    if renewal is None:
        return dict(data)
    return {**data, "renewal_date": getattr(renewal, "isoformat", lambda: renewal)()}


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


class InMemoryReportRepository:
    """Facts only (#648): no rule of any report is repeated here, so a router
    test runs the real ones in ``app.reports.figures``."""

    def __init__(self) -> None:
        self._sessions: list[HeldSession] = []
        self._attended: dict[str, list[date]] = {}
        self._members: list[ReportMember] = []

    def seed_session(
        self, day: str, *members: str | ReportMember, visitors: int = 0
    ) -> HeldSession:
        """A held Session on ``day``, with these Members (or Member ids) there."""
        held = HeldSession(
            str(uuid.uuid4()), date.fromisoformat(day), len(members), visitors
        )
        self._sessions.append(held)
        for member in members:
            member_id = member if isinstance(member, str) else member.id
            self._attended.setdefault(member_id, []).append(held.date)
        return held

    def seed_member(
        self,
        display_name: str = "Test Member",
        join_date: str = "2024-01-01",
        grade: Grade | None = None,
    ) -> ReportMember:
        member = ReportMember(
            id=str(uuid.uuid4()),
            first_name="Test",
            surname="Member",
            display_name=display_name,
            email=None,
            join_date=date.fromisoformat(join_date),
            status="active",
            grade=grade,
        )
        self._members.append(member)
        return member

    async def held_sessions(self, date_from: date, date_to: date) -> list[HeldSession]:
        return sorted(
            (s for s in self._sessions if date_from <= s.date <= date_to),
            key=lambda s: s.date,
        )

    async def attendance_dates(
        self, date_from: date | None, date_to: date
    ) -> dict[str, list[date]]:
        in_range = {
            member_id: [d for d in days if (date_from or d) <= d <= date_to]
            for member_id, days in self._attended.items()
        }
        return {member_id: days for member_id, days in in_range.items() if days}

    async def members(self) -> list[ReportMember]:
        return list(self._members)


# ---------------------------------------------------------------------------
# Dojo settings
# ---------------------------------------------------------------------------


class InMemoryDojoSettingsRepository:
    """Starts with nothing saved, unless given the fields to start from."""

    def __init__(self, **saved: Any) -> None:
        self._record = DEFAULT_DOJO_SETTINGS
        if saved:
            self._save(saved)

    def _save(self, data: dict[str, Any]) -> None:
        self._record = DojoSettingsRecord(
            **{
                **self._record.model_dump(),
                **data,
                "id": self._record.id or str(uuid.uuid4()),
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )

    async def get(self) -> DojoSettingsRecord:
        return self._record

    async def update(self, data: dict[str, Any]) -> DojoSettingsRecord:
        self._save(data)
        return self._record


# ---------------------------------------------------------------------------
# Unit of work
# ---------------------------------------------------------------------------


class _InertSession:
    """Accepts the raw statements a route runs and does nothing with them."""

    async def execute(self, *args: Any, **kwargs: Any) -> None:
        return None


class RecordingUnitOfWork:
    """Counts commits, so a test can show a failed write committed nothing."""

    def __init__(self) -> None:
        self.session = _InertSession()
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        return None

    async def __aenter__(self) -> RecordingUnitOfWork:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None
