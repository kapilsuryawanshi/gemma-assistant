"""What came up on which day: for each day the conversations you had, and what was new in them. The page of a
conversation is about its subject and changes in place, so it doesn't say when something came up.

    activity/2026-12.json   {"2026-12-28": [{"id", "name", "from", "to", "lines"}]}, one file for each month

No model is needed for this: when a page is updated, the code sees which lines are new (document.news). Days from
before this was there are in the journal folder, which is only read (Home.read_journal).

Also here: which days a question is about ("what did we talk about yesterday?").

Nothing in here needs the microphone, the voice or assistant.py.
"""

import json
import re
import threading
from datetime import datetime, timedelta

from home import write_safely

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# A question is about the past only if it has one of these: 'what did we talk about yesterday?',
# 'what was I working on last week?', 'remind me what we decided on Monday'.
PAST_CUE = re.compile(r"\b(?:did|was|were|had|talk(?:ed)?|discuss(?:ed)?|worked|said|told|mentioned|"
                      r"happen(?:ed)?|decided|ago|last|yesterday|earlier|previous|lately|recently|"
                      r"recap|remember|recall|journal)\b", re.I)
COUNT_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
               "seven": 7, "a couple of": 2, "couple of": 2, "a few": 3, "few": 3}


def days_asked(text, today=None):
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


LONGEST_LINE = 240      # characters
MOST_LINES = 40         # of one conversation on one day


def short(text, longest=LONGEST_LINE):
    text = " ".join(str(text or "").split())
    return text if len(text) <= longest else text[:longest].rsplit(" ", 1)[0].rstrip(",;:-") + "\u2026"


def told(entry, most=None):
    """One line about a conversation on a day: when, its name, and what was new. most: only so many of its lines."""
    when = entry["from"] if entry["from"] == entry["to"] else f"{entry['from']} to {entry['to']}"
    lines = entry["lines"][-most:] if most else entry["lines"]
    return f"{when} {entry['name']}: " + (". ".join(ln.rstrip(".") for ln in lines) + "." if lines else "this came up again, with nothing new.")


class Activity:
    def __init__(self, folder):
        self.folder, self.lock = folder, threading.RLock()

    def _path(self, day):
        return self.folder / f"{day[:7]}.json"

    def _read(self, path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except ValueError:  # damaged: it's kept, but not written over
            path.replace(path.with_suffix(".damaged"))
            return {}

    def _write(self, path, data):
        self.folder.mkdir(parents=True, exist_ok=True)
        write_safely(path, json.dumps(data, indent=0, ensure_ascii=False))

    def add(self, start, end, id, name, lines, gone=()):
        """What was new in a conversation. gone: the lines that aren't true any more. If they're from the same day,
        only what came of it stays. Returns what there was for that day before, for put_back."""
        day = f"{start:%Y-%m-%d}"
        with self.lock:
            data = self._read(self._path(day))
            entries = data.setdefault(day, [])
            was = next((e for e in entries if e["id"] == id), None)
            gone = {short(ln) for ln in gone}
            kept = [ln for ln in was["lines"] if ln not in gone] if was else []
            new = [ln for ln in map(short, lines) if ln not in kept]
            entry = {"id": id, "name": name, "from": min(f"{start:%H:%M}", was["from"] if was else "24"),
                     "to": max(f"{end:%H:%M}", was["to"] if was else ""), "lines": [*kept, *new][-MOST_LINES:]}
            data[day] = sorted([*(e for e in entries if e is not was), entry], key=lambda e: e["from"])
            self._write(self._path(day), data)
            return {"day": day, "entry": was}

    def put_back(self, id, before):
        """Undoes the last add for this conversation. before: what that returned."""
        with self.lock:
            path = self._path(before["day"])
            data = self._read(path)
            entries = [e for e in data.get(before["day"], []) if e["id"] != id] + ([before["entry"]] if before["entry"] else [])
            data[before["day"]] = sorted(entries, key=lambda e: e["from"])
            self._write(path, data)

    def day(self, day):
        """The conversations of a day, in order of time."""
        with self.lock:
            return self._read(self._path(f"{day:%Y-%m-%d}")).get(f"{day:%Y-%m-%d}", [])

    def _change(self, change):
        """change(entries of a day) changes them and returns True if it did."""
        with self.lock:
            for path in sorted(self.folder.glob("*.json")):
                data = self._read(path)
                if any([change(entries) for entries in data.values()]):
                    self._write(path, data)

    def merged(self, id, into):
        """The one conversation is part of the other now."""
        def change(entries):
            entry = next((e for e in entries if e["id"] == id), None)
            other = next((e for e in entries if e["id"] == into), None)
            if entry and other:
                other["lines"] += [ln for ln in entry["lines"] if ln not in other["lines"]]
                other["from"], other["to"] = min(entry["from"], other["from"]), max(entry["to"], other["to"])
                entries.remove(entry)
                entries.sort(key=lambda e: e["from"])
            elif entry:
                entry["id"] = into
            return bool(entry)
        self._change(change)

    def forget(self, about):
        """Leaves out the lines that about(text) is true for."""
        def change(entries):
            changed = False
            for e in entries:
                kept = [ln for ln in e["lines"] if not about(ln)]
                changed, e["lines"] = changed or len(kept) != len(e["lines"]), kept
            return changed
        self._change(change)
