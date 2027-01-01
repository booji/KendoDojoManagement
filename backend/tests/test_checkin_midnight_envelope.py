"""A Session whose segments run to or past midnight has an end of "24:15" or
later (#206). Its bounds roll into the next day, where parsing the hour failed.
test_check_in.py checks the Check-in that used to fail on one.
"""

from __future__ import annotations

from datetime import datetime


def test_envelope_datetimes_rolls_end_past_midnight() -> None:
    """An envelope end of "24:15" must roll into 00:15 the following day rather
    than raising ValueError."""
    from app.sessions.envelope import envelope_bounds

    start, end = envelope_bounds("2026-07-09", "22:00", "24:15")

    assert start == datetime(2026, 7, 9, 22, 0)
    assert end == datetime(2026, 7, 10, 0, 15)


def test_envelope_datetimes_same_day_unchanged() -> None:
    """A normal same-day envelope is unaffected."""
    from app.sessions.envelope import envelope_bounds

    start, end = envelope_bounds("2026-07-09", "18:00", "20:00")

    assert start == datetime(2026, 7, 9, 18, 0)
    assert end == datetime(2026, 7, 9, 20, 0)
