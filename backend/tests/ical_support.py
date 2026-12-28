"""Builds the calendar feed's input for the tests of ``build_ical``."""

from __future__ import annotations

from typing import Any

from app.sessions.ical import FeedSession

_OPTIONAL: dict[str, Any] = {
    "location": None,
    "info": None,
    "cancelled": False,
    "checkin_link": None,
}


def feed_session(**fields: Any) -> FeedSession:
    """A feed Session from plain values, with the nullable ones optional.

    Fields the feed does not declare are passed on, not refused: the tests
    that hand over ``coach_notes`` prove the model leaves them out.
    """
    segments = [{"title": None, **segment} for segment in fields.pop("segments")]
    return FeedSession.model_validate({**_OPTIONAL, **fields, "segments": segments})
