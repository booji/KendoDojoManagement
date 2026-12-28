"""How app/config.py reads booleans and numbers from the environment (#689).

An operator's `COOKIE_SECURE=1` used to mean false, silently. Every value is
now either understood or stops startup with an error naming the variable.
"""

import runpy
import traceback

import pytest

import app.config as config


def _load_config(monkeypatch: pytest.MonkeyPatch, **env: str) -> dict[str, object]:
    """The settings a process started with `env` would have.

    Settings resolve once, at import. Running the file afresh leaves this
    process's app.config alone, which reloading it would not, and a reload that
    raises would leave it half rebuilt.
    """
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return runpy.run_path(str(config.__file__))


BOOLEANS = ["COOKIE_SECURE", "TRUST_PROXY_XFF", "ALLOW_TEST_AUTH"]


@pytest.mark.parametrize("name", BOOLEANS)
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ("TRUE", True),
        ("1", True),
        ("yes", True),
        ("On", True),
        (" true ", True),
        ("false", False),
        ("False", False),
        ("0", False),
        ("no", False),
        ("OFF", False),
        (" false ", False),
    ],
)
def test_a_boolean_accepts_the_usual_spellings(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, expected: bool
) -> None:
    assert _load_config(monkeypatch, **{name: value})[name] is expected


@pytest.mark.parametrize("name", BOOLEANS)
def test_an_unknown_boolean_stops_startup_naming_the_variable_only(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Not the value: a secret pasted onto the wrong line must stay out of the
    logs, which print the whole exception chain."""
    pasted = "hunter2"
    with pytest.raises(RuntimeError, match=name) as exc_info:
        _load_config(monkeypatch, **{name: pasted})

    log = "".join(traceback.format_exception(exc_info.value))
    assert pasted not in log


NUMBERS = [
    "JWT_EXPIRE_MINUTES",
    "SESSION_MAX_MINUTES",
    "WEBAUTHN_CHALLENGE_TTL_SECONDS",
]


@pytest.mark.parametrize("name", NUMBERS)
def test_a_number_is_read_with_surrounding_spaces(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    assert _load_config(monkeypatch, **{name: " 90 "})[name] == 90


@pytest.mark.parametrize("name", NUMBERS)
@pytest.mark.parametrize("value", ["abc", "0", "-5", "1.5"])
def test_a_number_that_is_not_a_positive_integer_stops_startup(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    with pytest.raises(RuntimeError, match=name):
        _load_config(monkeypatch, **{name: value})


@pytest.mark.parametrize("blank", ["", "  "])
@pytest.mark.parametrize(
    ("name", "default"),
    [
        ("COOKIE_SECURE", True),
        ("TRUST_PROXY_XFF", False),
        ("ALLOW_TEST_AUTH", False),
        ("JWT_EXPIRE_MINUTES", 480),
        ("SESSION_MAX_MINUTES", 10080),
        ("WEBAUTHN_CHALLENGE_TTL_SECONDS", 300),
    ],
)
def test_a_blank_value_behaves_as_unset(
    monkeypatch: pytest.MonkeyPatch, name: str, default: object, blank: str
) -> None:
    """docker-compose.dev.yml passes "${COOKIE_SECURE}", which is an empty
    string when the variable is missing."""
    assert _load_config(monkeypatch, **{name: blank})[name] == default
