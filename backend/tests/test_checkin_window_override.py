"""A Session's own check-in window minutes (#193): what an edit accepts, and
that they survive the database. Which minutes win is in test_check_in.py.
"""

from __future__ import annotations

import uuid

import pytest

# ---------------------------------------------------------------------------
# AC4 — SessionInstanceUpdate validation
# ---------------------------------------------------------------------------


def test_session_instance_update_accepts_none_override_minutes() -> None:
    from app.sessions.schemas import SessionInstanceUpdate

    payload = SessionInstanceUpdate(
        checkin_window_before_minutes=None, checkin_window_after_minutes=None
    )
    assert payload.checkin_window_before_minutes is None
    assert payload.checkin_window_after_minutes is None


@pytest.mark.parametrize("value", [0, 30, 1440])
def test_session_instance_update_accepts_valid_override_minutes(value: int) -> None:
    from app.sessions.schemas import SessionInstanceUpdate

    payload = SessionInstanceUpdate(
        checkin_window_before_minutes=value, checkin_window_after_minutes=value
    )
    assert payload.checkin_window_before_minutes == value
    assert payload.checkin_window_after_minutes == value


@pytest.mark.parametrize("value", [-1, -100])
def test_session_instance_update_rejects_negative_override_minutes(
    value: int,
) -> None:
    from pydantic import ValidationError

    from app.sessions.schemas import SessionInstanceUpdate

    with pytest.raises(ValidationError):
        SessionInstanceUpdate(checkin_window_before_minutes=value)


@pytest.mark.parametrize("value", [1441, 5000])
def test_session_instance_update_rejects_over_max_override_minutes(
    value: int,
) -> None:
    from pydantic import ValidationError

    from app.sessions.schemas import SessionInstanceUpdate

    with pytest.raises(ValidationError):
        SessionInstanceUpdate(checkin_window_after_minutes=value)


# ---------------------------------------------------------------------------
# AC1/AC2 — real-DB round-trip: the override columns must survive the actual
# SqlSessionInstanceRepository used at check-in time, not just the stub. This
# guards the class of bug where the ORM has the columns but the dict handed to
# the check-in endpoint silently drops them (see issue #193 review).
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sql_session_instance_repo_get_returns_override_minutes(
    db_session,
) -> None:
    """SqlSessionInstanceRepository.get() — the repo actually used by the
    check-in endpoint — must serialise both override columns and the envelope
    end so the endpoint can honour them. A NULL override stays None, and an end
    past midnight does not wrap."""
    from app.sessions.db_models import (
        SessionInstance,
        SessionInstanceSegment,
    )
    from app.sessions.repository import (
        SqlSessionInstanceRepository,
    )

    instance_id = str(uuid.uuid4())
    instance = SessionInstance(
        id=instance_id,
        title="Override session",
        date="2099-06-01",
        checkin_window_before_minutes=120,
        checkin_window_after_minutes=None,
    )
    instance.segments = [
        SessionInstanceSegment(
            id=str(uuid.uuid4()),
            start_time="23:30",
            duration_minutes=60,
            position=0,
        )
    ]
    db_session.add(instance)
    await db_session.flush()

    repo = SqlSessionInstanceRepository(db_session)
    record = await repo.get(instance_id)

    assert record is not None
    assert record.checkin_window_before_minutes == 120
    assert record.checkin_window_after_minutes is None
    assert record.end_time == "24:30"
