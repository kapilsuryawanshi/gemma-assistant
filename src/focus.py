"""A nudge back to your goals, on a day that goes to other things.

The code here collects what today went to: what you said you were doing, the tasks you finished, the documents you worked on,
the meetings and the evidence. Each is for a goal, for something else, or not clear. Where a task doesn't say so itself, the
model judges it at a quiet moment (work()), with the questions in skills/focus-check.

A nudge that's wrong is worse than none, so it only comes, as a check-in (checkins.py), when all of this is true (drift()):

    - it's a workday, not in its first two hours or its last one
    - nothing today was for a goal, and enough is known about the day to say that
    - it isn't work that had to be done: due, high priority, or in the three you agreed to start with
    - there's a task for a goal that you could start on, and no meeting within half an hour

It comes once a day, and once more if you say 'later'. What you say about it is kept in focus.json: something that does count
for a goal is judged that way from then on, and is an example for judging what's like it.

Nothing in here needs the microphone, the voice or assistant.py. No windows, programs or websites are watched.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from checkins import Topic
from dates import spoken_day
from meetings import clock
from phrases import argument, asks_something, content_words, joined, said_no, said_yes, same_word
from questions import OpenQuestion
from skillbook import BOOK
from store import JsonStore
from tasks import NO_GOAL
from toolbox import Tool
from triage import DO, LATER, QUICK

SKILL = "focus-check"
ANSWER_WITHIN = timedelta(minutes=5)
AFTER_START, BEFORE_END = timedelta(hours=2), timedelta(hours=1)   # no nudge this soon after your working hours begin, or this close to their end
ONE_THING = timedelta(minutes=90)      # when only one thing is known about the day, it must have been going on for this long
ROOM = timedelta(minutes=30)           # a meeting sooner than this leaves no time to start on something
ASK_AGAIN = timedelta(hours=1)         # after 'later'
AHEAD = timedelta(days=21)             # a task that's due after this isn't pressing enough for a nudge
JUDGED_WHEN_ASKED = 6                  # most things that the model judges while you wait
EXAMPLES = 8                           # most things you said yourself that go along as examples
KEEP_DAYS = 30
NAMED = 3                              # most things named of one kind

GOAL, OTHER, UNCLEAR, PRIVATE, NEEDED = "goal", "other", "unclear", "private", "needed"

# Could this be about where the day goes? Broad on purpose: the model decides (see 'about').
_DAY = r"\b(?:today|so far|(?:my|the|this) (?:work ?)?day|this (?:morning|afternoon)|right now)\b"
_FOCUS = re.compile(rf"\b(?:off|on) track\b|\bdrift\w*\b|\bside-?track\w*\b|\bdistract\w*\b|\bnudges?\b(?! \w+ about)|\bnudging\b|\bfocus(?:ed)? (?:check|nudg\w*|remind\w*)\b|"
                    rf"\b(?:goals?|objectives?|focused)\b.*{_DAY}|{_DAY}.*\b(?:goals?|objectives?|focused)\b|"
                    rf"\bwhere (?:did|does|has|is) (?:all )?(?:my|the) (?:time|day)\b|\b(?:my|the) time (?:go|goes|going|went|gone)\b", re.I)
_SWITCH = re.compile(r"\b(?:stop|don'?t|do not|never|no more|turn|start|again|off|on|quit|without|leave me)\b", re.I)
_EDITS = re.compile(r"\b(?:due|priority|status|renam\w*|blocked|stuck|project|postpone|move|(?:mon|tues|wednes|thurs|fri|satur|sun)day|next week|tomorrow)\b", re.I)
_ALL = re.compile(r"\b(?:all|both|everything|they|these|those)\b", re.I)
_LATER = re.compile(r"\b(?:later|not (?:now|yet|right now)|in (?:a|an|half|\d+) ?\w*|after)\b", re.I)


@dataclass
class Piece:
    """Something that today went to."""
    text: str               # as it's said: 'fixing the printer', 'the document Travel form'
    verdict: str = None     # GOAL, OTHER, UNCLEAR, PRIVATE or NEEDED. None: still to be judged
    goal: str = None
    at: datetime = None     # when, if you said so yourself
    asks: str = ""          # how it's put to the model
    meeting: bool = False   # you were asked to be there: it only counts when it's for a goal


def _key(text):
    return " ".join(content_words(text)) or text.lower()


class Focus:
    typed = False   # the answer is shown in the quick bar, so it may have a layout

    open = OpenQuestion(ANSWER_WITHIN, clock=lambda focus: focus.clock())   # the nudge: {"task": title, "others": [texts], "goal": an ID that you said, when it isn't clear for what}

    def __init__(self, path, tasks, goals, checkins, evidence=None, meetings=None, finished=None, wrapup=None, sorter=None, ask_model=None,
                 name=lambda: "the user", hours=(8, 17), clock=datetime.now):
        """checkins: has what you said you were doing. hours: your working hours. ask_model(prompt, schema) returns parsed JSON.
        The others are the parts of the assistant by those names; evidence and what follows may be None."""
        self.tasks, self.goals, self.checkins, self.evidence, self.meetings = tasks, goals, checkins, evidence, meetings
        self.finished, self.wrapup, self.sorter, self.ask_model, self.name, self.hours = finished, wrapup, sorter, ask_model, name, hours
        self.file = JsonStore(Path(path))
        self.clock, self.heard = clock, ""

    # ================================================================ focus.json
    def _load(self):
        """{"judged": {what: {"text", "verdict", "goal", "goals", "on", "told"}}, "nudged": day, "again": time or "", "off": bool}"""
        data = self.file.load()
        judged = data.get("judged")
        data["judged"] = {k: v for k, v in judged.items() if isinstance(v, dict) and v.get("verdict") and v.get("on")} if isinstance(judged, dict) else {}
        return data

    def _change(self, change):
        with self.file.lock:
            data = self._load()
            change(data)
            self.file.save(data)

    def _keep(self, text, verdict, goal=None, told=False):
        today = self.clock().date()

        def change(data):
            oldest = (today - timedelta(days=KEEP_DAYS)).isoformat()
            data["judged"] = {k: v for k, v in data["judged"].items() if v["on"] >= oldest or v.get("told") and v["verdict"] == GOAL}
            data["judged"][_key(text)] = {"text": text, "verdict": verdict, "goal": goal, "goals": self.goals.fingerprint(), "on": today.isoformat(), "told": told}
        self._change(change)

    # ================================================================ what today went to
    def _known(self, piece, judged, now):
        """Fills in what was judged before, or what you said about it."""
        found = judged.get(_key(piece.text))
        if not found:
            return piece
        if found["verdict"] == NEEDED:   # that was about one day
            valid = found["on"] == now.date().isoformat()
        elif found["verdict"] == GOAL:
            valid = self._is_goal(found["goal"]) and (found.get("told") or found.get("goals") == self.goals.fingerprint())
        else:
            valid = found.get("goals") == self.goals.fingerprint()  # it may fit a new goal
        if valid:
            piece.verdict, piece.goal = found["verdict"], found["goal"]
        return piece

    def _is_goal(self, id):
        goal = self.goals.get(id or "")
        return bool(goal and not goal.get("gone"))

    def _of_task(self, task, text, judged, now, at=None):
        """What a task says about itself comes first, then whether it had to be done, and then the model."""
        if self._is_goal(task["goal"]):
            return Piece(text, GOAL, task["goal"], at)
        today = now.date()
        chosen = {t["title"] for t in self.wrapup.agreed(today)} if self.wrapup else set()
        if (task["priority"] == "high" or task["due"] and task["due"] <= today.isoformat() or task["title"] in chosen
                or (task.get("sorted") or {}).get("choice") in (DO, QUICK)):
            return Piece(text, NEEDED, at=at)
        piece = self._known(Piece(text, at=at, asks=f'A task on the to-do list of {self.name()}: "{task["title"]}"'), judged, now)
        if task["goal"] == NO_GOAL and piece.verdict in (None, UNCLEAR):
            piece.verdict = OTHER
        return piece

    def _task_of(self, text, items):
        """The task that you meant with 'working on the cost report', or None."""
        said = content_words(text)
        fits = [t for t in items if (words := content_words(t["title"])) and sum(any(same_word(w, s) for s in said) for w in words) >= max(min(2, len(words)), 0.6 * len(words))]
        return fits[0] if len(fits) == 1 else None

    def pieces(self, now=None):
        """What today went to, as far as it's known: [Piece]."""
        now = now or self.clock()
        today, judged, items, out = now.date(), self._load()["judged"], self.tasks.store.load(), []
        for t in items:
            if t["status"] == "done" and t["done_on"] == today.isoformat():
                out.append(self._of_task(t, t["title"], judged, now))
        done = {t["title"].lower() for t in items if t["status"] == "done"}
        for e in self.evidence.all() if self.evidence else []:
            if e["date"] == today.isoformat() and e["what"].lower() not in done and (goal := next(filter(self._is_goal, e["goals"]), None)):
                out.append(Piece(e["what"], GOAL, goal))
        for at, text in self.checkins.said_on(today):
            task = self._task_of(text, items)
            out.append(self._of_task(task, text, judged, now, at) if task else
                       self._known(Piece(text, at=at, asks=f'What {self.name()} said they were doing: "{text}"'), judged, now))
        for w in self.finished.works(today, today) if self.finished else []:
            goal = next((r["goal"] for r in self.finished.records() if r["path"] == w.path and r["state"] in ("open", "logged")), None)
            text = f"the {w.called}"
            out.append(Piece(text, GOAL, goal) if self._is_goal(goal) else self._known(
                Piece(text, asks=f'A {w.kind} that {self.name()} worked on: "{w.title}"' + (f', in the folder "{w.folder}"' if w.folder else "")), judged, now))
        for e in self.meetings.attended(now) if self.meetings else []:
            out.append(self._known(Piece(f"the meeting {e.title}", asks=f'A meeting that {self.name()} was in: "{e.title}"', meeting=True), judged, now))
        once = {}
        for p in out:
            if _key(p.text) not in once or p.verdict == GOAL:
                once[_key(p.text)] = p
        return list(once.values())

    # ================================================================ judging, at quiet moments
    def due(self, now=None):
        """Is there something to judge?"""
        now = now or self.clock()
        return self.goals.ready and not self._load().get("off") and self._at_work(now) and any(p.verdict is None for p in self.pieces(now))

    def work(self, ask_model=None, now=None, most=None):
        """Judges what's new. Interrupted, it keeps what it has and can be called again. Returns [Piece]."""
        now, judged = now or self.clock(), []
        for p in [p for p in self.pieces(now) if p.verdict is None][:most]:
            p.verdict, p.goal = self._judge(p, ask_model or self.ask_model)
            self._keep(p.text, p.verdict, p.goal)
            judged.append(p)
        return judged

    def _judge(self, piece, ask_model):
        """(verdict, goal). First without the goals: with them in sight, a small model finds one for lunch too."""
        def ask(part, answers, /, **values):
            fields = {"about": {"type": "string"}} if part == "goal" else {}
            return ask_model(BOOK.part(SKILL, "judge.md", part, what=piece.asks, **values), {
                "type": "object", "required": [*fields, part], "properties": {**fields, part: {"type": "string", "enum": answers}}}).get(part)
        kind = ask("kind", ["work", UNCLEAR, PRIVATE])
        if kind != "work":
            return PRIVATE if kind == PRIVATE else UNCLEAR, None
        ids = [g["id"] for g in self.goals.all()]
        found = ask("goal", [*ids, "maybe", "none"], name=self.name(), goals=self.goals.list_lines(items=True), wishes=self._examples() + BOOK.wishes_text(SKILL))
        return (GOAL, found) if found in ids else (OTHER, None) if found == "none" else (UNCLEAR, None)

    def _examples(self):
        told = [v for v in self._load()["judged"].values() if v.get("told") and v["verdict"] == GOAL and self._is_goal(v["goal"])][-EXAMPLES:]
        return f"\n\nWhat {self.name()} said about this before:\n" + "\n".join(f'- "{v["text"]}" is for {v["goal"]}' for v in told) if told else ""

    # ================================================================ is it time for a nudge?
    def _at_work(self, now):
        midnight = datetime.combine(now.date(), datetime.min.time())
        return now.weekday() < 5 and midnight + timedelta(hours=self.hours[0]) <= now <= midnight + timedelta(hours=self.hours[1])

    def _may(self, data, now):
        """Is it a time of day for it, and hasn't it been done today?"""
        midnight = datetime.combine(now.date(), datetime.min.time())
        if data.get("off") or now.weekday() > 4 or not midnight + timedelta(hours=self.hours[0]) + AFTER_START <= now <= midnight + timedelta(hours=self.hours[1]) - BEFORE_END:
            return False
        again = str(data.get("again") or "")
        return data.get("nudged") != now.date().isoformat() or again[:10] == now.date().isoformat() and f"{now:%Y-%m-%d %H:%M}" >= again

    def next_step(self, now=None):
        """The task for a goal that comes first now: what you agreed on, then what's due, then the weightage. None if there's none."""
        now = now or self.clock()
        today, last = now.date(), (now.date() + AHEAD).isoformat()
        agreed = [t["title"] for t in self.wrapup.agreed(today)] if self.wrapup else []

        def fits(t):
            if t["status"] in ("done", "blocked") or not self._is_goal(t["goal"]) or t["due"] and t["due"] > last or self.checkins.left_alone(f"task:{t['title']}", now):
                return False
            planned = (t.get("sorted") or {}).get("choice") == LATER and (not t["due"] or t["due"] > today.isoformat())  # you gave it a later day
            return not planned and not (self.sorter and self.sorter.undecided(t))
        return min(filter(fits, self.tasks.store.load()), default=None, key=lambda t: (
            t["title"] not in agreed, t["due"] or "9999", t["status"] != "in_progress", -self.checkins.weight(t)))

    def drift(self, now=None):
        """The things that today went to instead of your goals: [Piece]. Empty when it did go to them, or when that isn't sure."""
        now, pieces = now or self.clock(), self.pieces(now)
        if any(p.verdict is None or p.verdict == GOAL for p in pieces):
            return []
        there = [p for p in pieces if not p.meeting]
        others = [p for p in there if p.verdict == OTHER]
        doubts = sum(p.verdict in (UNCLEAR, NEEDED) for p in there)
        if not others or len(others) < doubts:
            return []
        if len(others) == 1 and not (others[0].at and now - others[0].at >= ONE_THING):
            return []
        return others

    def topic(self, now=None):
        """The nudge for checkins.py, or None."""
        now = now or self.clock()
        if not self.goals.ready or not self._may(self._load(), now) or self.meetings and self.meetings.soon(now, ROOM):
            return None
        if not (others := self.drift(now)) or not (task := self.next_step(now)):
            return None
        text = BOOK.part(SKILL, "nudge.md", "nudge", others=self._named(others), goal=self.goals.name(task["goal"]), task=task["title"],
                         due=self._due(task, now), free=self._free(now))
        return Topic("focus", "focus", 81, text, about=task["title"])

    def _due(self, task, now):
        due = task["due"] and date.fromisoformat(task["due"])
        return f", {'was due' if due < now.date() else 'due'} {spoken_day(due, now.date())}" if due else ""

    def _free(self, now):
        """' You are free until 3 PM.', when the calendar is known and has something later today."""
        events = self.meetings.known_on(now.date(), now) if self.meetings else None
        busy = [e for e in events or [] if e.takes_time and e.end > now]
        if not busy or any(e.start <= now for e in busy):
            return ""
        return " " + BOOK.part(SKILL, "nudge.md", "free", time=clock(min(e.start for e in busy)))

    @staticmethod
    def _named(pieces):
        more = len(pieces) - NAMED
        return ", ".join(p.text for p in pieces[:NAMED]) + f" and {more} more" if more > 0 else joined(p.text for p in pieces)

    def raised(self, topic, now=None):
        """It said this aloud."""
        if topic.kind != "focus":
            self.open = None
            return
        now = now or self.clock()
        self.open = {"task": topic.about, "others": [p.text for p in self.drift(now)]}
        self._change(lambda data: data.update(nudged=now.date().isoformat(), again="", times=1 + (data.get("times", 0) if data.get("nudged") == now.date().isoformat() else 0)))

    # ================================================================ your answer
    def _start(self, title=None):
        question, self.open = self.open, None
        items = [t for t in self.tasks.store.load() if t["status"] != "done"]
        said = title and title != question["task"] and self._task_of(self.heard, items)
        task = said or next((t for t in items if t["title"] == question["task"]), None)
        if not task:
            return "That task isn't on your list any more."
        if task["status"] != "in_progress":
            self.tasks.asked = None
            self.tasks.update_task(task=task["title"], status="in_progress")
        self.checkins.note_doing(f"working on the task {task['title']}", self.clock())
        return f"Okay, {task['title']} is in progress. I'll ask you later how it went."

    def _later(self):
        self.open = None
        now, data = self.clock(), self._load()
        if data.get("times", 1) > 1:
            return "Okay, I'll leave it for today."
        self._change(lambda data: data.update(again=f"{now + ASK_AGAIN:%Y-%m-%d %H:%M}"))
        return "Okay, I'll bring it up once more in about an hour."

    def _meant(self, others):
        """The things that you name: 'the printer was urgent'."""
        said = [w for w in content_words(self.heard) if len(w) > 3]
        return [t for t in others if any(same_word(w, s) for w in content_words(t) for s in said)]

    def _needed(self):
        for text in self._meant(self.open["others"]) or self.open["others"]:
            self._keep(text, NEEDED, told=True)
        self.open = None
        return "Understood, that had to be done. I'll leave it for today."

    def _counts(self, goal=None):
        """You say that something does count for a goal."""
        question, goals = self.open, self.goals
        id = goals._id_in(self.heard) or goals.find(self.heard) or question.get("goal")
        if not id and (guess := goals.get(goals._id_in(goal or "") or "")) and any(
                same_word(w, v) for w in content_words(guess["title"]) for v in content_words(self.heard) if len(v) > 3):
            id = guess["id"]
        if not self._is_goal(id):
            self.open = question  # its time starts again
            return "Which goal does it count for?"
        others = question["others"]
        chosen = self._meant(others) or (others if len(others) == 1 or _ALL.search(self.heard) else [])
        if not chosen:
            self.open = {**question, "goal": id}
            return f"Which one is for {goals.name(id)}: {' or '.join(others)}?"
        for text in chosen:
            self._keep(text, GOAL, id, told=True)
        self.open = None
        return f"Noted: {joined(chosen)} {'counts' if len(chosen) == 1 else 'count'} for {goals.name(id)}. I'll remember that."

    def answer_nudge(self, answer=None, task=None, goal=None):
        if not self.open:
            return None
        if answer == "counts_for_goal":
            return self._counts(argument(goal))
        other = argument(task) and self._task_of(self.heard, [t for t in self.tasks.store.load() if t["title"] != self.open["task"]])
        if answer == "start" or answer == "later" and other and not _LATER.search(self.heard):  # (a task only goes with start)
            return self._start(argument(task))
        if answer == "had_to_be_done":
            return self._needed()
        if answer == "later":
            return self._later()
        if answer == "not_today":
            self.open = None
            return "Okay, I'll leave it for today."
        return None

    # ================================================================ when you ask
    def check_focus(self):
        """What today went to so far, and the next step for a goal."""
        if not self.goals.ready:
            return "I need your goals first. Paste them into goals dot M D, in my folder, and tell me to read my goals."
        now = self.clock()
        if self.ask_model:
            self.work(now=now, most=JUDGED_WHEN_ASKED)
        pieces, parts = self.pieces(now), []

        def part(title, found, words=lambda p: p.text):
            if found:
                parts.append((title, [words(p) for p in found]))
        part("For your goals today", [p for p in pieces if p.verdict == GOAL], lambda p: f"{p.text}, for {self.goals.name(p.goal)}")
        part("Not for a goal", [p for p in pieces if p.verdict == OTHER and not p.meeting])
        part("Had to be done", [p for p in pieces if p.verdict == NEEDED])
        part("Not clear to me", [p for p in pieces if p.verdict in (None, UNCLEAR) and not p.meeting])
        said = [] if parts else ["I don't know yet what today went to. Tell me what you're working on."]
        if parts and parts[0][0] != "For your goals today":
            said.append("Nothing that I know of today was for your goals.")
        task = self.next_step(now)
        step = (f"Next for {self.goals.name(task['goal'])}: {task['title']}{self._due(task, now)}." if task else
                "No open task on your list is for a goal. Ask me to plan one of your goals.")
        if self.typed:
            return "\n\n".join([*said, *(f"**{title}**\n\n" + "\n".join(f"- {line}" for line in lines) for title, lines in parts), step])
        for title, lines in parts:
            more = len(lines) - NAMED
            said.append(f"{title}: {'; '.join(lines[:NAMED])}" + (f"; and {more} more" if more > 0 else "") + ".")
        return " ".join([*said, step])

    def focus_nudges(self, on=None):
        """Whether it speaks up by itself."""
        if not isinstance(on, bool) or not _SWITCH.search(self.heard):
            return None
        self._change(lambda data: data.update(off=not on))
        self.open = None
        return "Okay, I'll tell you when a day goes to other things than your goals." if on else (
            "Okay, I won't nudge you any more. You can still ask me whether you're on track.")

    # ================================================================ for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.heard = text.replace("\u2019", "'")
        if not (question := self.open):
            return None
        if question.get("goal"):  # 'which one is for G2?'
            return self._counts()
        if said_yes(self.heard, ("start", "start it", "i'll start", "will do")):
            return self._start()
        if said_no(self.heard):
            return self._later() if _LATER.search(self.heard) else self.answer_nudge("not_today")
        return None

    def drop_question(self):
        self.open = None

    sounds_like = ("am I on track with my goals today?", "am I getting distracted from my goals?", "stop nudging me about my goals")

    def _answers(self, text):
        return bool(self.open) and bool(self.heard) and text.replace("\u2019", "'").startswith(self.heard)

    def rules_out(self, text):
        return not self.goals.ready

    def about(self, text):
        return self.goals.ready and (self._answers(text) or bool(_FOCUS.search(text)))

    def instead_of(self, text):
        if not self.open:
            return ()
        # 'that counts for goal 2' is about what you did, and not about a task on the list
        return {"log_activity", "add_task", "log_evidence", "todays_focus"} | (set() if _EDITS.search(text) else {"update_task"}) | (
            set() if asks_something(text) or not self.meetings else {t.name for t in self.meetings.tools})  # 'after my next meeting'

    def context(self, text="", now=None):
        if not (question := self.open):
            return ""
        return (f"You just told the user that today went to other things than their goals ({'; '.join(question['others'])}), and asked whether they will start on "
                f"the task '{question['task']}' now. If they answer that, or say what one of those things was for, call answer_nudge. If they talk about something else, don't.\n"
                f"Their goals:\n{self.goals.list_lines(items=True)}")

    @property
    def tools(self):
        out = []
        if self.open:
            out.append(Tool("answer_nudge", "Record what the user says about your question whether they will start on the task for their goal.", self.answer_nudge, {
                "answer": ({"type": "string", "enum": ["start", "later", "not_today", "had_to_be_done", "counts_for_goal"]},
                           "start: they start now, on this task or on another one. later: not now, but in a while, such as in an hour or after something else. not_today: no, or not today. "
                           "had_to_be_done: the other things were urgent, necessary or ordered. counts_for_goal: they say that something they did today is for one of their goals, or counts for it", True),
                "task": ("string", "Only with start, when they start on another task: which one", False),
                "goal": ("string", "Only with counts_for_goal: the ID of the goal that they mean", False)}))
        else:
            out.append(Tool("check_focus", "Tell the user whether today goes to their goals: what they did for them, what went to other things, and the next step.",
                            self.check_focus, {}))
        if not self.heard or _SWITCH.search(self.heard):
            out.append(Tool("focus_nudges", "Turn the nudges, which come by themselves when a day goes to other things than the user's goals, on or off.",
                            self.focus_nudges, {"on": ("boolean", "False to turn them off", True)}))
        return out
