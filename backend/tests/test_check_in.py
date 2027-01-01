"""May this Member check in to this Session now? The rule, without HTTP (#715).

test_checkin_window_endpoint.py checks what the route answers for each refusal.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.attendance.check_in import (
    AlreadyCheckedIn,
    CheckInClosed,
    CheckInNotOpen,
    SessionCancelled,
    ensure_check_in_allowed,
)
from app.sessions.repository import SessionInstanceRecord
from app.settings.repository import DEFAULT_DOJO_SETTINGS
from tests.fake_repositories import InMemorySessionInstanceRepository

# 19:00 to 20:00, so by default (60 before, 120 after) open 18:00 to 22:00.
_DAY = datetime(2026, 7, 6)
_START = _DAY.replace(hour=19)


def _at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return _DAY + timedelta(hours=hour, minutes=minute, seconds=second)


def _session(
    *, minutes: int = 60, start: str = "19:00", **fields
) -> SessionInstanceRecord:
    segment = {"start_time": start, "duration_minutes": minutes, "type_ids": []}
    return InMemorySessionInstanceRepository().seed(
        date="2026-07-06", segments=[segment], **fields
    )


def _ask(
    session: SessionInstanceRecord, now: datetime, *, already_checked_in: bool = False
) -> None:
    ensure_check_in_allowed(
        session,
        DEFAULT_DOJO_SETTINGS,
        already_checked_in=already_checked_in,
        now=now,
    )


@pytest.mark.parametrize(
    "now",
    [_at(18), _START, _at(20), _at(22)],
    ids=["as it opens", "at the start", "at the end", "as it closes"],
)
def test_open_from_before_the_start_until_after_the_end(now) -> None:
    _ask(_session(), now)


def test_too_early_says_when_it_opens() -> None:
    with pytest.raises(CheckInNotOpen) as refused:
        _ask(_session(), _at(17, 59, 59))

    assert refused.value.opens_at == _at(18)


def test_closed_says_when_it_closed() -> None:
    with pytest.raises(CheckInClosed) as refused:
        _ask(_session(), _at(22, 0, 1))

    assert refused.value.closes_at == _at(22)


def test_closing_is_counted_from_the_end_of_the_session() -> None:
    """Counted from the start, an eight-hour Session would close at 11:00."""
    _ask(_session(start="09:00", minutes=8 * 60), _at(17))


def test_a_session_past_midnight_closes_the_next_day() -> None:
    """Its derived end is "24:15" (#206)."""
    session = _session(start="22:00", minutes=135)

    _ask(session, _at(26, 15))
    with pytest.raises(CheckInClosed) as refused:
        _ask(session, _at(26, 16))

    assert refused.value.closes_at == datetime(2026, 7, 7, 2, 15)


@pytest.mark.parametrize(
    ("before", "after", "opens", "closes"),
    [
        (90, None, _at(17, 30), _at(22)),
        (None, 30, _at(18), _at(20, 30)),
        (90, 30, _at(17, 30), _at(20, 30)),
        (0, 0, _START, _at(20)),
    ],
    ids=["before only", "after only", "both", "zero is a value, not unset"],
)
def test_a_sessions_own_minutes_win_each_on_its_own(
    before, after, opens, closes
) -> None:
    session = _session(
        checkin_window_before_minutes=before, checkin_window_after_minutes=after
    )

    with pytest.raises(CheckInNotOpen) as early:
        _ask(session, opens - timedelta(minutes=1))
    with pytest.raises(CheckInClosed) as late:
        _ask(session, closes + timedelta(minutes=1))

    assert (early.value.opens_at, late.value.closes_at) == (opens, closes)


@pytest.mark.parametrize("now", [_at(3), _START, _at(23)])
def test_a_cancelled_session_refuses_whatever_else_is_true(now) -> None:
    session = _session(cancelled=True)

    with pytest.raises(SessionCancelled):
        _ask(session, now, already_checked_in=True)


@pytest.mark.parametrize("now", [_at(3), _START, _at(23)])
def test_a_second_check_in_is_refused_as_one_even_outside_the_window(now) -> None:
    with pytest.raises(AlreadyCheckedIn):
        _ask(_session(), now, already_checked_in=True)
