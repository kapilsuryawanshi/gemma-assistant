"""Which past days a question is about: "what did we talk about yesterday?", "what was I working on last
week?". The journal files themselves are read and written by home.py.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import re
from datetime import datetime, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# A question is about the past only if it has one of these: 'what did we talk about yesterday?',
# 'what was I working on last week?', 'remind me what we decided on Monday'.
PAST_CUE = re.compile(r"\b(?:did|was|were|had|talk(?:ed)?|discuss(?:ed)?|worked|said|told|mentioned|"
                      r"happen(?:ed)?|decided|ago|last|yesterday|earlier|previous|lately|recently|"
                      r"recap|remember|recall|journal)\b", re.I)
COUNT_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
               "seven": 7, "a couple of": 2, "couple of": 2, "a few": 3, "few": 3}


def journal_window(text, today=None):
    """The days a question about the past asks about, as (first day, last day), or None.

    Understands: yesterday, N days ago, last week, this week, lately / recently / the past week,
    the other day / the last few days, a weekday ('on Monday' = the most recent one), a date
    ('December 20', '20th of Dec'), and today / this morning / earlier."""
    today = today or datetime.now().date()
    t = text.lower()
    if not PAST_CUE.search(t):
        return None
    if re.search(r"\byesterday\b", t):
        d = today - timedelta(days=1)
        return d, d
    m = re.search(r"\b(\d+|an?|one|two|three|four|five|six|seven|a couple of|couple of|a few|few)\s+days?\s+ago\b", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else COUNT_WORDS.get(m.group(1), 1)
        d = today - timedelta(days=min(n, 60))
        return d, d
    if re.search(r"\blast\s+week\b", t):
        start = today - timedelta(days=today.weekday() + 7)
        return start, start + timedelta(days=6)
    if re.search(r"\bthis\s+week\b", t):
        return today - timedelta(days=today.weekday()), today
    if re.search(r"\b(?:lately|recently|past\s+week|last\s+(?:7|seven)\s+days)\b", t):
        return today - timedelta(days=7), today
    if re.search(r"\b(?:the\s+other\s+day|(?:past|last)\s+(?:few|couple of)\s+days)\b", t):
        return today - timedelta(days=4), today - timedelta(days=1)
    m = re.search(r"\b(" + "|".join(WEEKDAYS) + r")\b", t)
    if m:
        back = (today.weekday() - WEEKDAYS.index(m.group(1))) % 7 or 7
        d = today - timedelta(days=back)
        return d, d
    months = "|".join(MONTHS)
    m = (re.search(rf"\b({months})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t) or
         re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({months})[a-z]*\b", t))
    if m:
        a, b = m.groups()
        mon, day = (a, b) if not a.isdigit() else (b, a)
        try:
            d = today.replace(month=MONTHS.index(mon[:3]) + 1, day=int(day))
            if d > today:
                d = d.replace(year=d.year - 1)
            return d, d
        except ValueError:
            return None
    if re.search(r"\b(?:today|this\s+morning|this\s+afternoon|earlier)\b", t):
        return today, today
    return None
