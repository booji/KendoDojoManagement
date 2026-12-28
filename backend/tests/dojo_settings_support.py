"""Shared test helpers describing the dojo settings response shape.

The dojo settings payload (GET/PUT /settings/dojo) is asserted by several test
files. Historically each carried its own copy of the default settings dict, so
adding a settings field silently broke unrelated files with a ``KeyError`` — a
new ``background_image_url`` field from the login-branding work (#213) took out
every test in ``test_checkin_window_settings.py`` this way.

Describing the shape once, here, localises that coupling: a new settings field
is added in one obvious place, and any test still asserting the old shape fails
with an explicit mismatch rather than an obscure ``KeyError`` in a file that has
nothing to do with the change. See issue #221.
"""

from __future__ import annotations

from typing import Any

# Canonical default dojo-settings payload — the shape returned by
# GET /settings/dojo when nothing has been saved. Written out by hand, not built
# from app/settings, so that a change to the response fails a test.
DEFAULT_DOJO_SETTINGS: dict[str, Any] = {
    "dojo_name": "My Dojo",
    "logo_url": None,
    "primary_colour": "#4F46E5",  # indigo-600
    "checkin_window_before_minutes": 60,
    "checkin_window_after_minutes": 120,
    "background_image_url": None,
    "login_show_background": False,
    "login_show_logo": True,
    "login_show_name": False,
}


def default_dojo_settings(**overrides: Any) -> dict[str, Any]:
    """A fresh copy of the canonical default settings, with optional overrides."""
    payload = dict(DEFAULT_DOJO_SETTINGS)
    payload.update(overrides)
    return payload
