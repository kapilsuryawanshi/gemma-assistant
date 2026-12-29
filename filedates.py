"""Which days a question about files means: 'changed today', 'from last week', 'since Monday', 'in the last two hours'.

The code works this out from your words, because a small model leaves the date out, or gets it wrong.
"""

import re
from datetime import datetime, time, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {
    "a": 1, "an": 1, "couple of": 2, "a couple of": 2, "few": 3, "a few": 3}
_N = r"(\d+|(?:a )?(?:couple of|few)|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")"
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"

NEW = re.compile(r"\b(?:creat\w+|new|added|made|arrived|saved|downloaded)\b", re.I)
CHANGED = re.compile(r"\b(?:modif\w+|chang\w+|edit\w+|updat\w+|touched|worked on)\b", re.I)
NEWEST = re.compile(r"\b(?:newest|latest|most recent(?:ly)?|last (?:changed|modified|edited|updated|created|added|files?|documents?|\d+ files?))\b", re.I)
# a month or a weekday may as well be part of a name, so it needs one of these in front
_AT = r"(?:(?:from|on|since|before|after|until|during|dated|of|for|in)\s+(?:the\s+)?(?:last\s+)?)"


def _number(word):
    return int(word) if word.isdigit() else _NUMBERS.get(word, 1)


def _month_start(year, month):
    return datetime(year + (month - 1) // 12, (month - 1) % 12 + 1, 1)


def _day(day):
    return datetime.combine(day, time())


def asked(text, now=None):
    """(from, until, how to say it) for the time in this sentence, or None if there's none."""
    now = now or datetime.now()
    t = " ".join(text.lower().replace("\u2019", "'").split())
    found = _span(t, now)
    if not found:
        return None
    start, end, said = found
    if re.search(r"\b(?:since|after)\b", t):
        return (start if "since" in t else end), now + timedelta(days=1), f"since {said.removeprefix('on ').removeprefix('in ')}"
    if re.search(r"\b(?:before|until|older than)\b", t):
        return datetime(1970, 1, 2), start, f"before {said.removeprefix('on ').removeprefix('in ')}"
    return start, end, said


def _span(t, now):
    today = _day(now.date())
    a_day = timedelta(days=1)
    if m := re.search(rf"\b(?:last|past|previous)\s+(?:{_N}\s+)?(minute|hour|day)s?\b(?<!last day)", t):
        n = _number(m[1] or "1")
        if m[2] != "day":
            return now - timedelta(**{m[2] + "s": n}), now + a_day, f"in the last {'' if n == 1 else f'{n} '}{m[2]}{'' if n == 1 else 's'}"
        return today - a_day * (n - 1 if n > 1 else 1), today + a_day, f"in the last {n} days"
    if m := re.search(rf"\b(?:last|past|previous)\s+{_N}\s+(week|month)s\b", t):
        n = _number(m[1])
        return today - a_day * (7 if m[2] == "week" else 30) * n, today + a_day, f"in the last {n} {m[2]}s"
    if m := re.search(rf"\b{_N}\s+(day|week|month)s?\s+ago\b", t):
        n = _number(m[1])
        if m[2] == "day":
            return today - a_day * n, today - a_day * (n - 1), f"{n} day{'' if n == 1 else 's'} ago"
        if m[2] == "week":
            start = today - a_day * (today.weekday() + 7 * n)
            return start, start + 7 * a_day, f"{n} week{'' if n == 1 else 's'} ago"
        start = _month_start(today.year, today.month - n)
        return start, _month_start(start.year, start.month + 1), f"in {start:%B %Y}"
    if re.search(r"\bday before yesterday\b", t):
        return today - 2 * a_day, today - a_day, "the day before yesterday"
    if re.search(r"\byesterday\b", t):
        return today - a_day, (today + a_day if re.search(r"\band today\b|\btoday and\b", t) else today), "yesterday" + (" and today" if re.search(r"\band today\b|\btoday and\b", t) else "")
    if re.search(r"\b(?:today|this (?:morning|afternoon|evening)|tonight)\b", t):
        return today, today + a_day, "today"
    if m := re.search(r"\b(last|past|previous|this)\s+(week|month|year)\b", t):
        this = {"week": today - a_day * today.weekday(), "month": today.replace(day=1), "year": today.replace(month=1, day=1)}[m[2]]
        if m[1] == "this":
            return this, today + a_day, f"this {m[2]}"
        if m[1] == "past":
            return today - a_day * {"week": 7, "month": 30, "year": 365}[m[2]], today + a_day, f"in the past {m[2]}"
        before = {"week": this - 7 * a_day, "month": _month_start(this.year, this.month - 1), "year": this.replace(year=this.year - 1)}[m[2]]
        return before, this, f"last {m[2]}"
    if re.search(r"\b(?:recently|lately|recent)\b", t):
        return today - 7 * a_day, today + a_day, "in the past week"
    if m := re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", t):
        try:
            day = datetime(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
        return day, day + a_day, f"on {day:%B} {day.day}, {day.year}"
    named = bool(NEW.search(t) or CHANGED.search(t))
    if m := re.search(rf"\b({'|'.join(WEEKDAYS)})\b(?! folder)", t):
        if named or re.search(rf"\b{_AT}{m[1]}\b", t):
            day = today - a_day * ((today.weekday() - WEEKDAYS.index(m[1])) % 7 or 7)
            return day, day + a_day, f"on {m[1].capitalize()}"
    day_first = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b(?:,?\s+(20\d\d))?(?! folder)", t)
    month_first = re.search(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!\d)(?:,?\s+(20\d\d))?(?! folder)", t)
    if (m := day_first or month_first) and (named or re.search(rf"\b{_AT}{re.escape(m[0])}", t)):
        number, month = (m[1], m[2]) if day_first else (m[2], m[1])
        try:
            day = datetime(int(m[3] or today.year), MONTHS.index(month[:3]) + 1, int(number))
        except ValueError:
            return None
        if day > today and not m[3]:
            day = day.replace(year=day.year - 1) if (day.month, day.day) != (2, 29) else day
        return day, day + a_day, f"on {day:%B} {day.day}" + (f", {day.year}" if day.year != today.year else "")
    if (m := re.search(rf"\b{_MONTH}\b(?:\s+(20\d\d))?(?! folder)", t)) and (named or re.search(rf"\b{_AT}{re.escape(m[0])}", t)) \
            and not (m[1] == "may" and not re.search(r"\b(?:in|since|before|during|from|of|last) may\b", t)):
        month = MONTHS.index(m[1][:3]) + 1
        start = datetime(int(m[2] or today.year - (month > today.month)), month, 1)
        return start, _month_start(start.year, month + 1), f"in {start:%B %Y}"
    if named and (m := re.search(r"\b(?:in|since|before|after|during) (20\d\d)\b(?! folder)", t)):
        return datetime(int(m[1]), 1, 1), datetime(int(m[1]) + 1, 1, 1), f"in {m[1]}"
    return None


# What a sentence about a time says besides the time, for telling whether it names a subject too
FILLER = frozenset("""today yesterday morning afternoon evening tonight week weeks month months year years day days hour hours minute minutes last past
    previous this since before after until during recent recently lately latest newest ago now created create creation made make new added add modified modify modification
    changed change changes changing edited edit updated update updates touched worked dated date saved instead only also just got get been were was did show list see tell give
    most couple few and""".split()) | set(WEEKDAYS) | set(_NUMBERS)
