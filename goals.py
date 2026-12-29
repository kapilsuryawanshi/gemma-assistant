"""Your goals, such as the objectives in your yearly appraisal form, kept in goals.md in the assistant's folder.

goals.md is yours: paste your goals in as they are, in any layout, and edit them any time. This file

    reads it     each line is an objective, an item under one, a measure (KPI) or something else. What a
                 heading or a label makes clear is decided here; the model sorts the other lines. It only
                 sorts them: titles, weightages and dates are taken from your own text, so none can be made up
    numbers it   G3 is an objective and G3.2 an item under it. You confirm them once. Then the IDs are written
                 into goals.md, in front of the lines they belong to. An ID stays with its line when you
                 change the wording, and is never given to another goal, also when a goal is removed
    knows it     index() is the short list that's always in the assistant's context, and block() is the
                 full text of a goal, for when it's being talked about

Everything that's tracked about a goal should refer to its ID. goals.json holds the confirmed goals (also
those you removed, so old references keep their meaning) and how each line was read. goals-outline.md shows
the result, to check. Nothing in here needs the microphone, the voice or assistant.py.
"""

import calendar
import codecs
import difflib
import hashlib
import json
import os
import re
import shutil
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from tasks import _ADVICE, _NO, _YES, _YES_START, _content, _count, _given, _join, _same_word, parse_due
from toolbox import Tool

LINES_AT_ONCE = 25     # most lines the model sorts in one call
LINE_CHARS = 160       # how much of a line the model sees
TITLE_CHARS = 80       # a longer title is cut in the index and in speech
BLOCK_CHARS = 1500     # most text about one goal that goes along with a message
ANSWER_WITHIN = timedelta(minutes=10)  # how long 'yes' can be about the goals that were just read
SAME_WORDING = 0.75    # how alike two lines are when one is an edit of the other (0-1)

TEMPLATE = """<!--
Paste your goals below, in any layout: the objectives of your appraisal form with their weightage,
sub-items, KPIs and due dates, or goals of your own. Save the file, then say "read my goals".

The assistant tells you what it found. When you say yes, it puts an ID in front of each goal, like
[G3], and in front of each item under it, like [G3.2]. Leave the IDs where they are when you edit
the text. This comment is ignored.
-->

# My role and responsibilities


# My goals

"""

KINDS = ("objective", "item", "measure", "detail", "other")

_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_MARKER = re.compile(r"\s*(?:(?:[-*+\u2022\u25aa\u25cf\u25e6\u00b7\u2013]|o(?=\s)|#{1,6}|\(?\d{1,2}(?:\.\d{1,2})*[.)]|\d{1,2}(?:\.\d{1,2})+|"
                     r"\(?[a-zA-Z][.)]|\(?[ivxIVX]{1,4}[.)])\s+)*")
_TAG = re.compile(r"\[(G\d+(?:\.\d+)?)\]\s*", re.I)
_RULE = re.compile(r"^[\s|:=_*-]*$")  # a line that only draws something
_HEADING = re.compile(r"\s*(#{1,6})\s")
_ROLE_HEADING = re.compile(r"^(?:my |the |key )?(?:roles?|responsibilit)[^.]{0,50}$", re.I)
_BARE_NUMBER = re.compile(r"^\(?\d+(?:\.\d+)?\s*%?\)?$")
# Labels of the columns or lines in a form: they say what comes next, and aren't goals themselves.
_LABELS = {
    "objective": r"(?:(?:key |main |annual |my |performance |business )*(?:objectives?|goals?)|kras?|key result areas?|goal title)",
    "item": r"(?:sub[- ]?(?:items?|objectives?|goals?|tasks?|points?|bullets?)|key (?:actions?|activities|results?)|action items?|activities|description)",
    "measure": r"(?:kpis?|key performance indicators?|measures?(?:ments?)?(?: criteria| of success)?|success (?:criteria|measures?)|metrics?|targets?)",
    "final": r"(?:final|revised|overall) weight(?:age|ing)?s?",
    "weight": r"weight(?:age|ing)?s?",
    "due": r"(?:due(?: dates?)?|deadlines?|timelines?|target dates?|time ?frames?|durations?|end dates?|completion dates?)",
    "other": r"(?:employee(?: name)?|name|s\.? ?no\.?|sr\.? ?no\.?|no\.?|#|comments?|remarks?|status|self[- ]rating|rating|manager'?s? comments?)"}
_LABEL = {kind: re.compile(rf"^{words}\s*(?:\(?%\)?|\(in %\))?\s*:?$", re.I) for kind, words in _LABELS.items()}
_LABELLED = {kind: re.compile(rf"^{_LABELS[label]}\s*(?:\(?%\)?)?\s*[:=\u2013-]\s*\S", re.I)
             for kind, label in (("measure", "measure"), ("detail", "final"), ("detail ", "weight"), ("detail  ", "due"), ("item", "item"))}
_ONLY_DETAIL = re.compile(rf"^(?:(?:{_LABELS['final']}|{_LABELS['weight']})\W*\d+(?:\.\d+)?\s*%?\W*)+$|^(?:due|deadline)\b(?! dilig)", re.I)

_NUMBER = r"(\d{1,3}(?:\.\d+)?)"
_FINAL = re.compile(rf"\b(?:final|revised|overall)(?: weight(?:age|ing)?)?s?\b[^\d\n]{{0,8}}{_NUMBER}\b\s*%?", re.I)
_WEIGHT = re.compile(rf"\bweight(?:age|ing)?s?\b[^\d\n]{{0,8}}{_NUMBER}\b\s*%?|\b{_NUMBER}\s*%\s*weight(?:age|ing)?\b", re.I)
_OWN_WEIGHT = re.compile(rf"[(\[:|\u2013\u2014-]\s*{_NUMBER}\s*%\s*[)\]]?\s*[.;]?\s*$")  # 'Delivery (25%)', not 'cut costs by 25%'
_OBJECTIVE_LABEL = re.compile(r"^(?:key |main )*(?:objective|goal|kra)s?\s*(?:#?\s*\d+\s*[:.)\u2013\u2014-]*|[:\u2013\u2014-])\s*(?=\S)", re.I)
_MEASURE_LABEL = re.compile(rf"^{_LABELS['measure']}\s*\d*\s*[:=\u2013-]\s*(?=\S)", re.I)

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|"
          r"nov(?:ember)?|dec(?:ember)?)\b\.?")
_YEAR = r"(\d{4}|'?\d{2})\b"
_DATES = [  # (pattern, the groups with day, month and year)
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), (3, 2, 1)),
    (re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4}|\d{2})\b"), (1, 2, 3)),
    (re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{4})\b"), (1, 2, 3)),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?:of )?{_MONTH}[\s,-]*{_YEAR}", re.I), (1, 2, 3)),
    (re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I), (2, 1, 3)),
    (re.compile(rf"\b{_MONTH}[\s,'-]*(\d{{4}}|(?<=')\d{{2}}|(?<=-)\d{{2}})\b", re.I), (None, 1, 2)),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?:of )?{_MONTH}", re.I), (1, 2, None)),
    (re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I), (2, 1, None)),
    (re.compile(rf"(?:\b(?:by|due|until|till|before|end of|to|in)|[:\u2013-])\s+(?:the )?(?:end of )?{_MONTH}", re.I), (None, 1, None))]
# A time that names no certain day. It's kept in your words: a quarter depends on when your company's year starts.
_VAGUE = re.compile(r"\b(?:(?:end of |by )?(?:Q[1-4]|H[12])(?:[\s,'-]*(?:FY)?[\s'-]*\d{2,4}(?:-\d{2,4})?)?|FY[\s'-]*\d{2,4}(?:\s*[-/]\s*\d{2,4})?|"
                    r"(?:first|second|third|fourth|1st|2nd|3rd|4th) (?:quarter|half)|(?:the )?(?:year[- ]end|end of (?:the )?(?:financial |fiscal )?year)|"
                    r"(?:in|within|for) \d{1,2} (?:weeks?|months?|quarters?))\b", re.I)

# ---- what you say
_GOAL_TALK = re.compile(r"\b(?:goals?|objectives?|appraisals?|kras?|weightage|g ?\d+)\b", re.I)
_SPOKEN_NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_NUM = r"(\d{1,2}|" + "|".join(_SPOKEN_NUMBERS) + ")"
_SPOKEN_ID = re.compile(rf"\b(?:g|gee|goal|objective)(?: number)?[\s-]*{_NUM}(?:\s*(?:\.|\bpoint\b|\bdot\b)\s*{_NUM})?\b(?!\s*%)", re.I)
_PLEASE = r"^\s*(?:(?:please|hey|okay|ok|so|and|now|can you|could you|would you)[\s,]+)*"
_READ = re.compile(_PLEASE + r"(?:re-?read|read|check|load|look (?:at|through)|go through|import|update) (?:in |through |over )?(?:my |the )?"
                   r"(?:new |updated |appraisal )*(?:goals?|objectives?)(?:[ .]?(?:file|md|document))*(?: again| file| now)*[\s.!]*(?:please)?[\s.!]*$", re.I)
_CONFIRM = re.compile(_PLEASE + r"(?:yes[\s,]+)?(?:(?:confirm|accept|approve|save) (?:my |the |these |those )?(?:goals?|objectives?)|"
                      r"(?:my |the |these |those )?(?:goals?|objectives?) (?:are|look|is|looks) (?:all )?(?:right|correct|good|fine|okay|ok))[\s.!]*$", re.I)
_LIST = re.compile(_PLEASE + r"(?:what are|list|show(?: me)?|tell me|read(?: me| out))\s+(?:all )?(?:of )?my (?:goals|objectives)[\s.?!]*(?:please)?[\s.?!]*$", re.I)


_PROGRESS = re.compile(r"\b(?:how (?:much|far)|on track|progress|finish(?:ed)?|done|left|completed?|status|how am i doing)\b", re.I)
_TAKE_ON = re.compile(r"\b(?:my|your) (?:job|role)|\bresponsib|\bsay (?:no|yes)\b|\b(?:asked|asking|wants?) me to\b|"
                      r"\btak(?:e|ing) (?:(?:it|this|that) )?on\b", re.I)


# ================================================================ the text of goals.md

def read_text(path):
    """(text, encoding): Notepad and Word may save something else than UTF-8. Line ends are kept."""
    raw = Path(path).read_bytes()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16"), "utf-16"
    try:
        return raw.decode("utf-8-sig"), "utf-8-sig" if raw.startswith(codecs.BOM_UTF8) else "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace"), "utf-8"


def write_file(path, text, encoding="utf-8"):
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_bytes(text.encode(encoding))
    os.replace(tmp, path)


@dataclass
class Piece:
    """A line of goals.md, or a cell when the line is a row of a table."""
    start: int           # where its text begins in the file (its ID, if there is one, goes here)
    text: str            # without the bullet, number or ID in front
    shown: str           # with them, as the model sees it
    tag: str = None      # the ID in front of it
    kind: str = None     # one of KINDS or 'role', when the text itself makes that clear
    column: str = None   # the label above it, in a table: 'weight', 'final', 'due', ...
    style: str = ""      # its indentation and kind of bullet or number: lines at one level share it

    @property
    def key(self):
        return _norm(self.text)


def _plain(text):
    return re.sub(r"[*_]{2,}|`", "", text).strip()


def _norm(text):
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def pieces(text):
    """The lines and table cells of goals.md, in order."""
    text = _COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), text)
    out, columns, role, start = [], {}, 0, 0  # role: the level of the heading about your role we're under
    for line in text.splitlines(keepends=True):
        at, start = start, start + len(line)
        line = line.rstrip("\r\n")
        if not line.strip() or _RULE.match(line):
            continue
        piped = line.lstrip().startswith("|")
        table = piped or "\t" in re.sub(r"^\s*\S{0,3}\t", "", line.rstrip()) and "\t" in line.strip() or bool(columns and "\t" in line)
        cells = re.finditer(r"[^|]+" if piped else r"[^\t]+", line) if table else [re.match(r".*", line)]
        row = []
        for m in cells:
            cell = m.group()
            if not re.search(r"\w", cell):
                continue
            marker = _MARKER.match(cell).group() if not _BARE_NUMBER.match(cell.strip()) else re.match(r"\s*", cell).group()
            if not re.search(r"\w", cell[len(marker):]):  # only '1.': the number of the next cell
                continue
            begin, tag = m.start() + len(marker), None
            words = cell[len(marker):]
            if t := _TAG.match(words):
                tag, words = t.group(1).upper(), words[t.end():]
            words = words.strip()
            if not words:
                continue
            style = re.sub(r"[a-zA-Z]", "a", re.sub(r"\d+", "1", marker)) + ("**" if words.startswith("**") else "")
            number = line[:m.start()].count("|" if piped else "\t")
            row.append((number, Piece(at + begin, words, (marker.replace("\t", "  ") + words).rstrip(), tag,
                                         style=style if style.strip() and not table else "")))
        if not row:
            continue
        labels = {n: next((k for k, r in _LABEL.items() if r.match(p.text.strip("* "))), None) for n, p in row}
        if table and len(row) > 1 and sum(bool(k) for k in labels.values()) * 2 > len(row):
            columns = {n: k for n, k in labels.items() if k}  # the row with the column names
            for _, p in row:
                p.kind = "other"
        elif not table:
            columns = {}
        for i, (n, p) in enumerate(row):
            if h := _HEADING.match(line):
                level = len(h.group(1))
                if _ROLE_HEADING.match(p.text):
                    role, p.kind = level, "other"
                elif role and level <= role:
                    role = 0
            if p.kind is None and not p.tag:
                p.column = columns.get(n) if table else None
                p.kind = "role" if role else _obvious(p)
            if table and i:
                p.shown = "  | " + p.text
            out.append(p)
    return out


def _obvious(piece):
    """What a line is when a label says so, or None: then the model decides."""
    if piece.column:
        return {"final": "detail", "weight": "detail", "due": "detail"}.get(piece.column, piece.column)
    text = _plain(piece.text)
    if any(r.match(text) for r in _LABEL.values()):
        return "other"
    if _BARE_NUMBER.match(text) or _ONLY_DETAIL.match(text):
        return "detail"
    return "objective" if _OBJECTIVE_LABEL.match(text) else next(
        (kind.strip() for kind, r in _LABELLED.items() if r.match(text)), None)


# ================================================================ weightages and dates

def _number(text):
    n = float(text)
    return int(n) if n == int(n) else n


def weights(own, details):
    """(weightage, final weightage) of a goal, from its own line and the lines about it."""
    weight = final = None
    for p in [own, *details]:
        text = _plain(p.text)
        if p.column in ("weight", "final") and (m := re.search(_NUMBER, text)):
            found = {p.column: _number(m[1])}
        else:
            found = {}
            if m := _FINAL.search(text):
                found["final"] = _number(m[1])
                text = text[:m.start()] + text[m.end():]
            if m := _WEIGHT.search(text) or (_OWN_WEIGHT.search(text) if p is own else None):
                found["weight"] = _number(next(g for g in m.groups() if g))
            elif p is not own and _BARE_NUMBER.match(text) and "%" in text:
                found["weight" if weight is None else "final"] = _number(re.search(_NUMBER, text)[1])
        weight = found.get("weight") if weight is None else weight
        final = found.get("final") if final is None else final
    return weight, final


def last_day(text, today, period=None):
    """(the last day named in a text, or None; how the text says it). A month means its last day. Without a
    year it's the next one to come, or the one inside the period that the goals are for."""
    found, left = [], text
    for pattern, (d, m, y) in _DATES:
        for hit in pattern.finditer(left):
            month = hit[m].lower()
            if month == "may" and hit[m] != "May" and not y:
                continue  # 'you may'
            month = _MONTHS.index(month[:3]) + 1 if month[:3] in _MONTHS else int(month)
            day = int(hit[d]) if d else None
            if y == 3 and d == 1 and hit[m].isdigit():
                if month > 12:
                    day, month = month, day
                elif day <= 12 and day != month:
                    found.append((None, hit.group()))  # 5/6/2027: the 5th of June or May 6?
                    continue
            year = int(hit[y].strip("'")) if y else None
            year = year + 2000 if year is not None and year < 100 else year
            try:
                if year is None:
                    year = (period or today).year
                    if period and _end(year, month, day) > period:
                        year -= 1
                    elif not period and _end(year, month, day) < today:
                        year += 1
                found.append((_end(year, month, day), hit.group()))
            except ValueError:
                continue
        left = pattern.sub(lambda hit: " " * len(hit.group()), left)
    days = [f for f in found if f[0]]
    if days:
        best = max(days, key=lambda f: f[0])
        return best[0], best[1].strip(" :-\u2013")
    if found:
        return None, found[0][1]
    vague = _VAGUE.search(text)
    return None, vague.group() if vague else None


def _end(year, month, day):
    return date(year, month, day or calendar.monthrange(year, month)[1])


def clean_title(text):
    """A goal's name: its line without 'Objective 1:', the weightage and markdown."""
    title = _plain(text)
    title = _OBJECTIVE_LABEL.sub("", title)
    title = re.sub(r"[(\[][^()\[\]]*(?:\d\s*%|weight)[^()\[\]]*[)\]]", " ", title, flags=re.I)
    title = _WEIGHT.sub(" ", _FINAL.sub(" ", title))
    title = _OWN_WEIGHT.sub("", title)
    title = re.sub(r"\s+", " ", title).strip(" .,;:|-\u2013\u2014")
    return title or text.strip()


def shorten(title, limit=TITLE_CHARS):
    if len(title) <= limit:
        return title
    return title[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."


def spoken_date(day):
    return f"{day:%B} {day.day}, {day.year}"


# ================================================================ from lines to goals

@dataclass
class Reading:
    """What goals.md says now, and how that differs from the goals you confirmed."""
    goals: list                                   # in the order of the file; see Goals._goal for the fields
    roles: list = field(default_factory=list)     # the lines about your role
    unused: list = field(default_factory=list)    # lines that aren't part of a goal
    tags: list = field(default_factory=list)      # (Piece, ID) where the ID isn't in the file yet
    new: list = field(default_factory=list)       # goals that aren't confirmed yet
    gone: list = field(default_factory=list)      # confirmed goals that aren't in the file any more

    @property
    def objectives(self):
        return [g for g in self.goals if not g["parent"]]


class Goals:
    def __init__(self, path, ask_model=None, today=None):
        """path: goals.md. ask_model(prompt, schema) returns parsed JSON."""
        self.path = Path(path)
        self.store_path = self.path.with_name("goals.json")
        self.outline_path = self.path.with_name("goals-outline.md")
        self.ask_model = ask_model
        self.today = today or date.today
        self.lock = threading.RLock()
        self.waiting = None    # (fingerprint of goals.md, until when) after 'is that right?'
        self.progress = lambda id: ""  # tasks.py fills this in: what the tasks say about a goal
        self.typed = False     # was this asked in the quick bar? Then answers can be longer
        self.asked = ""        # what was said
        self._cache = (None, None)  # goals.json's time stamp, what's in it

    def create(self):
        """An empty goals.md to paste into, the first time."""
        if not self.path.exists():
            self.path.write_text(TEMPLATE, encoding="utf-8")

    # ================================================================ goals.json
    def _load(self):
        with self.lock:
            try:
                stamp = self.store_path.stat().st_mtime_ns
                if stamp == self._cache[0]:
                    return self._cache[1]
                data = json.loads(self.store_path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("not an object")
            except FileNotFoundError:
                stamp, data = None, {}
            except ValueError as e:
                # Keep what's there. The IDs themselves are safe: they're in goals.md too.
                kept = self.store_path.with_name(f"goals.unreadable-{datetime.now():%Y%m%d-%H%M%S}.json")
                shutil.move(self.store_path, kept)
                print(f"Couldn't read goals.json ({e}). It's kept as {kept.name}.")
                stamp, data = None, {}
            data = {"goals": [], "roles": [], "kinds": {}, "fixed": [], "confirmed": None, **data}
            self._cache = (stamp, data)
            return data

    def _save(self, **changes):
        with self.lock:
            data = {**self._load(), **changes}
            write_file(self.store_path, json.dumps(data, indent=1, ensure_ascii=False))
            self._cache = (None, None)

    # ================================================================ reading goals.md
    def _text(self):
        try:
            return read_text(self.path)
        except OSError:
            return "", "utf-8"

    def fingerprint(self, text=None):
        return hashlib.md5((self._text()[0] if text is None else text).encode()).hexdigest()

    def settled(self):
        """Has goals.md been left alone for a bit? You may still be working on it."""
        try:
            return datetime.now().timestamp() - self.path.stat().st_mtime > 60
        except OSError:
            return False

    @staticmethod
    def _id_kind(tag):
        return "item" if "." in tag else "objective"

    def _kind(self, piece, kinds):
        if piece.tag:
            return self._id_kind(piece.tag)
        return piece.kind if piece.kind == "role" else kinds.get(piece.key) or piece.kind

    def _unsorted(self, found=None):
        kinds = self._load()["kinds"]
        return [p for p in (pieces(self._text()[0]) if found is None else found) if not self._kind(p, kinds)]

    def needs_sorting(self):
        """Are there lines in goals.md that the model hasn't looked at?"""
        return bool(self._unsorted())

    def sort_lines(self, ask_model=None):
        """Lets the model say what each new line is. What it says is kept after every call, so when it's
        interrupted, it goes on from there."""
        ask, found = ask_model or self.ask_model, pieces(self._text()[0])
        for first in range(0, len(found), LINES_AT_ONCE):
            part = found[first:first + LINES_AT_ONCE]
            open_ones = {str(i): p for i, p in enumerate(part, 1) if not self._kind(p, self._load()["kinds"])}
            if not open_ones:
                continue
            kinds = self._load()["kinds"]
            before = found[max(0, first - 6):first]
            told = [f"({self._kind(p, kinds) or '?'}) {p.shown[:LINE_CHARS]}" for p in before]
            lines = [f"{i}. " + ("" if str(i) in open_ones else f"({self._kind(p, kinds)}) ") + p.shown[:LINE_CHARS]
                     for i, p in enumerate(part, 1)]
            prompt = (
                "Someone pasted the goals from their yearly appraisal form into a text file. It has a few big objectives. "
                "Under each one there can be items, which are the smaller things to do for it, and measures (KPIs).\n\n"
                + ("The lines just before, already sorted:\n" + "\n".join(told) + "\n\n" if told else "")
                + "The lines to sort:\n" + "\n".join(lines) + "\n\n"
                "Say for each line what it is:\n"
                "- objective: the title of a big goal. The next lines, up to the next objective, belong to it\n"
                "- item: something to do or deliver for the objective above it\n"
                "- measure: how success is measured: a KPI, a target number, a success criterion\n"
                "- detail: more about the line above it, such as its weightage, dates, owner or an explanation\n"
                "- other: not about one goal, such as the title of the document, a name, a year or a section heading\n"
                "Numbering, bullets and indentation show what belongs to what.")
            schema = {"type": "object", "required": list(open_ones),
                      "properties": {n: {"type": "string", "enum": list(KINDS)} for n in open_ones}}
            answer = ask(prompt, schema)
            new = {p.key: answer[n] if answer.get(n) in KINDS else "other" for n, p in open_ones.items()}
            self._save(kinds={**self._load()["kinds"], **new})
        self._level_out(found)

    def _level_out(self, found):
        """Lines with the same indentation and numbering are at the same level. When the model calls most of
        them an objective and one an item (or the other way round), that one was a mistake."""
        data, levels = self._load(), {}
        for p in found:
            if p.style and (kind := self._kind(p, data["kinds"])) in ("objective", "item"):
                levels.setdefault(p.style, []).append((p, kind))
        better = {}
        for same in levels.values():
            objectives = sum(kind == "objective" for _, kind in same)
            if objectives * 2 != len(same):
                most = "objective" if objectives * 2 > len(same) else "item"
                better.update({p.key: most for p, kind in same
                               if kind != most and not p.tag and not p.kind and p.key not in data["fixed"]})
            if objectives > 1 and objectives * 2 > len(same):  # a title that came with its weightage, taken for a detail
                better.update({p.key: "objective" for p in found if p.style == same[0][0].style and not p.tag and not p.kind
                               and p.key not in data["fixed"] and weights(p, []) != (None, None)})
        if better:
            self._save(kinds={**data["kinds"], **better})

    def reading(self):
        """What goals.md says, as goals. Uses only what's already sorted, so this doesn't call the model."""
        data, today = self._load(), self.today()
        found = pieces(self._text()[0])
        known = {g["id"]: g for g in data["goals"]}
        kinds = [self._kind(p, data["kinds"]) or "other" for p in found]
        # a year or period above the first goal is for all of them
        above = [p.text for p, _ in zip(found, iter(lambda i=iter(kinds): next(i, "objective"), "objective"))]
        period = max((d for t in above if (d := last_day(t, today)[0])), default=None)
        goals, roles, unused, own = [], [], [], {}
        last = None
        for p, kind in zip(found, kinds):
            if kind == "item" and not last and not p.tag:
                kind = "objective"  # nothing it could belong to
            if kind in ("objective", "item"):
                last = {"piece": p, "kind": kind, "details": [], "measures": [], "rows": []}
                goals.append(last)
            elif kind == "role":
                roles.append(p.text)
            elif kind == "other" or not last:
                if not _BARE_NUMBER.match(p.text) and _obvious(p) != "other":
                    unused.append(p.text)
            else:
                last["details" if kind == "detail" else "measures"].append(p)
        self._lift(goals)
        ids = self._ids(goals, known)
        out, parent = [], None
        for g, id in zip(goals, ids):
            if g["kind"] == "objective":
                parent = id
            out.append(self._goal(g, id, parent if g["kind"] == "item" else None, known.get(id), today, period))
        for g in out:  # without a date of its own: an item is due with its objective
            if not g["due"] and not g["due_text"]:
                if up := next((o for o in out if o["id"] == g["parent"]), None):
                    g["due"], g["due_text"] = up["due"], up["due_text"]
                    continue
                items = [i["due"] for i in out if i["parent"] == g["id"]]
                g["due"] = period.isoformat() if period else max(items) if items and all(items) else None
        here = {g["id"] for g in out}
        return Reading(out, roles, unused, [(g["piece"], id) for g, id in zip(goals, ids) if g["piece"].tag != id],
                       new=[g for g in out if g["id"] not in known or known[g["id"]].get("gone")],
                       gone=[g for g in data["goals"] if g["id"] not in here and not g.get("gone")])

    @staticmethod
    def _lift(goals):
        """Forms often give the weightage or the KPIs of an objective below its items. When only one item
        has a weightage, or only the last one has measures, they're the objective's."""
        for n, g in enumerate(goals):
            if g["kind"] != "objective":
                continue
            items = []
            for i in goals[n + 1:]:
                if i["kind"] == "objective":
                    break
                items.append(i)
            weighted = [i for i in items if weights(i["piece"], i["details"]) != (None, None)]
            if len(weighted) == 1 and weights(g["piece"], g["details"]) == (None, None):
                own = [p for p in weighted[0]["details"] if weights(p, []) != (None, None) or p.column in ("weight", "final")
                       or _BARE_NUMBER.match(p.text)]
                g["details"] += own
                weighted[0]["details"] = [p for p in weighted[0]["details"] if p not in own]
            if len(items) > 1 and not g["measures"] and [i for i in items if i["measures"]] == items[-1:]:
                last = items[-1]["measures"]
                if not any(p.column for p in last):  # in a table, the row says what it belongs to
                    g["measures"], items[-1]["measures"] = last, []

    @staticmethod
    def _goal(g, id, parent, before, today, period):
        own, details = g["piece"], g["details"]
        weight, final = weights(own, details)
        due = text = None
        for p in [*(d for d in details if d.column == "due"), own, *details]:
            due, text = last_day(p.text, today, period)
            if text:
                break
        due = due.isoformat() if due else None
        if before and text and before.get("due_text") == text and before.get("due"):
            due = before["due"]  # 'by June' stays the June it meant when it was first read
        return {"id": id, "parent": parent, "title": clean_title(own.text), "text": own.text,
                "weight": weight, "final_weight": final, "due": due, "due_text": text,
                "measures": [_MEASURE_LABEL.sub("", _plain(p.text)) for p in g["measures"]], "details": [p.text for p in details],
                "added": (before or {}).get("added") or today.isoformat(), "gone": None}

    @staticmethod
    def _ids(goals, known):
        """The ID of each goal in the file: the one in front of it, the one it had when only its ID was
        removed or it was pasted in again, or a new one that no goal ever had."""
        ids, taken = [None] * len(goals), set()
        for i, g in enumerate(goals):
            if g["piece"].tag and g["piece"].tag not in taken:  # a copied line may have the same ID twice
                ids[i] = g["piece"].tag
                taken.add(ids[i])

        def give(least, also_gone):
            pairs = []
            for i, g in enumerate(goals):
                for id, k in known.items() if ids[i] is None else ():
                    if id not in taken and bool(k["parent"]) == (g["kind"] == "item") and (also_gone or not k.get("gone")):
                        a, b = _norm(g["piece"].text), _norm(k["text"])
                        alike = 1.0 if a == b else difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
                        if alike >= least:
                            pairs.append((-alike, i, id))
            for _, i, id in sorted(pairs):
                if ids[i] is None and id not in taken:
                    ids[i] = id
                    taken.add(id)

        give(1.0, True)
        give(SAME_WORDING, False)
        ever, objective = taken | set(known), None
        for i, g in enumerate(goals):
            if ids[i] is None:
                prefix = "G" if g["kind"] == "objective" else f"{objective}."
                used = [int(x[len(prefix):]) for x in ever if x.startswith(prefix) and x[len(prefix):].isdigit()]
                if prefix == "G":  # G4 is also used when only G4.1 is left
                    used += [int(x[1:].split(".")[0]) for x in ever]
                ids[i] = f"{prefix}{max(used, default=0) + 1}"
                ever.add(ids[i])
            if g["kind"] == "objective":
                objective = ids[i]
            objective = objective or ids[i].split(".")[0]
        return ids

    # ================================================================ confirming
    def pending(self):
        """The Reading when goals.md has goals to confirm, or lost some. None when there's nothing to ask,
        or when lines still have to be sorted. Other edits (wording, dates, weightage) count at once."""
        text = self._text()[0]
        if self._load()["confirmed"] == self.fingerprint(text) or self._unsorted(pieces(text)):
            return None
        reading = self.reading()
        if reading.new or reading.gone:
            return reading
        if reading.goals:
            self._settle(reading)
        return None

    def _settle(self, reading):
        """Makes this reading the goals: writes the IDs that are missing into goals.md, and saves it all."""
        with self.lock:
            text, encoding = self._text()
            if reading.tags:
                shutil.copy(self.path, self.path.with_name("goals.md.bak"))
                for piece, id in sorted(reading.tags, key=lambda t: -t[0].start):
                    rest = text[piece.start:]
                    if old := _TAG.match(rest):
                        rest = rest[old.end():]
                    text = f"{text[:piece.start]}[{id}] {rest}"
                write_file(self.path, text, encoding)
            here = {g["id"] for g in reading.goals}
            gone = [{**g, "gone": g.get("gone") or self.today().isoformat()} for g in self._load()["goals"] if g["id"] not in here]
            self._save(goals=reading.goals + gone, roles=reading.roles, confirmed=self.fingerprint(text))
            self._write_outline(reading, confirmed=True)

    def propose(self):
        """What was found in goals.md, as a question. After this, 'yes' confirms it."""
        reading = self.reading()
        self._write_outline(reading, confirmed=False)
        self.waiting = (self.fingerprint(), datetime.now() + ANSWER_WITHIN)
        first = not self.ready
        new = [g for g in reading.new if not g["parent"]]
        items = [g for g in reading.new if g["parent"]]
        said = []
        if first:
            under = f", with {_count(len(items), 'item')} under them" if items else ""
            said.append(f"I found {_count(len(new), 'goal')} in your goals file{under}: {self._names(new)}.")
        else:
            if new:
                said.append(f"Your goals file has {_count(len(new), 'new goal')}: {self._names(new)}.")
            if own := [g for g in items if g["parent"] not in {n["id"] for n in new}]:
                said.append(f"{'There are' if len(own) > 1 else 'There is'} {_count(len(own), 'new item')}: {self._names(own)}.")
            if reading.gone:
                said.append(f"No longer in it: {self._names(reading.gone)}.")
        said += self._doubts(reading)
        said.append("Is that right?" if self.typed else "The details are in goals outline, in my folder. Is that right?")
        return " ".join(said)

    @staticmethod
    def _names(goals, most=12):
        named = "; ".join(f"{g['id']}, {shorten(g['title'], 60)}" for g in goals[:most])
        return named + (f"; and {len(goals) - most} more" if len(goals) > most else "")

    @staticmethod
    def _weight(goal):
        return goal["weight"] if goal["final_weight"] is None else goal["final_weight"]

    def _doubts(self, reading):
        """What doesn't add up, so that a mistake in the file or in reading it is noticed."""
        out, tops = [], reading.objectives
        found = [self._weight(g) for g in tops]
        total = sum(w for w in found if w is not None)
        if None not in found and abs(total - 100) > 0.5:
            out.append(f"The weightage adds up to {total:g} percent, not 100.")
        elif None in found and any(w is not None for w in found):
            out.append(f"I found no weightage for {_join(g['id'] for g in tops if self._weight(g) is None)}.")
        if vague := [g for g in tops if not g["due"]]:
            which = "any of them" if len(vague) == len(tops) else _join(g["id"] for g in vague)
            out.append(f"I couldn't tell the exact due date for {which}." + (
                " If they're all for the same period, write it at the top of the file, like, January to December "
                f"{self.today().year + 1}." if len(vague) == len(tops) else ""))
        return out

    def read_goals_file(self):
        """Reads goals.md now, and says what was found."""
        found = pieces(self._text()[0])
        if not [p for p in found if p.kind not in ("role", "other")]:
            self.create()
            return "Your goals file is still empty. It's called goals dot M D, in my folder. Paste your goals into it, " \
                   "save it, and tell me to read my goals."
        try:
            self.sort_lines()
        except Exception as e:
            print(f"[goals] {e}")
            return "Sorry, I couldn't read your goals file just now. Nothing has changed. Please ask me again in a moment."
        reading = self.reading()
        if not reading.goals:
            return "I read your goals file, but I couldn't find a goal in it. Try putting a number in front of each one."
        if self.pending():
            return self.propose()
        return f"I've read your goals file. You have {_count(len(reading.objectives), 'goal')}, and the IDs are the same as before."

    def confirm_goals(self):
        self.waiting = None
        reading = self.pending()
        if not reading:
            if self.needs_sorting():
                return self.read_goals_file()
            return "Your goals are already saved." if self.ready else self.read_goals_file()
        try:
            self._settle(reading)
        except OSError as e:
            print(f"[goals] {e}")
            return "I couldn't write to your goals file, so nothing is saved yet. Close it if it's open somewhere, and say confirm my goals."
        return f"Great, I've saved {_count(len(reading.objectives), 'goal')} and put the IDs in your goals file. I'll keep them in mind."

    def correct_goal(self, goal=None, kind=None):
        """Changes how a line was read, while the goals aren't confirmed: 'G4 is part of G3'."""
        reading, kind = self.reading(), str(kind or "").lower()
        if kind not in ("objective", "item", "measure", "other"):
            return None
        fresh = {g["id"]: g for g in reading.new}
        target = _given(goal) or ""
        id = self._id_in(target)
        if id and id not in fresh:
            return f"{id} isn't one of the new goals, so I left it. You can change it in goals.md."
        lines = [fresh[id]["text"]] if id else self._lines_like(target)
        if len(lines) != 1:
            return "I'm not sure which line you mean, so I haven't changed anything. Say its ID, or a few more of its words."
        data, key = self._load(), _norm(lines[0])
        self._save(kinds={**data["kinds"], key: kind}, fixed=[*data["fixed"], key])
        return "Okay. " + self.propose()

    def _lines_like(self, words):
        """The untagged lines of goals.md with the most of these words in them."""
        words, score = set(_content(words)), {}
        for p in pieces(self._text()[0]):
            if not p.tag and p.kind != "role":
                score[p.text] = sum(any(_same_word(w, v) for v in _content(p.text)) for w in words)
        best = max(score.values(), default=0)
        return [t for t, n in score.items() if n == best] if best else []

    # ================================================================ knowing the goals
    @property
    def ready(self):
        """Are there confirmed goals?"""
        return bool(self.all())

    def all(self):
        return [g for g in self._load()["goals"] if not g.get("gone")]

    def objectives(self):
        return [g for g in self.all() if not g["parent"]]

    def get(self, id):
        """A goal by its ID, also one that's gone."""
        return next((g for g in self._load()["goals"] if g["id"] == id), None)

    def under(self, id):
        """The IDs that count towards this goal: its own and its items'."""
        return {id} | {g["id"] for g in self._load()["goals"] if g["parent"] == id}

    def objective_of(self, id):
        """The ID of the objective that a goal or item counts towards."""
        goal = self.get(id)
        return (goal["parent"] or id) if goal else id

    def name(self, id):
        """'G2, Delivery excellence', for speech."""
        goal = self.get(id)
        return f"{id}, {shorten(goal['title'], 60)}" if goal else id

    @staticmethod
    def _id_in(text):
        """The ID said in a text: 'G3', 'goal three', 'G 3 point 2'. None if there's none."""
        def number(n):
            return _SPOKEN_NUMBERS.get(n.lower()) or int(n)
        if not (m := _SPOKEN_ID.search(text or "")):
            return None
        return f"G{number(m[1])}" + (f".{number(m[2])}" if m[2] else "")

    def mentioned(self, text):
        """The goals a text is about: by ID, or by the words of their title. The best match first."""
        out = [self.get(self._id_in(m.group())) for m in _SPOKEN_ID.finditer(text)]
        out = [g for g in out if g and not g.get("gone")]
        if out:
            return out
        words, scored = _content(text), []
        for g in self.all():
            title = set(_content(g["title"]))
            hits = [v for v in title if len(v) > 2 and any(_same_word(w, v) for w in words)]
            if len(hits) >= 2 and len(hits) >= len(title) * 0.4 or title and len(hits) == len(title):
                scored.append((-len(hits) / len(title), g["id"], g))
        return [g for *_, g in sorted(scored)]

    def find(self, text):
        """The goal the model means with an ID or a title, or None."""
        found = self.mentioned(text or "")
        return found[0]["id"] if found else None

    def _when(self, goal):
        if goal["due"]:
            return spoken_date(date.fromisoformat(goal["due"]))
        return goal["due_text"]

    def _facts(self, goal):
        weight, when = self._weight(goal), self._when(goal)
        return ", ".join(filter(None, [f"counts for {weight:g}% of the appraisal" if weight is not None else None,
                                       f"due {when}" if when else None]))

    def list_lines(self, items=False):
        """The goals, one on a line: the IDs, titles, weightages and due dates."""
        out = []
        for g in self.all():
            if not g["parent"]:
                facts = self._facts(g)
                out.append(f"- {g['id']}: {shorten(g['title'])}" + (f" ({facts})" if facts else ""))
            elif items:
                out.append(f"  - {g['id']}: {shorten(g['title'])}")
        return "\n".join(out)

    def index(self, name="the user"):
        """The short list that's always in the assistant's context. It changes only when the goals do, so
        that Ollama can reuse the processed prompt."""
        if not self.ready:
            return ""
        return (f"# {name}'s goals\n{self.list_lines()}\n"
                f"Helping {name} reach these is what you're here for. Keep them in mind when they plan, choose what to work on "
                "or take on something new. In any other talk, leave the goals out. Use the title, not only the ID. When asked "
                "about progress on a goal, say only what your notes and their tasks show, and don't guess. "
                "The app keeps the goals, in the file goals.md: never say that you added, changed or finished one.")

    def block(self, text):
        """The full text of the goals a message is about (at most two)."""
        out = []
        for g in self.mentioned(text)[:2] if self.ready else ():
            top = self.get(self.objective_of(g["id"])) or g
            lines = [f"Goal {top['id']}: {top['title']}" + (f" ({self._facts(top)})" if self._facts(top) else "")]
            lines += [f"Measure: {m}" for m in top["measures"]]
            lines += [d for d in top["details"] if not _obvious(Piece(0, d, d))]
            for item in (i for i in self.all() if i["parent"] == top["id"]):
                lines.append(f"{item['id']}: {item['text']}" + "".join(f"; measure: {m}" for m in item["measures"]))
            block = "\n".join(lines)[:BLOCK_CHARS]
            block += f"\nWhat's known about the progress on it: {self.progress(top['id']) or 'nothing yet'}"
            if block not in out:
                out.append(block)
        return "\n".join(out)

    def weigh(self, text):
        """When they wonder whether to take something on: what to compare it with. It goes right after
        their words, because a small model passes over it in the background note."""
        if not (self.ready and _TAKE_ON.search(text)):
            return ""
        roles = "; ".join(self._load()["roles"])[:BLOCK_CHARS]
        return ("\n\n(" + (f"Their role: {roles}. " if roles else "") + "They may be deciding whether to take something on. If "
                f"so, look at their {'role and ' if roles else ''}goals above. If it's in neither, tell them kindly that it falls "
                "outside them, and offer to word a polite no. If it fits, say which goal it helps. It's their decision.)")

    def roles(self):
        """The lines about your role in goals.md."""
        return self._load()["roles"]

    def suggest(self, task, ask_model=None):
        """The goal that a new task probably counts towards, or None. It's a guess: ask before using it.
        ask_model: to use instead of its own. Then you hear when it fails."""
        if not self.ready or not (ask_model or self.ask_model):
            return None
        ids = [g["id"] for g in self.all()]
        prompt = (
            f"The user's goals for the year, with the items under each:\n{self.list_lines(items=True)}\n\n"
            f"A new task on their to-do list: {task}\n\n"
            "Which goal or item is this task clearly a step towards? Answer with its ID. Choose the item when one fits, and "
            "otherwise the goal. Answer none for errands, private things and anything that fits no goal clearly. "
            "Most small everyday tasks are none.")
        schema = {"type": "object", "required": ["goal"], "properties": {"goal": {"type": "string", "enum": ["none", *ids]}}}
        try:
            found = (ask_model or self.ask_model)(prompt, schema).get("goal")
        except Exception as e:  # the task is what matters
            if ask_model:
                raise
            print(f"[goals] couldn't match the task with a goal: {e}")
            return None
        return found if found in ids else None

    # ================================================================ goals-outline.md
    def outline(self, reading=None):
        goals = reading.goals if reading else self.all()
        out = []
        for g in goals:
            facts = []
            if g["weight"] is not None:
                facts.append(f"weightage {g['weight']:g}%")
            if g["final_weight"] is not None:
                facts.append(f"final weightage {g['final_weight']:g}%")
            up = next((o for o in goals if o["id"] == g["parent"]), None)
            if self._when(g) and not (up and self._when(up) == self._when(g)):
                facts.append(f"due {self._when(g)}")
            about = f" ({', '.join(facts)})" if facts else ""
            indent = "  " if g["parent"] else ""
            out.append(f"{indent}- **{g['id']}** {g['title']}{about}")
            out += [f"{indent}  - Note: {d}" for d in g["details"] if not _obvious(Piece(0, d, d))]
            out += [f"{indent}  - Measure: {m}" for m in g["measures"]]
        return "\n".join(out)

    def _write_outline(self, reading, confirmed):
        text = ["# How I read your goals\n", "These are your goals as you confirmed them." if confirmed else
                "Not confirmed yet. Say \"confirm my goals\" if this is right. If a line was read wrong, say so, like "
                "\"G4 is part of G3\" or \"G5 isn't a goal\", or change goals.md and say \"read my goals\".",
                "This file is written again each time, so make changes in goals.md.\n", self.outline(reading)]
        if reading.gone:
            text.append("\n## No longer in goals.md\n\n" + "\n".join(f"- **{g['id']}** {g['title']}" for g in reading.gone))
        if reading.roles:
            text.append("\n## Your role\n\n" + "\n".join(f"- {r}" for r in reading.roles))
        if doubts := self._doubts(reading):
            text.append("\n## Please check\n\n" + "\n".join(f"- {d}" for d in doubts))
        if reading.unused:
            text.append("\n## Lines I didn't use\n\n" + "\n".join(f"- {u}" for u in reading.unused))
        try:
            write_file(self.outline_path, "\n".join(text) + "\n")
        except OSError as e:  # open in another program: it's only for checking
            print(f"[goals] couldn't write {self.outline_path.name}: {e}")

    # ================================================================ what the model can call
    def list_goals(self):
        if not self.ready:
            return self.propose() if self.pending() else self.read_goals_file()
        if self.typed:
            return "Your goals:\n\n" + self.outline()
        named = "; ".join(", ".join(filter(None, [g["id"], shorten(g["title"], 60),
                                                  f"{self._weight(g):g} percent" if self._weight(g) is not None else None]))
                          for g in self.objectives())
        return f"You have {_count(len(self.objectives()), 'goal')}: {named}."

    def goal_details(self, goal=None):
        id = self.find(self.asked) or self.find(_given(goal) or "")
        if not id or _ADVICE.search(self.asked):
            return None  # maybe no goal of yours: the conversation can answer
        if _PROGRESS.search(self.asked):  # never left to the model: it takes a weightage of 25% for progress
            known = self.progress(id)
            return f"For {self.name(id)}, I know about {known}." if known else (
                f"I don't have anything on the progress of {self.name(id)} yet: no task is linked to it, and no evidence is logged.")
        g = self.get(id)
        items = [i for i in self.all() if i["parent"] == id]
        said = [f"{self.name(id)}" + (f": {self._facts(g).replace('%', ' percent')}" if self._facts(g) else "") + "."]
        if items:
            said.append(f"It has {_count(len(items), 'item')}: {'; '.join(shorten(i['title']) for i in items)}.")
        if g["measures"]:
            said.append(f"It's measured by: {'; '.join(shorten(m) for m in g['measures'][:4])}.")
        return " ".join(said)

    def _answer(self, text):
        """The answer to 'is that right?', or None if this isn't one."""
        waiting, self.waiting = self.waiting, None
        if not waiting or datetime.now() > waiting[1]:
            return None
        if _YES.match(text) and _YES_START.match(text) or re.match(r"^\s*(?:yes|yeah|yep),? (?:that's|it's|they're|all|looks?) [\w ]{0,20}(?:right|correct|good|fine|perfect)[\s.!]*$", text, re.I):
            if waiting[0] != self.fingerprint():
                return "Your goals file has changed since then. " + self.read_goals_file()
            return self.confirm_goals()
        self.waiting = waiting if (no := _NO.match(text)) else None
        if no and not text[no.end():].strip(" .!"):
            return "Okay, I haven't saved them. Tell me what's wrong, like, G4 is part of G3. Or change the file, and tell me to read my goals."
        return None

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.asked, open_question = text, self.waiting
        if answer := self._answer(text):
            return answer
        if _CONFIRM.match(text):
            return self.confirm_goals()
        if _LIST.match(text):
            return self.list_goals()
        if _READ.match(text):
            return self.read_goals_file()
        if open_question and self._id_in(text):  # 'G4 is part of G3': still about what was read
            self.waiting = open_question
        return None

    def drop_question(self):
        self.waiting = None

    def about(self, text):
        return bool(self.waiting) or bool(_GOAL_TALK.search(text))

    def context(self, text="", now=None):
        self.asked = text or self.asked
        if reading := self.pending():
            lines = "\n".join(f"{'  ' if g['parent'] else ''}- {g['id']}: {shorten(g['title'])}" for g in reading.goals)
            return ("These goals were just read from the user's goals file, and the user is checking them:\n" + lines +
                    "\nIf they say that one was read wrong, call correct_goal.")
        return "The user's goals:\n" + (self.list_lines() or "(none yet)")

    @property
    def tools(self):
        out = [
            Tool("list_goals", "Read out the list of the user's goals or appraisal objectives, when they ask for it.", self.list_goals, {}),
            Tool("goal_details", "Read out what one goal is: its items, weightage, due date and measures. Or how far the user "
                 "is with it. Not for advice or planning.", self.goal_details, {"goal": ("string", "The ID of the goal, like G2", True)}),
            Tool("read_goals_file", "Read the goals file again, when the user says that they changed it or put goals in it.",
                 self.read_goals_file, {})]
        if self.pending():
            out.append(Tool("correct_goal", "Correct how a line of the goals file was read.", self.correct_goal, {
                "goal": ("string", "The ID of the line that was read wrong, or its words if it has no ID", True),
                "kind": ({"type": "string", "enum": ["objective", "item", "measure", "other"]},
                         "What it really is. objective: a goal of its own. item: part of the goal above it. "
                         "measure: a KPI. other: not a goal", True)}))
        return out
