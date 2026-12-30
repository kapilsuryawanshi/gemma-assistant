"""Scheduled jobs ("routines"): something the assistant does regularly on its own, such as going through
the open tasks every weekday at 9, or asking every evening how the day went. Kept in routines.json.

The model works out from what you say what to do and when. The code here does the rest: it reads the
schedule (small models get dates wrong), refuses what the assistant has no way of doing, and says back
what was really set up. At run time the code also collects the facts, and the model only words them.

A routine can also use a skill (skills.py): 'draft my status report every Friday at 3'.

A routine reads and speaks, and never changes anything by itself. If something should change, it asks,
and your "yes" goes to the function that does it.

Nothing in here needs the microphone, the voice, the model or assistant.py, which decides when it's a
good moment to speak (Assistant._queue_routine) and runs the routine (Assistant._run_routine).
"""

import json
import os
import re
import shutil
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from tasks import PRIORITIES, parse_due, spoken_day
from toolbox import Tool

SHORTEST_GAP = 15      # minutes; anything more often would be nagging, and keep the model busy
MOST_ROUTINES = 20
MOST_TIMES = 6         # times a day, when they're listed one by one
SAID_KEPT = 5          # what a routine said the last few times, so that it doesn't repeat itself
RETRY_AFTER = timedelta(minutes=5)   # when the model didn't answer
TRIES = 3
ANSWER_WITHIN = timedelta(minutes=3)  # how long a question about a routine stays open
STAMP = "%Y-%m-%d %H:%M"

_REMIND_ME = re.compile(r"\bremind me\b", re.I)

SOURCES = {  # what a routine can look at, and how that's said
    "tasks": "your tasks", "reminders": "your reminders", "journal": "our recent conversations",
    "memory": "what I remember about you", "calendar": "your calendar"}  # (the calendar only if it can read that)
_OUTSIDE = {  # what it would need for some jobs, but doesn't have
    "internet": "look things up on the internet", "email_or_messages": "read your email or messages",
    "calendar": "see your calendar", "files_or_apps": "look into files or other apps",
    "devices": "control or read other devices"}

# ================================================================ schedules
#
# {"kind": "every", "minutes": 120, "days": [0..6], "from": "09:00", "to": "17:00"}   (from, to: or None)
# {"kind": "days", "days": [0, 4], "times": ["09:00"]}                                 (0 = Monday)
# {"kind": "gap", "days": 14, "start": "2026-12-25", "times": ["17:00"]}                every 14 days
# {"kind": "month", "day": 1, "times": ["09:00"]}                                      31 = the last day
# {"kind": "month", "nth": 1, "weekday": 0, "times": ["09:00"]}                        -1 = the last one

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_NUMBERS = {w: n for n, w in enumerate("""zero one two three four five six seven eight nine ten eleven twelve thirteen
    fourteen fifteen sixteen seventeen eighteen nineteen twenty""".split())}
_NUMBERS.update({"thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50, "sixty": 60, "ninety": 90})
_NTH = {"first": 1, "second": 2, "third": 3, "fourth": 4, "last": -1}
_DAY_NAME = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_PARTS = {"morning": "09:00", "noon": "12:00",
          "afternoon": "14:00", "evening": "18:00", "night": "21:00", "midnight": "00:00"}
# Says that something happens again and again. "Friday at 5" alone could just as well be once.
REPEATS = re.compile(
    r"\b(?:every|each)\s+(?:other\s+|single\s+|few\s+|couple of\s+|\d+(?:st|nd|rd|th)?\s+|\w+\s+and\s+a\s+half\s+|"
    r"[a-z]+(?:-[a-z]+)?\s+)?(?:half[- ]?hour|minute|min|hour|hr|day|week|month|morning|afternoon|evening|night|noon|"
    r"midnight|work|" + _DAY_NAME + r")|\bevery(?:day| \d)|\b(?:hourly|daily|nightly|weekly|biweekly|fortnightly|monthly)\b|"
    r"\b(?:weekdays|week ?nights|weekends|mornings|afternoons|evenings|nights|" + _DAY_NAME + r"s)\b|"
    r"\b(?:once|twice|\w+ times) (?:a|an|every|each|per) (?:hour|day|week|month)\b|"
    r"\b" + _DAY_NAME + r" (?:to|through|thru) " + _DAY_NAME + r"\b", re.I)
_START = re.compile(r",?\s*\b(?:starting|beginning|start|as of)(?: (?:from|on))?\s+((?:today|tomorrow|(?:the )?day after tomorrow|"
                    r"next week|next month|(?:next |this |on )?" + _DAY_NAME + r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|"
                    r"nov|dec)[a-z]* \d{1,2}(?:st|nd|rd|th)?))\b", re.I)
_END = re.compile(r"\b(?:until|till|through|up to) (?:the end|next|tomorrow|christmas|" + _DAY_NAME + r"|(?:jan|feb|mar|apr|may|jun|"
                  r"jul|aug|sep|oct|nov|dec)[a-z]*\b)|\bfor (?:the )?(?:next |coming )?(?:\w+ )?(?:days?|weeks?|months?)\b", re.I)


class BadSchedule(ValueError):
    """The schedule was understood, but it can't be done. The text says why."""


def _clean(text):
    t = text.lower().replace("\u2019", "'").replace("o'clock", "")
    t = re.sub(r"\b([ap])\.?\s?m\b\.?", r"\1m", t)
    t = re.sub(r"\b(?:lunch|lunch ?time|midday)\b", "noon", t)
    t = re.sub(r"\bweek ?nights?\b", "weekdays night", t)
    t = re.sub(r"\bhalf past (\w+)", lambda m: f"{_NUMBERS.get(m[1], m[1])}:30", t)
    t = re.sub(r"\bquarter past (\w+)", lambda m: f"{_NUMBERS.get(m[1], m[1])}:15", t)
    t = re.sub(r"\bquarter to (\w+)", lambda m: f"{(int(_NUMBERS.get(m[1], m[1])) - 2) % 12 + 1}:45"
               if str(_NUMBERS.get(m[1], m[1])).isdigit() else m[0], t)
    t = re.sub(r"\b(" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")\b(?!-)", lambda m: str(_NUMBERS[m[1]]), t)
    t = re.sub(r"\b(\d{1,2}) (15|30|45)(?=\s?(?:am|pm)\b)", r"\1:\2", t)  # "nine thirty am"
    return re.sub(r"\s+", " ", t).strip()


def _clock(hour, minute, half, part):
    """'HH:MM', guessing the half of the day when it wasn't said. None if there's no such time."""
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    elif 1 <= hour <= 12 and part != "morning":
        if part in ("afternoon", "evening", "night"):
            hour = 0 if part == "night" and hour == 12 else hour % 12 + 12
        elif hour < 7:
            hour += 12  # 'every day at 5' is seldom 5 in the morning
    return f"{hour:02}:{minute:02}" if hour < 24 and minute < 60 else None


def _read_times(t, part):
    """The times of day in the text, and the text without them."""
    one = r"(\d{1,2})(?::(\d\d))?\s?(am|pm)?(?![\d:])"
    found = []

    def take(m):
        found.append((int(m[1]), int(m[2] or 0), m[3]))
        return " , "

    # a bare number is a time only after 'at' or after another time
    rest = re.sub(r"\b(?:(?:at|around|about|by|from)\s+)?(\d{1,2})(?::(\d\d))?\s?(am|pm)\b", take, t)
    rest = re.sub(r"\b(?:(?:at|around|about|by|from)\s+)?(\d{1,2}):(\d\d)()(?!\d)", take, rest)
    rest = re.sub(rf"\b(?:at|around|by)\s+{one}(?!\s*(?:minute|hour|day|week|month))", take, rest)
    if found:
        while True:
            more = re.sub(rf"(?<=,)\s*(?:,|and|or|&)+\s*(?:at\s+)?{one}(?!\s*(?:minute|hour|day|week|month))", take, rest)
            if more == rest:
                break
            rest = more
    bare = re.search(r"\b(noon|midnight)\b", rest)
    times = [_clock(h, m, half, part) for h, m, half in found] + ([_PARTS[bare[1]]] if bare else [])
    if None in times:
        raise BadSchedule("That isn't a time of day I know.")
    if len(found) > 1 and not found[0][2] and found[-1][2]:  # '9 and 11 am'
        half = found[-1][2]
        times = [_clock(h, m, k or half, part) if h <= 12 else _clock(h, m, k, part) for h, m, k in found]
    return sorted(set(filter(None, times))), rest


def parse_schedule(text, now=None, repeats=None):
    """(schedule, was a time of day said?), or None if this isn't a repeating schedule.
    repeats: it's already known to repeat, so 'Friday at 5' is every Friday."""
    now = now or datetime.now()
    text = _START.sub(" ", text)  # see _start_of
    t = _clean(text)
    if not (repeats or REPEATS.search(t)):
        return None
    part = next((p for p in ("morning", "afternoon", "evening", "night") if re.search(rf"\b{p}s?\b|\b{p}ly\b", t)), None)

    if _END.search(re.sub(rf"\b{_DAY_NAME} (?:until|till|through) {_DAY_NAME}\b", " ", t)):
        raise BadSchedule("I can't end a routine on a given day by myself. Give me the schedule without the end, "
                          "and tell me to stop it when it's over.")

    # ---- every so many minutes or hours
    minutes = None
    if m := re.search(r"\b(?:every|each) (?:(\d+(?:\.\d+)?|other|couple of|few|half an?|half) ?-?)?"
                      r"(minute|min|hour|hr)s?\b(?: and (?:a half|(\d+) minutes))?|\bhourly\b|\b(?:once )?(?:an|per) hour\b", t):
        n = {None: 1, "other": 2, "couple of": 2, "few": 3, "half a": .5, "half an": .5, "half": .5}.get(m[1])
        n = float(m[1]) if n is None else n
        minutes = round(n * (1 if (m[2] or "hour").startswith("min") else 60))
        if m[0].endswith("and a half"):
            minutes += 30
        minutes += int(m[3] or 0)
        t = t.replace(m[0], " ")
        if minutes < SHORTEST_GAP:
            raise BadSchedule(f"The most often I can do something is every {SHORTEST_GAP} minutes.")
        if minutes > 12 * 60:
            raise BadSchedule("For something that rare, please give me a time of day, like every day at 9.")

    # ---- which days
    t = re.sub(r"\b(?:week ?days?|(?:work|business) ?days?|working days?)\b", " weekdays ", t)
    days, off = None, set()
    if m := re.search(rf"\b(?:except|but not|excluding|apart from)\b(.*)", t):
        off = {i for i, d in enumerate(_WEEKDAYS) if d in m[1]} | ({5, 6} if "weekend" in m[1] else set())
        t = re.sub(r"\b(?:except|but not|excluding|apart from)\b(?:\s*(?:on|the|for|and|,|weekends?|" + _DAY_NAME + r"s?))+", " ", t)
        if not off:
            raise BadSchedule("I didn't understand which days to leave out.")
    if m := re.search(rf"\b({_DAY_NAME})s? (?:to|through|thru|until|till) ({_DAY_NAME})s?\b", t):
        a, b = _WEEKDAYS.index(m[1]), _WEEKDAYS.index(m[2])
        days = {(a + i) % 7 for i in range((b - a) % 7 + 1)}
    elif named := {i for i, d in enumerate(_WEEKDAYS) if re.search(rf"\b{d}s?\b", t)}:
        days = named
    elif "weekdays" in t:
        days = {0, 1, 2, 3, 4}
    elif "weekend" in t:
        days = {5, 6}
    elif re.search(r"\b(?:daily|nightly|(?:every|each) ?(?:single )?(?:day|morning|afternoon|evening|night|noon|midnight)|"
                   r"mornings|afternoons|evenings|nights|(?:a|per) day)\b", t) or minutes or off:
        days = set(range(7))
    if days is not None:
        days = sorted(days - off)

    if minutes:
        window = [None, None]
        if m := re.search(r"\b(?:between|from) (\d{1,2})(?::(\d\d))? ?(am|pm)? (?:and|to|until|till|-) (\d{1,2})(?::(\d\d))? ?(am|pm)?", t):
            window = [_clock(int(m[1]), int(m[2] or 0), m[3], None), _clock(int(m[4]), int(m[5] or 0), m[6], None)]
            if None in window or window[0] >= window[1]:
                raise BadSchedule("I didn't understand between which times. Try something like between 9 AM and 5 PM.")
        elif part:
            raise BadSchedule("For that, please tell me between which times, like every hour between 9 AM and noon.")
        elif re.search(r"\b\d", t):  # something about times that would otherwise be ignored
            raise BadSchedule("I didn't understand all of that. Try something like every 2 hours between 9 AM and 5 PM.")
        return {"kind": "every", "minutes": minutes, "days": days, "from": window[0], "to": window[1]}, True

    # ---- once in so many days, weeks or months
    gap = month = None
    if m := re.search(r"\b(?:every|each) (other|\d+|couple of|few) (day|week|month|" + _DAY_NAME + r")s?\b|"
                      r"\b(biweekly|fortnightly|every fortnight)\b", t):
        n = {"other": 2, "couple of": 2, "few": 3, None: 2}.get(m[1]) or int(m[1])
        unit = m[2] or "week"
        if n > 1 and unit == "month":
            raise BadSchedule("I can do something every month, but not every few months.")
        if n > 1:
            gap = n * (1 if unit == "day" else 7)
        if unit == "day":
            days = None if gap else list(range(7))
        t = t.replace(m[0], " ")
    if re.search(r"\bmonth(?:ly|s)?\b", t):
        if m := re.search(rf"\b(first|second|third|fourth|last|1st|2nd|3rd|4th) ({_DAY_NAME})\b", t):
            nth = _NTH.get(m[1]) or int(m[1][0])
            month = {"nth": nth, "weekday": _WEEKDAYS.index(m[2])}
            t = t.replace(m[0], " ")
        elif m := re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b|\b(first|last)(?: day)?\b|\bday (\d{1,2})\b", t):
            day = int(m[1] or m[3] or {"first": 1, "last": 31}[m[2]])
            if not 1 <= day <= 31:
                raise BadSchedule("There's no such day of the month.")
            month = {"day": day}
            t = t.replace(m[0], " ")
        elif days is not None:
            raise BadSchedule("I didn't understand which day of the month. Try something like the first Monday of every month.")
        else:
            month = {"day": 1}
    if re.search(r"\b(?:\d+ times|twice|thrice)\b", t):
        t = re.sub(r"\b(?:\d+ times|twice|thrice)\b", " ", t)
        several = True
    else:
        several = False

    times, _ = _read_times(t, part)
    said = bool(times) or bool(part)
    if several and len(times) < 2 and not (days and 1 < len(days) < 7):
        raise BadSchedule("Please tell me the exact times, like every day at 9 AM and 5 PM.")
    if len(times) > MOST_TIMES:
        raise BadSchedule(f"I can do at most {MOST_TIMES} set times a day. You could say every 2 hours instead.")
    times = times or [_PARTS[part] if part else "09:00"]

    if month:
        return {"kind": "month", **month, "times": times}, said
    if gap:
        start = now.date()
        if days and len(days) == 1:
            start += timedelta(days=(days[0] - start.weekday()) % 7)
        elif days:
            raise BadSchedule("I can do that on one day only, like every other Friday.")
        if start == now.date() and times[-1] <= f"{now:%H:%M}":
            start += timedelta(days=7 if days else 1)
        return {"kind": "gap", "days": gap, "start": start.isoformat(), "times": times}, said
    if days is None:
        if not re.search(r"\bweek(?:ly)?\b", t):
            return ({"kind": "days", "days": list(range(7)), "times": times}, said) if times and said and repeats else None
        days = [now.weekday() if times[0] > f"{now:%H:%M}" else (now.weekday() + 1) % 7]
    if not days:
        raise BadSchedule("That leaves no day to do it on.")
    return {"kind": "days", "days": days, "times": times}, said


def _start_of(text, now):
    """When to start counting: now, or just before the day in 'starting Monday'."""
    m = _START.search(text)
    day = parse_due(m[1], now.date()) if m else None
    return max(now, datetime.combine(day, datetime.min.time()) - timedelta(minutes=1)) if day else now


def _on(schedule, day):
    """Is this one of its days?"""
    kind = schedule["kind"]
    if kind == "gap":
        n = (day - date.fromisoformat(schedule["start"])).days
        return n >= 0 and n % schedule["days"] == 0
    if kind == "month":
        last = ((day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
        if "day" in schedule:
            return day.day == min(schedule["day"], last)
        if day.weekday() != schedule["weekday"]:
            return False
        return day.day + 7 > last if schedule["nth"] == -1 else (day.day - 1) // 7 + 1 == schedule["nth"]
    return day.weekday() in schedule["days"]


def _at(day, clock):
    return datetime.combine(day, datetime.strptime(clock, "%H:%M").time())


def next_run(schedule, after):
    """The first time it's due after the given moment."""
    if schedule["kind"] == "every":
        step = timedelta(minutes=schedule["minutes"])
        if not schedule["from"]:
            at = after.replace(second=0, microsecond=0) + step
            while not _on(schedule, at.date()):
                at = _at(at.date() + timedelta(days=1), "00:00")
            return at
    for n in range(0, 800):
        day = after.date() + timedelta(days=n)
        if not _on(schedule, day):
            continue
        if schedule["kind"] == "every":
            at, end = _at(day, schedule["from"]), _at(day, schedule["to"])
            while at <= after and at <= end:
                at += step
            if at <= end:
                return at
        for clock in schedule.get("times", ()):
            if (at := _at(day, clock)) > after:
                return at
    raise ValueError(f"never due: {schedule}")


def _spoken_clock(clock):
    if clock in ("12:00", "00:00"):
        return "noon" if clock == "12:00" else "midnight"
    h, m = map(int, clock.split(":"))
    return f"{h % 12 or 12}{f':{m:02}' if m else ''} {'AM' if h < 12 else 'PM'}"


def _join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _spoken_days(days):
    if len(days) == 7:
        return "every day"
    if days == [0, 1, 2, 3, 4]:
        return "every weekday"
    if days == [5, 6]:
        return "every Saturday and Sunday"
    if len(days) == 6:
        return f"every day except {_WEEKDAYS[(set(range(7)) - set(days)).pop()].capitalize()}"
    return "every " + _join(_WEEKDAYS[d].capitalize() for d in days)


def _ordinal(n):
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def spoken_schedule(s):
    """'every weekday at 9 AM', from the schedule itself, so that it's what will really happen."""
    if s["kind"] == "every":
        n = s["minutes"]
        said = "every hour" if n == 60 else f"every {n // 60} hours" if n % 60 == 0 else f"every {n} minutes"
        if len(s["days"]) < 7:
            said += ", " + _spoken_days(s["days"])
        return said + (f", between {_spoken_clock(s['from'])} and {_spoken_clock(s['to'])}" if s["from"] else "")
    at = " at " + _join(_spoken_clock(c) for c in s["times"])
    if s["kind"] == "days":
        return _spoken_days(s["days"]) + at
    if s["kind"] == "gap":
        n = s["days"]
        if n % 7:
            return (f"every {n} days" if n > 2 else "every other day") + at
        day = f"{date.fromisoformat(s['start']):%A}"
        return (f"every other {day}" if n == 14 else f"every {n // 7} weeks on {day}") + at
    if "day" in s:
        return f"on the {'last day' if s['day'] == 31 else _ordinal(s['day'])} of every month" + at
    nth = next(w for w, n in _NTH.items() if n == s["nth"])
    return f"on the {nth} {_WEEKDAYS[s['weekday']].capitalize()} of every month" + at


def _spoken_moment(at, now):
    return f"{spoken_day(at.date(), now.date())} at {_spoken_clock(f'{at:%H:%M}')}"


def _too_late(schedule, due, now):
    """Was the computer off, or were you away, for so long that running it now makes no sense?"""
    late = now - due
    if schedule["kind"] == "every":
        return late > timedelta(minutes=schedule["minutes"] / 2)
    if late < timedelta(hours=3) or due.date() == now.date():
        return False
    rare = schedule["kind"] == "month" or schedule["kind"] == "gap" and schedule["days"] >= 7 or \
        schedule["kind"] == "days" and len(schedule["days"]) == 1
    return not (rare and late < timedelta(days=3))  # Friday's weekly review can still be done on Monday


def is_reminder(routine):
    """'Remind me every day at 10 PM to take my vitamins': like other reminders, it's tied to its time,
    so it asks again sooner when you have no moment, and is never skipped."""
    return bool(routine.get("reminder") or re.match(r"\s*remind\b", routine["activity"], re.I))


# ================================================================ the list on disk

class RoutineStore:
    """routines.json: a list of {id, name, activity, uses, only_if, schedule, active, created, next, last, said, skill}."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()

    def load(self):
        with self.lock:
            try:
                items = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(items, list):
                    raise ValueError("not a list")
            except FileNotFoundError:
                return []
            except ValueError as e:
                # Keep what's there: the next change would otherwise overwrite it with a new list.
                kept = self.path.with_name(f"{self.path.stem}.unreadable-{datetime.now():%Y%m%d-%H%M%S}.json")
                shutil.move(self.path, kept)
                print(f"Couldn't read {self.path.name} ({e}). It's kept as {kept.name}.")
                return []
            return [r for r in items if self._usable(r)]

    @staticmethod
    def _usable(r):
        """Skips an entry broken by hand editing, instead of stopping all the others."""
        try:
            datetime.strptime(r["next"], STAMP)
            spoken_schedule(r["schedule"])
            next_run(r["schedule"], datetime.now())
            r.update({"active": True, "uses": [], "only_if": False, "last": None, "said": [], **r})
            return bool(r["id"] and r["name"] and r["activity"])
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, StopIteration):
            return False

    def save(self, items):
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)

    def get(self, id):
        return next((r for r in self.load() if r["id"] == id), None)

    def update(self, id, **values):
        with self.lock:
            items = self.load()
            for r in items:
                if r["id"] == id:
                    r.update(values)
                    self.save(items)
                    return r
        return None


# ================================================================ what goes into a run

def task_facts(items, today, since=None):
    """The tasks, sorted into groups and counted here, because a small model miscounts. A task is in
    the first group it fits, so none is mentioned twice."""
    def due(t):
        return date.fromisoformat(t["due"]) if t.get("due") else None

    def line(t):
        more = [f"project {t['project']}"] if t.get("project") else []
        if due(t):
            more.append(f"{'was due' if due(t) < today else 'due'} {spoken_day(due(t), today)}")
        if t["priority"] == "high":
            more.append("high priority")
        return t["title"] + (f" ({', '.join(more)})" if more else "")

    groups = [("Overdue", lambda t: due(t) and due(t) < today), ("Due today", lambda t: due(t) == today),
              ("Blocked", lambda t: t["status"] == "blocked"), ("In progress", lambda t: t["status"] == "in_progress"),
              ("High priority, not started", lambda t: t["priority"] == "high"),
              ("Due in the next 7 days", lambda t: due(t) and due(t) <= today + timedelta(days=7)),
              ("Other open tasks", lambda t: True)]
    left = sorted((t for t in items if t["status"] != "done"),
                  key=lambda t: (t.get("due") or "9999", PRIORITIES.index(t["priority"])))
    lines = [f"Open tasks: {len(left)}"]
    for name, fits in groups:
        hits = [t for t in left if fits(t)]
        left = [t for t in left if t not in hits]
        if hits or name in ("Overdue", "Due today", "Blocked"):
            more = f"; and {len(hits) - 8} more" if len(hits) > 8 else ""
            lines.append(f"{name}: {len(hits)}" + (f" - {'; '.join(line(t) for t in hits[:8])}{more}" if hits else ""))
    since = since or today - timedelta(days=1)
    done = [t["title"] for t in items if t["status"] == "done" and (t.get("done_on") or "") >= since.isoformat()]
    lines.append(f"Finished since {spoken_day(since, today)}: {len(done)}" + (f" - {'; '.join(done[-8:])}" if done else ""))
    return "\n".join(lines)


_WATCHED = {  # what 'tell me only if' can be about, where the code can tell for sure
    r"\boverdue\b": lambda t, today: t.get("due") and t["due"] < today, r"\bblocked\b": lambda t, today: t["status"] == "blocked",
    r"\bdue today\b": lambda t, today: t.get("due") == today, r"\b(?:high[- ]priority|urgent)\b": lambda t, today: t["priority"] == "high"}


def watched(routine, items, today):
    """For a routine that only speaks up when there's something: the tasks it's about. None when it
    takes the model to tell."""
    if not routine["only_if"] or routine.get("skill") or routine["uses"] != ["tasks"] or re.search(
            r"\b(?:soon|tomorrow|week|month|upcoming|late|stuck|waiting)\b", routine["activity"], re.I):
        return None
    tests = [test for words, test in _WATCHED.items() if re.search(words, routine["activity"], re.I)]
    return [t for t in items if t["status"] != "done" and any(test(t, today.isoformat()) for test in tests)] if tests else None


REPORT_SCHEMA = {"type": "object", "required": ["found", "worth_saying", "say"], "properties": {
    "found": {"type": "string"}, "worth_saying": {"type": "boolean"}, "say": {"type": "string"}}}


def report_messages(routine, facts, assistant_name, user, now, rules=()):
    """What the model is asked when a routine runs. facts: {source: text}, collected by the code."""
    system = (
        f"You are {assistant_name}, {user}'s personal voice assistant. {user} gave you a job that you do on a "
        f"schedule, and it's time to do it. What you write in 'say' is read aloud to {user}.\n"
        "- Speak to them directly as 'you', formally and to the point, in one to three short sentences. No jokes, lists or markdown.\n"
        "- Use only the facts below for anything about their life, work, tasks or plans. Never make up a task, "
        f"a name, a date or a number. You have no internet{', email or calendar' if 'calendar' not in facts else ' or email'}, and no news or weather.\n"
        "- Name tasks by their title: 'The invoice was due yesterday', never just 'you have two overdue tasks'. "
        "Leave out what the job doesn't ask about.\n"
        "- If there's a lot, name the two that matter most (overdue first, then due today, then high priority). "
        "Don't count or mention the rest.\n"
        "- Don't end with an offer like 'Is there anything else I can help with?'.\n"
        "- If the job is to ask or remind them of something, do just that.\n"
        "- You haven't changed anything and can't during this job. If something should change, ask one question "
        "about one change, like 'Shall I mark the report as done?'.\n"
        + (f"- How {user} asked you to behave: {' '.join(rules)}\n" if rules else "") +
        "Fill in 'found' first: the titles or facts that the job is about, copied from below, or 'nothing'. "
        "'worth_saying': " + (
            "the user only wants to hear about it when there is something. So it's false when you found nothing "
            "that the job asks about." if routine["only_if"] else "always true for this job, also when all is well."))
    parts = [f"Your job: {routine['activity']}", f"It is now {now:%A, %B %d, %Y, %I:%M %p}."]
    parts += [f"# {SOURCES[name].capitalize()}\n{text or '(nothing)'}".replace("Your ", "Their ").replace(
        "What I remember about you", "What you know about them").replace("Our recent", "Your recent")
        for name, text in facts.items()]
    if routine["said"]:
        parts.append("What you said the last times (say something new, not this again):\n" +
                     "\n".join(f"- {s}" for s in routine["said"]))
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(parts)}]


def tidy_report(text):
    """Without the 'Is there anything else?' that small models like to end with."""
    return re.sub(r"(?<=[.!?])\s+(?:is there|do you need|would you like|let me know if)[^.!?]*\b(?:anything|help|assist)\b"
                  r"[^.!?]*[.!?]$", "", text.strip(), flags=re.I)


# ================================================================ what the model can call

_ABOUT = re.compile(r"\broutines?\b|(?<!'s )(?<!sleep )(?<!sleeping )(?<!school )\bschedul\w*|\brecurring\b|\bregularly\b|\bperiodic\w*|\bfrom now on\b|\bmonitor\w*|"
                    r"\bkeep (?:an eye|track|tabs|watch)\b|\bwatch (?:over|out|for|my)\b|\bstop (?:asking|telling|checking)\b", re.I)
_CHORE = r"^\s*(?:(?:please|hey|okay|ok|so|and|can you|could you|would you)[\s,]+)*"
_LIST = re.compile(_CHORE + r"(?:(?:what are|list|show(?: me)?|read(?: out)?|tell me|what(?: are)?)\s+(?:all\s+)?(?:of\s+)?"
                   r"(?:my|your|the)\s+(?:scheduled (?:jobs?|tasks?|routines?)|routines?)|"
                   r"what (?:routines|scheduled (?:jobs|tasks|routines)) do (?:i|you|we) have)(?: please)?[\s.?!]*$", re.I)
# Jobs that need something it doesn't have, in case the model doesn't notice. Only when the assistant is
# to look itself: "ask me whether I answered my email" is fine.
_LOOK = r"\b(?:check|monitor|watch|track|read|scan|summari[sz]e|look (?:at|up|through|for)|search|find|fetch|get|give me|tell me|" \
        r"go through|clean up|tidy(?: up)?|organi[sz]e|update me on|brief me on|report)\b(?:\s+[\w']+){0,5}?\s+"
_NEEDS = [(re.compile(_LOOK + words, re.I), what) for words, what in (
    (r"(?:e-?mails?|inbox|slack|whatsapp|text messages)\b", "email_or_messages"), (r"calendar\b", "calendar"),
    (r"(?:news|headlines|weather|forecast|stocks?|share prices?|exchange rates?|crypto|bitcoin|traffic|scores|"
     r"websites?|web|internet|online)\b", "internet"),
    (r"(?:downloads|desktop|documents|files|folders?|github|pull requests|repo(?:sitory)?|disk space)\b", "files_or_apps"))]
_ASKS = re.compile(r"\b(?:ask|remind)(?:s|ing)? (?:me|them|the user|him|her|you|if|whether|about|to)\b", re.I)
_ONLY_IF = re.compile(r"\b(?:warn|alert|notify|tell) me (?:only )?(?:if|when)\b|\blet me know (?:only )?(?:if|when)\b|"
                      r"\bonly (?:if|when) there(?:'s| is| are)\b", re.I)
# 'I go running every morning' tells something about you, and asks for nothing.
_JUST_TELLING = re.compile(r"^\s*(?:(?:well|so|and|oh|yeah)[\s,]+)*(?:i|we|he|she|they|my \w+)\b(?!.*\b(?:you|your|me|us|remind\w*|routine|"
                           r"want|need|like|should|please)\b)[^,.;:!?]*[.!]?\s*$", re.I)
_YES = re.compile(r"^(?:(?:yes|yeah|yep|yup|sure|ok|okay|correct|right|exactly|please|go ahead|do|it|that|remove|delete|stop|"
                  r"cancel|the|routine|thanks|thank you)\b[\s,.!]*)+$", re.I)
_NO = re.compile(r"^(?:no|nope|nah|never ?mind|don't|do not|leave it|keep it|forget it)\b[\s,.!]*(?:thanks|thank you|leave it|"
                 r"keep it|do it|do that)?[\s,.!]*$", re.I)
_ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "last": -1}
_FILLER = frozenset("""a an the i my me you your it its this that one ones of in on at to for with and or is are be please
    routine routines schedule scheduled job jobs check every day do does stop start remove delete cancel pause resume run
    change now not no don't more any want need can could""".split())


def _words(text):
    words = (re.sub(r"'s$", "", w) for w in re.findall(r"[^\W_]+(?:'\w+)?", str(text).lower().replace("\u2019", "'")))
    return [w for w in words if w not in _FILLER and len(w) > 1]


def _similar(a, b):
    a, b = (re.sub(r"(?:ing|ed|es|s|e)$", "", w) if len(w) > 4 else w for w in (a, b))
    return a == b


def _true(value):
    return value is True or str(value).strip().lower() in ("true", "yes", "1")


def _listed(value):
    """An array argument; small models sometimes send one string instead."""
    if isinstance(value, str):
        value = re.split(r"[,\s]+", value)
    return [str(v).strip().lower() for v in value] if isinstance(value, list) else []


class Routines:
    """The routine commands, and what's due. run(id) starts one right away."""

    def __init__(self, path, run=None, calendar=False, skills=None):
        """calendar: can it read your calendar? skills: skills.Skills, so that a routine can use one."""
        self.skills = skills
        self.store = RoutineStore(path)
        self.sources = [s for s in SOURCES if calendar or s != "calendar"]
        self.outside = {k: v for k, v in _OUTSIDE.items() if not (calendar and k == "calendar")}
        self.run = run
        self.asked = ("", datetime.now(), [])  # what was said, when, and the routines the model's numbers refer to
        self.waiting = None                    # a question that's still open: (kind, details, until when)
        self.failures = {}                     # id: (tries, not before)
        self._today = []                       # (when, name, what was said)

    # ---- running (used by assistant.py)
    def due(self, now=None, quiet=False, only_reminders=False):
        """The routine to run now, or None. One that was missed for too long moves on to its next time.
        quiet: it's quiet hours. A routine with a set time runs anyway, because you chose that time.
        only_reminders: you were just called and had no moment, so only those may call you again."""
        now = now or datetime.now()
        ready = []
        for r in self.store.load():
            at = datetime.strptime(r["next"], STAMP)
            if not r["active"] or at > now:
                continue
            if not is_reminder(r) and _too_late(r["schedule"], at, now):
                self._move_on(r, now)
            elif only_reminders and not is_reminder(r):
                continue
            elif now >= self.failures.get(r["id"], (0, now))[1] and not (
                    quiet and r["schedule"]["kind"] == "every" and not r["schedule"]["from"]):
                ready.append((at, r["id"], r))
        return min(ready)[2] if ready else None

    def due_soon(self, now=None, minutes=10):
        """Is one due within the next minutes? Then a check-in can wait for it."""
        soon = (now or datetime.now()) + timedelta(minutes=minutes)
        return any(r["active"] and datetime.strptime(r["next"], STAMP) <= soon for r in self.store.load())

    def _move_on(self, r, now, **values):
        self.failures.pop(r["id"], None)
        return self.store.update(r["id"], next=next_run(r["schedule"], now).strftime(STAMP), **values)

    def finished(self, r, said, now=None, by_hand=False):
        """It ran. said: what it said, or None if there was nothing to say. Starting it by hand
        doesn't change when it's due next."""
        now = now or datetime.now()
        values = {"last": now.strftime(STAMP), "said": (r["said"] + [said])[-SAID_KEPT:] if said else r["said"]}
        if by_hand:
            self.store.update(r["id"], **values)
        else:
            self._move_on(r, now, **values)
        if said:
            self._today = [x for x in self._today if x[0].date() == now.date()] + [(now, r["name"], said)]

    def failed(self, r, now=None):
        """The model didn't answer. True if that's the last try for this time."""
        now = now or datetime.now()
        tries = self.failures.get(r["id"], (0, now))[0] + 1
        if tries >= TRIES:
            self._move_on(r, now)
            return True
        self.failures[r["id"]] = (tries, now + RETRY_AFTER)
        return False

    def spoken_today(self, now=None):
        """[(when, name, what was said)]: what routines already brought up today."""
        today = (now or datetime.now()).date()
        return [x for x in self._today if x[0].date() == today]

    # ---- which routine is meant
    def _numbered(self, number):
        listed = self.asked[2]
        try:
            n = int(number)
        except (TypeError, ValueError):
            n = 0
        return listed[n - 1] if 1 <= n <= len(listed) else None

    def _with(self, number, verb, act):
        """Does act(routine) on the one that's meant, or asks when that isn't clear."""
        r = self._numbered(number)
        listed = self.asked[2]
        if not listed:
            return "You don't have any routines yet."
        if r:
            return act(r)
        if len(listed) == 1 and str(number or "").strip() in ("", "0"):
            return act(listed[0])
        self._ask("which", (listed, act))
        return f"Which routine should I {verb}: {_join(x['name'] for x in listed)}?"

    def _ask(self, kind, details):
        self.waiting = (kind, details, self.asked[1] + ANSWER_WITHIN)

    def _still(self, r):
        return self.store.get(r["id"])

    # ---- the commands
    def create_routine(self, name="", activity="", when="", looks_at=None, needs=None, only_if_something=False):
        said, now, listed = self.asked
        activity = re.sub(r"\s+", " ", str(activity)).strip()
        if _JUST_TELLING.match(said):
            return None
        if not activity:
            return "What should I do in that routine?"
        uses = self._uses(activity, said, looks_at)
        skill = self.skills and self.skills.meant(f"{said} {activity}")
        if not skill and (missing := self._missing(said, activity, needs, uses)):
            if not (skill := self.skills and self.skills.which(activity)):
                return missing
        if re.search(r"\bremind me\b", said, re.I) and not re.search(r"\b(?:remind|ask|tell|say)\b", activity, re.I):
            activity = f"Remind the user: {activity}"  # it's them who takes the vitamins
        if len(listed) >= MOST_ROUTINES:
            return f"You already have {len(listed)} routines, which is the most I can keep. Remove one first."
        draft = {"name": self._name(name, activity), "activity": activity, "uses": uses,
                 "only_if": not skill and _true(only_if_something) or bool((uses or skill) and _ONLY_IF.search(said))}
        if skill:  # that knows by itself what to look at
            draft.update(uses=[], skill=skill.name)
        return self._set_up(draft, str(when or ""), said, now)

    def _missing(self, said, activity, needs=None, uses=()):
        """Why it can't do this job, or None if it can."""
        what = []
        for text in (said, activity):
            asks = _ASKS.search(text)  # 'remind me to check my email' is fine, 'check my email and remind me' isn't
            what += [name for pattern, name in _NEEDS if name in self.outside and (m := pattern.search(text)) and not (asks and asks.start() < m.start())]
        # The model also names things that aren't needed. It's believed when it found nothing of its own to look at.
        if not (_ASKS.search(said) or _ASKS.search(activity) or uses):
            what += [n for n in _listed(needs) if n in self.outside]
        if not what:
            return None
        cannot = " or ".join(self.outside[w] for w in dict.fromkeys(what))
        return (f"I can't do that one, because I have no way to {cannot}. I haven't set anything up. On a schedule I can "
                f"go through your {'calendar, ' if 'calendar' in self.sources else ''}tasks, reminders, our conversations and my notes about you, or ask or remind you of something.")

    @staticmethod
    def _name(name, activity):
        name = re.sub(r"\s+", " ", re.sub(r"[_\"]", " ", str(name or ""))).strip(" .")
        name = re.sub(r"\s+routine$", "", name, flags=re.I)
        return " ".join((name or activity).split()[:6]).lower()

    def _uses(self, activity, said, looks_at):
        """What to look at: what the model picked, and what the words clearly call for."""
        uses = {s for s in _listed(looks_at) if s in self.sources}
        text = f"{activity} {said}"
        if re.search(r"\b(?:tasks?|to-?dos?|to do list|overdue|priorit\w+|backlog)\b", text, re.I):
            uses.add("tasks")
        if re.search(r"\breminders\b", text, re.I):
            uses.add("reminders")
        elif not re.search(r"\b(?:plan\w*|agenda|today|tomorrow|day|week|ahead|upcoming|coming up)\b", activity, re.I):
            uses.discard("reminders")  # small models add it to 'remind me to take my vitamins'
        if re.search(r"\b(?:calendar|agenda|meetings|appointments|my (?:day|schedule))\b", text, re.I) and "calendar" in self.sources:
            uses.add("calendar")
        return [s for s in self.sources if s in uses]

    @staticmethod
    def _invented(when, said):
        """Does the model's schedule have times or days in it that weren't said?"""
        def parts(text):
            t = _clean(text)
            return set(re.findall(r"\d+|week ?days?\b|weekends?\b|" + _DAY_NAME, t))
        return bool(when.strip() and said and parts(when) - parts(said))

    def _set_up(self, draft, when, said, now):
        """Saves it once the schedule is clear, and asks for the schedule otherwise."""
        try:
            start = _start_of(when if _START.search(when) else said, now)
            parsed = None
            if self._invented(when, said):  # small models copy times from the routines there are
                parsed = parse_schedule(said, start)
            parsed = parsed or parse_schedule(when, start, repeats=bool(when.strip() and (REPEATS.search(said) or REPEATS.search(when))))
            parsed = parsed or parse_schedule(said, start)
        except BadSchedule as problem:
            self._ask("when", (draft, when))
            return f"{problem} When should I do it?"
        if not parsed:
            self._ask("when", (draft, when))
            return "How often should I do that, and at what time? For example, every weekday at 9 AM."
        schedule, time_said = parsed
        with self.store.lock:
            items = self.store.load()
            for r in items:
                if r["schedule"] == schedule and r["activity"].lower() == draft["activity"].lower():
                    return f"I already do that {spoken_schedule(schedule)}, as {r['name']}."
            taken, name, n = {r["name"] for r in items}, draft["name"], 2
            while draft["name"] in taken:
                draft["name"], n = f"{name} {n}", n + 1
            at = next_run(schedule, start)
            r = {"id": max((int(x["id"]) for x in items if str(x["id"]).isdigit()), default=0) + 1, **draft,
                 "schedule": schedule, "active": True, "created": now.strftime(STAMP), "next": at.strftime(STAMP),
                 "last": None, "said": [], "reminder": bool(_REMIND_ME.search(said)) or is_reminder(draft)}
            self.store.save(items + [r])
        looks = f" I'll look at {_join(SOURCES[s] for s in r['uses'])}" if r["uses"] else ""
        if r.get("skill"):
            looks = f" I'll use the skill {r['skill'].replace('-', ' ')}"
        if r["only_if"]:
            looks = f"{looks}, and only speak up if there's something." if looks else " I'll only speak up if there's something."
        elif looks:
            looks += "."
        guess = "" if time_said else " You didn't say a time, so I picked that one."
        return (f"Okay, I set up {r['name']}, {spoken_schedule(schedule)}, starting {_spoken_moment(at, now)}."
                f"{looks}{guess}")

    def list_routines(self):
        now, items = self.asked[1], self.store.load()
        if not items:
            return "You don't have any routines yet. You could say, every weekday at 9, go through my tasks."
        on = sorted((r for r in items if r["active"]), key=lambda r: r["next"])
        parts = [f"{r['name']}, {spoken_schedule(r['schedule'])}" for r in on]
        said = f"You have {len(items)} routine{'' if len(items) == 1 else 's'}: {'; '.join(parts)}." if on else ""
        if on:
            said += f" Next is {on[0]['name']}, {_spoken_moment(datetime.strptime(on[0]['next'], STAMP), now)}." if len(on) > 1 else ""
        if off := [r["name"] for r in items if not r["active"]]:
            said += f" {_join(off)[:1].upper() + _join(off)[1:]} {'is' if len(off) == 1 else 'are'} paused."
        return said.strip()

    def change_routine(self, number=None, new_when=None, new_activity=None, state=None):
        said, now, _ = self.asked
        new_activity = re.sub(r"\s+", " ", str(new_activity or "")).strip()
        state = str(state or "").strip().lower()
        skill = self.skills and (self.skills.named(said) or new_activity and self.skills.meant(new_activity))
        if new_activity and not skill and (missing := self._missing(said, new_activity)):
            return missing.replace("I haven't set anything up", "I haven't changed anything")

        def act(r):
            r = self._still(r)
            if not r:
                return "That routine is gone already."
            values, done = {}, []
            if when := str(new_when or "").strip():
                try:
                    parsed = self._moved(r["schedule"], when, now, said)
                except BadSchedule as problem:
                    return f"{problem} I haven't changed anything."
                if not parsed:
                    return f"I didn't understand when. {r['name'].capitalize()} still runs {spoken_schedule(r['schedule'])}."
                if parsed[0] != r["schedule"]:
                    values["schedule"] = parsed[0]
                    done.append(f"now runs {spoken_schedule(parsed[0])}")
            if new_activity and new_activity.lower() != r["activity"].lower():
                values.update(activity=new_activity, uses=self._uses(new_activity, said, r["uses"]), said=[])
                done.append(f"now does this: {new_activity.rstrip('.')}")
            if skill and skill.name != r.get("skill"):
                values.update(skill=skill.name, uses=[])
                done.append(f"now uses the skill {skill.spoken}")
            elif new_activity and not skill and r.get("skill"):
                values["skill"] = None
            if state in ("paused", "active") and (state == "active") != r["active"]:
                values["active"] = state == "active"
                done.append("is paused. Say resume when you want it back" if state == "paused" else "is on again")
            if not done:
                return f"{r['name'].capitalize()} is already set that way: {spoken_schedule(r['schedule'])}" + (
                    "." if r["active"] else ", but paused.")
            at = next_run(values.get("schedule", r["schedule"]), now)
            self.failures.pop(r["id"], None)
            self.store.update(r["id"], next=at.strftime(STAMP), **values)
            after = f" Next time is {_spoken_moment(at, now)}." if values.get("active", r["active"]) else ""
            return f"Okay, {r['name']} {_join(done)}.{after}"

        return self._with(number, "change", act)

    @staticmethod
    def _moved(old, when, now, said):
        """The new schedule. If only a time was said ('to 8 am'), the days stay as they were, and the
        other way round, whatever the model made of it."""
        days_said = REPEATS.search(said) or re.search(rf"\b(?:{_DAY_NAME}|week|month|days?|hours?|minutes?)", said, re.I)
        parsed = parse_schedule(when, now, repeats=True) or parse_schedule(f"every day at {re.sub('^(at|to) ', '', when)}", now)
        if not parsed or "times" not in old or "times" not in parsed[0]:
            return parsed if days_said else None
        if not days_said:
            return {**old, "times": parsed[0]["times"]}, True
        return parsed if parsed[1] else ({**parsed[0], "times": old["times"]}, True)

    def remove_routine(self, number=None):
        def act(r):
            self._ask("remove", r)  # it can't be undone
            return f"Do you want me to remove {r['name']}, {spoken_schedule(r['schedule'])}?"

        return self._with(number, "remove", act)

    def _remove(self, r):
        with self.store.lock:
            items = self.store.load()
            left = [x for x in items if x["id"] != r["id"]]
            if len(left) == len(items):
                return "That routine is gone already."
            self.store.save(left)
        return f"Okay, I removed {r['name']}."

    def run_routine_now(self, number=None):
        def act(r):
            if not self.run:
                return "I can't start a routine right now."
            self.run(r["id"])
            return f"Okay, doing {r['name']} now."

        return self._with(number, "run", act)

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        now = now or datetime.now()
        waiting, self.waiting = self.waiting, None
        self.asked = (text, now, self.store.load())
        if waiting and now <= waiting[2]:
            if answer := self._answer(waiting, text.strip(), now):
                return answer
        return self.list_routines() if _LIST.match(text) else None

    def _answer(self, waiting, text, now):
        kind, details, _ = waiting
        if _NO.match(text):
            return "Okay, I haven't set it up." if kind == "when" else "Okay, I left it as it is."
        if kind == "remove":
            return self._remove(details) if _YES.match(text) else None
        if kind == "when":
            draft, before = details
            if len(text.split()) > 15 or not (REPEATS.search(text) or re.search(r"\d|noon|midnight|morning|evening|day\b", text, re.I)):
                return None
            # 'at 9' after 'every weekday' completes it; otherwise the answer stands on its own
            return self._set_up(draft, text if REPEATS.search(text) else f"{before} {text}", "", now)
        listed, act = details
        words = _words(text)
        if len(text.split()) > 10 or not words:
            return None
        if len(words) == 1 and words[0] in _ORDINALS:
            n = _ORDINALS[words[0]]
            return act(listed[n]) if n < len(listed) else None
        fits = [r for r in listed if all(any(_similar(w, v) for v in _words(r["name"])) for w in words)]
        return act(fits[0]) if len(fits) == 1 else None

    def instead_of(self, text):
        """'Remind me every day at 10' must not become a reminder for once."""
        once = re.search(r"\b(?:today|tonight|tomorrow|in (?:an?|\d+|\w+) (?:minutes?|hours?|days?))\b", _START.sub("", text), re.I)
        return {"set_reminder"} if REPEATS.search(text) and not once else set()

    def drop_question(self):
        self.waiting = None

    def about(self, text):
        if _ABOUT.search(text) or REPEATS.search(text):
            return True
        said = _words(text)
        for r in self.store.load():
            words = set(_words(r["name"]))
            hits = sum(any(_similar(w, v) for w in said) for v in words)
            if words and hits >= min(2, len(words)):
                return True
        return False

    def context(self, text, now):
        self.asked = (text, now, self.store.load())
        return ("The user's routines (things you do again and again on a schedule):\n" + ("\n".join(
            f"{n}. {r['name']}: {r['activity']} ({spoken_schedule(r['schedule'])}{'' if r['active'] else ', paused'})"
            for n, r in enumerate(self.asked[2], 1)) or "(none)") +
            "\nWhatever should happen repeatedly (every day, each Friday, weekly) is a routine, also when the user "
            "says 'remind me'. The other lists are for single reminders and tasks.")

    @property
    def tools(self):
        number = ("integer", "The number of the routine in the list", True)
        return [
            Tool("create_routine", "Set up something new for you, the assistant, to do repeatedly on a schedule: go "
                 "through something, watch for something, ask, tell or remind the user of something. Call it also "
                 "when it needs something you don't have, and say so in 'needs'.", self.create_routine, {
                     "name": ("string", "A short name of two to four words, like 'morning task review'", True),
                     "activity": ("string", "What to do each time, as a full instruction with everything the user asked "
                                  "for, but without when. Like 'Go through the open tasks and say which two matter most'",
                                  True),
                     "when": ("string", "How often and at what time, in the user's own words, like 'every weekday at "
                              "9 am' or 'every 2 hours between 9 and 5'. Empty if they didn't say.", True),
                     "looks_at": ({"type": "array", "items": {"type": "string", "enum": self.sources}},
                                  "What you need to look at for it. tasks: the to-do list. journal: what you talked "
                                  "about. memory: facts about the user. " + ("calendar: their meetings. " if "calendar" in self.sources else "") + "Empty for just asking or saying something.", True),
                     "needs": ({"type": "array", "items": {"type": "string", "enum": list(self.outside)}},
                               "What you would have to read or control yourself to do it, but can't. Weather, news and "
                               "prices need internet. Empty if you only ask or remind the user.", True),
                     "only_if_something": ("boolean", "True only if the user wants to hear from you just when there is "
                                           "something, as in 'tell me if' or 'warn me when'", False)}),
            Tool("change_routine", "Change a routine in the list: when it runs, what it does, or pause or resume it.",
                 self.change_routine, {
                     "number": number,
                     "new_when": ("string", "The new schedule in the user's own words, only if they change it", False),
                     "new_activity": ("string", "The full new instruction, only if they change what it does", False),
                     "state": ({"type": "string", "enum": ["active", "paused"]}, "Only to pause or resume it", False)}),
            Tool("remove_routine", "Remove a routine in the list for good, when the user no longer wants it.",
                 self.remove_routine, {"number": number}),
            Tool("run_routine_now", "Do a routine in the list right now, once.", self.run_routine_now, {"number": number}),
            Tool("list_routines", "Tell the user which routines there are and when they run.", self.list_routines, {}),
        ]
