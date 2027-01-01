"""Structured security event logging — pure function, no I/O beyond logging."""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Generator, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TextIO

_VALID_EVENT_TYPES = frozenset(
    {
        "login_passkey",
        "recovery_redeem",
        "admin_token_generated",
        "passkey_registered",
        "passkey_deleted",
        "invite_minted",
        "invite_revoked",
        "invite_redeemed",
        "setup_claim",
        "recovery_codes_issued",
        "sign_out_everywhere",
        # Admin writes and exports (#460)
        "member_created",
        "member_updated",
        "member_erased",
        "dojo_settings_updated",
        "report_exported",
        # A Member's Grades, Federation Memberships and Attendance (#724)
        "grade_assigned",
        "grade_approved",
        "grade_rejected",
        "federation_membership_added",
        "federation_membership_updated",
        "federation_membership_removed",
        "attendance_added",
        "attendance_removed",
        "visitor_added",
    }
)

# The client IP of the request being served, bound by ClientIPMiddleware, so
# every event raised during a request records where it came from without each
# call site threading the IP through (#460). None outside a request.
request_ip: ContextVar[str | None] = ContextVar("request_ip", default=None)

# Own stdout handler (#461): nothing configures the root logger, so without
# one every INFO event fell through to logging.lastResort and was dropped.
# The container's stdout is the journal (docs/deployment.md, "Logs").
# propagate=False so a later root config cannot print each event twice.
_logger = logging.getLogger("security_events")
_logger.setLevel(logging.INFO)
_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(logging.Formatter("%(message)s"))
_logger.addHandler(_handler)
_logger.propagate = False

_MAIN_PROCESS_STDOUT = "/proc/1/fd/1"


def _open_app_log() -> TextIO | None:
    """The main process's stdout, unless writing there would be wrong: it goes
    nowhere, as systemd's does on a host, or it is this command's own, as it can
    be in a container the command has to itself."""
    try:
        log = open(_MAIN_PROCESS_STDOUT, "a")
    except OSError:
        return None
    if any(os.path.samestat(os.fstat(log.fileno()), other) for other in _not_a_log()):
        log.close()
        return None
    return log


def _not_a_log() -> Iterator[os.stat_result]:
    yield os.stat(os.devnull)
    with suppress(OSError):  # a command may be run with stdout closed
        yield os.fstat(1)


@contextmanager
def events_to_app_log() -> Generator[None]:
    """Send events to the running app's log, for a command run beside it (#724).

    `podman exec` shows a command's output to the operator, and none of it
    reaches the container's log. The main process's stdout does, and belongs to
    the same user. Without one to borrow, events go to stderr. Never to this
    command's stdout, where it prints its token.
    """
    log = _open_app_log()
    # Assigned, not `setStream`, which flushes the old stream first: after a
    # failed write, which `logging` has already reported, that fails again. Every
    # event is flushed as it is written, so there is nothing to lose.
    previous, _handler.stream = _handler.stream, log or sys.stderr
    try:
        yield
    finally:
        _handler.stream = previous
        if log is not None:
            with suppress(OSError):
                log.close()


def log_security_event(
    event_type: str,
    result: str,
    *,
    user_id: str | None = None,
    detail: object | None = None,
) -> None:
    """Emit a single-line JSON security event to the 'security_events' logger."""
    if event_type not in _VALID_EVENT_TYPES:
        raise ValueError(f"Unknown security event type: {event_type!r}")
    entry: dict[str, object] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event_type": event_type,
        "result": result,
    }
    if user_id is not None:
        entry["user_id"] = user_id
    ip_address = request_ip.get()
    if ip_address is not None:
        entry["ip_address"] = ip_address
    if detail is not None:
        entry["detail"] = detail

    _logger.info(json.dumps(entry, separators=(",", ":")))


def log_admin_event(event_type: str, admin_id: str, **detail: object) -> None:
    """An Admin's write or export (#460): who, and which object, as detail."""
    log_security_event(event_type, "success", user_id=admin_id, detail=detail)


def changed_fields(
    before: Mapping[str, object], after: Mapping[str, object], keys: Iterable[str]
) -> list[str]:
    """The names of the keys whose value differs. Names only, never values:
    the values are the personal data being audited (#460)."""
    return sorted(k for k in keys if before[k] != after[k])
