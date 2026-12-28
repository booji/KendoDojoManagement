"""Shared by the tests that compare a whole Session or Template body."""

from __future__ import annotations

import uuid
from typing import Any


def without_segment_ids(body: dict[str, Any]) -> dict[str, Any]:
    """The body less the ids the database assigns, after checking them."""
    segments = [dict(segment) for segment in body["segments"]]
    ids = [str(uuid.UUID(segment.pop("id"))) for segment in segments]
    assert len(set(ids)) == len(segments)
    return {**body, "segments": segments}
