"""The rules behind each report, over plain facts and with no database (#648).

Terms are GLOSSARY.md's. The ``*_db.py`` report tests cover the same reports
end to end; the fact queries are covered in test_report_facts_db.py.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.grades.schemas import Grade
from app.reports import figures
from app.reports.facts import HeldSession, ReportMember
from app.reports.schemas import (
    AbsentMemberRead,
    AttendanceRateRead,
    AttendanceStreakRead,
    GradeCountRead,
    MembersReportRow,
    SessionAttendanceRead,
    SessionHeadcountRead,
)

# The Thursdays of March 2026.
THURSDAYS = [date(2026, 3, d) for d in (5, 12, 19, 26)]


def _member(id: str = "m", **overrides: Any) -> ReportMember:
    return ReportMember(
        **{
            "id": id,
            "first_name": id.title(),
            "surname": "Sato",
            "display_name": None,
            "email": f"{id}@dojo.test",
            "join_date": date(2025, 1, 1),
            "status": "active",
            "grade": None,
            **overrides,
        }
    )


def _held(*days: date) -> list[HeldSession]:
    return [HeldSession(f"s{i}", day, 0, 0) for i, day in enumerate(days)]


# --- Attendance Rate --------------------------------------------------------


@pytest.mark.parametrize(
    ("join_date", "status", "attended", "expected"),
    [
        pytest.param(
            date(2025, 1, 1), "active", THURSDAYS[:1], (1, 4, 0.25), id="attended-some"
        ),
        pytest.param(
            date(2026, 3, 12),
            "active",
            THURSDAYS[:2],
            (1, 3, 0.3333),
            id="before-joining-counts-on-neither-side",
        ),
        pytest.param(date(2025, 1, 1), "active", [], (0, 4, 0.0), id="active-at-zero"),
        pytest.param(date(2025, 1, 1), "inactive", [], None, id="inactive-absent"),
        pytest.param(
            date(2025, 1, 1),
            "inactive",
            THURSDAYS,
            (4, 4, 1.0),
            id="inactive-who-attended",
        ),
        pytest.param(
            date(2026, 3, 12),
            "inactive",
            THURSDAYS[:1],
            None,
            id="inactive-who-attended-only-before-joining",
        ),
        pytest.param(
            date(2026, 3, 27), "active", THURSDAYS, None, id="no-session-since-joining"
        ),
    ],
)
def test_member_rates(join_date, status, attended, expected) -> None:
    member = _member(join_date=join_date, status=status)

    rows = figures.member_rates(_held(*THURSDAYS), {"m": attended}, [member])

    assert rows == (
        []
        if expected is None
        else [
            AttendanceRateRead(
                member_id="m",
                display_name="M Sato",
                sessions_attended=expected[0],
                total_sessions=expected[1],
                attendance_rate=expected[2],
            )
        ]
    )


def test_two_sessions_on_one_day_count_separately_in_a_rate() -> None:
    day = THURSDAYS[0]

    [row] = figures.member_rates(_held(day, day, day), {"m": [day, day]}, [_member()])

    assert (row.sessions_attended, row.total_sessions) == (2, 3)


# --- Top 10 Attendance Rates ------------------------------------------------


def _top(held, attended, members, statuses=("active",)) -> list[str]:
    rows = figures.top_attendance_rates(held, attended, members, statuses)
    return [r.member_id for r in rows]


@pytest.mark.parametrize(("held", "ranked"), [(3, []), (4, ["m"])])
def test_a_rate_is_ranked_from_4_eligible_held_sessions(held, ranked) -> None:
    days = THURSDAYS[:held]

    assert _top(_held(*days), {"m": days}, [_member()]) == ranked


def test_sessions_before_joining_do_not_make_up_the_4() -> None:
    member = _member(join_date=THURSDAYS[1])

    assert _top(_held(*THURSDAYS), {"m": THURSDAYS}, [member]) == []


@pytest.mark.parametrize(
    ("better", "worse"),
    [
        pytest.param(
            ({"id": "z"}, THURSDAYS[:3]), ({"id": "a"}, THURSDAYS[:2]), id="higher-rate"
        ),
        pytest.param(
            ({"id": "z"}, [date(2026, 3, 1), *THURSDAYS]),
            ({"id": "a", "join_date": date(2026, 3, 2)}, THURSDAYS),
            id="same-rate-over-more-sessions",
        ),
        pytest.param(
            ({"id": "z", "display_name": "Ai"}, THURSDAYS),
            ({"id": "a", "display_name": "Bo"}, THURSDAYS),
            id="same-rate-and-sessions-by-name",
        ),
    ],
)
def test_the_order_of_ranked_rates(better, worse) -> None:
    held = _held(date(2026, 3, 1), *THURSDAYS)
    members = [_member(**worse[0]), _member(**better[0])]
    attended = {worse[0]["id"]: worse[1], better[0]["id"]: better[1]}

    assert _top(held, attended, members) == ["z", "a"]


def test_rates_that_round_alike_still_rank_by_the_exact_rate() -> None:
    day = THURSDAYS[0]
    # 1 of 20001 and 1 of 20000 both show as 0.0 (rounded to 4 places); over
    # rounded rates the tie-break would put the first on top.
    held = _held(date(2026, 3, 1), *[day] * 20000)
    more_sessions = _member("a")
    higher_rate = _member("z", join_date=date(2026, 3, 2))

    ranked = _top(held, {"a": [day], "z": [day]}, [more_sessions, higher_rate])

    assert ranked == ["z", "a"]


def test_only_the_10_highest_rates_are_ranked() -> None:
    members = [_member(f"m{i:02}") for i in range(12)]

    assert _top(_held(*THURSDAYS), {}, members) == [f"m{i:02}" for i in range(10)]


def test_only_the_chosen_statuses_are_ranked_by_rate() -> None:
    members = [_member(s, status=s) for s in ("active", "inactive", "suspended")]

    ranked = _top(_held(*THURSDAYS), {}, members, ["inactive", "suspended"])

    assert ranked == ["inactive", "suspended"]


# --- Top 10 Attendance Streaks ----------------------------------------------
# test_attendance_streak.py covers the week walk itself.

TODAY = date(2026, 3, 29)


def test_streaks_rank_longest_first_then_by_name() -> None:
    members = [_member("bo"), _member("al"), _member("cy")]
    attended = {"bo": THURSDAYS[:2], "al": THURSDAYS[2:], "cy": THURSDAYS[1:]}

    rows = figures.attendance_streaks(
        _held(*THURSDAYS), attended, members, ["active"], TODAY
    )

    assert rows == [
        AttendanceStreakRead(
            member_id="cy", display_name="Cy Sato", weeks=3, running=True
        ),
        AttendanceStreakRead(
            member_id="al", display_name="Al Sato", weeks=2, running=True
        ),
        AttendanceStreakRead(
            member_id="bo", display_name="Bo Sato", weeks=2, running=False
        ),
    ]


def _streaks(members, attended, statuses=("active",)) -> list[tuple[str, int]]:
    rows = figures.attendance_streaks(
        _held(*THURSDAYS), attended, members, statuses, TODAY
    )
    return [(r.member_id, r.weeks) for r in rows]


def test_attendance_before_joining_counts_toward_a_streak() -> None:
    member = _member(join_date=THURSDAYS[2])

    assert _streaks([member], {"m": THURSDAYS}) == [("m", 4)]


def test_a_member_with_no_streak_is_not_ranked() -> None:
    assert _streaks([_member("a"), _member("b")], {"b": []}) == []


def test_only_the_10_longest_streaks_are_ranked() -> None:
    members = [_member(f"m{i:02}") for i in range(12)]

    ranked = _streaks(members, {m.id: THURSDAYS for m in members})

    assert ranked == [(f"m{i:02}", 4) for i in range(10)]


def test_only_the_chosen_statuses_have_their_streak_ranked() -> None:
    members = [_member(s, status=s) for s in ("active", "inactive", "suspended")]
    attended = {m.id: THURSDAYS for m in members}

    ranked = _streaks(members, attended, ["inactive", "suspended"])

    assert ranked == [("inactive", 4), ("suspended", 4)]


# --- Absent Members ---------------------------------------------------------


@pytest.mark.parametrize(
    ("join_date", "attended", "expected"),
    [
        pytest.param(date(2025, 1, 1), [date(2026, 3, 15)], None, id="14-days-ago"),
        pytest.param(
            date(2025, 1, 1),
            [date(2026, 3, 14), date(2026, 3, 1)],
            ("2026-03-14", 15),
            id="15-days-ago",
        ),
        pytest.param(date(2026, 3, 15), [], None, id="joined-14-days-ago"),
        pytest.param(date(2026, 3, 14), [], (None, 15), id="joined-15-days-ago"),
        pytest.param(
            date(2026, 3, 28),
            [date(2026, 3, 1)],
            ("2026-03-01", 28),
            id="last-attended-before-joining",
        ),
    ],
)
def test_absent_members(join_date, attended, expected) -> None:
    member = _member(join_date=join_date)

    rows = figures.absent_members({"m": attended}, [member], ["active"], TODAY)

    assert rows == (
        []
        if expected is None
        else [
            AbsentMemberRead(
                member_id="m",
                display_name="M Sato",
                email="m@dojo.test",
                last_attended=expected[0],
                days_absent=expected[1],
            )
        ]
    )


def test_the_longest_absent_come_first_then_by_surname_and_first_name() -> None:
    day = date(2026, 1, 1)
    members = [
        # Shown by display name, but still ordered by surname.
        _member("d", surname="Ueda", display_name="Aa"),
        _member("c", first_name="Bo"),
        _member("b", first_name="Al"),
        _member("a", join_date=date(2025, 12, 31)),
    ]

    rows = figures.absent_members(
        {"b": [day], "c": [day], "d": [day]}, members, ["active"], TODAY
    )

    assert [r.member_id for r in rows] == ["a", "b", "c", "d"]


def test_only_the_chosen_statuses_are_absent_members() -> None:
    members = [_member(s, status=s) for s in ("active", "inactive", "suspended")]

    rows = figures.absent_members({}, members, ["inactive", "suspended"], TODAY)

    assert [r.member_id for r in rows] == ["inactive", "suspended"]


# --- Grade distribution -----------------------------------------------------


@pytest.mark.parametrize(
    ("grades", "expected"),
    [
        pytest.param([], [], id="nobody"),
        pytest.param([None], [("MUKYUU", "Mukyū", 1)], id="no-promotion-is-mukyu"),
        pytest.param(
            [None, Grade.MUKYUU], [("MUKYUU", "Mukyū", 2)], id="confirmed-mukyu"
        ),
        pytest.param(
            [Grade.GOKYUU, Grade.GOKYUU],
            [
                ("MUKYUU", "Mukyū", 0),
                ("ROKKYUU", "Rokkyū (6-kyu)", 0),
                ("GOKYUU", "Gokyū (5-kyu)", 2),
            ],
            id="zeros-kept-up-to-the-highest-held",
        ),
    ],
)
def test_grade_distribution(grades, expected) -> None:
    members = [_member(f"m{i}", grade=g) for i, g in enumerate(grades)]

    rows = figures.grade_distribution(members, ["active"])

    assert rows == [
        GradeCountRead(grade=g, display_name=name, count=n) for g, name, n in expected
    ]


def test_only_the_chosen_statuses_are_in_the_grade_distribution() -> None:
    members = [
        _member("a", grade=Grade.SHODAN),
        _member("b", status="inactive"),
        _member("c", status="archived"),
    ]

    rows = figures.grade_distribution(members, ["inactive", "archived"])

    assert [(r.grade, r.count) for r in rows] == [("MUKYUU", 2)]


# --- Session and Member rows ------------------------------------------------


def test_headcount_splits_members_and_visitors_and_the_report_adds_them() -> None:
    held = [HeldSession("s", THURSDAYS[0], members=2, visitors=1)]

    assert figures.headcount(held) == [
        SessionHeadcountRead(session_id="s", date="2026-03-05", members=2, visitors=1)
    ]
    assert figures.attendance_report(held) == [
        SessionAttendanceRead(session_id="s", date="2026-03-05", headcount=3)
    ]


@pytest.mark.parametrize(
    ("grade", "short_name", "number"),
    [
        (None, None, None),
        (Grade.MUKYUU, "Mukyū", -7),
        (Grade.SHODAN, "Shodan", 1),
    ],
)
def test_the_members_report_names_and_numbers_the_grade(
    grade, short_name, number
) -> None:
    assert figures.members_report([_member(status="archived", grade=grade)]) == [
        MembersReportRow(
            member_id="m",
            display_name="M Sato",
            join_date="2025-01-01",
            current_grade=short_name,
            grade_number=number,
        )
    ]
