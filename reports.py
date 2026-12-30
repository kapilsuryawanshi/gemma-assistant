"""Drafts of the reports that you have to hand in again and again: your timesheet, a status report, and any other.

What a report looks like is a format: a short text file in the folder 'reports' that says which parts it has. The timesheet
and the status report are only the first two. Each part is a heading, and below it a table with your own columns, or a few
words about what belongs there. The model reads such a part once, and says which kinds of facts go in it (workfacts.py has
the kinds); after that the code fills it, always in the same way. So another format needs no other code: paste the one that
your company uses, or say what should change.

    reports/timesheet.md, reports/status report.md     the formats
    reports/projects.md                                your projects, their codes and what belongs to them
    reports/drafts/                                    what was drafted
    reports.json                                       hours that you told, and how the parts of the formats are understood

Everything in a draft is something that's noted somewhere. Only a part that asks for a summary is written by the model, and
one with a number or a name that isn't in the facts is thrown away. Hours that nobody noted are estimates, and carry a ~.
Nothing is sent or filled in anywhere: it's a draft for you.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import hashlib
import json
import re
import shutil
import threading
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from evidence import past_day
from home import write_safely
from meetings import period
from results import Results
from tasks import _NO, _UNDO, _YES, _YES_START, _content, _count, _given, _join, _same_word, _words, spoken_day
from toolbox import Tool
from workfacts import KINDS, NOT_WORK, is_in

HOURS_A_DAY, ROUND_TO = 8.0, 0.25
ANSWER_WITHIN = timedelta(minutes=5)
GOES_ON = timedelta(minutes=20)       # how long what you say may be about the draft
NAMED = 3                             # most things named in one sentence
LONGEST_PERIOD = 92                   # days
SUMMARY_FACTS = 30                    # most facts that the model gets for a summary
CELL = 44                             # characters of a cell in the quick bar; the file has all of it
KEEP_DAYS = 400                       # how long hours that you told are kept

TIMESHEET = """# Timesheet

Covers: a week
Hours a day: 8
Round to: a quarter of an hour

## Hours
| Day | Project | Code | Hours | What I did |

## Per project
| Project | Code | Hours |
"""
STATUS = """# Status report

Covers: a week

## Summary
Two or three sentences for my manager

## Done
What I finished, by project

## Worked on
What went on without being finished

## Decisions
What was decided

## Risks and delays
What's stuck or late, and what I'm waiting for

## Next
What's planned for the time after this
"""
STANDARD = {"timesheet": TIMESHEET, "status report": STATUS}

# ================================================================ formats

_SETTING = re.compile(r"^\s*(covers|hours a day|round to)\s*:\s*(.+?)\s*$", re.I)
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)


@dataclass
class Section:
    heading: str
    text: str = ""                                   # what you wrote about what belongs there
    columns: list = field(default_factory=list)      # for a table

    @property
    def key(self):
        return " ".join(_words(f"{self.heading} {self.text}")) or "-"


@dataclass
class Format:
    title: str = ""
    lead: list = field(default_factory=list)         # lines above the first part, such as your name: they stay as they are
    sections: list = field(default_factory=list)
    settings: dict = field(default_factory=dict)

    @property
    def expected(self):
        return min(24.0, _number(self.settings.get("hours a day", ""), HOURS_A_DAY))

    @property
    def step(self):
        said = self.settings.get("round to", "").lower()
        if re.search(r"\bquarter|\b15\b", said):
            return 0.25
        if re.search(r"\bhalf\b|\b30\b", said):
            return 0.5
        if re.search(r"\b(?:whole|full|an|one) hour|^hours?$", said):
            return 1.0
        given = _number(said, ROUND_TO)
        return given if 0 < given <= 8 else ROUND_TO

    @property
    def covers(self):
        said = self.settings.get("covers", "").lower()
        return "month" if "month" in said else "day" if re.search(r"\b(?:day|daily)\b", said) else "two weeks" if re.search(r"\b(?:two|2) weeks|fortnight|bi-?weekly", said) else "week"


def _number(text, otherwise):
    m = re.search(r"\d+(?:[.,]\d+)?", str(text))
    return float(m[0].replace(",", ".")) if m else otherwise


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def read_format(text):
    f, section = Format(), None
    for line in _COMMENT.sub("", text).splitlines():
        if m := re.match(r"\s*(#{1,6})\s+(.*)", line):
            if not f.title and not f.sections and len(m[1]) == 1:
                f.title = m[2].strip()
            else:
                f.sections.append(section := Section(m[2].strip().rstrip(":")))
        elif section is None and (m := _SETTING.match(line)):
            f.settings[m[1].lower()] = m[2]
        elif re.match(r"\s*\|.*\|", line):
            if re.fullmatch(r"[\s|:-]+", line):
                continue
            if section is None:
                f.sections.append(section := Section(""))
            if not section.columns:
                section.columns = [c for c in _cells(line) if c]
        elif line.strip():
            if section is None:
                f.lead.append(line.strip())
            else:
                section.text = f"{section.text}\n{line.strip()}".strip()
    return f


# ================================================================ what a part or a column is about

FIELDS = {
    "day": "the day or date", "weekday": "the name of the day only", "project": "the project, customer or assignment", "code": "the code or number of the project",
    "hours": "the number of hours", "what": "what was done: activity, task, description, comment or item", "who": "the other person it's about", "due": "the date that it's due",
    "status": "whether it's done, late, stuck ...", "goal": "the goal or objective it's for", "other": "something else"}
_FIELD_NAMES = {
    "day": "day date", "weekday": "weekday", "project": "project customer client", "code": "code number id charge wbs", "hours": "hours time hrs duration", "what": "what description activity task comment item did work notes",
    "who": "who owner person", "due": "due deadline", "status": "status state", "goal": "goal objective"}
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()

def _standard():
    """The parts of the two formats above, as the model would have to read them."""
    ways = {"Summary": ("summary", "done worked_on decision late blocked", False, 3), "Done": ("list", "done", True, 0), "Worked on": ("list", "worked_on in_progress", True, 0),
            "Decisions": ("list", "decision", False, 0), "Risks and delays": ("list", "blocked late owed", False, 0), "Next": ("list", "next", False, 0)}
    return {s.key: dict(zip(("how", "kinds", "by_project", "most"), (ways[s.heading][0], ways[s.heading][1].split(), *ways[s.heading][2:]))) for s in read_format(STATUS).sections}


UNDERSTOOD = _standard()
NOT_NOTED = "something_else"
SUMMED_UP = "done worked_on decision late blocked".split()   # what a summary of the work is about


def ask_part(section, about=None):
    """(prompt, schema) to find out which kind of facts belongs in a part of a format. about: only this piece of what you wrote
    there. A small model chooses the wrong kind, or all of them, unless it writes an example of what would stand there first."""
    kinds = "\n".join(f"{k}: {v}" for k, v in KINDS.items())
    text = about or section.text
    return (
        f"A part of someone's work report has this heading: {section.heading or 'Report'}\n" + (f"Under it they wrote what belongs there: {text}\n" if text else "")
        + (f"It's a table with the columns: {', '.join(section.columns)}\n" if section.columns else "")
        + "\nWrite one typical short line that would stand in this part, at most ten words. Then choose what kind of thing it tells:\n"
        f"{kinds}\n{NOT_NOTED}: a number, amount, rating, colour, feeling, opinion or name",
        {"type": "object", "required": ["line", "kind"], "properties": {"line": {"type": "string"}, "kind": {"type": "string", "enum": [*KINDS, NOT_NOTED]}}})


def pieces(section):
    """What you wrote about a part, one thing at a time: 'what's late, and what I'm waiting for' is two."""
    text = section.text or section.heading
    found = [p.strip(" .,") for p in re.split(r";|\n|,? (?:and|or)(?= (?:what|who|which|the|my|our|all|open|any)\b)|(?<=\w)[.] ", text)]
    return [p for p in found if p][:4] or [text]


def part_from(kinds, section):
    """What goes in a part: {"how": "list", "summary" or "user_writes", "kinds", "by_project", "most"}. The model gave the kinds, the
    rest is in your own words."""
    text = f"{section.heading} {section.text}"
    kinds = [k for k in dict.fromkeys(kinds) if k in KINDS]
    summary = bool(re.search(r"\b(?:summary|summari[sz]e\w*|sentences?|paragraphs?|in (?:a )?few words|overview)\b", text, re.I)) and not section.columns
    if summary and kinds and kinds[0] in SUMMED_UP:
        kinds = SUMMED_UP
    numbers = [int(w) if w.isdigit() else _NUMBER[w] for w in _words(text) if w.isdigit() or w in _NUMBER and w not in ("a", "an")]
    return {"how": "user_writes" if not kinds else "summary" if summary else "list", "kinds": kinds,
            "by_project": bool(re.search(r"\b(?:by|per|for each|grouped|under each) (?:\w+ )?(?:projects?|customers?|clients?|assignments?)\b", text, re.I)),
            "most": max((n for n in numbers if 0 < n <= 20), default=0)}


def ask_column(name, section):
    fields = "\n".join(f"{k}: {v}" for k, v in FIELDS.items())
    return (f"A table in a work report has these columns: {', '.join(section.columns)}\n\nFor the column '{name}': first give an example of what is written in it, then choose what kind of thing "
            f"that is:\n{fields}", {"type": "object", "required": ["example", "field"], "properties": {"example": {"type": "string"}, "field": {"type": "string", "enum": list(FIELDS)}}})


CHANGES = {
    "rename": "value = the new name", "remove": "value = empty", "move": "value = start, end, before ... or after ...", "swap": "value = the other one, both change places",
    "add_part": "a new heading, value = start, end, before ... or after ...", "add_column": "a new column in the table, value = start, end, before ... or after ...",
    "only_parts": "the user lists the headings that they want, and all others go: name = empty, value = those headings in order, with | between them",
    "only_columns": "the user lists the columns that they want, and all others go: name = empty, value = those columns in order, with | between them",
    "none": "nothing about the headings or columns changes"}


def ask_changes(name, form, said):
    """(prompt, schema) to change a format, or to make a new one. The model gives small changes, and apply_changes() does them: when it
    has to write the whole format again, it leaves things as they were or drops others."""
    def listed(parts):
        return "\n".join(f"- {heading}" + (f", a table with the columns {' | '.join(columns)}" if columns else "") for heading, columns in parts) or "(nothing yet)"
    examples = [("Call the outlook plans, and I don't need the results", [("rename", "Outlook", "Plans"), ("remove", "Results", "")]), ("They only want to see problems and plans", [("only_parts", "", "Problems | Plans")]),
                ("A row for each task and the weekdays next to it", [("only_columns", "", "Task | Mon | Tue | Wed | Thu | Fri")]), ("Leave out the task, and put the outlook at the top", [("remove", "Task", ""), ("move", "Outlook", "start")]),
                ("It has to have the date, the task and a place", [("only_columns", "", "Date | Task | Place")]), ("Add a cost column at the end", [("add_column", "Cost", "end")]), ("I want the place next to the day", [("add_column", "Place", "after Day")]),
                ("The time should come before the task, and I also want to say what I learned", [("move", "Time", "before Task"), ("add_part", "What I learned", "end")]), ("The results and the outlook the other way round", [("swap", "Results", "Outlook")])]
    if not form.sections:
        examples = [("A weekly club note with the results, what's planned and thanks", [("only_parts", "", "Results | What's planned | Thanks")]), ("A table with date, task and place", [("only_columns", "", "Date | Task | Place")])]
    said = re.sub(rf"[\s.,;]*\b(?:and )?(?:call|name) it (?:the |a |my )?[\"']?{re.escape(name)}[\"']?", "", said, flags=re.I)
    kinds = [x for x in CHANGES if form.sections or x.startswith("only")]
    return (
        "Work out how the user wants to change a report. A change has a name, which is the heading or column that it's about, and a value. The changes are:\n" + "\n".join(f"{k}: {CHANGES[k]}" for k in kinds)
        + f"\n\nExamples, for a report with:\n{listed([('Results', []), ('Hours', ['Day', 'Task', 'Time']), ('Outlook', [])] if form.sections else [])}\n"
        + "\n".join(f"{asked} -> {json.dumps([dict(zip(('do', 'name', 'value'), c)) for c in changes])}" for asked, changes in examples)
        + f"\n\nNow the user's {name}, with:\n{listed([(s.heading or 'Table', s.columns) for s in form.sections])}\n\nThe user says: {said}\n\nWrite down all changes that they ask for, and no others."
        + (" How long it covers, rounding and the hours in a day are done already, so leave those out." if settings_said(said, not form.sections) else ""),
        {"type": "object", "required": ["changes"], "properties": {"changes": {"type": "array", "minItems": 1, "maxItems": 10, "items": {
            "type": "object", "required": ["do", "name", "value"], "properties": {"do": {"type": "string", "enum": kinds}, "name": {"type": "string"}, "value": {"type": "string"}}}}}})


def _weekday(name):
    """'Mon' -> 0. None if it isn't a day of the week."""
    word = name.lower().strip(". ")
    if word in ("m", "w", "f"):
        return "mwf".index(word) * 2
    return next((n for n, day in enumerate(_WEEKDAYS) if len(word) >= 2 and day.startswith(word)), None)


def _clean(text):
    return re.sub(r"[#|\s]+", " ", str(text or "")).strip(" :.,-")


def _name(x):
    return x if isinstance(x, str) else x.heading or "Table"


def _at(name, among):
    """Where in a list of parts or columns the one with that name is. None if it isn't there."""
    name = _clean(name).lower()
    return next((n for same in (lambda x: x == name, lambda x: name and (is_in(name, x) or is_in(x, name))) for n, x in enumerate(among) if same(_name(x).lower())), None)


def _place(value):
    """'after Day' -> ('after', 'Day')"""
    m = re.match(r"(before|after)\s+(.+)", value, re.I)
    return (m[1].lower(), _clean(m[2])) if m else ("start" if value.lower() == "start" else "end", "")


def _put(thing, among, value):
    where, other = _place(value)
    at = _at(other, among) if other else 0 if where == "start" else None
    among.insert(len(among) if at is None else at + (where == "after"), thing)


def _which(name, other, parts):
    """The list that a change is about: the headings, or the columns of a table. The same name can be in several ('Hours'), and then
    it's the one that has what the change also names, one with exactly that name, and a column rather than a heading."""
    lists = [*(s.columns for s in parts if s.columns), parts]
    fits = [x for x in lists if _at(name, x) is not None and (not other or _at(other, x) is not None)] or [x for x in lists if _at(name, x) is not None]
    return next((x for x in fits if _clean(name).lower() in (_name(y).lower() for y in x)), fits[0] if fits else None)


def wrong_with(form, changes, said):
    """What can't be right about the changes that the model gave, in words that it can use to give better ones. '' if nothing."""
    heard, there = _words(said), [_name(x) for s in form.sections for x in (s, *s.columns)]
    for c in changes if isinstance(changes, list) else []:
        do, name, value = (c.get("do"), _clean(c.get("name")), str(c.get("value") or "")) if isinstance(c, dict) else (None, "", "")
        if do in ("rename", "remove", "move", "swap") and _at(name, there) is None:
            return f"There's no {name or 'empty name'} in the report. The name has to be one of these: {', '.join(there)}."
        if do in ("move", "swap") and (other := _clean(value) if do == "swap" else _place(value)[1]) and _at(other, there) is None:
            return f"There's no {other} in the report. The value has to name one of these: {', '.join(there)}."
        if do in ("add_part", "add_column"):
            if name.lower() in (x.lower() for x in there) and not (do == "add_column" and name.lower() not in (x.lower() for s in form.sections for x in s.columns) and any(_same_word(w, h) for w in _words(name) for h in heard)):
                return f"{name} is in the report already. The name has to be the new one that the user asks for."
            if not any(_same_word(w, h) for w in _words(name) for h in heard):
                return f"The user didn't say {name}. Use the user's own words for the name."
        if do in ("only_parts", "only_columns"):
            for x in filter(None, map(_clean, value.split("|"))):
                if _weekday(x) is None and not any(_same_word(w, h) for w in _words(x) for h in heard):
                    return f"The user didn't say {x}. Give the names that the user lists, in the user's own words."
    return ""


def apply_changes(form, changes):
    """The parts of a format after the changes that the model gave."""
    parts = [Section(s.heading, s.text, list(s.columns)) for s in form.sections]
    for c in changes if isinstance(changes, list) else []:
        do, name, value = (c.get("do"), _clean(c.get("name")), str(c.get("value") or "").strip()) if isinstance(c, dict) else (None, "", "")
        cells, table = [x for x in map(_clean, value.split("|")) if x], next((s for s in parts if s.columns), None)
        if do in ("rename", "remove", "move", "swap"):
            other = _clean(value) if do == "swap" else _place(value)[1] if do == "move" else ""
            among = _which(name, other, parts)
            if among is None:
                continue
            at = _at(name, among)
            thing = among[at]
            if do == "rename" and _clean(value):
                if isinstance(thing, str):
                    among[at] = _clean(value)
                else:
                    thing.text, thing.heading = thing.text or thing.heading, _clean(value)
            elif do == "remove" and (among is parts or len(among) > 1):
                among.pop(at)
            elif do == "move" and not (other and _at(other, among) in (None, at)):
                among.pop(at)
                _put(thing, among, value)
            elif do == "swap" and (to := _at(other, among)) is not None:
                among[at], among[to] = among[to], among[at]
        elif do == "add_column" and name and table:
            if name.lower() not in map(str.lower, table.columns):
                _put(name, table.columns, value)
        elif do == "add_part" and name and name.lower() not in (_name(s).lower() for s in parts):
            _put(Section(name), parts, value)
        elif do == "only_columns" and cells:
            if table is None:
                parts.append(table := Section(name))
            if all(_weekday(c) is not None for c in cells):  # it also has to say what the hours of those days are for
                cells = [next((c for c in table.columns if _words(c) and _words(c)[0] in _FIELD_NAMES["project"].split()), "Project"), *cells]
            table.columns = cells
        elif do == "only_parts" and cells:
            parts = [replace(parts[at], heading=x) if (at := _at(x, parts)) is not None else Section(x) for x in cells]
    return parts


def layout_in(text):
    """The parts of a layout that you pasted, when it can be read without the model: headings with #, or the header of a table, with |
    or tabs between the columns. [] otherwise."""
    before, colon, after = text.partition(":")
    body = after if colon and len(before) < 120 and "|" not in before and "\t" not in before else text
    lines = []
    for line in body.splitlines():
        cells = [c.strip() for c in (line.split("\t") if "\t" in line else line.strip().strip("|").split("|"))]
        lines.append("| " + " | ".join(c for c in cells if c) + " |" if sum(map(bool, cells)) > 1 else line)
    form = read_format("\n".join(lines))
    parts = [s for s in form.sections if s.heading or s.columns]
    if form.title and not re.match(r"\s*#", form.title) and parts and not any(s.columns for s in parts) and len(parts) < 2:
        return []
    return parts if any(s.columns for s in parts) or len(parts) > 1 else []


def settings_said(text, new=False):
    """The settings that you change with these words. new: it's a new report, so 'monthly' is enough."""
    out, t = {}, text.lower()
    if m := re.search(r"\bround\w*\b.*?\b(quarters?|half|halves|(?:whole|full) hours?|\d+ minutes)\b|\b(quarter|half|whole|full)[- ]hour (?:steps|blocks|units)\b", t):
        said = m[1] or m[2]
        out["round to"] = "a quarter of an hour" if said.startswith("quarter") or said == "15 minutes" else "half an hour" if said.startswith("hal") or said == "30 minutes" else "a whole hour" if re.match("whole|full", said) else f"{int(said.split()[0]) / 60:g}"
    if m := re.search(r"\b(\d+(?:[.,]\d+)?|six|seven|eight|nine)(?: and a (half))? hours (?:a|per|each|every|in a|is a) (?:working ?)?day\b", t):
        out["hours a day"] = f"{(_NUMBER.get(m[1]) or float(m[1].replace(',', '.'))) + (0.5 if m[2] else 0):g}"
    span = r"(two weeks|fortnight\w*|biweekly|month(?:ly)?|week(?:ly)?|daily)\b"
    if m := re.search(rf"\b{span}" if new else rf"\b(?:covers?|make (?:it|that|this|them)(?: a)?|(?:reports?|time ?sheets?) (?:for|per|every|each|is|are|should be)) (?:a |one |the |whole |every |each )*{span}|\bcovers a (day)\b", t):
        said = next(filter(None, m.groups()))
        out["covers"] = "a month" if "month" in said else "two weeks" if re.match("two|fort|biw", said) else "a week" if "week" in said else "a day"
    return out


def write_format(form):
    out = [f"# {form.title}", "", *form.lead, *(f"{k[:1].upper() + k[1:]}: {v}" for k, v in form.settings.items())]
    for s in form.sections:
        out += ["", *([f"## {s.heading}"] if s.heading else []), *([s.text] if s.text else []), *(["| " + " | ".join(s.columns) + " |"] if s.columns else [])]
    return "\n".join(out).strip() + "\n"


# ================================================================ which days, and how many hours

_NUMBER = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {"a": 1, "an": 1}
_N = r"(\d+(?:[.,]\d+)?|" + "|".join(sorted(_NUMBER, key=len, reverse=True)) + ")"
_HOURS = re.compile(rf"\b{_N}(?: (?:and )?(?:a )?(half|quarter))?[ -]*(?:hours?|hrs?|h)\b(?: and (?:a )?(half|quarter|\d+ minutes))?|\b(half) (?:an|a) (?:hour|day)\b|\b{_N} minutes\b|\b(?:a|the) (?:full|whole) day\b|\ball day\b", re.I)


def hours_in(text, day=HOURS_A_DAY):
    """All amounts of time in a sentence, in hours: 'two and a half hours', '90 minutes', 'half a day'."""
    out, part = [], {"half": 0.5, "quarter": 0.25}
    for m in _HOURS.finditer(text):
        if m[1]:
            n = _NUMBER.get(m[1].lower()) if m[1].lower() in _NUMBER else float(m[1].replace(",", "."))
            more = m[2] or m[3]
            out.append(n + (part.get(more.lower()) or int(re.match(r"\d+", more)[0]) / 60 if more else 0))
        elif m[4]:
            out.append(day / 2 if "day" in m[0].lower() else 0.5)
        elif m[5]:
            out.append((_NUMBER.get(m[5].lower()) if m[5].lower() in _NUMBER else float(m[5].replace(",", "."))) / 60)
        else:
            out.append(day)
    return out


def _months_later(day, n):
    month = day.year * 12 + day.month - 1 + n
    return date(month // 12, month % 12 + 1, 1)


_MONTHS = "january february march april may june july august september october november december".split()


def days_meant(text, today, covers="week"):
    """(first, last) that a report is asked for, or None when the words don't say."""
    t, monday = (text or "").lower().replace("\u2019", "'"), today - timedelta(days=today.weekday())
    if re.search(r"\b(?:week before last|two weeks ago)\b", t):
        return monday - timedelta(days=14), monday - timedelta(days=8)
    if re.search(r"\b(?:last|past) (?:two|2) weeks\b", t):
        return monday - timedelta(days=14), monday - timedelta(days=1)
    if m := re.search(r"\b(last|previous|past|this|current) (?:work ?)?(week|month)\b(?! before)", t):
        back = m[1] in ("last", "previous", "past")
        if m[2] == "week":
            return (monday - timedelta(days=7), monday - timedelta(days=1)) if back else (monday, monday + timedelta(days=6))
        first = _months_later(today, -1 if back else 0)
        return first, _months_later(first, 1) - timedelta(days=1)
    dates = [d for m in re.finditer(r"\b\d{4}-\d\d-\d\d\b|\b(?:" + "|".join(m[:3] for m in _MONTHS) + r")[a-z]* \d{1,2}(?:st|nd|rd|th)?\b(?:,? \d{4})?|\b\d{1,2}(?:st|nd|rd|th)? (?:of )?(?:"
                                    + "|".join(m[:3] for m in _MONTHS) + r")[a-z]*\b(?: \d{4})?", t) if (d := past_day(m[0], today))]
    if dates and re.search(r"\bweek\b", t):
        start = dates[0] - timedelta(days=dates[0].weekday())
        return start, start + timedelta(days=6)
    if len(dates) > 1 and dates[0] <= dates[1]:
        return dates[0], min(dates[1], dates[0] + timedelta(days=LONGEST_PERIOD))
    if not dates and (m := re.search(r"\b(?:for|in|of) (" + "|".join(_MONTHS) + r")\b", t)):
        first = date(today.year, _MONTHS.index(m[1]) + 1, 1)
        first = first.replace(year=first.year - 1) if first > today else first
        return first, _months_later(first, 1) - timedelta(days=1)
    day = dates[0] if dates else past_day(t, today) if re.search(r"\b(?:today|yesterday|" + "|".join(_WEEKDAYS) + r")\b", t) else None
    return (day, day) if day else None


def usual_days(covers, today):
    """The days that a report is about when you don't say: the period that's nearly over, or else the one before it."""
    monday = today - timedelta(days=today.weekday())
    if covers == "day":
        return today, today
    if covers == "month":
        first = _months_later(today, 0 if (today + timedelta(days=5)).month != today.month else -1)
        return first, _months_later(first, 1) - timedelta(days=1)
    first = monday if today.weekday() >= 3 else monday - timedelta(days=7)
    return first - timedelta(days=7 if covers == "two weeks" else 0), first + timedelta(days=6)


def date_text(day):
    return f"{day:%B} {day.day}"


def span_text(first, last):
    """'December 21 to 27, 2026'"""
    if first == last:
        return f"{date_text(first)}, {first.year}"
    end = str(last.day) if (first.year, first.month) == (last.year, last.month) else date_text(last)
    return f"{date_text(first)}{'' if first.year == last.year else f', {first.year}'} to {end}, {last.year}"


def hours_text(hours, estimated=False):
    return ("~" if estimated else "") + f"{hours:.2f}".rstrip("0").rstrip(".")


def _hours(hours):
    return f"{hours_text(hours)} hour{'' if hours == 1 else 's'}"


# ================================================================ a draft

@dataclass
class Draft:
    name: str
    format: Format
    first: date
    last: date
    work: object                    # workfacts.Work
    only: str = None                # the one project that it's about, if you named one
    parts: list = field(default_factory=list)   # [(Section, lines or a table as a list of rows)]
    path: Path = None

    @property
    def rows(self):
        return [r for r in self.work.rows if not self.only or r.project == self.only]

    @property
    def has_hours(self):
        return any(isinstance(p, list) and s.columns and s.with_hours for s, p in self.parts)

    def title(self):
        return f"{self.format.title or self.name[:1].upper() + self.name[1:]}{f' {self.only}' if self.only else ''}, {span_text(self.first, self.last)}"


def _table(rows, widest=None):
    """A Markdown table; with widest, in columns of even width for a font like that."""
    clean = [[re.sub(r"\s+", " ", str(c)).replace("|", "/") for c in row] for row in rows]
    if widest:
        clean = [[c if len(c) <= widest else c[:widest - 1].rstrip() + "\u2026" for c in row] for row in clean]
        width = [max(len(row[n]) for row in clean) for n in range(len(clean[0]))]
        lines = ["  ".join(c.ljust(w) for c, w in zip(row, width)).rstrip() for row in clean]
        return "\n".join([lines[0], "  ".join("-" * w for w in width), *lines[1:]])
    lines = ["| " + " | ".join(row) + " |" for row in clean]
    return "\n".join([lines[0], "|" + "---|" * len(clean[0]), *lines[1:]])


class Reports:
    def __init__(self, folder, path, facts, ask_model=None, copy=None, note=print, on_start=None, today=None):
        """folder: for the formats and drafts. path: reports.json. facts: workfacts.WorkFacts. ask_model(prompt, schema) returns
        parsed JSON. copy(text) puts a text on the clipboard and says whether it did. on_start() is called before it starts."""
        self.folder, self.path, self.facts, self.ask_model = Path(folder), Path(path), facts, ask_model
        self.copy, self.note, self.on_start, self.today = copy or (lambda text: False), note, on_start or (lambda: None), today or date.today
        self.projects = facts.projects
        self.lock = threading.RLock()
        self.heard = ""
        self.draft, self.draft_at = None, datetime.min     # the last one, which what you say next may be about
        self.open = None       # a question: {"kind": "format" or "project", "until", ...}
        self.before = None     # (what was changed, reports.json, projects.md, a format's name and text): for 'undo that'
        self.fresh = False     # did the last turn change something? Then a bare 'undo that' is about it
        self._shown = ("", "")

    # ================================================================ files
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not what it should be")
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as e:
            if self.path.exists():
                kept = self.path.with_name(f"{self.path.stem}.unreadable-{datetime.now():%Y%m%d-%H%M%S}.json")
                shutil.move(self.path, kept)
                self.note(f"Couldn't read {self.path.name} ({e}). It's kept as {kept.name}.")
            data = {}
        told = [t for t in data.get("told") or [] if isinstance(t, dict) and isinstance(t.get("hours"), (int, float)) and t.get("day")]
        return {**data, "told": [{"project": None, "what": "", **t} for t in told], "understood": data.get("understood") if isinstance(data.get("understood"), dict) else {},
                "drafts": data.get("drafts") if isinstance(data.get("drafts"), dict) else {}}

    def _save(self, **changes):
        with self.lock:
            write_safely(self.path, json.dumps({**self._load(), **changes}, indent=1, ensure_ascii=False))

    def _remember(self, what, name=None):
        """Keeps how everything was, for 'undo that'."""
        def text(path):
            return path.read_text(encoding="utf-8") if path.exists() else None
        file = self._file(name) if name else None
        self.before, self.fresh = (what, self._load()["told"], text(self.projects.path), file, text(file) if file else None), True

    def _undo(self):
        what, told, projects, file, text = self.before
        self.before = self.open = None
        self._save(told=told)
        for path, was in ((self.projects.path, projects), (file, text)):
            if path and was is not None:
                write_safely(path, was)
            elif path and path.exists():
                path.unlink()  # it was made by the change that's undone
        return f"Okay, I took back {what}." + self._again()

    def _file(self, name):
        return self.folder / (re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name).strip(" .")[:60] + ".md")

    def names(self):
        """The reports that there's a format for."""
        there = {f.stem: f for f in sorted(self.folder.glob("*.md")) if f.stem != self.projects.path.stem} if self.folder.exists() else {}
        return list(dict.fromkeys([*STANDARD, *there]))

    def text_of(self, name):
        """The format of a report as text: yours, or the standard one."""
        try:
            return self._file(name).read_text(encoding="utf-8-sig")
        except (OSError, ValueError):
            return STANDARD.get(name, "")

    def _create(self):
        """Puts the standard formats in the folder, so that you can see and edit them."""
        self.folder.mkdir(parents=True, exist_ok=True)
        for name, text in STANDARD.items():
            if not self._file(name).exists():
                write_safely(self._file(name), text)
        if not self.projects.path.exists():
            self.projects.save([])

    def _meant(self, given=None):
        """The name of the report that you mean, or None."""
        names = self.names()
        if hit := next((n for n in sorted(names, key=len, reverse=True) if is_in(n, self.heard)), None):
            return hit
        if re.search(r"\btime ?-?(?:sheets?|cards?|registration)\b", self.heard, re.I):
            return "timesheet"
        given = (_given(given) or "").lower()
        return next((n for n in names if n.lower() == given), None)

    # ================================================================ understanding a format
    def _understood(self, section):
        """What goes in a part, as ask_part() describes it. The model is asked once; what it said is kept."""
        if known := UNDERSTOOD.get(section.key) or self._load()["understood"].get(section.key):
            return known
        try:
            kinds = [self.ask_model(*ask_part(section, piece if section.text else None)).get("kind") for piece in pieces(section)] if self.ask_model else []
        except Exception as e:
            self.note(f"[reports] {type(e).__name__}: {e}")
            return {"how": "user_writes", "kinds": [], "by_project": False, "most": 0}  # not kept: next time it's asked again
        out = part_from(kinds, section)
        self._save(understood={**self._load()["understood"], section.key: out})
        return out

    def _field(self, name, section):
        """What goes in a column: one of FIELDS, or a number for a day of the week."""
        words = _words(name)
        if (day := _weekday(name)) is not None:
            return day
        hits = {f for f, known in _FIELD_NAMES.items() for w in words if w in known.split()}
        if len(hits) == 1:
            return hits.pop()
        if "code" in hits:  # 'Project code'
            return "code"
        key = "column " + " ".join(words)
        if known := self._load()["understood"].get(key):
            return known
        try:
            said = self.ask_model(*ask_column(name, section)).get("field") if self.ask_model else None
        except Exception as e:
            self.note(f"[reports] {type(e).__name__}: {e}")
            return "other"
        said = said if said in FIELDS else "other"
        self._save(understood={**self._load()["understood"], key: said})
        return said

    # ================================================================ filling it
    def _goal(self, id):
        goals = self.facts.goals
        return goals.name(id) if id and goals and goals.get(id) else ""

    def _line(self, f):
        """A fact as a line of a list."""
        due = f.due and date_text(f.due)
        if f.kind == "owed":
            return f"{f.who + ': ' if f.who else ''}{f.text}" + (f" (expected {due})" if due else "")
        said = {"late": f"was due {due}", "blocked": "stuck", "next": f"due {due}", "asked": f"for {f.who}" if f.who else "", "decision": f.more, "done": f.more}.get(f.kind, "")
        return f.text + (f" ({said})" if said else "")

    def _facts_for(self, draft, how):
        out, seen = [], set()
        for kind in how["kinds"]:
            for f in draft.work.facts:
                if f.kind == kind and f.text.lower() not in seen and (not draft.only or f.project == draft.only):
                    seen.add(f.text.lower())
                    out.append(f)
        return out

    def _list(self, facts, how):
        if not facts:
            return ["Nothing noted."]
        groups = {}
        for f in facts:
            groups.setdefault(f.project if how["by_project"] else None, []).append(self._line(f))
        cut = how["most"]
        if len(groups) == 1 and not next(iter(groups)):
            lines = [f"- {line}" for line in next(iter(groups.values()))]
            return lines[:cut] if cut else lines
        out = []
        for project, lines in sorted(groups.items(), key=lambda g: g[0] is None):
            out += ["", f"**{project or 'Other'}**", "", *(f"- {line}" for line in (lines[:cut] if cut else lines))]
        return out[1:]

    def _summary(self, facts, section, how):
        """A few sentences by the model, checked against the facts."""
        if not facts or not self.ask_model:
            return ["Nothing noted."] if not facts else ["(for you to write)"]
        said = {"late": "Late", "blocked": "Stuck", "decision": "Decided", "done": "Finished", "worked_on": "Worked on, not finished", "in_progress": "In progress", "next": "Planned", "owed": "Waiting for",
                "asked": "Asked by others", "meeting": "Meeting"}
        lines = "\n".join(f"- {said[f.kind]}: {self._line(f)}" + (f" [project {f.project}]" if f.project else "") for f in facts[:SUMMARY_FACTS])
        try:
            text = self.ask_model(
                f"Write the part '{section.heading}' of a work report, as the user, in the first person. What it has to be: {section.text or 'a short summary'}\n\nWhat's noted:\n{lines}\n\n"
                f"Write {how['most'] or 'two or three'} plain, factual sentences, with the most important things first. Use only what's noted. Don't add numbers, names, effects or praise, and don't call "
                "something finished that isn't.", {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}}).get("text")
        except Exception as e:
            self.note(f"[reports] {type(e).__name__}: {e}")
            return ["(for you to write)"]
        text = re.sub(r"\s+", " ", str(text or "")).strip()
        made_up = Results._made_up(text, f"{lines} {section.heading} {section.text}")
        if made_up or len(set(_content(text)) & set(_content(lines))) < 2:
            self.note(f"[reports] left out a summary with {', '.join(made_up) or 'nothing from the facts'} in it")
            return ["(for you to write)"]
        return [text]

    def _hours_table(self, draft, section, fields):
        """Rows of hours, added up for what the other columns tell apart."""
        week = [f for f in fields if isinstance(f, int)]
        by_day, by_project = "day" in fields or "weekday" in fields, "project" in fields or "code" in fields
        groups = {}
        for r in sorted(draft.rows, key=lambda r: (r.day if by_day else date.min, r.project is None, (r.project or "").lower())):
            key = (r.day if by_day else None, (r.project if by_project else None), None if by_day or by_project or "what" not in fields else "; ".join(r.what))
            groups.setdefault(key, []).append(r)
        out = [section.columns]
        for (day, project, _), rows in groups.items():
            def total(some):
                return hours_text(sum(r.hours for r in some), any(r.estimated for r in some)) if some else ""
            cells = []
            for f in fields:
                here = [r for r in rows if r.day.weekday() == f] if isinstance(f, int) else rows
                cells.append(total(here) if isinstance(f, int) or f == "hours" else f"{day:%a}, {day:%b} {day.day}" if f == "day" and day else f"{day:%A}" if f == "weekday" and day
                             else project or "(project?)" if f == "project" else self.projects.code(project) if f == "code"
                             else "; ".join(dict.fromkeys(w for r in rows for w in r.what)) if f == "what" else "")
            out.append(cells)
        return out if len(out) > 1 or week else [*out, ["" for _ in fields]]

    def _fact_table(self, draft, section, fields):
        how = self._understood(section)
        rows = [section.columns]
        facts = self._facts_for(draft, how)
        for f in facts[:how["most"] or None]:
            values = {"day": f.day and f"{f.day:%b} {f.day.day}", "weekday": f.day and f"{f.day:%A}", "project": f.project, "code": self.projects.code(f.project), "what": f.text if "who" in fields or "due" in fields else self._line(f),
                      "who": f.who, "due": f.due and f"{f.due:%b} {f.due.day}", "status": f.kind.replace("_", " "), "goal": self._goal(f.goal)}
            rows.append([values.get(x) or "" for x in fields])
        return rows if facts else [*rows, ["" for _ in fields]]

    def _fill(self, draft):
        draft.parts = []
        for section in draft.format.sections:
            section.with_hours = False
            if section.columns:
                fields = [self._field(c, section) for c in section.columns]
                section.with_hours = "hours" in fields or any(isinstance(f, int) for f in fields)
                draft.parts.append((section, (self._hours_table if section.with_hours else self._fact_table)(draft, section, fields)))
                continue
            how = self._understood(section)
            facts = self._facts_for(draft, how)
            draft.parts.append((section, ["(for you to write)"] if how["how"] == "user_writes" else self._summary(facts, section, how) if how["how"] == "summary" else self._list(facts, how)))

    def _make(self, name, first, last, only=None):
        form = read_format(self.text_of(name))
        work = self.facts.collect(first, last, self._load()["told"], form.expected, form.step)
        draft = Draft(name, form, first, last, work, only)
        self._fill(draft)
        self._write(draft)
        self.draft, self.draft_at = draft, datetime.now()
        return draft

    # ================================================================ the draft as a text
    def _body(self, draft, table):
        """The parts as text. table(rows) lays out a table."""
        out = [*draft.format.lead]
        for section, part in draft.parts:
            out += ["", *([f"## {section.heading}", ""] if section.heading else []), *([table(part)] if section.columns else part)]
        return "\n".join(out).strip()

    def _checks(self, draft):
        """What you should look at before you use it: [(short enough to say, all of it)]."""
        out, w = [], draft.work
        if w.trouble:
            out.append((f"The meetings are missing. {w.trouble}", None))
        elif self.facts.meetings is None and draft.has_hours:
            out.append(("It has no meetings, because I can't read your calendar.", None))
        if draft.has_hours:
            loose = self._loose(draft)
            if loose:
                out.append((f"{_count(len(loose), 'entry').replace('entrys', 'entries')} {'has' if len(loose) == 1 else 'have'} no project.", f"No project: {'; '.join(loose)}"))
            if w.unknown and not draft.only:
                days = [f"{hours_text(h)} on {spoken_day(d, self.today()) if (self.today() - d).days > 6 else f'{d:%A}'}" for d, h in w.unknown]
                out.append((f"{hours_text(sum(h for _, h in w.unknown))} working hours have nothing noted: {_join(days[:NAMED])}" + (f", and {len(days) - NAMED} more days" if len(days) > NAMED else "") + ".",
                            f"Working hours with nothing noted: {', '.join(days)}"))
            if w.no_hours and not draft.only:
                out.append((f"You worked on something on {_join(f'{d:%A}' for d in w.no_hours[:NAMED])}, but I counted no hours for it.", None))
            if w.left_out >= 0.25 and not draft.only:
                out.append((f"Your own blocks in the calendar aren't counted: {_hours(round(w.left_out * 4) / 4)}.", None))
            if any(r.estimated for r in draft.rows):
                out.append(("", "Hours with a ~ are estimates: what was left of the working day after your meetings, divided over what you worked on that day"))
            uses = [f for s, _ in draft.parts if s.with_hours for f in (self._field(c, s) for c in s.columns)]
            if "code" in uses and (missing := [p for p in dict.fromkeys(r.project for r in draft.rows) if p and not self.projects.code(p)]):
                out.append((f"I don't know the code of {_join(missing[:NAMED])}" + (f" and {len(missing) - NAMED} more" if len(missing) > NAMED else "") + ".", f"No code: {', '.join(missing)}"))
        mine = [s.heading for s, part in draft.parts if part == ["(for you to write)"]]
        if mine:
            out.append((f"{_join(mine)} {'is' if len(mine) == 1 else 'are'} for you to write.", None))
        return out

    @staticmethod
    def _loose(draft):
        """What has no project, longest hours first."""
        hours = {}
        for r in draft.rows:
            if not r.project:
                for w in r.what:
                    hours[w] = hours.get(w, 0) + r.hours
        return sorted(hours, key=lambda w: -hours[w])

    def _write(self, draft):
        """Writes the file. One that you changed is kept under another name."""
        folder, checks = self.folder / "drafts", self._checks(draft)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{self._file(draft.name + (f' {draft.only}' if draft.only else '')).stem} {draft.first:%Y-%m-%d}{'' if draft.first == draft.last else f' to {draft.last:%Y-%m-%d}'}.md"
        text = f"# {draft.title()}\n\n{self._body(draft, _table)}\n"
        if checks:
            text += "\n---\n\nTo check before you use this (leave this part out):\n\n" + "".join(f"- {(full or short).rstrip('.')}\n" for short, full in checks)
        prints = self._load()["drafts"]
        if path.exists() and hashlib.md5(path.read_bytes()).hexdigest() != prints.get(path.name):
            path.replace(path.with_name(f"{path.stem} until {datetime.now():%Y%m%d-%H%M%S}.md"))
        write_safely(path, text)
        self._save(drafts={**{k: v for k, v in prints.items() if (folder / k).exists()}, path.name: hashlib.md5(path.read_bytes()).hexdigest()})
        draft.path = path

    def _to_paste(self, draft):
        """What goes on the clipboard: a table so that Excel and web forms take it in cells, or the text without marks."""
        def cells(rows):
            # a title from an invitation that starts like a formula must not become one
            return "\n".join("\t".join(("'" if re.match(r"[=+@-]", str(c)) else "") + re.sub(r"\s+", " ", str(c)) for c in row) for row in rows)
        first, part = draft.parts[0] if draft.parts else (None, None)
        if first and first.columns:
            return cells(part)
        return draft.title() + "\n\n" + re.sub(r"\n{3,}", "\n\n", re.sub(r"\*\*(.+?)\*\*", r"\1", re.sub(r"^#+ ", "", self._body(draft, cells), flags=re.M)))

    def shown(self, answer):
        """The draft that goes with an answer it just gave, for the quick bar. Not read aloud. '' when there's none."""
        return self._shown[1] if self._shown[0] and self._shown[0] in answer else ""

    def _present(self, draft, said):
        body = self._body(draft, lambda rows: f"```\n{_table(rows, CELL)}\n```")
        self._shown = (said, f"**{draft.title()}**\n\n{re.sub(r'^## ', '### ', body, flags=re.M)}")
        return said

    # ================================================================ what the model can call
    def _when(self, day, form):
        today = self.today()
        if found := days_meant(self.heard, today):
            return found
        ahead = period(self.heard, today)  # 'next week'
        return (ahead.first, ahead.last) if ahead and ahead.first > today else days_meant(_given(day), today) or usual_days(form.covers, today)

    def draft_report(self, report=None, days=None):
        name = self._meant(report)
        if not name:
            return f"Which report do you mean: {_join(self.names())}?"
        self._create()
        self.on_start()
        form = read_format(self.text_of(name))
        first, last = self._when(days, form)
        if first > self.today():
            return "Those days are still to come, so there's nothing to report yet."
        rest = " ".join(w for w in _words(self.heard) if w not in _words(name))
        only = next((p for p in sorted(self.facts.project_names(), key=len, reverse=True) if is_in(p, rest)), None)
        try:
            draft = self._make(name, first, last, only)
        except OSError as e:
            self.note(f"[reports] {e}")
            return "I couldn't write the draft. Close it if it's open somewhere, and ask me again."
        self.before = self.open = None
        said = f"Your {name}{f' for {only}' if only else ''} for {self._period_name(first, last)} is drafted"
        if draft.has_hours:
            guessed = sum(r.guessed for r in draft.rows)
            total = sum(r.hours for r in draft.rows)
            said += f": {_hours(total)}" + (f", {'all' if guessed == total else hours_text(guessed)} of them estimated" if guessed else "")
        copied = self.copy(self._to_paste(draft))
        said += f". It's {'on the clipboard and ' if copied else ''}in the folder reports."
        said += "".join(f" {short}" for short, _ in self._checks(draft)[:4] if short)
        first_time = name in STANDARD and name not in self._load().get("introduced", [])
        if first_time:
            self._save(introduced=[*self._load().get("introduced", []), name])
            if self.text_of(name).strip() == STANDARD[name].strip():
                said += " This is a standard layout: paste yours, and I'll use that."
        return self._present(draft, said + self._ask_project(draft))

    def _period_name(self, first, last):
        today, monday = self.today(), self.today() - timedelta(days=self.today().weekday())
        if first == last:
            return spoken_day(first, today)
        for name, start in (("this week", monday), ("last week", monday - timedelta(days=7))):
            if (first, last) == (start, start + timedelta(days=6)):
                return name
        return f"{date_text(first)} to {date_text(last)}"

    def _ask_project(self, draft):
        """The one question at the end: where something without a project belongs."""
        self.open = None
        loose = self._loose(draft) if draft.has_hours else []
        if not loose:
            return ""
        self.open = {"kind": "project", "what": loose[0], "until": datetime.now() + ANSWER_WITHIN}
        return f" Which project is {loose[0]} for?"

    def _recent(self):
        return self.draft if self.draft and datetime.now() - self.draft_at < GOES_ON else None

    def _again(self):
        """Makes the last draft again after a change, if it's still the subject. Returns what to add to the answer."""
        draft = self._recent()
        if not draft:
            return ""
        try:
            draft = self._make(draft.name, draft.first, draft.last, draft.only)
        except OSError as e:
            self.note(f"[reports] {e}")
            return " The draft itself is still the old one, because its file couldn't be written."
        copied = self.copy(self._to_paste(draft))
        total = f" It's {_hours(sum(r.hours for r in draft.rows))} now." if draft.has_hours else ""
        return f" The {draft.name} is updated{', also on the clipboard' if copied else ''}.{total}"

    def _changed(self, said):
        """The answer to a change, with the new draft under it."""
        said += self._again()
        draft = self._recent()
        return self._present(draft, said + self._ask_project(draft)) if draft else said

    # ---- hours and projects
    def _day_said(self, day):
        """The day that hours are for: in your words, or what the model made of them. Within the draft, if one is open."""
        draft, today = self._recent(), self.today()
        for text in (self.heard, _given(day) or ""):
            if m := re.search(r"\b(" + "|".join(_WEEKDAYS) + r")\b", text.lower()):
                if draft and (fits := [d for n in range((draft.last - draft.first).days + 1) if (d := draft.first + timedelta(days=n)).weekday() == _WEEKDAYS.index(m[1])]) and len(fits) == 1:
                    return fits[0]
                if today.weekday() == _WEEKDAYS.index(m[1]) and not re.search(r"\blast\b", text, re.I):
                    return today
            if found := past_day(text, today):
                return found
        return None

    def _project_said(self, project):
        """(the project that you named, or None; was it one that's known?)"""
        names = self.facts.project_names()
        draft = self._recent()
        names += [r.project for r in draft.rows if r.project and r.project not in names] if draft else []
        given = _given(project) or ""
        for text in (given, self.heard):
            if text and (hits := [n for n in names if is_in(n, text)]) and (text is self.heard or any(_same_word(w, h) for w in _content(given) or _words(given) for h in _words(self.heard))):
                return max(hits, key=len), True
        if re.search(r"\b(?:not work|isn'?t work|no work|private|personal)\b", self.heard, re.I) and not given or given.lower() in ("not work", "private", "personal"):
            return NOT_WORK, True
        words = _words(given)
        said = bool(words) and all(any(_same_word(w, h) for h in _words(self.heard)) for w in words)
        return (re.sub(r"^the\s+|\s+project$", "", given, flags=re.I).strip()[:40] or None if said else None), False

    def tell(self, entries, what):
        """Keeps hours that you told, which replace what's known about that project on that day: [{"day", "project", "hours", "what"}].
        what: what this changes, for 'undo that'."""
        self._remember(what)
        told, oldest = self._load()["told"], (self.today() - timedelta(days=KEEP_DAYS)).isoformat()
        for e in entries:
            told = [t for t in told if not (t["day"] == e["day"] and t["project"] == e["project"] and (e["project"] or t["what"] == e["what"]))] + [e]
        self._save(told=[t for t in told if t["day"] >= oldest])

    def note_hours(self, hours=None, project=None, day=None, what=None):
        said = hours_in(self.heard)
        if len(said) != 1:
            try:
                given = float(hours)
            except (TypeError, ValueError):
                given = None
            if given is None or given not in said and str(hours) not in self.heard:
                return "How many hours were that?"
            said = [given]
        if not 0 <= said[0] <= 24:
            return "A day has 24 hours, so that can't be right. I noted nothing."
        when = self._day_said(day) or (None if self._recent() else self.today())
        if not when:
            return "Which day is that for?"
        name, _ = self._project_said(project)
        text = _given(what) or ""
        if text and not any(_same_word(w, h) for w in _content(text) for h in _words(self.heard)):
            text = ""  # made up
        if name is None:
            text = text or _given(project) or ""
            if not text:
                return "Which project is that for?"
            name = self.projects.find(text, None, self.facts.project_names())
        if name and is_in(text or "-", name):
            text = ""
        entry = {"day": when.isoformat(), "project": name, "hours": said[0], "what": text[:1].upper() + text[1:]}
        self.tell([entry], f"the {_hours(said[0])} for {name or text}")
        answer = f"Noted: {_hours(said[0])} for {name or text} on {when:%A}, {date_text(when)}."
        if not self._recent():
            if not name:
                self.open = {"kind": "project", "what": entry["what"], "until": datetime.now() + ANSWER_WITHIN}
                answer += " Which project is that for?"
            return answer
        return self._changed(answer)

    def set_project(self, project=None, code=None, belongs=None):
        name, _ = self._project_said(project)
        given = [belongs] if isinstance(belongs, str) else belongs if isinstance(belongs, list) else []
        asked = self.open["what"] if self.open and self.open["kind"] == "project" else None
        code = _given(code)
        if code and re.sub(r"\W+", "", code).lower() not in re.sub(r"\W+", "", self.heard).lower():
            code = None  # made up
        draft, things = self._recent(), []
        titles = list(dict.fromkeys(w for r in draft.work.rows for w in r.what)) if draft else []
        for text in filter(None, map(_given, given)):
            if name and is_in(text, name) or code and code in text:
                continue
            hits = [t for t in titles if is_in(text, t)]
            if hits or all(any(_same_word(w, h) for h in _words(self.heard)) for w in _words(text)):
                things += hits if len(hits) == 1 else [text]
        if not name:
            return "Which project do you mean?"
        if not things and not code:
            things = self._things_named(name, titles, asked)
            if things is None and re.search(r"\bcodes?\b", self.heard, re.I):
                return f"What's the code of {name}?"
            if things is None:
                return f"Which meeting, task or document do you mean? Say its title and the project, like: {(titles or ['the design review'])[0]} is for {name}."
        if not code and not things:
            return f"What do you want me to know about {name}: its code, or what belongs to it?"
        self._remember(f"what you said about {name}")
        name = self.projects.set(name, code, things)
        self._projectless(things, name)
        self.open = None
        said = [f"the code of {name} is {code}"] if code else []
        said += [f"{_join(things)} {'is' if len(things) == 1 else 'are'} left out of reports" if name == NOT_WORK else f"{_join(things)} belong{'s' if len(things) == 1 else ''} to {name}"] if things else []
        return self._changed(f"Noted: {' and '.join(said)}.")

    def _things_named(self, name, titles, asked):
        """What you said belongs to a project, when the model left it out: [titles], or None when that isn't clear. asked: what
        it just asked about, which is meant when you name nothing else."""
        rest = [w for w in _content(self.heard) if w not in self._ANSWER and not any(_same_word(w, n) for n in _words(name))]
        if not rest:
            return [asked] if asked else []
        fits = {t: sum(any(_same_word(w, v) for v in _words(t)) for w in rest) for t in dict.fromkeys([*([asked] if asked else []), *titles])}
        most = max(fits.values(), default=0)
        hits = [t for t in fits if fits[t] == most]
        return hits if most and len(hits) == 1 else None

    def _projectless(self, things, name):
        """Hours that you told without a project get this one."""
        told = self._load()["told"]
        for t in told:
            if not t["project"] and any(is_in(x, t["what"]) for x in things):
                t["project"] = name
        self._save(told=[t for t in told if t["project"] != NOT_WORK])

    # ---- the formats
    def change_report_format(self, report=None, change=None):
        """The model writes the format again, the code says what's different, and it's used after your yes."""
        name = self.open["name"] if self.open and self.open["kind"] == "format" else self._meant(report)
        if not name and (draft := self._recent()) and not _given(report):
            name = draft.name
        if not name:
            name = re.sub(r"\b(?:the|my|a|new|format|template|layout)\b", " ", _given(report) or "", flags=re.I)
            name = re.sub(r"\s+", " ", name).strip().lower()
            if not name or not all(any(_same_word(w, h) for h in _words(self.heard)) for w in _words(name)):
                return f"Which report do you mean: {_join(self.names())}? Or give me a name for a new one."
        if not self.ask_model:
            return None
        self.on_start()
        old = self.open["text"] if self.open and self.open["kind"] == "format" else self.text_of(name)
        was = read_format(old)
        parts = layout_in(self.heard)
        if len(parts) == 1 and not parts[0].heading and was.sections:
            parts[0].heading = was.sections[0].heading
        if not parts:
            prompt, schema = ask_changes(name, was, self.heard)
            changes = self.ask_model(prompt, schema).get("changes")
            if wrong := wrong_with(was, changes, self.heard):
                changes = self.ask_model(f"{prompt}\n\nYou wrote: {json.dumps(changes)}\nThat's wrong. {wrong}", schema).get("changes")
            parts = apply_changes(was, changes)
        new = write_format(Format(was.title or name[:1].upper() + name[1:], was.lead, parts, {**was.settings, **settings_said(self.heard, not old)}))
        now = read_format(new)
        if not now.sections or not any(s.heading or s.columns for s in now.sections):
            return "I couldn't work out that format, so nothing has changed. Name the headings or the columns that you want, in their order."
        if [vars(s) for s in was.sections] == [vars(s) for s in now.sections] and was.settings == now.settings and was.lead == now.lead and was.title == now.title:
            return "I don't see what has to change for that. Name the heading or the column, and what should happen to it."
        self.open = {"kind": "format", "name": name, "text": new, "until": datetime.now() + ANSWER_WITHIN}
        said = f"The {name} would then have: {'; '.join(self._parts_said(now))}.{self._settings_said(was, now)}"
        still = {x for s in now.sections for x in (s.heading.lower(), s.text)}  # one with a new heading isn't gone
        gone = [s.heading for s in was.sections if s.heading and s.heading.lower() not in still and s.heading not in still and not (s.text and s.text in still)] if old else []
        said += (f" No longer in it: {_join(gone)}." if gone else "") + " Shall I use that from now on?"
        self._shown = (said, f"```\n{new.strip()}\n```")
        return said

    @staticmethod
    def _parts_said(form):
        return [(s.heading or "a table") + (f", a table with {_join(s.columns)}" if s.columns else "") for s in form.sections]

    @staticmethod
    def _settings_said(was, now):
        return "".join(f" {k[:1].upper() + k[1:]}: {v}." for k, v in now.settings.items() if was.settings.get(k) != v)

    def _use_format(self):
        name, text = self.open["name"], self.open["text"]
        self.folder.mkdir(parents=True, exist_ok=True)
        self._remember(f"the change to the {name}", name)
        write_safely(self._file(name), text)
        self.open = None
        draft = self._recent()
        if draft and draft.name == name:
            self.on_start()
            return self._changed("Okay, I'll use that from now on.")
        return f"Okay, I'll use that from now on. Say, draft my {name}, to see it."

    def show_report_format(self, report=None):
        name = self._meant(report) or (self._recent().name if self._recent() else None)
        if not name:
            return f"I have formats for these reports: {_join(self.names())}."
        text = self.text_of(name)
        said = f"The {name} has: {'; '.join(self._parts_said(read_format(text)))}."
        self._shown = (said, f"```\n{text.strip()}\n```")
        return said

    # ================================================================ for the toolbox (toolbox.py says what each of these is for)
    _ABOUT = re.compile(r"\btime ?-?(?:sheets?|cards?|registration)\b|\b(?:status|progress|weekly|monthly|daily|project|activity|work|team|manager'?s?) (?:reports?|updates?)\b|\breports?\b.*\b(?:format|template|layout|sections?|columns?|draft)\b|"
                        r"\b(?:draft|format|template|layout)\b.*\breports?\b|\b(?:project|charge|billing|customer) (?:codes?|numbers?)\b|\bthe code (?:for|of)\b|\bbillable\b", re.I)
    _SPENT = re.compile(r"\b(?:spent|spend|worked|work|took (?:me|us)|log|book|note|put|charge|count|record|add)\b", re.I)
    _NOT_HOURS = re.compile(r"\bremind\w*\b|\b(?:in|within|every|for the next|after|before) (?:\w+ ){0,3}(?:hours?|minutes)\b|\bper week\b|\ba week\b|\?\s*$|^\W*(?:how|what|when|should|can i)\b", re.I)
    _GOES_ON = re.compile(r"\b(?:hours?|minutes|projects?|codes?|belongs?|sections?|parts?|headings?|columns?|format|layout|report|draft|not work|private|is (?:for|part of)|was (?:for|only)|were for|leave out|left out|remove|"
                          r"add|move|put|change|rename|instead|estimates?|" + "|".join(_WEEKDAYS) + r")\b", re.I)
    _LATER = re.compile(r"^\W*(?:not now|later|skip(?: (?:it|this|that))?|i don'?t know|no idea|none|no project|leave it|never ?mind|no,? thanks?(?: you)?|no)[\s.!]*$", re.I)

    _ANSWER = frozenset("project work working not isn't private personal belong belongs belonged part count counts leave left out one ones think should goes go under yes no okay sure guess probably".split())

    def command(self, text, now=None):
        self.heard, (fresh, self.fresh) = text.replace("\u2019", "'"), (self.fresh, False)
        text = self.heard
        if fresh and self.before and _UNDO.match(text):
            return self._undo()
        if self.open and datetime.now() > self.open["until"]:
            self.open = None
        if not self.open:
            return None
        if self.open["kind"] == "format":
            if _YES.match(text) and _YES_START.match(text):
                return self._use_format()
            if (no := _NO.match(text)) and not text[no.end():].strip(" .!"):
                self.open = None
                return "Okay, the format stays as it was."
            return None
        if self._LATER.match(text):
            self.open = None
            return "Okay, I left it without a project."
        # 'Northwind', as the answer to which project it is
        name, known = self._project_said(None)
        if known and len(text.split()) <= len(name.split()) + 5 and not re.search(r"\?|^\W*(?:what|who|when|where|how|why|show|tell|draft|open)\b|\bnot\b(?! work)|n't\b(?! work)|\d", text, re.I) and self._things_named(name, [], self.open["what"]):
            return self.set_project(name)
        return None

    def drop_question(self):
        self.fresh, self.open = False, None

    def _tells_hours(self, text):
        return bool(hours_in(text)) and bool(self._SPENT.search(text)) and not self._NOT_HOURS.search(text)

    def _is_about_draft(self, text):
        return bool(self._recent()) and bool(self._GOES_ON.search(text) or hours_in(text))

    def gives_layout(self, text):
        """Does this say what a report has to look like? Then it may be long, or go on over several lines."""
        first = text[:300]
        return (len(text) <= 4000 and bool(re.search(r"\b(?:format|layout|template|looks? like|headings|sections|columns)\b", first, re.I))
                and bool(re.search(r"\btime ?-?sheets?\b|\b(?:my|our|a new|the new) (?:\w+ ){0,2}(?:reports?|updates?)\b", first, re.I) or any(is_in(n, first) for n in self.names()))
                and not re.search(r"^\W*(?:write|summari[sz]e|translate|fix|correct|improve|proofread|rewrite|reply)\b", first, re.I))

    def about(self, text):
        text = text.replace("\u2019", "'")
        if self.open and self.heard and text.startswith(self.heard):
            return True
        return bool(self._ABOUT.search(text) or self._tells_hours(text) or self._is_about_draft(text)) or any(is_in(n, text) for n in self.names() if n not in STANDARD)

    def instead_of(self, text):
        out = set()
        if self._ABOUT.search(text) or self.open:
            out |= {"create_results", "week_of_work", "weekly_review", "what_i_did", "log_activity"}
        if self._tells_hours(text) or self._is_about_draft(text) and hours_in(text):
            out |= {"log_activity", "what_i_did", "find_free_time", "show_meetings"}
        return out

    def context(self, text="", now=None):
        draft = self._recent()
        out = ("The reports that you can draft for the user: " + ", ".join(self.names()) + f". Their projects: {', '.join(self.facts.project_names()) or '(none yet)'}.")
        if draft:
            out += f" You just drafted the {draft.name} for {self._period_name(draft.first, draft.last)}."
            if draft.has_hours:
                out += " Its hours:\n" + "\n".join(f"- {r.day:%A}: {r.project or '(no project)'}, {hours_text(r.hours)} hours: {'; '.join(r.what)}"[:140] for r in draft.rows[:30])
        if self.open and self.open["kind"] == "project":
            out += f"\nYou just asked the user which project this is for: {self.open['what']}. If they answer that, call set_project. If they talk about something else, don't."
        if self.open and self.open["kind"] == "format":
            out += f"\nYou just showed the user a new format for the {self.open['name']}, and asked if it's right. If they want it different, call change_report_format."
        return out

    @property
    def tools(self):
        report = ("string", "The report: " + ", ".join(self.names()), True)
        return [
            Tool("draft_report", "Draft a report about the user's work for them to hand in, such as their timesheet or status report, from what is noted.", self.draft_report, {
                "report": report, "days": ("string", "The days it's about, in the user's words, like 'last week'. Empty if they said none", False)}),
            Tool("note_hours", "Note or correct how many hours the user worked on a project on a day, when they say a number of hours.", self.note_hours, {
                "hours": ("number", "The hours, like 2.5", True), "project": ("string", "The project, if they named one", False),
                "day": ("string", "The day in the user's words. Empty if they said none", False), "what": ("string", "What they did, if they said so", False)}),
            Tool("set_project", "Remember the code of a project, or that a meeting, task or document belongs to a project, or is not work.", self.set_project, {
                "project": ("string", "The project, or 'not work' for something private", True), "code": ("string", "The code, only if they said one", False),
                "belongs": ({"type": "array", "items": {"type": "string"}}, "The titles of the meetings, tasks or documents that belong to it, only if they named some", False)}),
            Tool("change_report_format", "Change what a report looks like from now on: its sections, columns, order, period or rounding. Or use a layout that the user gives, or make a new kind of report.",
                 self.change_report_format, {"report": ("string", "The report: " + ", ".join(self.names()) + ". Or a name for a new one", True)}),
            Tool("show_report_format", "Tell which sections and columns a report has now.", self.show_report_format, {"report": ("string", "The report", False)}),
        ]
