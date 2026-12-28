"""
Tests for issue #52 — iCal feed endpoint.
Also covers pure unit tests for build_ical (issue #56).

Acceptance criteria:
  1. GET /sessions/ical returns 200 text/calendar without authentication
  2. Feed includes VEVENT blocks with title, date/time, duration, location, info
  3. coach_notes is never included in iCal output
  4. UIDs are stable (UUID of the session instance)
  6. All new behaviour covered by tests

AC5 covered persisting a single-use token URL to SessionInstance.checkin_url.
That link was retired in favour of the one tokenless check-in link a session
has; see test_checkin_link_api.py.

NO real DB: the shared in-memory fakes stand in. Dependencies are overridden via
app.dependency_overrides to inject in-memory stubs.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.sessions.dependencies import get_session_instance_repo, get_session_type_repo
from app.sessions.repository import SessionInstanceRecord
from app.settings.dependencies import get_dojo_settings_repo
from tests.fake_repositories import (
    InMemoryDojoSettingsRepository,
    InMemorySessionInstanceRepository,
    InMemorySessionTypeRepository,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def settings_repo() -> InMemoryDojoSettingsRepository:
    repo = InMemoryDojoSettingsRepository()
    app.dependency_overrides[get_dojo_settings_repo] = lambda: repo
    return repo


@pytest.fixture()
def instance_repo() -> InMemorySessionInstanceRepository:
    repo = InMemorySessionInstanceRepository()
    app.dependency_overrides[get_session_instance_repo] = lambda: repo
    return repo


@pytest.fixture()
def type_repo() -> InMemorySessionTypeRepository:
    repo = InMemorySessionTypeRepository()
    app.dependency_overrides[get_session_type_repo] = lambda: repo
    return repo


# ---------------------------------------------------------------------------
# Seed helpers
# ---------------------------------------------------------------------------


async def _seed_instance(
    instance_repo: InMemorySessionInstanceRepository,
    *,
    title: str = "Weekly Keiko",
    session_type_id: str | None = None,
    instance_date: str = "2099-06-02",
    start_time: str = "19:00",
    duration_minutes: int = 90,
    location: str | None = "Main Hall",
    info: str | None = "Bring your shinai",
    coach_notes: str | None = None,
    cancelled: bool = False,
) -> SessionInstanceRecord:
    return await instance_repo.add(
        {
            "title": title,
            "date": instance_date,
            "segments": [
                {
                    "start_time": start_time,
                    "duration_minutes": duration_minutes,
                    "type_ids": [session_type_id or str(uuid.uuid4())],
                }
            ],
            "template_id": str(uuid.uuid4()),
            "location": location,
            "info": info,
            "coach_notes": coach_notes,
            "cancelled": cancelled,
        }
    )


# ---------------------------------------------------------------------------
# AC1 — GET /sessions/ical returns 200 text/calendar without authentication
# ---------------------------------------------------------------------------


async def test_ical_endpoint_returns_200_no_auth(instance_repo) -> None:
    """GET /sessions/ical must return 200 with content-type text/calendar
    without requiring any authentication."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    assert response.status_code == 200
    assert "text/calendar" in response.headers.get("content-type", "")


async def test_ical_endpoint_returns_valid_ical_structure(
    instance_repo, type_repo
) -> None:
    """GET /sessions/ical must return a valid iCal document beginning with BEGIN:VCALENDAR."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    assert response.status_code == 200
    body = response.text.replace("\r\n ", "")
    assert body.startswith("BEGIN:VCALENDAR")
    assert "END:VCALENDAR" in body
    assert "PRODID:-//KendoDojoManagement//EN" in body


# ---------------------------------------------------------------------------
# AC2 — Feed includes VEVENT blocks with title, date/time, duration, location, info
# ---------------------------------------------------------------------------


async def test_ical_feed_includes_vevent_with_summary(instance_repo, type_repo) -> None:
    """Each session instance must appear as a VEVENT with SUMMARY set to its title."""
    t = type_repo.seed(name="Men Waza Practice")
    await _seed_instance(instance_repo, title="Men Waza Practice", session_type_id=t.id)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    body = response.text.replace("\r\n ", "")
    assert "BEGIN:VEVENT" in body
    assert "SUMMARY:Men Waza Practice" in body


async def test_ical_feed_includes_dtstart_and_dtend(instance_repo, type_repo) -> None:
    """VEVENT must include DTSTART and DTEND derived from date, start_time,
    and duration_minutes."""
    await _seed_instance(
        instance_repo,
        instance_date="2099-06-02",
        start_time="19:00",
        duration_minutes=90,
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    body = response.text.replace("\r\n ", "")
    # DTSTART should encode 2099-06-02 19:00 in iCal format
    assert "DTSTART" in body
    assert "20990602" in body
    # DTEND should encode 2099-06-02 20:30 (start + 90 min)
    assert "DTEND" in body


async def test_ical_feed_includes_location(instance_repo, type_repo) -> None:
    """VEVENT must include LOCATION when set on the instance."""
    await _seed_instance(instance_repo, location="Dojo East Wing")
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    body = response.text.replace("\r\n ", "")
    assert "LOCATION:Dojo East Wing" in body


async def test_ical_feed_includes_description_from_info(
    instance_repo, type_repo
) -> None:
    """VEVENT must include DESCRIPTION containing the info field."""
    await _seed_instance(instance_repo, info="Practice focus: kote strikes")
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    body = response.text.replace("\r\n ", "")
    description_line = next(
        line
        for line in body.replace("\r\n ", "").split("\r\n")
        if line.startswith("DESCRIPTION:")
    )
    assert "Practice focus: kote strikes" in description_line


async def test_ical_feed_omits_location_when_null(instance_repo, type_repo) -> None:
    """VEVENT must not include a LOCATION line when location is None."""
    await _seed_instance(instance_repo, location=None)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    assert response.status_code == 200
    body = response.text.replace("\r\n ", "")
    assert "BEGIN:VEVENT" in body
    assert "LOCATION" not in body


async def test_ical_feed_description_omits_info_when_info_null(
    instance_repo, type_repo
) -> None:
    """When info is None, DESCRIPTION still appears (segment breakdown) but
    must not contain a trailing info line."""
    await _seed_instance(instance_repo, info=None)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    assert response.status_code == 200
    body = response.text.replace("\r\n ", "")
    assert "BEGIN:VEVENT" in body
    description_line = next(
        line
        for line in body.replace("\r\n ", "").split("\r\n")
        if line.startswith("DESCRIPTION:")
    )
    # Only the segment breakdown line should be present, e.g. "19:00-20:30 ..."
    assert "19:00-20:30" in description_line


# ---------------------------------------------------------------------------
# AC3 — coach_notes is never included in iCal output
# ---------------------------------------------------------------------------


async def test_ical_feed_never_includes_coach_notes(instance_repo, type_repo) -> None:
    """iCal feed must never expose coach_notes regardless of the stored value."""
    await _seed_instance(
        instance_repo,
        coach_notes="SECRET: work on nuki-waza",
        info="General training",
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    assert response.status_code == 200
    body = response.text.replace("\r\n ", "")
    assert "BEGIN:VEVENT" in body
    assert "SECRET" not in body
    assert "nuki-waza" not in body
    assert "coach_notes" not in body.lower()


# ---------------------------------------------------------------------------
# AC4 — UIDs are stable (UUID of the session instance)
# ---------------------------------------------------------------------------


async def test_ical_vevent_uid_equals_instance_uuid(instance_repo, type_repo) -> None:
    """Each VEVENT UID must equal the session instance UUID."""
    inst = await _seed_instance(instance_repo)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    body = response.text.replace("\r\n ", "")
    assert f"UID:{inst.id}" in body


async def test_ical_vevent_uid_stable_across_requests(instance_repo, type_repo) -> None:
    """VEVENT UIDs must remain identical across two consecutive requests."""
    inst = await _seed_instance(instance_repo)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        r1 = await c.get("/sessions/ical/My%20Dojo")
        r2 = await c.get("/sessions/ical/My%20Dojo")
    assert f"UID:{inst.id}" in r1.text
    assert f"UID:{inst.id}" in r2.text


# ---------------------------------------------------------------------------
# AC2 extra — multiple instances all produce VEVENTs
# ---------------------------------------------------------------------------


async def test_ical_feed_includes_all_upcoming_sessions(
    instance_repo, type_repo
) -> None:
    """Every upcoming non-cancelled instance appears as its own VEVENT."""
    ta = type_repo.seed(name="Type A")
    tb = type_repo.seed(name="Type B")
    tc = type_repo.seed(name="Type C")
    await _seed_instance(
        instance_repo,
        title="Session A",
        session_type_id=ta.id,
        instance_date="2099-06-02",
    )
    await _seed_instance(
        instance_repo,
        title="Session B",
        session_type_id=tb.id,
        instance_date="2099-06-09",
    )
    # Cancelled — must NOT appear
    await _seed_instance(
        instance_repo,
        title="Cancelled Session",
        session_type_id=tc.id,
        instance_date="2099-06-16",
        cancelled=True,
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")
    body = response.text.replace("\r\n ", "")
    assert "SUMMARY:Session A" in body
    assert "SUMMARY:Session B" in body
    assert "SUMMARY:Cancelled Session" not in body
    assert body.count("BEGIN:VEVENT") == 2


# ---------------------------------------------------------------------------
# Issue #177 — multi-segment session driven through the real endpoint path
# (repo -> type-name enrichment -> build_ical), not just the pure builder.
# ---------------------------------------------------------------------------


async def test_ical_feed_multi_segment_single_vevent_envelope_no_leak(
    instance_repo, type_repo
) -> None:
    """A two-segment session must, through the live /sessions/ical endpoint,
    yield exactly one VEVENT whose DTSTART/DTEND span the derived envelope and
    whose DESCRIPTION carries both segments' breakdowns then the session info —
    while never leaking segment-level coach_notes."""
    kihon = type_repo.seed(name="Kihon")
    jigeiko = type_repo.seed(name="Jigeiko")
    await instance_repo.add(
        {
            "title": "Tuesday Training",
            "date": "2099-06-02",
            "segments": [
                {
                    "start_time": "18:30",
                    "duration_minutes": 70,  # ends 19:40
                    "coach_notes": "SECRET: footwork focus",
                    "type_ids": [kihon.id],
                },
                {
                    "start_time": "19:45",
                    "duration_minutes": 90,  # ends 21:15
                    "coach_notes": "SECRET: sparring pairs",
                    "type_ids": [kihon.id, jigeiko.id],
                },
            ],
            "location": "Main Dojo",
            "info": "Bring your bogu",
            "coach_notes": "SECRET: session-level note",
            "cancelled": False,
        }
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/My%20Dojo")

    assert response.status_code == 200
    body = response.text.replace("\r\n ", "")

    # Exactly one VEVENT for the whole multi-segment night.
    assert body.count("BEGIN:VEVENT") == 1
    assert body.count("END:VEVENT") == 1

    # Envelope: earliest start 18:30 -> latest end 21:15. Through the live
    # endpoint the times are dojo-timezone-tagged (TZID), not floating.
    assert "20990602T183000" in body
    assert "20990602T211500" in body
    assert "DTSTART;TZID=" in body

    description_line = next(
        line
        for line in body.replace("\r\n ", "").split("\r\n")
        if line.startswith("DESCRIPTION:")
    )
    # Both segment breakdowns present, then the public info.
    assert "18:30-19:40" in description_line
    assert "19:45-21:15" in description_line
    assert "Kihon" in description_line
    assert "Jigeiko" in description_line
    assert "Bring your bogu" in description_line

    # No private field — session or segment coach_notes, notes — leaks.
    # (issue #191 legitimately adds a public "Check in:" line to the feed, so
    # this does not forbid the substring "checkin" outright.)
    assert "SECRET" not in body
    assert "coach_notes" not in body.lower()
    assert "tok123" not in body


# ---------------------------------------------------------------------------
# Unit tests for build_ical (issue #56 — added to close coverage gaps)
# These test the pure function directly without going through the HTTP layer.
# ---------------------------------------------------------------------------

from app.sessions.ical import FeedSession, build_ical  # noqa: E402
from tests.ical_support import feed_session  # noqa: E402


def test_build_ical_empty_list_returns_valid_vcalendar() -> None:
    """build_ical([]) must return a valid, non-empty iCal document with no VEVENTs."""
    result = build_ical([])
    assert result.startswith("BEGIN:VCALENDAR")
    assert "END:VCALENDAR" in result
    assert "BEGIN:VEVENT" not in result


def test_build_ical_uses_crlf_line_endings() -> None:
    """RFC 5545 §3.1 requires CRLF (\\r\\n) line endings throughout the output."""
    result = build_ical([])
    # Every line break must be \\r\\n
    assert "\r\n" in result
    # There must be no bare \\n (i.e. \\n not preceded by \\r)
    import re

    bare_lf_count = len(re.findall(r"(?<!\r)\n", result))
    assert bare_lf_count == 0, f"Found {bare_lf_count} bare \\n line endings"


def test_build_ical_excludes_cancelled_sessions() -> None:
    """build_ical strips sessions where cancelled=True even when passed directly."""
    sessions = [
        {
            "id": "uid-active",
            "title": "Active Session",
            "date": "2099-07-01",
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 60,
                    "type_names": ["General"],
                }
            ],
            "location": None,
            "info": None,
            "cancelled": False,
        },
        {
            "id": "uid-cancelled",
            "title": "Cancelled Session",
            "date": "2099-07-08",
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 60,
                    "type_names": ["General"],
                }
            ],
            "location": None,
            "info": None,
            "cancelled": True,
        },
    ]
    result = build_ical([feed_session(**s) for s in sessions])
    assert "SUMMARY:Active Session" in result
    assert "SUMMARY:Cancelled Session" not in result
    assert result.count("BEGIN:VEVENT") == 1


def test_build_ical_strips_admin_only_fields() -> None:
    """build_ical must not include coach_notes or any other admin-only field
    even when the caller passes them."""
    sessions = [
        {
            "id": "uid-secret",
            "title": "Tameshigiri Night",
            "date": "2099-07-15",
            "segments": [
                {
                    "start_time": "18:00",
                    "duration_minutes": 90,
                    "coach_notes": "SECRET segment guidance",
                    "type_names": ["Tameshigiri"],
                }
            ],
            "location": "Dojo",
            "info": "Public info",
            "coach_notes": "SECRET coach guidance",
            "cancelled": False,
        }
    ]
    result = build_ical([feed_session(**s) for s in sessions])
    assert "SECRET" not in result
    assert "coach_notes" not in result.lower()
    # Public fields should be present
    assert "SUMMARY:Tameshigiri Night" in result
    description_line = next(
        line
        for line in result.replace("\r\n ", "").split("\r\n")
        if line.startswith("DESCRIPTION:")
    )
    assert "Public info" in description_line


def test_build_ical_dtend_calculated_from_duration() -> None:
    """DTEND must equal DTSTART + duration_minutes."""
    sessions = [
        {
            "id": "uid-dur",
            "title": "Duration Test",
            "date": "2099-08-01",
            "segments": [
                {
                    "start_time": "18:00",
                    "duration_minutes": 90,
                    "type_names": ["General"],
                }
            ],
            "location": None,
            "info": None,
            "cancelled": False,
        }
    ]
    result = build_ical([feed_session(**s) for s in sessions])
    # DTSTART: 2099-08-01 18:00  → 20990801T180000
    # DTEND:   2099-08-01 19:30  → 20990801T193000
    assert "DTSTART:20990801T180000" in result
    assert "DTEND:20990801T193000" in result


def test_build_ical_vevent_ends_with_end_vevent() -> None:
    """Each VEVENT block must be terminated with END:VEVENT."""
    sessions = [
        {
            "id": "uid-term",
            "title": "Termination Check",
            "date": "2099-09-01",
            "segments": [
                {
                    "start_time": "10:00",
                    "duration_minutes": 60,
                    "type_names": ["General"],
                }
            ],
            "location": None,
            "info": None,
            "cancelled": False,
        }
    ]
    result = build_ical([feed_session(**s) for s in sessions])
    assert "END:VEVENT" in result


def test_build_ical_escapes_crlf_injection_in_summary() -> None:
    """Newlines in free-text fields must not inject new iCal property lines."""
    sessions = [
        {
            "id": "uid-inject",
            "title": "Training\r\nSTATUS:CONFIRMED\r\nATTACH:http://evil.example/",
            "date": "2099-10-01",
            "segments": [
                {
                    "start_time": "19:00",
                    "duration_minutes": 90,
                    "type_names": ["General"],
                }
            ],
            "location": "Dojo\nINJECTED:yes",
            "info": "Normal info\r\nX-INJECTED:yes",
            "cancelled": False,
        }
    ]
    result = build_ical([feed_session(**s) for s in sessions])
    # Real CRLF line breaks must only occur between iCal property lines —
    # none of the injected text should produce a standalone CRLF-prefixed property.
    lines = result.replace("\r\n ", "").split("\r\n")
    assert not any(ln.startswith("STATUS:") for ln in lines)
    assert not any(ln.startswith("ATTACH:") for ln in lines)
    assert not any(ln.startswith("INJECTED:") for ln in lines)
    assert not any(ln.startswith("X-INJECTED:") for ln in lines)


# ---------------------------------------------------------------------------
# Calendar name — calendar apps show the Calendar Feed under the dojo's name
# ---------------------------------------------------------------------------


def test_build_ical_names_the_calendar() -> None:
    result = build_ical([], calendar_name="Kenshikai, Leeds")
    lines = result.replace("\r\n ", "").split("\r\n")
    assert "X-WR-CALNAME:Kenshikai\\, Leeds" in lines
    assert "NAME:Kenshikai\\, Leeds" in lines


@pytest.mark.parametrize("name", [None, "", "   "])
def test_build_ical_falls_back_when_dojo_name_blank(name: str | None) -> None:
    lines = build_ical([], calendar_name=name).split("\r\n")
    assert "X-WR-CALNAME:Kendo Dojo Management" in lines
    assert "NAME:Kendo Dojo Management" in lines


async def test_ical_feed_is_named_after_the_dojo(
    instance_repo, type_repo, settings_repo
) -> None:
    await settings_repo.update({"dojo_name": "Kenshikai"})
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        response = await c.get("/sessions/ical/Kenshikai")
    assert "X-WR-CALNAME:Kenshikai" in response.text.split("\r\n")


# ---------------------------------------------------------------------------
# Session info is markdown: DESCRIPTION carries it as readable plain text
# ---------------------------------------------------------------------------


def _session_with_info(info: str, **overrides: Any) -> FeedSession:
    fields: dict[str, Any] = {
        "id": "uid-md",
        "title": "Keiko",
        "date": "2099-10-01",
        "segments": [
            {"start_time": "19:00", "duration_minutes": 90, "type_names": ["General"]}
        ],
        "info": info,
    }
    return feed_session(**{**fields, **overrides})


def _property(ical: str, name: str) -> str:
    """The unfolded, unescaped value of the first `name` property."""
    unfolded = ical.replace("\r\n ", "")
    raw = next(
        line.split(":", 1)[1]
        for line in unfolded.split("\r\n")
        if line.split(":", 1)[0].split(";", 1)[0] == name
    )
    out, i = [], 0
    while i < len(raw):
        if raw[i] == "\\" and i + 1 < len(raw):
            out.append("\n" if raw[i + 1] in "nN" else raw[i + 1])
            i += 2
        else:
            out.append(raw[i])
            i += 1
    return "".join(out)


@pytest.mark.parametrize(
    ("markdown", "plain"),
    [
        ("**Bring** your *shinai*", "Bring your shinai"),
        ("~~Kata~~ Jigeiko", "Kata Jigeiko"),
        ("Use `bogu`", "Use bogu"),
        ("# Notes\n\nKeiko first", "Notes\n\nKeiko first"),
        ("- bogu\n- tenugui", "• bogu\n• tenugui"),
        ("1. warm up\n2. kata", "1. warm up\n2. kata"),
        ("- bogu\n  - men", "• bogu\n  • men"),
        ("[Map](https://x.example/map)", "Map (https://x.example/map)"),
        ("<https://x.example/map>", "https://x.example/map"),
        ("First\n\nSecond", "First\n\nSecond"),
        ("<b>raw</b>", "<b>raw</b>"),
    ],
)
def test_build_ical_description_renders_info_markdown_as_plain_text(
    markdown: str, plain: str
) -> None:
    description = _property(build_ical([_session_with_info(markdown)]), "DESCRIPTION")
    assert description == f"19:00-20:30 - General\n{plain}"


# ---------------------------------------------------------------------------
# X-ALT-DESC carries the same description as HTML, for apps that render it
# ---------------------------------------------------------------------------


def test_build_ical_alt_description_is_html() -> None:
    session = _session_with_info(
        "**Bring** <b>x</b>",
        segments=[
            {"start_time": "19:00", "duration_minutes": 30, "type_names": ["Kihon"]},
            {"start_time": "19:30", "duration_minutes": 60, "type_names": ["Jigeiko"]},
        ],
        checkin_link="https://dojo.example/checkin/session/1?a=1&b=2",
    )
    result = build_ical([session])
    assert "X-ALT-DESC;FMTTYPE=text/html:" in result
    link = "https://dojo.example/checkin/session/1?a=1&amp;b=2"
    assert _property(result, "X-ALT-DESC") == (
        "<html><body>"
        f'<p>Check in: <a href="{link}">{link}</a></p>'
        "<p>19:00-19:30 - Kihon<br>19:30-20:30 - Jigeiko</p>"
        "<p><strong>Bring</strong> &lt;b&gt;x&lt;/b&gt;</p>\n"
        "</body></html>"
    )


def test_build_ical_alt_description_drops_script_links() -> None:
    html = _property(
        build_ical([_session_with_info("[x](javascript:alert(1))")]), "X-ALT-DESC"
    )
    assert "javascript:" not in html.replace("[x](javascript:alert(1))", "")
    assert "<a " not in html


# ---------------------------------------------------------------------------
# RFC 5545 §3.1: content lines fold at 75 octets
# ---------------------------------------------------------------------------


def test_build_ical_folds_long_lines_at_75_octets() -> None:
    info = "剣道 keiko " * 40
    result = build_ical([_session_with_info(info)], calendar_name="道場" * 50)
    for line in result.split("\r\n"):
        assert len(line.encode()) <= 75, line
    # Folding splits between characters, so unfolding restores every value.
    assert _property(result, "NAME") == "道場" * 50
    assert _property(result, "DESCRIPTION").endswith(info.strip())


# ---------------------------------------------------------------------------
# The Calendar Feed URL ends in the dojo name: Thunderbird and GNOME Calendar
# name a subscription after the URL's last segment, not X-WR-CALNAME.
# ---------------------------------------------------------------------------


async def _get(path: str):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api"
    ) as c:
        return await c.get(path)


@pytest.mark.parametrize(
    ("dojo_name", "segment"),
    [
        ("Shoshinkai Reading", "Shoshinkai%20Reading"),
        ("Kendo Club A/B", "Kendo%20Club%20A-B"),
        ("  Shoshinkai  ", "Shoshinkai"),
        ("   ", "Kendo%20Dojo%20Management"),
    ],
)
async def test_ical_feed_url_ends_in_the_dojo_name(
    instance_repo, type_repo, settings_repo, dojo_name: str, segment: str
) -> None:
    await settings_repo.update({"dojo_name": dojo_name})
    response = await _get(f"/sessions/ical/{segment}")
    assert response.status_code == 200
    assert "text/calendar" in response.headers["content-type"]


async def test_ical_feed_url_with_another_name_is_not_found(
    instance_repo, type_repo, settings_repo
) -> None:
    await settings_repo.update({"dojo_name": "Shoshinkai Reading"})
    response = await _get("/sessions/ical/My%20Dojo")
    assert response.status_code == 404


async def test_ical_feed_has_no_url_without_a_name(instance_repo, type_repo) -> None:
    response = await _get("/sessions/ical")
    assert "text/calendar" not in response.headers.get("content-type", "")
