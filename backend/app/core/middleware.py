import asyncio
import logging
import time
from collections.abc import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import config
from app.core.request_ip import client_ip
from app.core.security_logger import request_ip

# The passkey "begin" endpoints answer for any email, registered or not. Their
# real path (known/authorized email) does strictly more work than their decoy
# path -- an extra SELECT, a pending_challenge UPDATE, a commit, and the
# session teardown that commit implies -- so it is measurably slower. That
# delta is a side channel: it enumerates registered emails from response
# latency alone, without reading a single response body.
_log = logging.getLogger(__name__)

# Each padded path and the config setting that holds its floor. Login
# complete and recovery redeem have their own: their work is heavier than
# begin's, and an unknown email would otherwise skip work a known one does
# (#587, #594).
# Each floor is read per request, not bound here, so it can be tuned or
# overridden in tests.
_CONSTANT_TIME_FLOORS: dict[str, tuple[str, Callable[[], int]]] = {
    config.API_PREFIX + "/auth/login/passkey/begin": (
        "AUTH_BEGIN_MIN_DURATION_MS",
        lambda: config.AUTH_BEGIN_MIN_DURATION_MS,
    ),
    config.API_PREFIX + "/auth/invites/redeem/begin": (
        "AUTH_BEGIN_MIN_DURATION_MS",
        lambda: config.AUTH_BEGIN_MIN_DURATION_MS,
    ),
    config.API_PREFIX + "/auth/login/passkey/complete": (
        "LOGIN_COMPLETE_MIN_DURATION_MS",
        lambda: config.LOGIN_COMPLETE_MIN_DURATION_MS,
    ),
    config.API_PREFIX + "/auth/recovery/redeem": (
        "RECOVERY_REDEEM_MIN_DURATION_MS",
        lambda: config.RECOVERY_REDEEM_MIN_DURATION_MS,
    ),
}


# How far short of the deadline the pad's sleep stops, leaving the rest to a
# yield loop (#596). `asyncio.sleep` can wake a whole millisecond late for some
# durations, so a pad that only sleeps ends later on whichever path happens to
# leave such a duration to pad. 5ms covers the sleep's worst observed lateness
# on a single shared CPU (2.36ms) with room to spare; the price is at most this
# long spent yielding per padded request.
_PAD_SPIN_MARGIN_S = 0.005


async def _sleep_until(deadline: float) -> None:
    """Return at `deadline` (a `time.perf_counter()` value), not after it.

    On Linux, asyncio's `EpollSelector` rounds a timeout up to whole
    milliseconds as `math.ceil(t * 1e3) * 1e-3`. For some k that float lands
    just above k/1000 (`18 * 1e-3 == 0.018000000000000002`) and CPython's
    `epoll.poll` rounds it up again, so a timeout of 9, 13, 18, 26, ... 87 ms
    waits a whole extra millisecond. Sleeping to just short of the deadline
    and yielding the rest makes the wake-up independent of what was left.
    """
    coarse = deadline - time.perf_counter() - _PAD_SPIN_MARGIN_S
    if coarse > 0:
        await asyncio.sleep(coarse)
    while time.perf_counter() < deadline:
        await asyncio.sleep(0)


class ConstantTimeAuthMiddleware:
    """Hold the passkey login and invite begin endpoints, login complete and
    recovery redeem to a fixed minimum response time.

    This lives in middleware rather than inside the service functions on
    purpose. An earlier revision padded inside `login_passkey_begin` /
    `register_passkey_begin` and still leaked ~1.3ms, because the unit-of-work
    is a `yield` dependency: its commit/rollback/close runs *after* the
    service function returns, so the most expensive asymmetry in the request
    sat outside the padded region. Raising the floor did not help -- the
    residual is not part of what was being padded. Measuring at the outermost
    layer is the only way to cover everything the client can observe, and it
    additionally covers request validation and rate-limit rejections.

    Pure ASGI, because both ends of the padded region are messages (#733):

    - It starts when the body arrives, not when the request does. Otherwise the
      time a caller takes to send the body comes off the floor.
    - It ends when the app has finished, teardown included, and only then is
      the response sent. These responses are small enough to hold.

    `config.AUTH_BEGIN_MIN_DURATION_MS` is read per request, not bound at
    import, so it can be tuned or overridden in tests. It must stay above the
    real path's p99: once the real path overruns the floor there is nothing
    left to pad and the delta reappears. That p99 is measured, not assumed --
    see docs/auth-timing-calibration.md for the numbers behind the default and
    for why the warning below is a capacity signal rather than a prompt to
    raise the floor.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Without a final newline: a route's pattern ends in `$`, which matches
        # before one too, so `.../begin%0A` runs the route and needs the floor.
        path = scope.get("path", "").removesuffix("\n")
        padded = _CONSTANT_TIME_FLOORS.get(path) if scope["type"] == "http" else None
        if padded is None:
            await self.app(scope, receive, send)
            return
        setting, read_floor = padded

        start = time.perf_counter()
        held: list[Message] = []

        async def receive_body() -> Message:
            nonlocal start
            # Every part restarts the clock, not only the last: a body can be
            # refused part-way, by the size limit that raises here. Never
            # a cancellation: middleware inside cancels its wait for a
            # disconnect once the work is done, and that work must count.
            try:
                message = await receive()
            except Exception:
                start = time.perf_counter()
                raise
            if message["type"] == "http.request":
                start = time.perf_counter()
            return message

        async def hold(message: Message) -> None:
            held.append(message)

        try:
            await self.app(scope, receive_body, hold)
        finally:
            await _pad(path, setting, start, read_floor())
            for message in held:
                await send(message)


async def _pad(path: str, setting: str, start: float, floor_ms: int) -> None:
    """Return `floor_ms` after `start`, or at once, with a warning, if that has
    passed."""
    elapsed_ms = (time.perf_counter() - start) * 1000
    if elapsed_ms < floor_ms:
        await _sleep_until(start + floor_ms / 1000)
        return
    # The request already outran the floor, so there is nothing left to pad and
    # the real-vs-decoy delta is observable again. This is the one condition
    # that silently voids the fix, so it has to be visible to an operator rather
    # than inferred from a breach. No email or user id is logged: the whole
    # point is that this path must not record who was being probed.
    _log.warning(
        "Constant-time floor exceeded on %s: %.1fms elapsed vs "
        "%dms floor. Timing side channel is no longer masked; "
        "raise %s above the real path's p99 or investigate the "
        "slowdown.",
        path,
        elapsed_ms,
        floor_ms,
        setting,
    )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # img-src is widened deliberately: Admin Settings previews an upload
        # from a `blob:` URL while the POST is in flight, and Vite inlines
        # small assets as `data:` URIs in the built CSS. Neither is reachable
        # under a bare default-src 'self'. Everything else stays same-origin,
        # which means no inline <script> anywhere in the SPA — see
        # test_spa_html_has_no_inline_script, and frontend/public/theme.js for
        # where the pre-paint theme script went (#385). object-src and
        # base-uri are pinned because neither falls back to default-src in a
        # way worth relying on.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; "
            "object-src 'none'; base-uri 'self'"
        )
        return response


class ClientIPMiddleware:
    """Bind the client IP for every security event raised by this request.

    Pure ASGI rather than BaseHTTPMiddleware: the binding is reset when the
    request ends, so it never leaks into whatever runs next in the context.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = request_ip.set(client_ip(Request(scope)))
        try:
            await self.app(scope, receive, send)
        finally:
            request_ip.reset(token)
