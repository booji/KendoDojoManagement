"""What the report figures are computed from: plain records, no rules."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from app.grades.schemas import Grade
from app.members.schemas import MembershipStatus, member_name


@dataclass(frozen=True)
class HeldSession:
    id: str
    date: date
    members: int
    visitors: int


@dataclass(frozen=True)
class ReportMember:
    id: str
    first_name: str
    surname: str
    display_name: str | None
    email: str | None
    join_date: date
    status: MembershipStatus
    # None with no confirmed Promotion. Not the same as a confirmed Mukyū,
    # which the members CSV names.
    grade: Grade | None

    @property
    def name(self) -> str | None:
        return member_name(self.display_name, self.first_name, self.surname)


# Member id -> the date of each held Session they attended, one entry per
# Session, so a day with two Sessions appears twice. In no set order.
type AttendanceDates = Mapping[str, Sequence[date]]
