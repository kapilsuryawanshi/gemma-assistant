"""The documents you finished, as evidence for your goals, and what you worked on in a week.

filing.py knows which files in your folders changed on which day. A document that you worked on and then left
alone for two working days is probably finished. When it also fits a goal, a check-in asks whether to log it:

    look()          at a quiet moment: the code picks the documents, and the model says which goal each one is
                    for, if any. It only chooses a goal, so it can't make up what you did
    ask()           the question. Nothing is logged before your yes, and a document is never suggested again after
                    a no
    worked_on()     the documents that changed in a week, for the weekly review (reviews.py)

What was found and what you answered is kept in finished.json in the assistant's folder. The documents themselves
aren't copied: evidence.json only says where they are. Nothing in here needs the microphone, the voice or
assistant.py.
"""

import hashlib
import json
import os
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from tasks import _NO, _ORDINALS, _UNDO, _YES, _YES_START, _content, _count, _join, _same_word, spoken_day
from toolbox import Tool
from workfolder import Refused

ANSWER_WITHIN = timedelta(minutes=3)
LOOK_BACK = 30           # days; an older document isn't suggested any more
QUIET_DAYS = 2           # working days without a change before a document counts as finished
ASK_TIMES = 2            # a suggestion that got no answer this often isn't brought up any more
AT_ONCE = 3              # most documents in one question, when you ask for them
JUDGED_WHEN_ASKED = 8    # most documents the model looks at while you wait
WRITING = timedelta(minutes=10)   # changed this long after it was made: it was written here, not only received
READ_CHARS = 1200        # how much of a document the model sees
SPOKEN, SHOWN = 6, 30    # most documents named in one answer, aloud and on the screen
KEEP_DAYS = 400          # how long an answer is remembered

_KINDS = {"document": (".docx", ".docm", ".doc", ".md", ".txt", ".rtf", ".odt", ".pdf"),
          "presentation": (".pptx", ".pptm", ".ppsx", ".ppt", ".odp"),
          "spreadsheet": (".xlsx", ".xlsm", ".xls", ".ods"),
          "diagram": (".vsdx", ".vsd", ".drawio", ".puml", ".mmd", ".archimate", ".qea", ".eapx")}
KIND_OF = {ext: kind for kind, exts in _KINDS.items() for ext in exts}

_FINAL = re.compile(r"\b(?:final|approved|signed(?: off)?|released|published|issued)\b", re.I)
_NOT_FINAL = re.compile(r"\b(?:draft|wip|work in progress|unfinished|to ?do|template|backup|old|temp|tmp|scratch)\b", re.I)
# What a name has besides the title: versions, dates, 'final', 'copy (2)'
_EXTRA = re.compile(r"\b(?:v(?:ersion|er)?[ .]?\d+(?:[. ]\d+)*|rev(?:ision)?[ .]?\d+|(?:19|20)\d\d[ .-]?[01]\d[ .-]?[0-3]\d|final|approved|signed(?: off)?|"
                    r"released|published|issued|draft|wip|copy(?: of)?|kopie)\b|\(\d+\)", re.I)

_ASKS = re.compile(r"\b(?:files?|documents?|folders?|presentations?)\b.*\b(?:evidence|proof|goals?|objectives?|appraisal|finished|completed)\b|"
                   r"\b(?:evidence|proof|finished|completed)\b.*\b(?:files?|documents?|folders?|presentations?)\b", re.I)
_STOP = re.compile(r"\b(?:stop|don'?t|do not|never|no more|quit)\b.*\b(?:suggest|ask|offer|propos|bring)\w*\b.*\b(?:files|documents)\b", re.I)
_START = re.compile(r"\b(?:start|begin|do|please|can|you may|you can|again)\b.*\bsuggest\w*\b.*\b(?:files?|documents?)\b.*\b(?:evidence|goals?|again)\b", re.I)
_NOT_YET = re.compile(r"\b(?:not (?:yet|finished|done|ready|complete\w*|quite|final)|isn'?t (?:yet |quite )?(?:finished|done|ready|complete\w*|final)|unfinished|"
                      r"still (?:working|work|writing|busy|a draft|in progress|needs?|to|have)|almost|nearly|later)\b", re.I)
_NEVER = re.compile(r"\b(?:never|stop|don'?t (?:ask|suggest|log|bring)|not mine|isn'?t mine|didn'?t (?:write|make)|someone else|nothing to do with|doesn'?t (?:count|matter|fit|belong)|no evidence)\b", re.I)
_ALL = re.compile(r"\b(?:all|both|everything|them|every one)\b", re.I)
_EXCEPT = re.compile(r"\b(?:except|but not|without|not|apart from|leave out)\b", re.I)
_RESULT = re.compile(r"^(?:the|they|it|he|she|we|i|my|our|it's|everyone|\w+ (?:approved|accepted|signed|liked|reviewed))\b", re.I)
_QUESTION = re.compile(r"^(?:what|who|when|where|why|how|which|is|are|does|did|do|can|could|will|would)\b|\?\s*$", re.I)


def title_of(name):
    """'Northwind_runbook-v1.2 FINAL.docx' -> 'Northwind runbook'"""
    stem = re.sub(r"\.[A-Za-z]\w{0,9}$", "", name)
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", re.sub(r"[_\s]+", " ", stem))
    title = re.sub(r"(?<=\w)-(?=\w)", " ", _EXTRA.sub(" ", re.sub(r"-(?=\D)", " ", spaced)))
    title = re.sub(r"\s+", " ", re.sub(r"\(\s*\)", " ", title)).strip(" .-,")
    return title if re.search(r"[^\W\d_]", title) else spaced.strip()


def workdays_after(day, today):
    """The number of working days since that day, today included."""
    return sum((day + timedelta(days=n)).weekday() < 5 for n in range(1, (today - day).days + 1))


def _worked(change):
    """(the days it was worked on, when it was last, was it changed after it was made). A file that's copied to the
    folder is new there, but keeps its old time: the day it arrived is no day of work."""
    entry = change.entry
    if not entry or not entry.made:
        return set(change.days), change.last, change.kind == "modified" or len(change.days) > 1
    days, changed, made = set(change.days), datetime.fromtimestamp(entry.changed), datetime.fromtimestamp(entry.made)
    if made > changed + timedelta(minutes=1) and len(days) > 1:
        days.discard(made.date())
    return days, changed, len(days) > 1 or change.kind == "modified" or changed - made > WRITING


class Work:
    """One document: a file, or several that are versions or a PDF of the same one."""

    def __init__(self, changes):
        worked = {c.place: _worked(c) for c in changes}
        self.changes = sorted(changes, key=lambda c: worked[c.place][1], reverse=True)
        self.times = {last.isoformat() for _, last, _ in worked.values()}
        # the PDF is the export: the document itself is what can be read best, and what you know it by
        self.main = next((c for c in self.changes if not c.name.lower().endswith(".pdf")), self.changes[0])
        self.title = title_of(self.main.name)
        self.days = sorted(set().union(*(days for days, _, _ in worked.values())))
        self.last = worked[self.changes[0].place][1]
        self.kind = KIND_OF[_extension(self.main.name)]
        self.folder = self.main.place.rpartition("/")[0]
        self.path = str(Path(self.main.root, *self.main.place.split("/")))
        names = re.sub(r"[_-]+", " ", " ".join(c.name for c in changes))
        self.exported = any(c.name.lower().endswith(".pdf") for c in changes) and not self.main.name.lower().endswith(".pdf")
        self.only_pdf = self.main.name.lower().endswith(".pdf")
        self.not_final = bool(_NOT_FINAL.search(re.sub(r"[_-]+", " ", self.changes[0].name)))
        self.final = bool(_FINAL.search(names)) and not self.not_final
        self.edited = len(self.days) > 1 or any(edited for _, _, edited in worked.values())

    @property
    def called(self):
        return f"{self.kind} {self.title}"


def _extension(name):
    return os.path.splitext(name)[1].lower()


class Finished:
    typed = False   # the answer is shown in the quick bar, so it may have a layout

    def __init__(self, path, filing, goals, evidence, ask_model=None, today=None):
        """filing: has changes(since, until) and text_of(change). ask_model(prompt, schema) returns parsed JSON."""
        self.path, self.filing, self.goals, self.evidence = Path(path), filing, goals, evidence
        self.ask_model, self.today = ask_model, today or date.today
        self.lock = threading.RLock()
        self.asked = ""
        self.turn = 0         # counts what you said, so that a question isn't dropped in the turn it's asked in
        self.open = None      # the question that's open: {items, turn, until}
        self.latest = None    # what the last turn logged: [(evidence ID, was it only the proof, path)]
        self.fresh = False    # did the last turn log something? Then a bare 'undo that' is about it

    # ================================================================ finished.json
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        data["files"] = [f for f in data.get("files") or [] if isinstance(f, dict) and f.get("path") and f.get("last")]
        return data

    def _save(self, data):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def _mark(self, path, /, **values):
        with self.lock:
            data = self._load()
            for f in data["files"]:
                if f["path"] == path:
                    f.update(values)
            self._save(data)

    @staticmethod
    def _is(record, work):
        """Is this record about this document? Also when it was moved, renamed or saved as a new version."""
        return (record["path"] == work.path or record["last"] in work.times
                or record["title"].lower() == work.title.lower() and os.path.dirname(record["path"]) == os.path.dirname(work.path))

    # ================================================================ which documents
    def _works(self, since, until=None):
        """The documents that changed in these days, the last one first."""
        groups = {}
        for c in self.filing.changes(since, until):
            if not c.at_once and _extension(c.name) in KIND_OF:
                groups.setdefault((c.root, c.place.rpartition("/")[0], title_of(c.name).lower()), []).append(c)
        return sorted(map(Work, groups.values()), key=lambda w: w.last, reverse=True)

    def _done(self, w, asked=False):
        """Does this look like a finished document of yours? asked: you asked for them, so with less proof."""
        quiet = workdays_after(w.last.date(), self.today())
        if w.not_final or w.only_pdf and not w.final:  # (a PDF on its own is mostly from someone else)
            return False
        if w.final or w.exported:
            return quiet >= 1
        return quiet >= QUIET_DAYS and (w.edited or asked)

    def _new(self, asked=False):
        """The finished documents that the model hasn't looked at yet."""
        records, goals = self._load()["files"], self._goals_key()
        out = []
        for w in self._works(self.today() - timedelta(days=LOOK_BACK)):
            known = next((r for r in records if self._is(r, w)), None)
            if known and known["path"] != w.path and not os.path.exists(known["path"]):
                self._moved(known["path"], w.path)
            if known and not (known["state"] in ("later", "none") and known["last"] < w.last.isoformat()
                              or known["state"] == "none" and known.get("goals") != goals):
                continue
            if self._done(w, asked):
                out.append(w)
        return out

    def _goals_key(self):
        """Changes with the goals: what fitted none of last year's may fit one of the new ones."""
        return hashlib.md5(self.goals.list_lines(items=True).encode()).hexdigest()[:12]

    def _moved(self, old, new):
        """A document was moved or renamed: the evidence has to say where it is now."""
        self._mark(old, path=new)
        for e in self.evidence.all():
            if e["where"] == old:
                self.evidence._change(e["id"], where=new)

    def _logged_as(self, w):
        """The evidence that's already there about this document, or None."""
        title = _content(w.title)
        for e in reversed(self.evidence.all()):
            if e["where"] and w.path.lower() in e["where"].lower():
                return e
            words = _content(e["what"])
            hits = [v for v in title if any(_same_word(v, u) for u in words)]
            if len(hits) >= 2 and len(hits) >= 0.6 * len(title) and abs((date.fromisoformat(e["date"]) - w.last.date()).days) <= LOOK_BACK:
                return e
        return None

    def _goal_for(self, w, ask_model):
        """The goal that a document counts towards, or None. A guess by the model, so you're asked before it's used."""
        try:
            text = re.sub(r"\s+", " ", self.filing.text_of(w.main) or "")[:READ_CHARS]
        except (Refused, OSError):
            text = ""  # an Excel file or a diagram: its name has to do
        document = (f"A {w.kind} on the user's computer: {w.title}\nIts folder: {w.folder or '(none)'}\n"
                    + (f"How it starts:\n<<<\n{text}\n>>>\n" if text else ""))
        # First without the goals: with them in sight, a small model finds one for a shopping list too
        kind = ask_model(
            f"{document}\nWhat kind of document is it?\n"
            "professional: the content of their profession, such as a design, plan, status, review, report, proposal, study or training\n"
            "office: forms, bills, expenses, orders, leave, contact lists and office parties\n"
            "private: home, family, health, hobbies, food, shopping and holidays",
            {"type": "object", "required": ["kind"], "properties": {
                "kind": {"type": "string", "enum": ["professional", "office", "private"]}}}).get("kind")
        if kind != "professional":
            return None
        ids = [g["id"] for g in self.goals.all()]
        found = ask_model(
            f"The user's goals for the year, with the items under each:\n{self.goals.list_lines(items=True)}\n\n{document}\n"
            "Which goal or item is this document clearly a result of, or a step towards? Answer with its ID. Choose the item when one "
            "fits, and otherwise the goal. Answer none if it fits no goal clearly.",
            {"type": "object", "required": ["goal"], "properties": {"goal": {"type": "string", "enum": ["none", *ids]}}}).get("goal")
        return found if found in ids else None

    def look_due(self):
        """Is there a finished document that hasn't been looked at?"""
        try:
            return bool(self.goals.ready and not self._load().get("off") and self._new())
        except (Refused, OSError):  # such as a network drive that's away: later, then
            return False

    def look(self, ask_model=None, most=None, asked=False):
        """Has the model sort the new ones. Interrupted, it keeps what it has and can be called again."""
        found = []
        for w in self._new(asked)[:most]:
            entry = self._logged_as(w)
            if entry:
                goal, state = next(iter(entry["goals"]), None), "logged" if entry["where"] else "open"
            else:
                goal = self._goal_for(w, ask_model or self.ask_model)
                state = "open" if goal else "none"
            record = {"path": w.path, "title": w.title, "kind": w.kind, "last": w.last.isoformat(), "goal": goal, "state": state,
                      "proof_of": entry["id"] if entry else None, "asked": 0, "goals": self._goals_key()}
            with self.lock:
                data, oldest = self._load(), (datetime.now() - timedelta(days=KEEP_DAYS)).isoformat()
                data["files"] = [r for r in data["files"] if not self._is(r, w) and r["last"] > oldest] + [record]
                self._save(data)
            if state == "open":
                found.append(w.title)
        return found

    def waiting(self, asked=False):
        """The documents to ask about: the goal with the highest weightage first."""
        def weight(r):
            goal = self.goals.get(self.goals.objective_of(r["goal"] or "") or "") or {}
            return goal.get("final_weight") or goal.get("weight") or 0
        evidence = {e["id"]: e for e in self.evidence.all()}
        data = self._load()
        if data.get("off") and not asked or not self.goals.ready:
            return []
        fits = [r for r in data["files"] if r["state"] == "open" and (asked or r["asked"] < ASK_TIMES)
                and (r["proof_of"] in evidence and not evidence[r["proof_of"]]["where"] if r["proof_of"] else
                     (g := self.goals.get(r["goal"])) and not g.get("gone")) and os.path.exists(r["path"])]
        return sorted(sorted(fits, key=lambda r: r["last"], reverse=True), key=weight, reverse=True)

    # ================================================================ the question
    def due(self):
        """Is there one to ask about, and hasn't it been done today?"""
        return self._load().get("asked_on") != self.today().isoformat() and bool(self.waiting())

    def ask(self):
        """Asks about one document on its own accord. '' if there's none, or it did that today already."""
        if not self.due():
            return ""
        r = self.waiting()[0]
        with self.lock:
            data = self._load()
            data["asked_on"] = self.today().isoformat()
            self._save(data)
        self._mark(r["path"], asked=r["asked"] + 1)
        return self._question([r])

    def _question(self, items):
        self.open = {"items": items, "turn": self.turn, "until": datetime.now() + ANSWER_WITHIN}
        if len(items) == 1:
            r = items[0]
            since = spoken_day(datetime.fromisoformat(r["last"]).date(), self.today())
            said = f"The {r['kind']} {r['title']} hasn't changed since {since}. "
            if r["proof_of"]:
                return said + f"Is it the proof for this evidence: {self._entry(r['proof_of'])['what']}?"
            return said + f"Is it finished, and shall I log it as evidence for {self.goals.name(r['goal'])}?"
        parts = [f"{r['title']}, " + (f"as proof for {self._entry(r['proof_of'])['what']}" if r["proof_of"] else f"for {self.goals.name(r['goal'])}")
                 for r in items]
        listed = "\n\n" + "\n".join(f"{n}. {p}" for n, p in enumerate(parts, 1)) + "\n\n" if self.typed else f" {'; '.join(parts)}. "
        return f"These look finished and fit your goals:{listed}Shall I log all of them, or only some?"

    def _entry(self, id):
        return next(e for e in self.evidence.all() if e["id"] == id)

    def _log(self, items, result=None):
        done = []
        for r in items:
            if r["proof_of"]:
                entry = self.evidence._change(r["proof_of"], where=r["path"])
            else:
                entry = self.evidence._add(what=f"finished the {r['kind']} {r['title']}", goals=[r["goal"]], where=r["path"], result=result,
                                           date=min(datetime.fromisoformat(r["last"]).date(), self.today()).isoformat())
            if entry:
                self._mark(r["path"], state="logged")
                done.append((entry, r))
        self.latest, self.fresh = [(e["id"], bool(r["proof_of"]), r["path"]) for e, r in done], True
        if len(done) == 1:
            entry, r = done[0]
            return "Okay, I've noted where the proof is." if r["proof_of"] else (
                self.evidence._logged(entry).replace("logged finished the", "logged the", 1))
        return f"I've logged {_join(r['title'] for _, r in done)}." if done else "That evidence is gone, so I haven't logged anything."

    def _undo(self):
        for id, only_proof, path in self.latest:
            if only_proof:
                self.evidence._change(id, where=None)
            else:
                self.evidence._remove([id])
            self._mark(path, state="no")
        self.evidence.open = self.latest = None
        return "Okay, I took that out of the evidence again."

    def _named(self, text, items):
        """The documents that an answer names: 'only the first', 'just the runbook'."""
        low, out = text.lower(), []
        for word, n in _ORDINALS.items():
            if re.search(rf"\b{word}\b", low) and n < len(items):
                out.append(items[n])
        said = _content(text)
        for r in items:
            others = [w for o in items if o is not r for w in _content(o["title"])]
            if any(_same_word(w, v) for w in _content(r["title"]) if not any(_same_word(w, o) for o in others) for v in said):
                out.append(r)
        return [r for r in items if r in out]

    def _refuse(self, items, state):
        for r in items:
            self._mark(r["path"], state=state)

    def _answer(self, text):
        question, self.open = self.open, None
        if not question or datetime.now() > question["until"]:
            return None
        items, yes, no = question["items"], _YES_START.match(text), _NO.match(text)
        goal = self.goals._id_in(text)
        goal = goal if goal and self.goals.get(goal) and not self.goals.get(goal).get("gone") else None
        if len(items) > 1:
            named = self._named(text, items)
            if _QUESTION.search(text):
                return self._again(question)
            if named and _EXCEPT.search(text):
                named = [r for r in items if r not in named]
            elif not named and not no and (_ALL.search(text) or yes and _YES.match(text)):
                named = items
            if named and not _NOT_YET.search(text):
                if goal and len(named) == 1:
                    named = [{**named[0], "goal": goal, "proof_of": None}]
                return self._log(named)
            if no and not text[no.end():].strip(" .!"):
                self._refuse(items, "no")
                return "Okay, I won't log them, and I won't suggest them again."
            return self._again(question)
        if _QUESTION.search(text):
            return self._again(question)
        if _NOT_YET.search(text) and len(text.split()) <= 15:
            return self._later(items)
        if _NEVER.search(text) and len(text.split()) <= 12:
            self._refuse(items, "no")
            return "Okay, I won't suggest it again."
        if goal and len(text.split()) <= 12 and not re.search(r"\bnot\b|n't\b", text):
            return self._log([{**items[0], "goal": goal, "proof_of": None}])
        if no and not text[no.end():].strip(" .!"):
            self._refuse(items, "no")
            return "Okay, I won't log it, and I won't suggest it again."
        if yes and _YES.match(text):
            return self._log(items)
        if yes and not items[0]["proof_of"]:  # 'yes, the customer approved it'
            rest = re.sub(r"^(?:(?:yes|yeah|yep|yup|sure|ok|okay|correct|right|exactly|please|go ahead|it is|it's finished|it's done|and)\b[\s,.!]*)+", "", text, flags=re.I)
            if re.fullmatch(r"(?:it'?s |it is |that'?s )?(?:finished|done|complete|ready|final|log it)?(?:[,. ]+(?:please|log it|you can log it))*[\s.!]*", rest, re.I):
                return self._log(items)
            if _RESULT.match(rest) and len(rest.split()) >= 3:
                return self._log(items, result=rest.strip(" .!"))
        return self._again(question)

    def _again(self, question):
        self.open = question  # the model decides what it was (see tools)
        return None

    def _later(self, items):
        self._refuse(items, "later")
        return "Okay, I'll ask again when you've worked on it and left it alone for a while."

    # ================================================================ what the model can call
    def answer_about_document(self, answer=None):
        question, self.open = self.open, None
        if not question:
            return None
        items = question["items"]
        if answer == "finished" and not _QUESTION.search(self.asked):
            return self._log(items) if len(items) == 1 else None
        if answer == "not_finished":
            return self._later(items)
        if answer == "do_not_log":
            self._refuse(items, "no")
            return "Okay, I won't log it, and I won't suggest it again."
        return None

    def find_evidence_in_files(self):
        if not self.goals.ready:
            return "I need your goals first. Paste them into goals dot M D, in my folder, and tell me to read my goals."
        if not self._works(self.today() - timedelta(days=LOOK_BACK)):
            return ("I haven't seen a document change in your folders in the last month. You choose the folders in the tray menu, by "
                    "right-clicking my icon.")
        self.look(most=JUDGED_WHEN_ASKED, asked=True)
        found = self.waiting(asked=True)
        if not found:
            return "I found no finished documents that fit your goals and aren't logged yet."
        more = f" There are {len(found) - AT_ONCE} more after these." if len(found) > AT_ONCE else ""
        return self._question(found[:AT_ONCE]) + more

    # ================================================================ the week
    def works(self, since, until):
        """The documents that you worked on in these days: [Work]. [] when the files can't be read now."""
        try:
            return [w for w in self._works(since, until) if (not w.only_pdf or w.edited) and any(since <= d <= until for d in w.days)]
        except (Refused, OSError):
            return []

    def worked_on(self, since, until=None):
        """What you worked on in these days, by folder, for the weekly review. '' if there's nothing."""
        until = until or self.today()
        works = self.works(since, until)
        if not works:
            return ""

        def effort(w):
            return sum(since <= d <= until for d in w.days)
        works.sort(key=effort, reverse=True)  # stays in order of the last change where that's equal
        most, by_folder = SHOWN if self.typed else SPOKEN, {}
        for w in works[:most]:
            by_folder.setdefault(w.folder.split("/")[0] or "", []).append(w)
        more = len(works) - most
        said = f"In your files, you worked on {_count(len(works), 'document')}"
        if self.typed:
            lines = []
            for folder, own in by_folder.items():
                lines += [f"**{folder or 'Not in a folder'}**\n", *(f"- {w.title} ({_count(effort(w), 'day')})" for w in own), ""]
            return f"{said}:\n\n" + "\n".join(lines).rstrip() + (f"\n\nAnd {_count(more, 'other')}." if more > 0 else "")
        parts = [(f"in {re.sub(r'[_-]+', ' ', folder)}, " if folder else "") + _join(w.title for w in own) for folder, own in by_folder.items()]
        return f"{said}: {'; '.join(parts)}" + (f"; and {_count(more, 'other')}" if more > 0 else "") + "."

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.turn += 1
        self.asked, (fresh, self.fresh) = text, (self.fresh, False)
        if fresh and self.latest and _UNDO.match(text):
            return self._undo()
        if _STOP.search(text):
            return self._switch(True)
        if self._load().get("off") and _START.search(text) and not _QUESTION.search(text):
            return self._switch(False)
        return self._answer(text)

    def _switch(self, off):
        with self.lock:
            data = self._load()
            data["off"] = off
            self._save(data)
        self.open = None
        return ("Okay, I won't suggest documents as evidence on my own any more. You can still ask me for them." if off else
                "Okay, I'll suggest finished documents as evidence again.")

    def drop_question(self):
        self.fresh = False
        if self.open and self.open["turn"] != self.turn:  # one asked just now belongs to the answer
            self.open = None

    def about(self, text):
        return bool(self.goals.ready and (self.open and self.asked and text.startswith(self.asked) or _ASKS.search(text)))

    def context(self, text="", now=None):
        if not self.open:
            return ""
        return ("You just asked the user whether this is finished and should be logged as evidence: "
                + _join(r["title"] for r in self.open["items"]) + ". If they answer that, call answer_about_document. If they talk about "
                "something else, don't.")

    @property
    def tools(self):
        out = [Tool("find_evidence_in_files", "Look through the user's files for finished documents that can be evidence for their goals.",
                    self.find_evidence_in_files, {})]
        if self.open:
            out.append(Tool("answer_about_document", "Record the user's answer about the document you asked about.", self.answer_about_document, {
                "answer": ({"type": "string", "enum": ["finished", "not_finished", "do_not_log"]},
                           "finished: it's done, or it may be logged. not_finished: they still work on it. do_not_log: it's no evidence, or "
                           "isn't theirs", True)}))
        return out
