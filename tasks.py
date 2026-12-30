"""A light task list for the assistant, kept in tasks.json in its folder.

The model decides what you want and calls one of the tools at the bottom (Tasks.tools; toolbox.py
explains how). The code here decides which task you mean, makes the change, and words the answer from
what was really done. So a wrong guess by the model can't turn into "Okay, done" when nothing
happened, and when it isn't clear which task is meant, nothing changes and you're asked.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import json
import os
import re
import shutil
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from toolbox import Tool, Unable

STATUSES = {"todo": "to do", "in_progress": "in progress", "blocked": "blocked", "done": "done"}
PRIORITIES = ("high", "normal", "low")
GROUPINGS = ("project", "priority", "status", "due")
NO_GOAL = "none"    # a task you said serves no goal; None means that nobody said
_OPEN = set(STATUSES) - {"done"}
SPOKEN_TASKS = 10   # most tasks read out in one answer
UNDO_STEPS = 10     # how many changes can be undone, one at a time
CONTEXT_TASKS = 30  # most open tasks the model is told about
LATEST_FOR = timedelta(minutes=10)    # how long 'that one' means the task talked about last
ANSWER_WITHIN = timedelta(minutes=3)  # how long a question about a task stays open

# Other words the model may use for a status or a priority.
_STATUS_WORDS = {
    "to do": "todo", "not started": "todo", "pending": "todo", "new": "todo", "backlog": "todo",
    "reopened": "todo", "doing": "in_progress", "started": "in_progress", "ongoing": "in_progress",
    "in process": "in_progress", "working": "in_progress", "working on it": "in_progress", "active": "in_progress",
    "waiting": "blocked", "on hold": "blocked", "stuck": "blocked", "paused": "blocked",
    "complete": "done", "completed": "done", "finished": "done", "closed": "done"}
_PRIORITY_WORDS = {
    "urgent": "high", "important": "high", "highest": "high", "top": "high", "critical": "high",
    "medium": "normal", "mid": "normal", "moderate": "normal", "regular": "normal", "default": "normal",
    "lowest": "low", "minor": "low"}
# What small models put in an argument that wasn't mentioned. It counts as not given; taking a
# project or due date off a task needs the separate 'clear' argument, so it can't happen by accident.
_NOT_GIVEN = {"", "none", "null", "n/a", "na", "unknown", "unspecified", "not specified", "undefined", "any"}

# Words that don't say which task is meant.
_FILLER = frozenset("""a an the i i'm my me mine you your it its this that these those one ones of in on at to for
    with from and or is are was be been called named titled about regarding please task tasks todo todos to-do item
    items entry list have has need needs do did""".split())
_LATEST = frozenset("it this that one last latest recent same just added".split())

# Could this be about tasks? Broad on purpose: the model decides (see 'about').
_TASK_TALK = re.compile(r"\b(?:tasks?|to-?dos?|to do list|(?:my|the|that|this) list|backlog|overdue|priorit\w+|"
                        r"projects?|(?:have|need|got|left) to do|what should i (?:do|work on)|what(?:'s| is) (?:next|due|pending|left))\b", re.I)
# Verbs that start many tasks: one of these alone doesn't make a sentence about a task.
_COMMON = frozenset("""call make write send check work find look tell show open read talk take give create update help
    review change prepare finish start plan think know want like good time today tomorrow week month about some
    what when where which with from more this that""".split())
_POLITE = r"^\s*(?:(?:please|hey|okay|ok|so|and|can you|could you|would you)[\s,]+)*"
# Said just like this, there's nothing for the model to work out.
_LIST_ALL = re.compile(_POLITE + r"(?:(?:what are|what's on|what is on|list|show(?: me)?|read(?: out)?|tell me) (?:all )?"
                       r"my (?:open |pending )?(?:tasks|to-?dos|(?:to-?do|to do|task) list))(?: please)?[\s.?!]*$", re.I)
# Otherwise 'forget ...' is about the assistant's memory.
_FORGET_TASK = re.compile(_POLITE + r"forget (?:about )?(?:the |my )(?P<task>.+?) (?:task|to-?do)[\s.!]*$", re.I)
_CHANGE = re.compile(r"\b(?:change|update|edit|modify|adjust|rename|move)\b", re.I)
_UNDO = re.compile(_POLITE + r"(?:undo(?: (?:that|it))?|(?:bring|put) (?:that|it) back)(?:,? please)?[\s.!]*$", re.I)
_YES = re.compile(r"^(?:(?:yes|yeah|yep|yup|sure|ok|okay|correct|right|exactly|please|go ahead|do|it|that|one|and|the|"
                  r"complete|finish|remove|delete|change|thanks|thank you)\b[\s,.!]*)+$", re.I)
_YES_START = re.compile(r"^(?:yes|yeah|yep|yup|sure|ok|okay|correct|right|exactly|please|go ahead|do)\b", re.I)
_NO = re.compile(r"^(?:no|nope|nah|never ?mind|don't|do not|leave it|forget it)\b[\s,.!]*(?:thanks|thank you|leave it|"
                 r"do it|do that)?[\s,.!]*", re.I)
_ADVICE = re.compile(r"\b(?:how (?:can|do|should|could|would) (?:i|we)|should i|help me|advice|ideas?|suggest\w*|plan(?:ning)?)\b", re.I)
_NO_GOAL = re.compile(r"\b(?:no|not|isn't|doesn't|none|nothing|without|unrelated)\b.*\b(?:goals?|objectives?)\b(?! ?(?:\d|one|two|three|four|five|six|"
                      r"seven|eight|nine|ten)\b)", re.I)
_LINK_ANSWER = re.compile(r"^(?:no|nope|yes|yeah|actually|rather|it|its|it's|that|that's|for|to|towards?|goal|objective|g ?\d+)\b[^?]*$", re.I)
_NOT_THAT = re.compile(r"^(?:no,? )?(?:it|that) (?:doesn't|does not|isn't|is not)(?: count| really| it)*[\s.!]*$", re.I)
_COUNTS = re.compile(r"^(?:(?:yes|yeah|yep|sure|right),? )?(?:it|that|they) (?:does|do|counts?|is)(?: indeed)?[\s.!]*$", re.I)
_ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "last": -1}

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "a couple of": 2, "couple of": 2, "a few": 3}


# ================================================================ understanding the arguments

def _given(value):
    """An argument as clean text, or None if the model left it out or filled it with a placeholder."""
    text = re.sub(r"\s+", " ", str(value)).strip() if value is not None else ""
    return None if text.lower() in _NOT_GIVEN else text


def _choice(value, allowed, synonyms):
    """'In progress' -> 'in_progress', 'urgent' -> 'high'. None if it's neither."""
    text = re.sub(r"[\s_-]+", " ", value.lower()).strip()
    text = re.sub(r"\s+(?:priority|status)$", "", text)
    if text.replace(" ", "_") in allowed:
        return text.replace(" ", "_")
    return synonyms.get(text)


def _words(text):
    """The words that carry meaning, in lower case. (The ranges keep accents and Indian vowel signs,
    which \\w leaves out, inside their word.)"""
    words = re.split(r"[^\w'\u0300-\u036f\u0900-\u0dff]+", text.lower().replace("\u2019", "'"))
    words = [re.sub(r"'s$", "", w.strip("'_")) for w in words]
    return [w for w in words if w]


def _content(text):
    return [w for w in _words(text) if w not in _FILLER]


def _stem(word):
    """'eating' and 'eats' -> 'eat', 'groceries' -> 'grocery', 'planning' -> 'plan'."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    for end in ("ing", "ed", "es", "s"):
        base = word[:-len(end)]
        if word.endswith(end) and len(base) >= 3 and not word.endswith("ss"):
            if end in ("ing", "ed") and base[-1] == base[-2] and base[-1] not in "lsz":
                base = base[:-1]
            return base
    return word


def _same_word(a, b):
    if a == b:
        return True
    a, b = _stem(a), _stem(b)
    # 'write'/'writing' and 'invoice'/'invoices' differ only by the final e once the ending is off
    return a == b or (min(len(a), len(b)) >= 3 and (a == b + "e" or b == a + "e"))


def parse_due(text, today=None):
    """The day meant by 'tomorrow', 'Friday', 'next week', 'in 3 days', 'December 28' or
    '2026-12-28', worked out here because small models get dates wrong. None if it isn't a day.

    A weekday is the next one to come. 'Next Friday' is the one in the following calendar week."""
    today = today or date.today()
    t = re.sub(r"[,.]", " ", text.lower())
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(?:(?:due|by|on|for|before|the|until)\s+)+", "", t)).strip()
    if m := re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})\b", t):
        try:
            return date(*map(int, m.groups()))
        except ValueError:
            return None
    if re.search(r"\bday after tomorrow\b", t):
        return today + timedelta(days=2)
    if re.search(r"\btomorrow\b", t):
        return today + timedelta(days=1)
    if re.search(r"\byesterday\b", t):
        return today - timedelta(days=1)
    if re.search(r"\b(?:today|tonight|this (?:morning|afternoon|evening)|end of (?:the )?day)\b", t):
        return today
    number = r"(\d{1,3}|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + ")"
    if m := re.search(rf"\b(?:in|within) {number} (day|week|month)s?\b|\b{number} (day|week|month)s? from (?:now|today)\b", t):
        n, unit = (m[1], m[2]) if m[1] else (m[3], m[4])
        n = int(n) if n.isdigit() else _NUMBERS[n]
        return _add_months(today, n) if unit == "month" else today + timedelta(days=n * (7 if unit == "week" else 1))
    if m := re.search(r"\b(next )?(" + "|".join(_WEEKDAYS) + r")\b", t):
        day = _WEEKDAYS.index(m[2])
        if m[1]:
            return today + timedelta(days=7 - today.weekday() + day)
        return today + timedelta(days=(day - today.weekday()) % 7 or 7)
    if re.search(r"\bnext week\b", t):  # its Monday
        return today + timedelta(days=7 - today.weekday())
    if re.search(r"\b(?:this week|end of (?:the )?week)\b", t):  # Friday, or Sunday once that's past
        return today + timedelta(days=(4 if today.weekday() <= 4 else 6) - today.weekday())
    if re.search(r"\bnext month\b", t):
        return _add_months(today.replace(day=1), 1)
    if re.search(r"\b(?:this month|end of (?:the )?month)\b", t):
        return _add_months(today.replace(day=1), 1) - timedelta(days=1)
    months = "(" + "|".join(_MONTHS) + r")[a-z]*"
    m = re.search(rf"\b{months} (\d{{1,2}})(?:st|nd|rd|th)?\b(?: (\d{{4}}))?", t)
    month, day, year = (m[1], m[2], m[3]) if m else (None, None, None)
    if not m and (m := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?{months}\b(?: (\d{{4}}))?", t)):
        day, month, year = m[1], m[2], m[3]
    if not m:
        return None
    try:
        due = date(int(year or today.year), _MONTHS.index(month) + 1, int(day))
        return due.replace(year=due.year + 1) if due < today and not year else due
    except ValueError:
        return None


def _add_months(day, n):
    month = day.month - 1 + n
    year, month = day.year + month // 12, month % 12 + 1
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(day.day, last))


def spoken_day(day, today=None):
    """'today', 'tomorrow', 'Friday', and 'Monday, January 4' when it's a week or more away."""
    today = today or date.today()
    days = (day - today).days
    if days in (-1, 0, 1):
        return ("yesterday", "today", "tomorrow")[days + 1]
    if 1 < days < 7:
        return f"{day:%A}"
    return f"{day:%A, %B} {day.day}" + (f", {day.year}" if day.year != today.year and abs(days) > 180 else "")


def _due(task):
    return date.fromisoformat(task["due"]) if task.get("due") else None


def _join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _count(n, word="task"):
    return f"{n} {word}{'' if n == 1 else 's'}"


# ================================================================ the list on disk

class TaskStore:
    """tasks.json: a list of {title, project, priority, status, due, created, done_on, goal}. goal is the ID
    of the goal that the task counts towards (see goals.py), NO_GOAL or None."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self._undo = []  # (what was changed, the list before it)

    def load(self):
        with self.lock:
            try:
                items = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(items, list):
                    raise ValueError("not a list")
                return [self._complete(t) for t in items if isinstance(t, dict) and t.get("title")]
            except FileNotFoundError:
                return []
            except ValueError as e:
                # Keep what's there: the next change would otherwise overwrite it with a new list.
                kept = self.path.with_name(f"{self.path.stem}.unreadable-{datetime.now():%Y%m%d-%H%M%S}.json")
                shutil.move(self.path, kept)
                print(f"Couldn't read {self.path.name} ({e}). It's kept as {kept.name}.")
                return []

    @staticmethod
    def _complete(task):
        """Fills in what's missing or was mistyped when the file was edited by hand."""
        task = {"project": None, "due": None, "created": None, "done_on": None, "goal": None, **task}
        task["title"] = str(task["title"])
        if task.get("status") not in STATUSES:
            task["status"] = "todo"
        if task.get("priority") not in PRIORITIES:
            task["priority"] = "normal"
        try:
            _due(task)
        except (TypeError, ValueError):
            task["due"] = None
        return task

    def save(self, items, change):
        """Writes the list. `change` names what was done, for undo ('adding buy milk')."""
        with self.lock:
            before = self.load()
            self._write(items)
            self._undo = (self._undo + [(change, before)])[-UNDO_STEPS:]

    def undo(self):
        """Puts the list back as it was before the last change. Returns what was undone, or None."""
        with self.lock:
            if not self._undo:
                return None
            change, before = self._undo[-1]
            self._write(before)
            self._undo.pop()
            return change

    def add_quietly(self, task):
        """Adds a task that nobody asked for just now (see emails.py). 'Undo that' is still about your own last change,
        and doesn't take this one away."""
        with self.lock:
            self._write(self.load() + [task])
            self._undo = [(change, before + [dict(task)]) for change, before in self._undo]

    def remove_quietly(self, fits):
        """Takes away the tasks for which fits(task) is true, also from what 'undo that' would bring back."""
        with self.lock:
            items = self.load()
            if any(fits(t) for t in items):
                self._write([t for t in items if not fits(t)])
            self._undo = [(change, [t for t in before if not fits(t)]) for change, before in self._undo]

    @property
    def can_undo(self):
        return bool(self._undo)

    def _write(self, items):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)


# ================================================================ what the model can call

class Tasks:
    """The task commands. Each one takes what the model filled in and returns the sentence to say."""

    def __init__(self, path, today=None, goals=None):
        self.store = TaskStore(path)
        self.goals = goals   # goals.Goals, or None: tasks work without goals too
        if goals:
            goals.progress = self._progress
        self.evidence = None  # evidence.Evidence sets this: finished tasks can be evidence for a goal
        self.linking = None  # (tasks, the goal it suggested, until when) after 'does that count towards ...?'
        self.today = today or date.today
        self.latest = None   # (title, project) of the task talked about last, for 'that one'
        self.waiting = None  # (tasks, what to do with the chosen one, until when) after 'which one?'
        self.asked = None    # what was said, while the model's choice is carried out
        self.fresh = False   # did the last turn change a task? Then a bare 'undo that' is about it
        self.shown = (0.0, [])   # when you last saw or heard a list of tasks, and which: [(title, project)], for 'mark these as done'
        self.typed = False   # the answer is shown in the quick bar, so it may have a layout

    @property
    def latest(self):
        return self._latest if datetime.now() - self._latest_at < LATEST_FOR else None

    @latest.setter
    def latest(self, task):
        self._latest, self._latest_at = task, datetime.now()

    # ---- which task is meant
    def _find(self, target, items, among):
        """The tasks in `among` that `target` could mean, as (tasks, True). If none fits, those that
        come close, and False."""
        words = _content(target)
        if not words or all(w in _LATEST for w in words):
            hits = [t for t in items if self.latest == (t["title"], t["project"])]
            return hits, bool(hits)
        same = [t for t in among if _words(t["title"]) == _words(target)]
        if same:
            return same, True

        def score(task):
            title, project = _content(task["title"]), _content(task["project"] or "")
            in_title = [w for w in words if any(_same_word(w, v) for v in title)]
            rest = [w for w in words if w not in in_title and not any(_same_word(w, v) for v in project)]
            return len(in_title), not rest

        scored = [(score(t), t) for t in among]
        hits = [t for (n, full), t in scored if n and full]
        if hits:
            return hits, True
        best = max((n for (n, _), _ in scored), default=0)
        return [t for (n, _), t in scored if n and n == best], False

    def _choose(self, target, verb, statuses, act):
        """Does act(items, task) on the one task that's meant, or asks when that isn't clear."""
        items = self.store.load()
        if not target:
            return f"Which task should I {verb}?"
        if not items:
            return "Your task list is empty."
        hits, exact = [], False
        for among in statuses:  # the likelier ones first: a finished task is seldom what's meant
            found, exact = self._find(target, items, [t for t in items if t["status"] in among])
            hits = hits or found
            if exact:
                hits = self._rivals(found, among, items)
                break
        if not hits:
            return Unable(f"I couldn't find a task like {target}, so I haven't changed anything.")
        if exact and len(hits) == 1 and self._mentioned(hits[0]):
            return self._do(hits[0], act)
        self.waiting = (hits[:4], act, datetime.now() + ANSWER_WITHIN)
        named = [self._name(t) for t in hits[:4]]
        if len(hits) == 1:
            return f"Do you mean {named[0]}? I haven't changed anything yet."
        more = f", and {len(hits) - 4} more" if len(hits) > 4 else ""
        return f"That could be {'; '.join(named)}{more}. Which one should I {verb}?"

    def _rivals(self, found, among, items):
        """The model gives one task even when what was said ('finish the call task') fits several.
        Adds the tasks that it fits just as well, so that you're asked."""
        def fits(task):
            words = _content(task["title"]) + _content(task["project"] or "")
            return {w for w in self._said() if any(_same_word(w, v) for v in words)}
        if len(found) != 1 or self.latest == (found[0]["title"], found[0]["project"]):
            return found
        reasons = fits(found[0])
        return found + [t for t in items if reasons and t is not found[0] and t["status"] in among
                        and reasons <= fits(t)]

    def _said(self):
        """The words of what was said that could tell which task is meant."""
        return _content(re.sub(r"\b(?:yes|yeah|yep|sure|okay|ok|please|go ahead|do)\b", " ", self.asked or "", flags=re.I))

    def _mentioned(self, task):
        """Does what was said fit the task the model picked? If not, it may have guessed."""
        words = self._said()
        if not words or self.latest == (task["title"], task["project"]):
            return True
        return any(_same_word(w, v) for w in words for v in _content(task["title"]))

    def _do(self, task, act):
        with self.store.lock:
            items = self.store.load()
            if task not in items:
                return "That task isn't on your list any more."
            return act(items, items[items.index(task)])

    def _answer(self, text):
        """The answer to 'which one?' or 'do you mean ...?', or None if this isn't one."""
        waiting, self.waiting = self.waiting, None
        if not waiting or datetime.now() > waiting[2]:
            return None
        hits, act, _ = waiting
        text = text.strip()
        if m := _NO.match(text):
            text = text[m.end():]
            if not text:
                return "Okay, I left it as it is."
        if _YES.match(text) and _YES_START.match(text):
            if len(hits) == 1:
                return self._do(hits[0], act)
            self.waiting = waiting  # 'yes' doesn't say which
            return f"Which one: {'; '.join(self._name(t) for t in hits)}?"
        words = [w for w in _words(text) if w not in _FILLER and not _YES.match(w)]
        if not words or len(_words(text)) > 10:
            return None
        if len(words) == 1 and words[0] in _ORDINALS:
            n = _ORDINALS[words[0]]
            return self._do(hits[n], act) if n < len(hits) else None
        # every word must fit the title or the project: 'the bank one', 'the one in Website'
        fits = [t for t in hits if all(any(_same_word(w, v) for v in _content(self._name(t))) for w in words)]
        return self._do(fits[0], act) if len(fits) == 1 else None

    @staticmethod
    def _name(task):
        return task["title"] + (f" in {task['project']}" if task["project"] else "")

    def _save(self, items, change):
        self.store.save(items, change)
        self.fresh = True

    def _touch(self, task):
        self.latest = (task["title"], task["project"])

    def _project(self, name, items):
        """The project's name as it's already written, so 'web site' and 'Website' stay one project."""
        def key(text):
            return re.sub(r"[\W_]+", "", re.sub(r"^the\s+|\bproject\b", "", text, flags=re.I)).lower()
        for t in items:
            if t["project"] and key(t["project"]) == key(name):
                return t["project"]
        name = re.sub(r"^the\s+|\s+project$", "", name, flags=re.I).strip()
        return name[:1].upper() + name[1:]

    # ---- goals
    @property
    def _has_goals(self):
        return bool(self.goals and self.goals.ready)

    def _goal(self, goal):
        """The goal the model filled in, checked against what was said: an ID, NO_GOAL, or None."""
        said = self.asked
        if not self._has_goals:
            return None
        if not (goal := _given(goal)):  # the model tends to leave out that there is none
            return NO_GOAL if said and _NO_GOAL.search(said) else None
        if re.sub(r"[\s_-]+", " ", goal.lower()) in ("no goal", "not a goal"):
            return NO_GOAL if said is None or _NO_GOAL.search(said) else None
        id = self.goals.find(goal)
        if said is None or not id:
            return id
        named = [g["id"] for g in self.goals.mentioned(said)]  # the model likes to fill one in by itself
        return id if id in named else named[0] if named else None

    def _progress(self, id):
        """What the tasks say about how far a goal is, or ''."""
        mine = [t for t in self.store.load() if t["goal"] in self.goals.under(id)]
        done = [t["title"] for t in mine if t["status"] == "done"]
        left = [t["title"] for t in mine if t["status"] != "done"]
        said = [f"{_count(len(done), 'finished task')}: {'; '.join(done[-5:])}"] if done else []
        said += [f"{_count(len(left), 'open task')}: {'; '.join(left[:5])}"] if left else []
        return ". ".join(said)

    def _suggest_goal(self, added):
        """Asks whether new tasks count towards the goal that they seem to fit. '' if they fit none."""
        titles = _join(t["title"] for t in added)
        project = added[0]["project"]
        id = self.goals.suggest(titles + (f" (project {project})" if project else ""))
        if not id:
            return ""
        self.linking = ([(t["title"], t["project"]) for t in added], id, datetime.now() + ANSWER_WITHIN)
        return f" Does {'that' if len(added) == 1 else 'it all'} count towards {self.goals.name(id)}?"

    def _answer_goal(self, text):
        """The answer to 'does that count towards G2?', or None if this isn't one."""
        linking, self.linking = self.linking, None
        if not linking or datetime.now() > linking[2] or len(text.split()) > 12:
            return None
        keys, id, _ = linking
        no = _NO.match(text)
        if _NO_GOAL.search(text):
            id = NO_GOAL
        elif named := self.goals.mentioned(text) if re.search(r"\d|\bgoal\b", text) or no else []:
            if _LINK_ANSWER.match(text) is None:
                return None  # about a goal, but something else
            id = named[0]["id"]
        elif no and not text[no.end():].strip(" .!") or _NOT_THAT.match(text):
            return "Okay, I left it without a goal. If it counts towards another one, tell me which."
        elif not (_YES.match(text) and _YES_START.match(text) or _COUNTS.match(text)):
            return None
        with self.store.lock:
            items = self.store.load()
            found = [t for t in items if (t["title"], t["project"]) in keys and t["status"] != "done"]
            if not found:
                return "That task isn't on your list any more."
            for t in found:
                t["goal"] = id
            self._save(items, f"the goal of {_join(t['title'] for t in found)}")
        return "Okay, it serves no goal." if id == NO_GOAL else f"Okay, it counts towards {self.goals.name(id)}."

    def _read(self, priority, status, due):
        """Checks these arguments. Returns (values, problem); with a problem, nothing may change."""
        out = {}
        if priority := _given(priority):
            out["priority"] = _choice(priority, PRIORITIES, _PRIORITY_WORDS)
            if not out["priority"]:
                return {}, f"I didn't understand the priority {priority}. It can be high, normal or low."
        if status := _given(status):
            out["status"] = _choice(status, STATUSES, _STATUS_WORDS)
            if not out["status"]:
                return {}, f"I didn't understand the status {status}. It can be {_join(STATUSES.values())}."
        if due := _given(due):
            day = parse_due(due, self.today())
            if not day:
                return {}, f"I didn't understand the due date {due}. Try something like Friday, or January 5."
            out["due"] = day.isoformat()
        return out, None

    # ---- the commands
    def add_task(self, titles=None, project=None, priority=None, due=None, goal=None):
        titles = [titles] if isinstance(titles, str) else titles if isinstance(titles, list) else []
        titles = [t for x in titles if (t := (_given(x) or "").strip(" ."))]
        if not titles:
            return "What should the task be?"
        values, problem = self._read(priority, None, due)
        if problem:
            return problem + f" I haven't added {_join(titles)} yet."
        with self.store.lock:
            items = self.store.load()
            project = self._project(project, items) if (project := _given(project)) else None
            goal, added, there = self._goal(goal), [], []
            for title in titles:
                same = [t for t in items if t["status"] != "done" and _words(t["title"]) == _words(title)
                        and project in (None, t["project"])]
                if same:
                    there.append(same[0])
                    continue
                task = {"title": title, "project": project, "priority": "normal", "status": "todo", "due": None,
                        "created": self.today().isoformat(), "done_on": None, "goal": goal, **values}
                items.append(task)
                added.append(task)
            if added:
                self._save(items, f"adding {_join(t['title'] for t in added)}")
            self._touch((added or there)[-1])
        said = f"Added {_join(t['title'] for t in added)}{self._details(added[0])}." if added else ""
        for t in there:
            said += f" {t['title']} is already on your list{self._details(t)}."
        if added and not goal and self._has_goals:
            said += self._suggest_goal(added)
        return said.strip()

    def add_from_email(self, title, due, email):
        """A task that emails.py found in an email. due: 'YYYY-MM-DD' or None. email: how emails.py knows that email."""
        self.store.add_quietly({"title": title, "project": None, "priority": "normal", "status": "todo", "due": due,
                                "created": self.today().isoformat(), "done_on": None, "goal": None, "email": email})

    def add_from_meeting(self, title, due, meeting, debrief, asked_by=""):
        """A task from what you told after a meeting (see debrief.py). debrief: its number there. asked_by: who waits for it."""
        self.store.add_quietly({"title": title, "project": None, "priority": "normal", "status": "todo", "due": due,
                                "created": self.today().isoformat(), "done_on": None, "goal": None, "asked_by": asked_by,
                                "meeting": meeting, "debrief": debrief})

    def drop_titles(self, titles):
        """Removes the open tasks with these titles. Returns those that were there."""
        with self.store.lock:
            items = self.store.load()
            gone = [t for t in items if t["title"] in titles and t["status"] != "done"]
            if gone:
                self._save([t for t in items if t not in gone], f"removing {_join(t['title'] for t in gone)}")
                self.latest = None
            return [t["title"] for t in gone]

    def update_task(self, task=None, title=None, project=None, priority=None, status=None, due=None, goal=None, clear=None):
        values, problem = self._read(priority, status, due)
        if problem:
            return problem + " I haven't changed anything."
        if title := (_given(title) or "").strip(" ."):
            values["title"] = title
        if goal := self._goal(goal):
            values["goal"] = goal
        project = _given(project)
        clear = [clear] if isinstance(clear, str) else clear if isinstance(clear, list) else []
        clear = {str(c).lower() for c in clear} & {"project", "due"}
        if self.asked and not (values or project or clear) and not _CHANGE.search(self.asked):
            return None  # 'my garage is such a mess': just talk

        def act(items, found):
            old, new = dict(found), dict(values)
            if project:
                new["project"] = self._project(project, items)
            for field in clear:
                new.setdefault(field, None)
            changed = {k: v for k, v in new.items() if v != old[k]}
            self._touch(found)
            if not changed:
                return f"{old['title']} is already set that way." if new else (
                    f"What should I change about {old['title']}? You can change its name, project, priority, "
                    "status or due date.")
            if "status" in changed:
                changed["done_on"] = self.today().isoformat() if changed["status"] == "done" else None
            found.update(changed)
            self._save(items, f"the change to {old['title']}")
            self._touch(found)
            if self.evidence and "status" in changed:
                self.evidence.tasks_changed(items)
            return f"Okay, {old['title']} {self._changes(found, changed)}." + (
                self._as_evidence(found) if changed.get("status") == "done" else "")

        return self._choose(_given(task), "change", [_OPEN, {"done"}], act)

    def _changes(self, task, changed):
        said = []
        if "title" in changed:
            said.append(f"is now called {task['title']}")
        if "status" in changed:
            said.append(f"is now {STATUSES[task['status']]}")
        if "priority" in changed:
            said.append(f"is now {task['priority']} priority")
        if "project" in changed:
            said.append(f"is now in {task['project']}" if task["project"] else "is no longer in a project")
        if "due" in changed:
            said.append(f"is now due {spoken_day(_due(task), self.today())}" if task["due"]
                        else "no longer has a due date")
        if "goal" in changed:
            said.append("serves no goal" if task["goal"] == NO_GOAL else f"counts towards {self.goals.name(task['goal'])}")
        return _join(said)

    def complete_task(self, task=None):
        def act(items, found):
            self._touch(found)
            if found["status"] == "done":
                return f"{found['title']} was already done."
            found.update(status="done", done_on=self.today().isoformat())
            self._save(items, f"completing {found['title']}")
            left = sum(t["status"] != "done" for t in items)
            return f"Nice, {found['title']} is done. " + (
                f"{_count(left)} left." if left else "That was the last one.") + self._as_evidence(found)

        return self._choose(_given(task), "mark as done", [_OPEN, {"done"}], act)

    def remove_task(self, task=None):
        def act(items, found):
            items.remove(found)
            self._save(items, f"removing {found['title']}")
            self.latest = None
            return f"Okay, I removed {found['title']}. Say undo that to bring it back."

        return self._choose(_given(task), "remove", [_OPEN, {"done"}], act)

    def list_tasks(self, project=None, priority=None, status=None, due=None, group_by=None, goal=None):
        today = self.today()
        items = self.store.load()
        about = []  # how the filter is said: 'high priority', 'in Website', 'due today'
        status_text = (_given(status) or "").lower()
        when = (_given(due) or "").lower()
        if status_text in ("open", "all", "remaining", "unfinished", "incomplete"):
            status = None
        values, problem = self._read(priority, status, None)
        if problem:
            return problem
        if status_text != "all":
            items = [t for t in items if (t["status"] == values["status"] if "status" in values
                                          else t["status"] != "done")]
        kind = {"todo": "to-do ", "in_progress": "in-progress ", "blocked": "blocked ", "done": "finished "}.get(
            values.get("status"), "" if status_text == "all" else "open ")
        if "priority" in values:
            items = [t for t in items if t["priority"] == values["priority"]]
            kind = f"{values['priority']} priority " + kind
        if project := _given(project):
            known = {t["project"] for t in self.store.load() if t["project"]}
            project = self._project(project, self.store.load())
            if project not in known:
                have = f" Your projects are {_join(sorted(known))}." if known else ""
                return f"You don't have any tasks in a project called {project}.{have}"
            items = [t for t in items if t["project"] == project]
            about.append(f"in {project}")
        if self._has_goals and (wanted := _given(goal)):
            if re.search(r"\b(?:un|not )linked\b|\bno[ _]goal\b|\bwithout\b", wanted, re.I):
                items = [t for t in items if t["goal"] in (None, NO_GOAL)]
                about.append("without a goal")
            elif id := self._goal(wanted):
                items = [t for t in items if t["goal"] in self.goals.under(id)]
                about.append(f"for {self.goals.name(id)}")
        if when:
            if "overdue" in when or "late" in when.split():
                items = [t for t in items if t["due"] and _due(t) < today and t["status"] != "done"]
                about.append("overdue")
            elif "week" in when and not re.search(r"\bin\b", when):
                monday = today - timedelta(days=today.weekday()) + timedelta(days=7 if "next" in when else 0)
                first = monday if "next" in when else date.min  # 'this week' includes what's overdue
                items = [t for t in items if t["due"] and first <= _due(t) <= monday + timedelta(days=6)]
                about.append("due next week" if "next" in when else "due this week")
            elif day := parse_due(when, today):
                # 'what's due today' includes what's overdue
                items = [t for t in items if t["due"] and (_due(t) == day or (day == today and _due(t) < day))]
                about.append(f"due {spoken_day(day, today)}")
            else:
                return f"I didn't understand the due date {due}. Try today, this week or overdue."
        what = (kind + "task{}" + (" " + " ".join(about) if about else ""))
        if not items:
            return f"You don't have any {what.format('s')}."
        items.sort(key=self._order)
        self.show(items)
        intro = f"You have {len(items)} {what.format('' if len(items) == 1 else 's')}"
        group_by_said, group_by = group_by, _choice(_given(group_by) or "", GROUPINGS, {"due date": "due", "projects": "project",
                                                              "priorities": "priority", "statuses": "status"})
        if self._has_goals and re.search(r"\b(?:goals?|objectives?)\b", _given(group_by_said) or "", re.I):
            group_by = "goal"
        read, left = items[:SPOKEN_TASKS], len(items) - SPOKEN_TASKS
        more = f" There {'is' if left == 1 else 'are'} {left} more." if left > 0 else ""
        if not group_by:
            return f"{intro}: {'; '.join(self._line(t, priority) for t in read)}.{more}"
        groups = {}
        for t in read:
            groups.setdefault(self._group(t, group_by), []).append(t)
        parts = [f"{name[1]}: {'; '.join(self._line(t, priority, group_by) for t in groups[name])}."
                 for name in sorted(groups)]
        return f"{intro}. {' '.join(parts)}{more}"

    def _as_evidence(self, task):
        return self.evidence.task_done(task) if self.evidence else ""

    def show(self, items):
        """You see or hear these tasks now, in this order: 'these' and 'the last two' are about them."""
        self.shown = (time.time(), [(t["title"], t["project"]) for t in items])

    def undo_task_change(self):
        change = self.store.undo()
        if change and self.evidence:
            self.evidence.tasks_changed(self.store.load())
        self.latest, self.fresh = None, bool(change)
        return f"Okay, I undid {change}." if change else "There's no recent task change to undo."

    # ---- wording
    def _details(self, task):
        parts = [f"in {task['project']}"] if task["project"] else []
        if task["priority"] != "normal":
            parts.append(f"{task['priority']} priority")
        if task["status"] != "todo":
            parts.append(STATUSES[task["status"]])
        if task["due"]:
            parts.append(f"due {spoken_day(_due(task), self.today())}")
        if self._has_goals and task["goal"] not in (None, NO_GOAL):
            parts.append(f"for {self.goals.name(task['goal'])}")
        return "".join(f", {p}" for p in parts)

    def _line(self, task, priority=None, group_by=None):
        """A task as it's read out, without what the question or the group already says."""
        said = [task["title"]]
        if task["priority"] != "normal" and not priority and group_by != "priority":
            said.append(f"{task['priority']} priority")
        if task["status"] in ("in_progress", "blocked") and group_by != "status":
            said.append(STATUSES[task["status"]])
        if task["due"] and task["status"] != "done":
            late = _due(task) < self.today()
            if late or group_by != "due":
                said.append(("was due " if late else "due ") + spoken_day(_due(task), self.today()))
        return ", ".join(said)

    def _group(self, task, by):
        """(where the group comes in the answer, its name)"""
        if by == "project":
            return (not task["project"], task["project"] or "No project")
        if by == "priority":
            return (PRIORITIES.index(task["priority"]), f"{task['priority'].capitalize()} priority")
        if by == "status":
            order = ("in_progress", "blocked", "todo", "done")
            return (order.index(task["status"]), STATUSES[task["status"]].capitalize())
        if by == "goal":
            id = None if task["goal"] in (None, NO_GOAL) else self.goals.objective_of(task["goal"])
            return (not id, int(id[1:]) if id else 0), f"For {self.goals.name(id)}" if id else "Without a goal"
        if not task["due"]:
            return ("9999", "No due date")
        if _due(task) < self.today():
            return ("", "Overdue")
        day = spoken_day(_due(task), self.today())
        return (task["due"], day[:1].upper() + day[1:])

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.asked, (fresh, self.fresh) = None, (self.fresh, False)
        if answer := self._answer_goal(text):
            return answer
        if answer := self._answer(text):
            return answer
        if fresh and _UNDO.match(text):
            return self.undo_task_change()
        if _LIST_ALL.match(text):
            return self.list_tasks()
        if m := _FORGET_TASK.match(text):
            return self.remove_task(m["task"])
        return None

    def drop_question(self):
        self.waiting = self.linking = None
        self.fresh = False

    def about(self, text):
        if _TASK_TALK.search(text) or (self.store.can_undo and re.search(r"\bundo\b", text, re.I)):
            return True
        words = [w for w in _content(text) if len(w) > 2]
        for t in self.store.load():
            if t["status"] != "done":
                if any(v not in _COMMON and len(v) > 2 and v in words for v in _content(t["project"] or "")):
                    return True
                hits = {v for v in _content(t["title"]) if len(v) > 2 and any(_same_word(w, v) for w in words)}
                if hits - _COMMON or len(hits) > 1:
                    return True
        return False

    def context(self, text="", now=None):
        """The open tasks, so the model can use their real names."""
        self.asked = text
        items = [t for t in self.store.load() if t["status"] != "done"]
        items.sort(key=self._order)
        lines = [f"- {t['title']} (" + ", ".join(filter(None, [
            t["project"] and f"project {t['project']}", f"{t['priority']} priority", STATUSES[t["status"]],
            t["due"] and f"due {t['due']}", self._has_goals and t["goal"] not in (None, NO_GOAL) and f"goal {t['goal']}"])) + ")" for t in items[:CONTEXT_TASKS]]
        if len(items) > CONTEXT_TASKS:
            lines.append(f"(and {len(items) - CONTEXT_TASKS} more)")
        latest = f"\nThe task added or changed last: {self.latest[0]}" if self.latest else ""
        goals = f"\n\nThe user's goals, which a task can count towards:\n{self.goals.list_lines()}" if (
            self._has_goals and self.goals.about(text)) else ""
        return "The user's to-do list:\n" + ("\n".join(lines) or "(empty)") + latest + goals

    @staticmethod
    def _order(task):
        return task["due"] or "9999", PRIORITIES.index(task["priority"])

    @property
    def tools(self):
        which = ("string", "Which task: its title, copied from the to-do list", True)
        project = ("string", "Project name, only if the user said one", False)
        priority = ({"type": "string", "enum": list(PRIORITIES)}, "Only if the user said one", False)
        due = ("string", "Due day in the user's own words, like 'tomorrow', 'next Friday' or 'January 5'. "
                         "Only if the user said one", False)
        # only when it's about goals: the fewer arguments there are, the better a small model fills them in
        goal = {"goal": ("string", "The ID of the goal the user says it counts towards, like G2, or no_goal if they say "
                                   "it serves no goal", False)} if self._has_goals and self.goals.about(self.asked or "") else {}
        groupings = [*GROUPINGS, "goal"] if goal else list(GROUPINGS)
        return [
            Tool("add_task", "Add one or more new tasks to the to-do list. Not for reminders, which speak up at "
                 "a set time.", self.add_task, {
                     "titles": ({"type": "array", "items": {"type": "string"}},
                                "What to do, one short title for each task, like 'call the plumber'", True),
                     "project": project, "priority": priority, "due": due, **goal}, simple="change"),
            Tool("update_task", "Change a task in the to-do list: rename it, move it to a project, or set its "
                 "priority, status or due date. Give only what changes.", self.update_task, {
                     "task": which, "title": ("string", "The new title, only when renaming", False),
                     "project": project, "priority": priority,
                     "status": ({"type": "string", "enum": list(STATUSES)}, "Only if the user said one", False),
                     "due": due, **goal,
                     "clear": ({"type": "array", "items": {"type": "string", "enum": ["project", "due"]}},
                               "What to take off the task, only if the user asks for that", False)}, simple="change"),
            Tool("complete_task", "Mark a task in the to-do list as done, when the user says they did it.",
                 self.complete_task, {"task": which}, simple="change"),
            Tool("remove_task", "Delete a task from the to-do list, when the user no longer wants it.",
                 self.remove_task, {"task": which}, simple="change"),
            Tool("list_tasks", "Read out the to-do list, or the part of it the user asks about.", self.list_tasks, {
                "project": project, "priority": priority,
                "status": ({"type": "string", "enum": ["open", *STATUSES, "all"]}, "Open if they didn't say", False),
                "due": ("string", "Only tasks due then, like 'today', 'this week' or 'overdue'", False),
                "group_by": ({"type": "string", "enum": groupings}, "How to group them, if they ask", False),
                **({"goal": ("string", "Only tasks for this goal: its ID, like G2. Or unlinked, for tasks without a goal", False)}
                   if goal else {})}, simple="tell"),
            Tool("undo_task_change", "Undo the last change to the to-do list.", self.undo_task_change, {}),
        ]
