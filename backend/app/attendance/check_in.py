"""May this Member check in to this Session now? (#715)

The whole rule, as one pure function: the caller looks up the facts, reads the
clock and words the refusals. An Admin Override does not ask it.
"""

from datetime import datetime, timedelta

from app.sessions.envelope import envelope_bounds
from app.sessions.repository import SessionInstanceRecord
from app.settings.repository import DojoSettingsRecord


class SessionCancelled(Exception):
    """The Session is under Cancellation."""


class AlreadyCheckedIn(Exception):
    """The Member has an Attendance at this Session."""


class CheckInNotOpen(Exception):
    def __init__(self, opens_at: datetime) -> None:
        super().__init__()
        self.opens_at = opens_at


class CheckInClosed(Exception):
    def __init__(self, closes_at: datetime) -> None:
        super().__init__()
        self.closes_at = closes_at


def ensure_check_in_allowed(
    session: SessionInstanceRecord,
    dojo: DojoSettingsRecord,
    *,
    already_checked_in: bool,
    now: datetime,
) -> None:
    """Return if the Check-in is allowed; otherwise raise the first of
    SessionCancelled, AlreadyCheckedIn, CheckInNotOpen or CheckInClosed to
    apply.

    Check-in is open from some minutes before the Session's start until some
    minutes after its **end**, both inclusive. Each of the two is the
    Session's own where it has one, even 0, and the dojo's default otherwise.

    ``now`` is naive local time, as a Session's date and times are.
    """
    if session.cancelled:
        raise SessionCancelled
    if already_checked_in:
        raise AlreadyCheckedIn
    before = session.checkin_window_before_minutes
    if before is None:
        before = dojo.checkin_window_before_minutes
    after = session.checkin_window_after_minutes
    if after is None:
        after = dojo.checkin_window_after_minutes
    start, end = envelope_bounds(session.date, session.start_time, session.end_time)
    opens_at = start - timedelta(minutes=before)
    closes_at = end + timedelta(minutes=after)
    if now < opens_at:
        raise CheckInNotOpen(opens_at)
    if now > closes_at:
        raise CheckInClosed(closes_at)
