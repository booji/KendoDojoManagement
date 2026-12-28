"""
Unit tests for issue #174 — pure time-envelope derivation for session segments.

A session's displayed time is DERIVED from its segments on read:
  envelope_start = min(segment.start_time for segment in segments)
  envelope_end   = max(segment.start_time + segment.duration_minutes for segment in segments)
"""

from __future__ import annotations

from app.sessions.envelope import session_time_envelope
from app.sessions.repository import SegmentRecord


def _segment(start_time: str, duration_minutes: int) -> SegmentRecord:
    return SegmentRecord(
        id="s1",
        start_time=start_time,
        duration_minutes=duration_minutes,
        title=None,
        type_ids=[],
    )


def test_single_segment_envelope_is_its_own_start_and_end() -> None:
    """A session with exactly one segment has an envelope equal to that
    segment's own start time and start+duration end time."""
    segments = [_segment("19:00", 60)]
    start, end = session_time_envelope(segments)
    assert start == "19:00"
    assert end == "20:00"


def test_multiple_nonoverlapping_segments_envelope_spans_all() -> None:
    """For non-overlapping, sequential segments the envelope must span from
    the earliest segment start to the latest segment end."""
    segments = [
        _segment("18:00", 30),  # 18:00-18:30
        _segment("18:30", 45),  # 18:30-19:15
        _segment("19:15", 30),  # 19:15-19:45
    ]
    start, end = session_time_envelope(segments)
    assert start == "18:00"
    assert end == "19:45"


def test_overlapping_segments_envelope_uses_min_start_max_end() -> None:
    """Overlapping segments must still produce a correct envelope: the
    earliest start across all segments and the latest end across all
    segments, regardless of declared order."""
    segments = [
        _segment("19:00", 90),  # 19:00-20:30
        _segment("19:30", 30),  # 19:30-20:00 (nested)
        _segment("18:45", 20),  # 18:45-19:05 (overlaps start)
    ]
    start, end = session_time_envelope(segments)
    assert start == "18:45"
    assert end == "20:30"


def test_segments_out_of_order_in_input_still_derive_correct_envelope() -> None:
    """Input order must not matter — envelope is derived from values, not
    list position."""
    segments = [
        _segment("20:00", 15),  # 20:00-20:15 (latest end)
        _segment("09:00", 10),  # 09:00-09:10 (earliest start)
    ]
    start, end = session_time_envelope(segments)
    assert start == "09:00"
    assert end == "20:15"
