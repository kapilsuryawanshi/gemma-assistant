"""Which day is meant by 'tomorrow', 'last Friday', 'in 3 days' or 'December 28', worked out here because small
models get dates wrong. Also how a day is said.

    parse_due(text)     a day to come, as for a task: 'Friday' is the next one
    past_day(text)      a day that was, as for evidence: 'Friday' is the last one
    days_asked(text)    the days that a question about the past is about
    named_date(text)    only a day and a month: 'December 28', 'the 3rd of May 2027'

What belongs to one feature stays there and uses the tables from here: the times of files (filedates.py), days and
hours in the calendar (meetings.py), the period of a report (reports.py), and until when a goal runs (goals.py).
"""

import re
from datetime import date, timedelta

from phrases import AMOUNTS

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = "january february march april may june july august september october november december".split()

# Pieces of patterns. Whole names, or 'the 3 decisions' would be December 3.
WEEKDAY = "(" + "|".join(WEEKDAYS) + ")"
MONTH = "(" + "|".join(f"{m[:3]}(?:{m[3:]})?" if m not in ("may", "september") else m if m == "may" else "sep(?:t(?:ember)?)?" for m in MONTHS) + r")\b\.?"
_NTH = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(\d{4})\b)?"
MONTH_DAY = rf"\b{MONTH}\s+{_NTH}\b{_YEAR}"
DAY_MONTH = rf"\b{_NTH}\s+(?:of\s+)?{MONTH}{_YEAR}"
AMOUNT = r"(\d{1,3}|" + "|".join(sorted(AMOUNTS, key=len, reverse=True)) + ")"


# ================================================================ counting with days

def amount(word):
    """3 for '3', 'three' and 'a few'."""
    return int(word) if word.isdigit() else AMOUNTS[word]


def month_number(name):
    """12 for 'December' and 'dec'."""
    return next(n for n, m in enumerate(MONTHS, 1) if m.startswith(name.lower()[:3]))


def monday_of(day):
    return day - timedelta(days=day.weekday())


def next_weekday(name, today):
    """The next Friday to come; a week away if today is one."""
    return today + timedelta(days=(WEEKDAYS.index(name.lower()) - today.weekday()) % 7 or 7)


def last_weekday(name, today):
    """The last Friday before today."""
    return today - timedelta(days=(today.weekday() - WEEKDAYS.index(name.lower())) % 7 or 7)


def first_of_month(day, months_later=0):
    month = day.year * 12 + day.month - 1 + months_later
    return date(month // 12, month % 12 + 1, 1)


def end_of_month(day, months_later=0):
    return first_of_month(day, months_later + 1) - timedelta(days=1)


def add_months(day, n):
    """The same day n months later, or the last one of a month that's shorter."""
    return first_of_month(day, n).replace(day=min(day.day, end_of_month(day, n).day))


# ================================================================ understanding

def named_date(text, today, past=False):
    """The day in 'December 28' or 'the 28th of December 2027'. Without a year it's the next one to come, or with past
    the last one that was; today counts for both. None if there's no such day, or none is named."""
    text = text.lower()
    if m := re.search(MONTH_DAY, text):
        month, day, year = m.groups()
    elif m := re.search(DAY_MONTH, text):
        day, month, year = m.groups()
    else:
        return None
    # February 29 can be up to eight years away
    for y in [int(year)] if year else range(today.year, today.year + (-9 if past else 9), -1 if past else 1):
        try:
            found = date(y, month_number(month), int(day))
        except ValueError:
            continue
        if year or (found <= today if past else found >= today):
            return found
    return None


def _days_away(t, today):
    """'tomorrow', 'the day before yesterday', 'two days ago': the same day in a question, a task and a report."""
    if re.search(r"\bday after tomorrow\b", t):
        return today + timedelta(days=2)
    if re.search(r"\btomorrow\b", t):
        return today + timedelta(days=1)
    if re.search(r"\bday before yesterday\b", t):
        return today - timedelta(days=2)
    if re.search(r"\byesterday\b", t):
        return today - timedelta(days=1)
    if m := re.search(rf"\b{AMOUNT}\s+days?\s+ago\b", t):
        return today - timedelta(days=amount(m[1]))
    return None


def parse_due(text, today=None):
    """The day meant by 'tomorrow', 'Friday', 'next week', 'in 3 days', 'December 28' or '2026-12-28'. None if it
    isn't a day.

    A weekday is the next one to come. 'Next Friday' is the one in the following calendar week."""
    today = today or date.today()
    t = re.sub(r"[,.]", " ", text.lower())
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(?:(?:due|by|on|for|before|the|until)\s+)+", "", t)).strip()
    if m := re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})\b", t):
        try:
            return date(*map(int, m.groups()))
        except ValueError:
            return None
    if day := _days_away(t, today):
        return day
    if re.search(r"\b(?:today|tonight|this (?:morning|afternoon|evening)|end of (?:the )?day)\b", t):
        return today
    if m := re.search(rf"\b(?:in|within) {AMOUNT} (day|week|month)s?\b|\b{AMOUNT} (day|week|month)s? from (?:now|today)\b", t):
        n, unit = amount(m[1] or m[3]), m[2] or m[4]
        return add_months(today, n) if unit == "month" else today + timedelta(days=n * (7 if unit == "week" else 1))
    if m := re.search(rf"\b(next )?{WEEKDAY}\b", t):
        return monday_of(today) + timedelta(days=7 + WEEKDAYS.index(m[2])) if m[1] else next_weekday(m[2], today)
    if re.search(r"\bnext week\b", t):  # its Monday
        return monday_of(today) + timedelta(days=7)
    if re.search(r"\b(?:this week|end of (?:the )?week)\b", t):  # Friday, or Sunday once that's past
        return monday_of(today) + timedelta(days=4 if today.weekday() <= 4 else 6)
    if re.search(r"\bnext month\b", t):
        return first_of_month(today, 1)
    if re.search(r"\b(?:this month|end of (?:the )?month)\b", t):
        return end_of_month(today)
    return named_date(t, today)


def past_day(text, today):
    """The day something was done: 'yesterday', 'last Friday', 'December 3'. None if it isn't clear, or still to come."""
    t = text.lower()
    if m := re.search(rf"\b{WEEKDAY}\b", t):
        return last_weekday(m[1], today)
    if re.search(r"\blast week\b", t):
        return monday_of(today) - timedelta(days=3)  # its Friday
    if re.search(r"\blast (?:night|evening)\b", t):
        return today - timedelta(days=1)
    if re.search(r"\bthis (?:week|month)\b", t):
        return today
    day = named_date(t, today, past=True) or parse_due(t, today)
    return day if day and day <= today else None


# A question is about the past only if it has one of these: 'what did we talk about yesterday?',
# 'what was I working on last week?', 'remind me what we decided on Monday'.
_PAST_CUE = re.compile(r"\b(?:did|was|were|had|talk(?:ed)?|discuss(?:ed)?|worked|said|told|mentioned|"
                       r"happen(?:ed)?|decided|ago|last|yesterday|earlier|previous|lately|recently|"
                       r"recap|remember|recall|journal)\b", re.I)


def days_asked(text, today=None):
    """The days a question about the past asks about, as (first day, last day), or None.

    Understands: yesterday, N days ago, last week, this week, lately / recently / the past week,
    the other day / the last few days, a weekday ('on Monday' = the most recent one), a date
    ('December 20', '20th of Dec'), and today / this morning / earlier."""
    today, t = today or date.today(), text.lower()
    if not _PAST_CUE.search(t):
        return None
    if (day := _days_away(t, today)) and day < today:
        day = max(day, today - timedelta(days=60))  # it looks no further back than two months
        return day, day
    if re.search(r"\blast\s+week\b", t):
        return monday_of(today) - timedelta(days=7), monday_of(today) - timedelta(days=1)
    if re.search(r"\bthis\s+week\b", t):
        return monday_of(today), today
    if re.search(r"\b(?:lately|recently|past\s+week|last\s+(?:7|seven)\s+days)\b", t):
        return today - timedelta(days=7), today
    if re.search(r"\b(?:the\s+other\s+day|(?:past|last)\s+(?:few|couple of)\s+days)\b", t):
        return today - timedelta(days=4), today - timedelta(days=1)
    if m := re.search(rf"\b{WEEKDAY}\b", t):
        day = last_weekday(m[1], today)
        return day, day
    if re.search(MONTH_DAY, t) or re.search(DAY_MONTH, t):
        day = named_date(t, today, past=True)
        return (day, day) if day else None
    if re.search(r"\b(?:today|this\s+morning|this\s+afternoon|earlier)\b", t):
        return today, today
    return None


# ================================================================ saying it

def spoken_day(day, today=None):
    """'today', 'tomorrow', 'Friday', and 'Monday, January 4' when it's a week or more away."""
    today = today or date.today()
    days = (day - today).days
    if days in (-1, 0, 1):
        return ("yesterday", "today", "tomorrow")[days + 1]
    if 1 < days < 7:
        return f"{day:%A}"
    return f"{day:%A, %B} {day.day}" + (f", {day.year}" if day.year != today.year and abs(days) > 180 else "")


def on_day(day, today=None):
    """The day in a sentence: 'today', 'on Friday'."""
    said = spoken_day(day, today)
    return said if said in ("today", "tomorrow", "yesterday") else f"on {said}"
