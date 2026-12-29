"""Evidence for your goals: what you did, when, for which goal, what came of it and where the proof is.

It's kept in evidence.json in the assistant's folder, and refers to goals by their ID (goals.py). The
proof itself isn't copied: only where it is, in your words, such as a link, a file or a person.

Evidence comes from four places:

    you say it       'I presented the design to the customer'. When you name the goal it's logged at once.
                     Otherwise the model suggests one, and it's logged after your yes
    finished tasks   a task that counts towards a goal is logged when it's done
    a check-in       late in the afternoon it asks whether anything else moved a goal forward (checkins.py)
    your files       a document you finished is suggested, and logged after your yes (finished.py)

What's logged has to be made of words you said: the model only picks them out. Nothing in here needs the
microphone, the voice or assistant.py.
"""

import json
import os
import re
import shutil
import threading
from datetime import date, datetime, timedelta
from pathlib import Path, PurePath, PureWindowsPath

from tasks import (_NO, _UNDO, _WEEKDAYS, _YES, _YES_START, _content, _count, _given, _join, _same_word, parse_due,
                   spoken_day)
from toolbox import Tool

ANSWER_WITHIN = timedelta(minutes=3)  # how long a question about evidence stays open
LATEST_FOR = timedelta(minutes=10)    # how long 'that' means the evidence logged last
SPOKEN = 5                            # most pieces of evidence read out in one answer

_LOG = re.compile(r"\b(?:log|record|note(?: down)?|add|save|keep|count|track)\b.*\b(?:evidence|achievements?|accomplishments?|goals?|objectives?|appraisal)\b", re.I)
_TALK = re.compile(r"\b(?:evidence|proof|achievements?|accomplishments?)\b", re.I)
# 'I finished ...', 'we just went live with ...'. Broad on purpose: the model and the goals decide.
_DID = re.compile(r"\b(?:i|we)(?:'ve| have)?(?: \w+ly| just| already| also| now| finally| today| yesterday)* (?!was\b|need|bleed|feed|\w*\bneeded\b)(?:\w{2,}ed|ran|held|"
                  r"gave|got|won|built|wrote|led|sent|made|set|did|done|taught|spoke|brought|put|took|went|met|cut|won)\b", re.I)
_NOT_DONE = re.compile(r"\b(?:not|haven't|hasn't|didn't|never|almost|nearly|will|want(?:ed)? to|need(?:ed)? to|have to|had to|should|if)\b", re.I)
_SKIP = re.compile(r"^(?:(?:no|nope|skip|nothing|none|not now|later|that's|that|is|it|all|leave|just|thanks|thank you|more|to add|please)\b[\s,.!]*)+$", re.I)
_QUESTION = re.compile(r"^(?:what|who|when|where|why|how|which|is|are|does|did|do|can|could|will|would)\b|\?\s*$", re.I)
_WRONG = re.compile(r"^(?:no|nope|yes|yeah|actually|rather|it|its|it's|that|that's|for|to|towards?|goal|objective|g ?\d+)\b[^?]*$", re.I)


def past_day(text, today):
    """The day something was done: 'yesterday', 'last Friday', 'December 3'. None if it isn't clear."""
    if m := re.search(r"\b(" + "|".join(_WEEKDAYS) + r")\b", text.lower()):
        return today - timedelta(days=(today.weekday() - _WEEKDAYS.index(m[1])) % 7 or 7)
    if re.search(r"\blast week\b", text, re.I):
        return today - timedelta(days=today.weekday() + 3)  # its Friday
    if re.search(r"\blast (?:night|evening)\b", text, re.I):
        return today - timedelta(days=1)
    day = parse_due(text, today)
    if day and day > today and not re.search(r"\d{4}", text):
        try:
            day = day.replace(year=day.year - 1)
        except ValueError:
            return None
    return day if day and day <= today else None


def spoken_place(where):
    """Where the proof is, for speech: a path becomes the name of the file and its folder."""
    if not re.match(r"(?:[A-Za-z]:|\\)\\|/", where):
        return where
    path = (PurePath if where.startswith("/") else PureWindowsPath)(where)
    return f"the file {path.name}" + (f" in {path.parent.name}" if path.parent.name else "")


class Evidence:
    def __init__(self, path, goals, tasks=None, today=None):
        self.path, self.goals, self.tasks = Path(path), goals, tasks
        self.today = today or date.today
        self.lock = threading.RLock()
        self.asked = ""       # what was said
        self.turn = 0         # counts what you said, so that a question isn't dropped in the turn it's asked in
        self.open = None      # the question that's open: {kind, entry or id, goals, turn, until}
        self.expected = None  # until when what you say may answer the check-in about today
        self.latest = None    # (ID, when) of the evidence logged or changed last
        self.fresh = False    # did the last turn log something? Then a bare 'undo that' is about it
        from_tasks = goals.progress
        goals.progress = lambda id: ". ".join(filter(None, [from_tasks(id), self._progress(id)]))
        if tasks:
            tasks.evidence = self

    # ================================================================ evidence.json
    def _load(self):
        with self.lock:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not isinstance(data.get("evidence"), list):
                    raise ValueError("not a list of evidence")
            except FileNotFoundError:
                data = {"next": 1, "evidence": []}
            except ValueError as e:
                # Keep what's there: a year of evidence must not be overwritten because of a typing mistake.
                kept = self.path.with_name(f"evidence.unreadable-{datetime.now():%Y%m%d-%H%M%S}.json")
                shutil.move(self.path, kept)
                print(f"Couldn't read evidence.json ({e}). It's kept as {kept.name}.")
                data = {"next": 1, "evidence": []}
            empty = {"goals": [], "result": None, "where": None, "task": None, "date": self.today().isoformat()}
            data["evidence"] = [{**empty, **e} for e in data["evidence"] if isinstance(e, dict) and e.get("what") and e.get("id")]
            return data

    def _save(self, data):
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)

    def all(self, goal=None):
        """The evidence, oldest first. goal: only what counts towards this goal or an item under it."""
        items = sorted(self._load()["evidence"], key=lambda e: e["date"])
        ids = self.goals.under(goal) if goal else None
        return [e for e in items if ids is None or ids & set(e["goals"])]

    def _add(self, **entry):
        with self.lock:
            data = self._load()
            number = max([data.get("next", 1), *(int(e["id"][1:]) + 1 for e in data["evidence"] if e["id"][1:].isdigit())])
            entry = {"id": f"E{number}", "date": self.today().isoformat(), "result": None, "where": None, "task": None, **entry}
            data["evidence"].append(entry)
            data["next"] = number + 1  # like goal IDs, these are never used again
            self._save(data)
        self.latest = (entry["id"], datetime.now())
        return entry

    def _change(self, id, **values):
        with self.lock:
            data = self._load()
            for e in data["evidence"]:
                if e["id"] == id:
                    e.update(values)
                    self._save(data)
                    self.latest = (id, datetime.now())
                    return e
        return None

    def _remove(self, ids):
        with self.lock:
            data = self._load()
            data["evidence"] = [e for e in data["evidence"] if e["id"] not in ids]
            self._save(data)

    # ================================================================ finished tasks
    def task_done(self, task):
        """A task was just finished. Logs it when it counts towards a goal, or asks. Returns what to add
        to the answer."""
        if not self.goals.ready or task["goal"] == "none":
            return ""
        if any(e["task"] == task["title"] and e["date"] == task["done_on"] for e in self.all()):
            return ""
        entry = {"what": task["title"], "task": task["title"], "date": task["done_on"]}
        if task["goal"]:
            return " " + self._logged(self._add(**entry, goals=[task["goal"]]))
        project = f" (project {task['project']})" if task["project"] else ""
        if not (id := self.goals.suggest(task["title"] + project)):
            return ""
        self._ask("goal", entry=entry, goals=[id])
        return f" Shall I log it as evidence for {self.goals.name(id)}?"

    def offer(self, what):
        """Something you achieved, told in another way (see debrief.py). Asks whether to log it, or gives '' when it fits no goal."""
        if not self.goals.ready or any(e["what"].lower() == what.lower() for e in self.all()) or not (id := self.goals.suggest(what)):
            return ""
        self._ask("goal", entry={"what": what}, goals=[id])
        return f"Shall I log this as evidence for {self.goals.name(id)}: {what}?"

    def tasks_changed(self, items):
        """Takes out the evidence of tasks that turn out not to be done, such as after an undo."""
        undone = {t["title"] for t in items if t["status"] != "done"} - {t["title"] for t in items if t["status"] == "done"}
        today = self.today().isoformat()  # an older one can be the same task from last month, done again now
        if gone := [e["id"] for e in self._load()["evidence"] if e["task"] in undone and e["date"] == today]:
            self._remove(gone)
            self.open = None

    # ================================================================ questions
    def _ask(self, kind, **about):
        self.open = {"kind": kind, "turn": self.turn, "until": datetime.now() + ANSWER_WITHIN, **about}

    def _names(self, ids):
        return _join(self.goals.name(i) for i in ids)

    def _logged(self, entry):
        """What to say about new evidence, with a question about what's missing."""
        missing = [q for q, there in (("what came of it", entry["result"]), ("where can I find the proof", entry["where"])) if not there]
        said = f"I've logged {'that' if entry['task'] else entry['what']} as evidence for {self._names(entry['goals'])}."
        if not missing:
            return said
        self._ask("details", id=entry["id"])
        question = " and ".join(missing)
        return f"{said} {question[0].upper() + question[1:]}?"

    def expect(self):
        """The check-in asked what moved a goal forward today: what's said next may be evidence."""
        self.expected = datetime.now() + ANSWER_WITHIN

    def check_in(self):
        """The question for the end of the day."""
        today = [e["what"] for e in self.all() if e["date"] == self.today().isoformat()]
        if today:
            return f"Today I logged {_join(today[-3:])} for your goals. Did anything else move a goal forward?"
        return "Before the day is over: did anything today move one of your goals forward?"

    def _answer(self, text):
        """The answer to an open question, when it's clear without the model."""
        question = self.open
        if question and (datetime.now() > question["until"]):
            question = self.open = None
        expected, self.expected = self.expected, None
        if not question:
            if expected and datetime.now() < expected:
                if _SKIP.match(text):
                    return "Okay, nothing to log then."
                self.expected = expected  # until the model has looked at it
            return None
        if question["kind"] == "details":
            if _QUESTION.search(text):  # something else
                self.open = None
                return None
            if _SKIP.match(text):
                self.open = None
                return "Okay, it's logged as it is."
            return None  # the model finds the result and the place in it
        self.open = None
        no, named = _NO.match(text), self.goals.mentioned(text) if _WRONG.match(text) and len(text.split()) <= 12 else []
        if named:
            ids = [g["id"] for g in named]
            ids = ids if re.search(r"\d|\bgoal\b", text) else ids[:1]
        elif no and not text[no.end():].strip(" .!") or re.search(r"\bno goal\b|\bnot? .*\bany goal\b", text, re.I):
            return "Okay, it isn't linked to a goal." if question.get("id") else "Okay, I won't log it."
        elif question["goals"] and _YES.match(text) and _YES_START.match(text):
            ids = question["goals"]
        else:
            return None
        if question.get("id"):
            entry = self._change(question["id"], goals=ids)
            return self._logged(entry) if entry else None
        return self._logged(self._add(**question["entry"], goals=ids))

    # ================================================================ what the model can call
    def _said(self, words):
        """Were these words really said? A detail that the model made up must not become evidence."""
        content, said = _content(words or ""), _content(self.asked)
        return bool(content) and sum(any(_same_word(w, v) for v in said) for w in content) >= 0.75 * len(content)

    def _checked(self, value):
        value = (_given(value) or "").strip(" .")
        return value if value and self._said(value) else None

    def _goals_said(self):
        """The goals that were named by ID or with the word goal: the model fills one in too easily."""
        if not re.search(r"\b(?:g ?\d|goals?|objectives?)\b", self.asked, re.I):
            return []
        return list(dict.fromkeys(g["id"] for g in self.goals.mentioned(self.asked)))

    def log_evidence(self, what=None, result=None, where=None, when=None):
        what = self._checked(what)
        if not what or re.search(r"\?\s*$", self.asked):
            return None
        explicit = bool(_LOG.search(self.asked) or _TALK.search(self.asked))
        if not explicit and _NOT_DONE.search(self.asked):
            return None  # 'I haven't finished it', 'I need to get it signed'
        if self.tasks and (task := self._open_task()):
            return self.tasks.complete_task(task)  # which logs it too
        what = re.sub(r"^(?:that )?(?:i|we)(?:'ve| have)? (?:just |already |finally |also )*", "", what, flags=re.I)
        what = re.sub(r"[\s,]+(?:that's |it's )?(?:for|towards) (?:my )?(?:goal|objective|g) ?\w+(?:[. ]\d+)?$", "", what, flags=re.I)
        ids = self._goals_said()
        id = None if ids else self.goals.suggest(what)
        if not (ids or id or explicit or self.expected):
            return None  # 'I finished lunch'
        day = self.today()
        if (when := _given(when)) and self._said(when):
            day = past_day(when, day)
            if not day:
                return f"I didn't understand when that was, so I haven't logged it. Try something like, yesterday, or {self.today():%B} 3."
        entry = {"what": what, "result": self._checked(result), "where": self._checked(where), "date": day.isoformat()}
        if entry["result"] and set(_content(entry["result"])) <= set(_content(what)):
            entry["result"] = None  # the model repeated itself
        if ids:
            self.expected, self.fresh = None, True
            return self._logged(self._add(**entry, goals=ids))
        if id:
            self.expected = None
            self._ask("goal", entry=entry, goals=[id])
            return f"Shall I log {what} as evidence for {self.goals.name(id)}?"
        self.expected, self.fresh = None, True
        saved = self._add(**entry, goals=[])
        self._ask("goal", id=saved["id"], goals=[])
        return f"I've logged {what}, but I can't tell for which goal. Which one is it?"

    def _open_task(self):
        """The title of the open task that was said to be done, if all its words were said."""
        said = _content(self.asked)
        fits = [t["title"] for t in self.tasks.store.load() if t["status"] != "done" and (words := _content(t["title"]))
                and all(any(_same_word(w, v) for v in said) for w in words) and len(words) > 1]
        return fits[0] if len(fits) == 1 else None

    def _which(self, words=None):
        """The evidence that's meant: by its words, or the one logged last. None when it isn't clear."""
        items = self.all()
        if self.open and self.open["kind"] == "details":
            return next((e for e in items if e["id"] == self.open["id"]), None)
        wanted = [w for w in _content(words or "") if w not in ("evidence", "last", "proof")]
        if wanted and self._said(words):
            fits = [e for e in items if all(any(_same_word(w, v) for v in _content(e["what"])) for w in wanted)]
            if len(fits) == 1 or len({e["what"] for e in fits}) == 1:
                return fits[-1]
            return None
        if self.latest and datetime.now() - self.latest[1] < LATEST_FOR:
            return next((e for e in items if e["id"] == self.latest[0]), None)
        return None

    def update_evidence(self, evidence=None, result=None, where=None):
        found, answering = self._which(evidence), bool(self.open)
        new = {k: v for k, v in (("result", self._checked(result)), ("where", self._checked(where))) if v}
        if not answering and (ids := self._goals_said()):
            new["goals"] = ids
        if not new:
            return None
        if not found:
            return "I'm not sure which evidence you mean, so I haven't changed anything. Say a few of its words."
        self.open = None
        entry = self._change(found["id"], **new)
        parts = [f"the result: {entry['result']}"] if "result" in new else []
        parts += [f"where the proof is: {entry['where']}"] if "where" in new else []
        parts += [f"that it's for {self._names(entry['goals'])}"] if "goals" in new else []
        return f"Okay, I've noted {_join(parts)}."

    def remove_evidence(self, evidence=None):
        found = self._which(evidence)
        if not found:
            return "I'm not sure which evidence you mean, so I haven't removed anything. Say a few of its words."
        self._remove([found["id"]])
        self.open = self.latest = None
        return f"Okay, I removed the evidence {found['what']}."

    def list_evidence(self, goal=None):
        named = self._goals_said() or ([id] if (id := self.goals.find(_given(goal) or "")) and self.goals.mentioned(self.asked) else [])
        if not named:
            items = self.all()
            if not items:
                return "I haven't logged any evidence for your goals yet."
            without = [g["id"] for g in self.goals.objectives() if not self.all(g["id"])]
            counts = [f"{len(n)} for {self.goals.name(g['id'])}" for g in self.goals.objectives() if (n := self.all(g["id"]))]
            loose = [e for e in items if not any(self.goals.get(i) for i in e["goals"])]
            said = f"I have {_count(len(items), 'piece')} of evidence" + (f": {_join(counts)}" if counts else "") + "."
            if loose:
                said += f" {len(loose)} without a goal: {'; '.join(e['what'] for e in loose[-SPOKEN:])}."
            return said + (f" There's nothing yet for {_join(self.goals.name(i) for i in without)}." if without else "")
        said = []
        for id in named:
            items = self.all(id)
            if not items:
                said.append(f"I haven't logged any evidence for {self.goals.name(id)} yet.")
                continue
            lines = [f"{e['what']}, {spoken_day(date.fromisoformat(e['date']), self.today())}"
                     + (f", result: {e['result']}" if e["result"] else "") + (f", proof: {spoken_place(e['where'])}" if e["where"] else "")
                     for e in reversed(items[-SPOKEN:])]
            more = f" And {len(items) - SPOKEN} older." if len(items) > SPOKEN else ""
            said.append(f"For {self.goals.name(id)}, I have {_count(len(items), 'piece')} of evidence: {'; '.join(lines)}.{more}")
        return " ".join(said)

    def _progress(self, id):
        items = self.all(id)
        return f"{_count(len(items), 'piece')} of evidence: {'; '.join(e['what'] for e in items[-SPOKEN:])}" if items else ""

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.turn += 1
        self.asked, (fresh, self.fresh) = text, (self.fresh, False)
        if fresh and _UNDO.match(text):
            return self.remove_evidence()
        return self._answer(text)

    def drop_question(self):
        self.fresh = False
        if self.open and self.open["turn"] != self.turn:  # one asked just now belongs to the answer
            self.open = None

    def about(self, text):
        if not self.goals.ready:
            return False
        waits = self.open and self.open["kind"] == "details" or self.expected
        return bool(waits and text.startswith(self.asked)) or bool(_TALK.search(text) or _LOG.search(text) or _DID.search(text))

    def context(self, text="", now=None):
        if self.open and self.open["kind"] == "details" and (entry := self._which()):
            return (f"The user just logged this as evidence for a goal: {entry['what']}. You asked what came of it and where the "
                    "proof is. If they answer that, call update_evidence with what they said. If they talk about something "
                    "else, don't.")
        out = "Evidence is a record of what the user has done for their yearly goals."
        if self.expected:
            out += " You just asked them what they did today for a goal. If they tell you, call log_evidence."
        if recent := self.all()[-8:]:
            out += "\nLogged so far:\n" + "\n".join(f"- {e['what']}" for e in recent)
        return out

    @property
    def tools(self):
        result = ("string", "What came of it, in their words, only if they said so: 'the customer approved it'", False)
        where = ("string", "Where the proof can be found, in their words, only if they said so: a link, file, folder, "
                           "email or person", False)
        update = Tool("update_evidence", "Add to evidence that's already logged: the result, where the proof is, or its goal.",
                      self.update_evidence, {
                          "result": result, "where": where,
                          "evidence": ("string", "Which one: its words from the list, if they name one", False)})
        if self.open and self.open["kind"] == "details":
            return [update]
        return [
            Tool("log_evidence", "Record something the user says they have done or achieved. Not for a task on "
                 "the to-do list, for plans, or for work that isn't finished.", self.log_evidence, {
                     "what": ("string", "What they did, short, in their own words: 'presented the design to the customer'", True),
                     "result": result, "where": where,
                     "when": ("string", "The day, only if they said one: 'yesterday', 'last Friday'", False)}),
            update,
            Tool("list_evidence", "Tell what evidence has been logged, for one goal or for all.", self.list_evidence, {
                "goal": ("string", "The ID of the goal, like G2, only if they name one", False)}),
            Tool("remove_evidence", "Remove evidence that was logged, when the user asks for that.", self.remove_evidence, {
                "evidence": ("string", "Which one: its words from the list. Leave out for the last one", False)})]
