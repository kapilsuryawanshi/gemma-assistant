"""Working out dates: which days a question is about, and how long ago a note was made."""

from datetime import date, datetime

import pytest

from journal import journal_window
from memory import split_fact
from wording import ago, part_of_day

TODAY = date(2026, 12, 23)  # a Wednesday


def day(month, number, year=2026):
    """A window of one day."""
    return date(year, month, number), date(year, month, number)


@pytest.mark.parametrize("text, expected", [
    ("What did we talk about yesterday?", day(12, 22)),
    ("What did I say 3 days ago?", day(12, 20)),
    ("What did I say a day ago?", day(12, 22)),
    ("What did we discuss two days ago?", day(12, 21)),
    ("What did we discuss a couple of days ago?", day(12, 21)),
    ("What did we discuss a few days ago?", day(12, 20)),
    ("What did we talk about today?", day(12, 23)),
    ("What did I say this morning?", day(12, 23)),
    ("What did I tell you earlier?", day(12, 23)),
])
def test_single_days(text, expected):
    assert journal_window(text, TODAY) == expected


def test_days_ago_stops_at_sixty():
    assert journal_window("What did I say 400 days ago?", TODAY) == day(10, 24)


@pytest.mark.parametrize("text, first, last", [
    ("What was I working on last week?", date(2026, 12, 14), date(2026, 12, 20)),
    ("What did we decide this week?", date(2026, 12, 21), TODAY),
    ("What have we talked about lately?", date(2026, 12, 16), TODAY),
    ("What did I say in the last 7 days?", date(2026, 12, 16), TODAY),
    ("What did I say the other day?", date(2026, 12, 19), date(2026, 12, 22)),
    ("What did I say in the last few days?", date(2026, 12, 19), date(2026, 12, 22)),
])
def test_ranges(text, first, last):
    assert journal_window(text, TODAY) == (first, last)


@pytest.mark.parametrize("text, expected", [
    ("Remind me what we decided on Monday", day(12, 21)),
    ("What did we talk about on Thursday?", day(12, 17)),
    # today is a Wednesday, so "on Wednesday" means the one a week back
    ("What did we talk about on Wednesday?", day(12, 16)),
])
def test_weekdays_mean_the_most_recent_one(text, expected):
    assert journal_window(text, TODAY) == expected


@pytest.mark.parametrize("text, expected", [
    ("What did I say on December 20?", day(12, 20)),
    ("What did I say on December 20th?", day(12, 20)),
    ("What did I say on Dec. 3?", day(12, 3)),
    ("What did I say on the 20th of Dec?", day(12, 20)),
    ("What did I say on December 23?", day(12, 23)),
    ("What did I say on December 24?", day(12, 24, 2025)),  # still to come this year: last year's
])
def test_calendar_dates(text, expected):
    assert journal_window(text, TODAY) == expected


def test_a_date_that_does_not_exist_gives_nothing():
    assert journal_window("What did I say on November 31?", TODAY) is None


def test_yesterday_crosses_the_new_year():
    assert journal_window("What did I say yesterday?", date(2027, 1, 1)) == day(12, 31)


@pytest.mark.parametrize("text", [
    "What's the weather like today?",       # nothing about the past
    "Let's meet on Monday",
    "What did you mean?",                   # about the past, but no day
])
def test_other_questions_have_no_window(text):
    assert journal_window(text, TODAY) is None


# Known bugs, found while writing these tests. Each one says what should happen; strict means the
# test run fails once the bug is fixed, as a reminder to move the case up to the tests above.
@pytest.mark.parametrize("text, today, expected", [
    pytest.param("What did we talk about the day before yesterday?", TODAY, day(12, 21),
                 id="day-before-yesterday-read-as-yesterday"),
    pytest.param("What were the 3 decisions we talked about?", TODAY, None,
                 id="3-decisions-read-as-december-3"),
    pytest.param("What did I say on December 20, 2024?", TODAY, day(12, 20, 2024),
                 id="year-is-ignored"),
    pytest.param("What did I say on February 29?", date(2025, 1, 10), day(2, 29, 2024),
                 id="february-29-not-found-in-other-years"),
])
@pytest.mark.xfail(strict=True, raises=AssertionError, reason="known bug in journal_window")
def test_known_bugs(text, today, expected):
    assert journal_window(text, today) == expected


@pytest.mark.parametrize("stamp, expected", [
    ("2026-12-23 08:00", "earlier today"),
    ("2026-12-22 23:59", "yesterday"),      # calendar days, not 24-hour periods
    ("2026-12-20", "3 days ago"),
    ("2025-12-23 10:00", "365 days ago"),
    ("", "recently"),
    ("not a date", "recently"),
    (None, "recently"),
])
def test_ago(stamp, expected):
    assert ago(stamp, now=datetime(2026, 12, 23, 0, 30)) == expected


@pytest.mark.parametrize("hour, expected", [
    (0, "night"), (4, "night"), (5, "morning"), (11, "morning"), (12, "afternoon"),
    (16, "afternoon"), (17, "evening"), (21, "evening"), (22, "night"),
])
def test_part_of_day(hour, expected):
    assert part_of_day(datetime(2026, 12, 23, hour, 59)) == expected


@pytest.mark.parametrize("line, expected", [
    ("[2026-12-23 01:02] Has a sister.", ("2026-12-23 01:02", "Has a sister.")),
    ("[2026-12-23] Has a sister.", ("2026-12-23", "Has a sister.")),
    ("Has a sister.", ("", "Has a sister.")),
    ("[soon] Has a sister.", ("", "[soon] Has a sister.")),
])
def test_split_fact_reads_the_date_of_a_note(line, expected):
    assert split_fact(line) == expected
