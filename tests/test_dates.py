"""Working out dates: which days a question is about, and how long ago a note was made."""

from datetime import date, datetime

import pytest

from dates import add_months, days_asked, parse_due, past_day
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
    assert days_asked(text, TODAY) == expected


def test_days_ago_stops_at_sixty():
    assert days_asked("What did I say 400 days ago?", TODAY) == day(10, 24)


@pytest.mark.parametrize("text, first, last", [
    ("What was I working on last week?", date(2026, 12, 14), date(2026, 12, 20)),
    ("What did we decide this week?", date(2026, 12, 21), TODAY),
    ("What have we talked about lately?", date(2026, 12, 16), TODAY),
    ("What did I say in the last 7 days?", date(2026, 12, 16), TODAY),
    ("What did I say the other day?", date(2026, 12, 19), date(2026, 12, 22)),
    ("What did I say in the last few days?", date(2026, 12, 19), date(2026, 12, 22)),
])
def test_ranges(text, first, last):
    assert days_asked(text, TODAY) == (first, last)


@pytest.mark.parametrize("text, expected", [
    ("Remind me what we decided on Monday", day(12, 21)),
    ("What did we talk about on Thursday?", day(12, 17)),
    # today is a Wednesday, so "on Wednesday" means the one a week back
    ("What did we talk about on Wednesday?", day(12, 16)),
])
def test_weekdays_mean_the_most_recent_one(text, expected):
    assert days_asked(text, TODAY) == expected


@pytest.mark.parametrize("text, expected", [
    ("What did I say on December 20?", day(12, 20)),
    ("What did I say on December 20th?", day(12, 20)),
    ("What did I say on Dec. 3?", day(12, 3)),
    ("What did I say on the 20th of Dec?", day(12, 20)),
    ("What did I say on December 23?", day(12, 23)),
    ("What did I say on December 24?", day(12, 24, 2025)),  # still to come this year: last year's
])
def test_calendar_dates(text, expected):
    assert days_asked(text, TODAY) == expected


def test_a_date_that_does_not_exist_gives_nothing():
    assert days_asked("What did I say on November 31?", TODAY) is None


def test_yesterday_crosses_the_new_year():
    assert days_asked("What did I say yesterday?", date(2027, 1, 1)) == day(12, 31)


@pytest.mark.parametrize("text", [
    "What's the weather like today?",       # nothing about the past
    "Let's meet on Monday",
    "What did you mean?",                   # about the past, but no day
])
def test_other_questions_have_no_window(text):
    assert days_asked(text, TODAY) is None


@pytest.mark.parametrize("text, today, expected", [
    ("What did we talk about the day before yesterday?", TODAY, day(12, 21)),
    ("What were the 3 decisions we talked about?", TODAY, None),  # not December 3
    ("What did I say on December 20, 2024?", TODAY, day(12, 20, 2024)),
    ("What did I say on February 29?", date(2025, 1, 10), day(2, 29, 2024)),
])
def test_what_used_to_go_wrong(text, today, expected):
    assert days_asked(text, today) == expected


@pytest.mark.parametrize("text, expected", [
    ("the day before yesterday", date(2026, 12, 21)),
    ("two days ago", date(2026, 12, 21)),
    ("this week", TODAY),                  # used to be a day in the year before
    ("this month", TODAY),
    ("last Friday", date(2026, 12, 18)),
    ("Wednesday", date(2026, 12, 16)),
    ("last week", date(2026, 12, 18)),
    ("December 24", date(2025, 12, 24)),
    ("tomorrow", None),
    ("in 3 days", None),
    ("next week", None),
])
def test_a_day_that_was(text, expected):
    assert past_day(text, TODAY) == expected


@pytest.mark.parametrize("text, expected", [
    ("February 29", date(2028, 2, 29)),
    ("the 28th of December", date(2026, 12, 28)),
    ("Sept. 5", date(2027, 9, 5)),
    ("December 20, 2024", date(2024, 12, 20)),
    ("the 3 decisions", None),
    ("marketing 5", None),
    ("in a couple of months", date(2027, 2, 23)),
])
def test_a_day_to_come(text, expected):
    assert parse_due(text, TODAY) == expected


def test_months_of_different_lengths():
    assert add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert add_months(date(2026, 12, 31), 2) == date(2027, 2, 28)
    assert add_months(date(2027, 3, 15), -3) == date(2026, 12, 15)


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
