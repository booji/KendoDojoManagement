"""The constant-time floor counts the server's work, not the caller's (#733).

Time a caller spends sending the body must not use the floor up, and nothing
the server does, its teardown included, may fall outside it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

import pytest

from app import config
from app.core import middleware
from app.core.middleware import ConstantTimeAuthMiddleware
from app.dependencies import get_uow
from app.main import app as real_app
from tests.fake_repositories import RecordingUnitOfWork

_FLOOR_S = 0.1
_BEGIN = config.API_PREFIX + "/auth/login/passkey/begin"

# How far after the last byte the clock may start: the time to return from
# `receive`, far below the work in the tests that use it.
_AT_ONCE_S = _FLOOR_S / 4

App = Callable[..., Awaitable[None]]


@pytest.fixture(autouse=True)
def floors(monkeypatch: pytest.MonkeyPatch) -> None:
    for setting, _ in middleware._CONSTANT_TIME_FLOORS.values():
        monkeypatch.setattr(config, setting, round(_FLOOR_S * 1000))


@pytest.fixture
def deadlines(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """When each pad aims to end. Asserting on that, not on when it did, keeps
    a stalled machine from failing an upper bound."""
    aimed: list[float] = []
    sleep_until = middleware._sleep_until

    async def record(deadline: float) -> None:
        aimed.append(deadline)
        await sleep_until(deadline)

    monkeypatch.setattr(middleware, "_sleep_until", record)
    return aimed


class _Client:
    """Sends the body in `parts`, each after its delay, and notes when the last
    left and when each part of the response came back."""

    def __init__(self, *parts: tuple[float, bytes]) -> None:
        self._parts = list(parts)
        self.last_sent = time.perf_counter()
        self.messages: list[dict] = []
        self.answered_at: float | None = None

    async def receive(self) -> dict:
        if not self._parts:
            await asyncio.Event().wait()  # an idle connection, as uvicorn's
        delay, body = self._parts.pop(0)
        await asyncio.sleep(delay)
        self.last_sent = time.perf_counter()
        return {"type": "http.request", "body": body, "more_body": bool(self._parts)}

    async def send(self, message: dict) -> None:
        if self.answered_at is None:
            self.answered_at = time.perf_counter()
        self.messages.append(message)

    @property
    def status(self) -> int:
        return self.messages[0]["status"]

    @property
    def waited(self) -> float:
        """From the last byte sent to the first byte back: what timing shows."""
        assert self.answered_at is not None
        return self.answered_at - self.last_sent

    async def post(self, app: App, path: str = _BEGIN) -> None:
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": [(b"host", b"test"), (b"content-type", b"application/json")],
            "client": ("203.0.113.9", 1),
            "server": ("test", 80),
        }
        await app(scope, self.receive, self.send)


async def _answer(send, status: int = 200) -> None:
    await send({"type": "http.response.start", "status": status, "headers": []})
    await send({"type": "http.response.body", "body": b"{}"})


async def _reads_then_answers(scope, receive, send) -> None:
    while (await receive())["more_body"]:
        pass
    await _answer(send)


@pytest.mark.parametrize("path", list(middleware._CONSTANT_TIME_FLOORS))
async def test_a_late_body_does_not_use_up_the_floor(path: str) -> None:
    client = _Client((0, b'{"email":'), (_FLOOR_S * 1.5, b'"x"}'))

    await client.post(ConstantTimeAuthMiddleware(_reads_then_answers), path)

    assert client.waited >= _FLOOR_S


async def test_a_body_that_arrives_at_once_waits_the_floor_and_no_longer(
    deadlines: list[float],
) -> None:
    client = _Client((0, b"{}"))

    await client.post(ConstantTimeAuthMiddleware(_reads_then_answers))

    assert client.waited >= _FLOOR_S
    assert deadlines == [pytest.approx(client.last_sent + _FLOOR_S, abs=_AT_ONCE_S)]


async def test_an_answer_given_without_reading_the_body_is_held_to_the_floor() -> None:
    """As the rate limiter's 429 is."""
    started = time.perf_counter()
    client = _Client((0, b"{}"))

    async def refuses(scope, receive, send) -> None:
        await _answer(send, 429)

    await client.post(ConstantTimeAuthMiddleware(refuses))

    assert client.answered_at is not None
    assert client.answered_at - started >= _FLOOR_S


async def test_nothing_is_sent_until_the_app_has_finished(
    deadlines: list[float],
) -> None:
    """A `yield` dependency cleans up after the response is sent, and that work
    must be inside the floor as well."""
    client = _Client((0, b"{}"))
    sent_before_teardown_ended = None

    async def tears_down_afterwards(scope, receive, send) -> None:
        nonlocal sent_before_teardown_ended
        await _reads_then_answers(scope, receive, send)
        await asyncio.sleep(_FLOOR_S / 2)
        sent_before_teardown_ended = len(client.messages)

    await client.post(ConstantTimeAuthMiddleware(tears_down_afterwards))

    assert sent_before_teardown_ended == 0
    assert [m["type"] for m in client.messages] == [
        "http.response.start",
        "http.response.body",
    ]
    assert client.waited >= _FLOOR_S
    assert deadlines == [pytest.approx(client.last_sent + _FLOOR_S, abs=_AT_ONCE_S)]


async def test_giving_up_waiting_for_a_disconnect_does_not_restart_the_clock(
    deadlines: list[float],
) -> None:
    """Middleware inside listens for one while the route works. Restarting
    then would put the route's work outside the floor."""
    client = _Client((0, b"{}"))

    async def listens_while_working(scope, receive, send) -> None:
        await receive()
        listening = asyncio.create_task(receive())
        await asyncio.sleep(_FLOOR_S / 2)
        listening.cancel()
        await asyncio.wait([listening])
        await _answer(send)

    await client.post(ConstantTimeAuthMiddleware(listens_while_working))

    assert deadlines == [pytest.approx(client.last_sent + _FLOOR_S, abs=_AT_ONCE_S)]


async def test_a_failure_is_held_to_the_floor_and_still_raised() -> None:
    client = _Client((_FLOOR_S, b"{}"))

    async def fails(scope, receive, send) -> None:
        await receive()
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await client.post(ConstantTimeAuthMiddleware(fails))

    assert time.perf_counter() - client.last_sent >= _FLOOR_S


async def test_a_slow_connection_does_not_report_the_floor_as_exceeded(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _Client((_FLOOR_S * 2, b"{}"))

    with caplog.at_level(logging.WARNING, logger=middleware.__name__):
        await client.post(ConstantTimeAuthMiddleware(_reads_then_answers))

    assert "floor exceeded" not in caplog.text


@pytest.mark.parametrize(
    ("parts", "status"),
    [
        ([(0, b'{"email":'), (_FLOOR_S * 1.5, b'"nope"}')], 422),
        ([(0, b"a" * 600_000), (_FLOOR_S * 1.5, b"a" * 600_000), (9, b"")], 413),
    ],
    ids=["an invalid email", "an oversized body"],
)
async def test_the_whole_app_holds_its_refusals_to_the_floor(
    parts: list[tuple[float, bytes]], status: int
) -> None:
    client = _Client(*parts)

    await client.post(real_app)

    assert client.status == status
    assert client.waited >= _FLOOR_S


@pytest.mark.parametrize("path", list(middleware._CONSTANT_TIME_FLOORS))
async def test_a_trailing_newline_does_not_get_past_the_floor(path: str) -> None:
    """The router's pattern ends in `$`, which also matches before a newline,
    so `.../begin%0A` runs the route."""
    client = _Client((0, b"{}"))

    await client.post(real_app, path + "\n")

    assert client.status == 422  # the route's own refusal, not a 404
    assert client.waited >= _FLOOR_S


async def test_the_rate_limiters_refusal_is_held_to_the_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uow = RecordingUnitOfWork()
    monkeypatch.setitem(real_app.dependency_overrides, get_uow, lambda: uow)
    # The allowance is used up; refusing is still the limiter's own work.
    monkeypatch.setattr(
        real_app.state.limiter.limiter, "hit", lambda *args, **kwargs: False
    )

    refused = _Client((0, b""), (_FLOOR_S * 1.5, b'{"email": "a@dojo.test"}'))
    await refused.post(real_app)

    assert refused.status == 429
    assert refused.waited >= _FLOOR_S
