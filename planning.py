"""Plans for goals: from a goal to tasks with dates, made in a short conversation and saved after your yes.

You say 'let's plan goal 2'. It asks what it doesn't know: until when, how many hours a week you can give
it, and what's done already or has to be in it. Then

    the model   breaks the goal into steps and guesses the hours for each. The items under a goal in
                goals.md are its milestones; for a goal without items, the model proposes them
    the code    does the rest: it gives the steps dates at an even pace, checks them against your hours
                and the due dates, and says so when it doesn't fit

You can change the proposal in words before you say yes. The steps then become normal tasks that count
towards the goal. plans.json keeps the hours a week, goal-plans.md shows all plans. A plan that slipped
can be given new dates (replan), which the weekly review in reviews.py offers too.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import json
import math
import os
import re
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from goals import last_day, shorten
from tasks import _NO, _UNDO, _YES, _YES_START, _content, _count, _given, _join, _same_word, _words, parse_due, spoken_day
from toolbox import Tool

ANSWER_WITHIN = timedelta(minutes=10)  # how long a question about a plan stays open
KEEP_DRAFT = timedelta(hours=12)       # how long 'save the plan' still works after that
BUFFER = 0.85          # a plan aims to be done after this part of the time, so that a bad week does no harm
MOST_STEPS = 16        # most new steps in one plan
MOST_HOURS = 40        # a step that takes longer should be more than one step

_NUMBERS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                       "fifteen sixteen seventeen eighteen nineteen twenty".split())}
_NUMBERS.update({"a": 1, "an": 1, "half": 0.5, "half an": 0.5, "a couple of": 2, "a few": 3, "thirty": 30, "forty": 40})
_N = r"(\d+(?:\.\d+)?|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")"
_HOURS = re.compile(rf"\b{_N}( and a half)?\s*(?:-| to | or )?\s*(?:{_N}\s*)?(?:hours?|hrs?|h)\b( and a half)?", re.I)
_PER = re.compile(r"\b(?:a|per|each|every) (day|week|month)\b|\b(daily|weekly|monthly)\b", re.I)
_ALONE = re.compile(rf"^\W*(?:about |around |maybe |say |roughly |like )*{_N}\W*$", re.I)
_MINUTES = re.compile(rf"\b{_N}\s*(?:minutes?|mins?)\b", re.I)
_ORDINALS = {w: n for n, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}

_PLAN = re.compile(r"\b(?:re-?plan|re-?schedule|break(?:ing)? (?:\w+ ){0,6}(?:down|up|into)|work breakdown|milestones?|road ?map)\b|"
                   r"\bplan(?:s|ning|ned)?\b.*\b(?:goals?|objectives?|g ?\d+|until|deadline)\b|\b(?:goals?|objectives?|g ?\d+)\b.*\bplan(?:s|ned)?\b|"
                   r"\b(?:my|the) plans?\b", re.I)
_REPLAN = re.compile(r"^(?=.*\b(?:plans?|goals?|objectives?|g ?\d+|steps)\b)\W*(?:(?:please|can you|could you|okay|ok)[\s,]+)*(?:re-?plan|re-?schedule|give (?:\w+ ){0,5}new dates|set new dates|update the dates)\b", re.I)
_SAVE = re.compile(r"^\W*(?:(?:yes|okay|ok|please|now)[\s,]+)*(?:save|add|use|accept|confirm|go (?:ahead )?with) (?:the|this|that|my) (?:plan|steps|tasks)\b[\w\s]{0,15}[.!]*$", re.I)
_ORDER = re.compile(r"\b(?:remind me|(?:to|on|from) (?:my|the) (?:\w+ )?(?:tasks?|list|to-?dos?)|tell me|show me|search|play)\b", re.I)
_CANCEL = re.compile(r"^\W*(?:(?:no|okay|ok|actually|please)[\s,]+)*(?:cancel|stop|never ?mind|forget (?:it|the plan)|drop (?:it|the plan)|leave it)\b[\w\s]{0,12}[.!]*$", re.I)
_NOTHING = re.compile(r"^\W*(?:(?:no|nope|nothing|none|not really|skip|not yet|that's all|just plan it|go ahead|you decide|else|special|i don't think so)\b[\s,.!]*)+$", re.I)
_ELSE = re.compile(r"^(?:what|who|when|where|why|how|which|is|are|does|did|do|can|could|will|would)\b|\?\s*$", re.I)


# ================================================================ time

def add_workdays(day, n):
    while n > 0:
        day += timedelta(days=1)
        n -= day.weekday() < 5
    return day


def workdays(start, end):
    """The working days after start, up to and including end."""
    if end <= start:
        return 0
    weeks, rest = divmod((end - start).days, 7)
    return weeks * 5 + sum((end - timedelta(days=i)).weekday() < 5 for i in range(rest))


def schedule(steps, weekly, today):
    """Gives each step a day, at an even pace. steps: [(hours, deadline or None)], in the order to do them.
    Returns (days, hours a week, fits?, hours a week that it would take)."""
    order = sorted(range(len(steps)), key=lambda i: steps[i][1] or date.max)  # a stable sort: equal ones keep their order

    def needed(part):
        total = most = 0
        for i in order:
            hours, deadline = steps[i]
            total += hours
            if deadline:
                days = workdays(today, deadline) * part
                most = max(most, total / days * 5 if days else math.inf)
        return most

    relaxed, least = needed(BUFFER), needed(1)
    has_deadline = any(d for _, d in steps)
    pace = max(relaxed, min(weekly, 1)) if has_deadline and relaxed <= weekly else weekly
    days, total = [None] * len(steps), 0
    for i in order:
        total += steps[i][0]
        days[i] = add_workdays(today, max(1, math.ceil(total / pace * 5 - 1e-6)))
    return days, pace, least <= weekly + 1e-6, least


def hours_in(text, alone=False):
    """The hours named in a text, or None. alone: a bare number counts too."""
    def value(word):
        return _NUMBERS[word.lower()] if word.lower() in _NUMBERS else float(word)
    if m := _HOURS.search(text):
        low = value(m[1]) + (0.5 if m[2] or m[4] else 0)
        return (low + value(m[3])) / 2 if m[3] else low
    if m := _MINUTES.search(text):
        return value(m[1]) / 60
    if alone and (m := _ALONE.match(text)):
        return value(m[1])
    return None


def hours_a_week(text, alone=False):
    """'three hours a week', 'half an hour a day' -> hours a week, or None. alone: 'three' and 'three hours' too."""
    hours, per = hours_in(text, alone), _PER.search(text)
    if not hours or not (per or alone):
        return None
    unit = (per[1] or per[2]).lower() if per else "week"
    hours = hours * 5 if unit in ("day", "daily") else hours / 4.3 if unit in ("month", "monthly") else hours
    return hours if 0 < hours <= 80 else None


def spoken_hours(hours):
    hours = max(0.5, round(hours * 2) / 2) if hours < 10 else round(hours)
    return _count(int(hours) if hours == int(hours) else hours, "hour")


def _key(title):
    return " ".join(_words(title))


# ================================================================ plans

class Planner:
    def __init__(self, path, goals, tasks, evidence=None, ask_model=None, today=None):
        """path: plans.json. ask_model(prompt, schema) returns parsed JSON."""
        self.path = Path(path)
        self.outline_path = self.path.with_name("goal-plans.md")
        self.goals, self.tasks, self.evidence = goals, tasks, evidence
        self.ask_model = ask_model
        self.today = today or date.today
        self.asked = ""
        self.typed = False   # asked in the quick bar? Then the steps are in the answer
        self.turn = 0        # counts what you said, so that a question isn't dropped in the turn it's asked in
        self.open = None     # the question that's open: {what, until, turn, typed}. what: goal, due, hours, wishes,
        #                      save, move (new dates for a plan that slipped), which (plan to move) or offer
        self.offered = None  # the goal of 'shall we plan it?'
        self.draft = None    # the plan being made
        self.draft_at = None
        self.fresh = False   # did the last turn save a plan? Then a bare 'undo that' is about it
        known = goals.progress
        goals.progress = lambda id: ". ".join(filter(None, [known(id), self.status(id)]))

    # ---- plans.json: {objective ID: {weekly, pace, dues, made}}. dues: {goal ID: its new date}, for what isn't
    # due when goals.md says. The steps are in tasks.json, like all tasks.
    def plans(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except FileNotFoundError:
            return {}
        except ValueError as e:
            kept = self.path.with_name(f"plans.unreadable-{datetime.now():%Y%m%d-%H%M%S}.json")
            shutil.move(self.path, kept)
            print(f"Couldn't read plans.json ({e}). It's kept as {kept.name}.")
            return {}
        return {id: {"dues": {}, "weekly": 2, "pace": 0, **p} for id, p in data.items() if isinstance(p, dict)}

    def _store(self, plans):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(plans, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def steps(self, id, done=False):
        """The planned tasks of a goal that are open, or those that are done; the first ones first."""
        ids = self.goals.under(id)
        found = [t for t in self.tasks.store.load() if t.get("hours") and t["goal"] in ids and (t["status"] == "done") == done]
        return sorted(found, key=lambda t: t["due"] or "9999")

    def _deadline(self, id, plan=None):
        """The day a goal or an item must be done: as in goals.md, or the new date that the plan has."""
        dues, goal, top = (plan or {}).get("dues", {}), self.goals.get(id), self.goals.get(self.goals.objective_of(id))
        if id in dues:
            return date.fromisoformat(dues[id])
        own = goal["due"] if goal else None
        if top and top["id"] in dues:  # an item isn't later than its goal; one that's due with it moves along
            whole = dues[top["id"]]
            own = whole if not own or own == top["due"] else min(own, whole)
        return date.fromisoformat(own) if own else None

    def status(self, id):
        """How the plan of a goal is going, for whoever asks about its progress."""
        plan = self.plans().get(self.goals.objective_of(id))
        left, done = self.steps(id), self.steps(id, done=True)
        if not plan or not (left or done):
            return ""
        late = [t for t in left if t["due"] and t["due"] < self.today().isoformat()]
        said = f"{len(done)} of {_count(len(left) + len(done), 'planned step')} done"
        if late:
            said += f", {len(late)} late"
        return said + (f", the last one is planned for {spoken_day(date.fromisoformat(left[-1]['due']), self.today())}"
                       if left and left[-1]["due"] else "")

    # ================================================================ the conversation
    def plan_goal(self, goal=None):
        """Starts planning, and asks the first thing that isn't known."""
        if not self.goals.ready:
            return "I need your goals first. Paste them into goals dot M D, in my folder, and tell me to read my goals."
        id = self.goals.find(self.asked) or (self.goals.find(_given(goal) or "") if self._said_goal(goal) else None)
        if not id:
            if not re.search(r"\b(?:goals?|objectives?|appraisal|g ?\d+)\b", self.asked, re.I):
                return None  # 'what's the plan for dinner?'
            self._ask("goal")
            return f"Which goal shall we plan? You have {'; '.join(self.goals.name(g['id']) for g in self.goals.objectives())}."
        if self.steps(id) and re.match(r"\W*(?:what|which|when|show|tell)\b", self.asked, re.I):
            return self.show_plan()  # 'what are the milestones for goal 1?'
        return self._begin(id)

    def _said_goal(self, goal):
        named = self.goals.get(self.goals.find(_given(goal) or "") or "")
        return bool(named) and any(_same_word(w, v) for w in _content(self.asked) for v in _content(named["title"]))

    def _begin(self, id):
        plan = self.plans().get(self.goals.objective_of(id), {})
        self.draft = {"goal": id, "dues": dict(plan.get("dues", {})), "weekly": hours_a_week(self.asked), "wishes": None, "new": [], "removed": []}
        self.draft_at = datetime.now()
        said = re.search(r"\b(?:by|until|before)\b(.+)", self.asked, re.I)
        if said and (day := self._day(said[1])):  # 'plan goal 3, it has to be done by June'
            self.draft["dues"][id] = day.isoformat()
        return self._next()

    def _next(self):
        """Asks for what's still missing, or makes the proposal."""
        d = self.draft
        name, today = self.goals.name(d["goal"]), self.today()
        deadline = self._deadline(d["goal"], d)
        if not deadline or deadline <= today:
            self._ask("due")
            when = f"{name} was due {spoken_day(deadline, today)}. What's the new date" if deadline else f"By when should {name} be done"
            return f"{when}? You can say a day or a month."
        if not d["weekly"]:
            self._ask("hours")
            return f"Let's plan {name}, due {spoken_day(deadline, today)}. How many hours a week can you give it?"
        if d["wishes"] is None:
            self._ask("wishes")
            if left := len(self.steps(d["goal"])):
                return f"There {'is' if left == 1 else 'are'} {_count(left, 'open step')} in the plan already. What should be added? Say nothing, and I'll only set new dates."
            return "Is anything done already, or is there something that has to be in it? If not, just say no."
        return self._propose()

    def _ask(self, what):
        self.open = {"what": what, "until": datetime.now() + ANSWER_WITHIN, "turn": self.turn, "typed": self.typed}

    def _answer(self, text):
        if not self.open or self.open["typed"] != self.typed:
            return None  # what's typed doesn't answer what was asked aloud
        question, self.open = self.open, None
        if datetime.now() > question["until"]:
            return None
        what, yes, no = question["what"], _YES.match(text) and _YES_START.match(text), _NO.match(text)
        no = bool(no) and not text[no.end():].strip(" .!")
        if _CANCEL.match(text):
            self.draft = None
            return "Okay, I left the plan as it was."
        if what == "offer":
            return self._begin(self.offered) if yes else "Okay, maybe another time." if no else None
        if what == "which":
            id = self.goals.find(text) if len(text.split()) < 12 else None
            return self.move(self.goals.objective_of(id)) if id else None
        if what == "goal":
            id = self.goals.find(text)
            if not id and (m := re.match(r"^\W*(?:the )?(\w+)(?: one)?\W*$", text)):  # 'the second one', '2'
                id = f"G{_ORDINALS.get(m[1].lower()) or _NUMBERS.get(m[1].lower()) or m[1]}"
                id = id if self.goals.get(id) else None
            return self._begin(id) if id else None
        if what == "due":
            if day := self._day(text):
                self.draft["dues"][self.draft["goal"]] = day.isoformat()
                return self._next()
        elif what == "hours":
            if weekly := hours_a_week(text, alone=True):
                self.draft["weekly"] = weekly
                return self._next()
        elif what == "wishes":
            if not _ELSE.search(text) and not _ORDER.search(text):
                self.draft["wishes"] = "" if _NOTHING.match(text) else text
                return self._propose()
        elif what in ("save", "move"):
            if yes:
                saved = self.save()
                more = self.catch_up() if what == "move" else ""  # another plan may have slipped too
                return f"{saved} {more}".strip()
            if no and what == "move":
                self.draft = None
                return "Okay, the dates stay as they are."
            if no:
                self._ask(what)
                return "Okay, nothing is saved. Tell me what to change, like, make it three hours a week, or, leave out the workshop."
            if changed := self._adjust(text):
                return changed
            self._ask(what)  # the model may see a change in it
            return None
        self._ask(what)  # something else was said; the question is still open
        return None

    def _day(self, text):
        """A day in the future: 'June 30', 'end of March', 'in six weeks'."""
        today = self.today()
        day = last_day(text, today)[0] or parse_due(text, today) or last_day(f"by {text.strip(' .!')}", today)[0]
        return day if day and day > today else None

    def _adjust(self, text):
        """Another number of hours a week or another end, for the plan as it is."""
        weekly = hours_a_week(text)
        day = self._day(text) if re.search(r"\b(?:by|until|till|due|date|finish|end|done|ready|deadline|move it to)\b", text, re.I) else None
        if not weekly and not day:
            return None
        if weekly:
            self.draft["weekly"] = weekly
        if day:
            self.draft["dues"][self.draft["goal"]] = day.isoformat()
        return "Okay. "+ self._summary()

    # ================================================================ making the plan
    def _groups(self, id):
        """The milestones that your goals file gives: the items under the goal, or the item itself."""
        items = [g for g in self.goals.all() if g["parent"] == id]
        goal = self.goals.get(id)
        return items or ([goal] if goal["parent"] else [])

    def _propose(self):
        d = self.draft
        kept = self.steps(d["goal"])
        if not (kept and d["wishes"] == ""):
            try:
                d["new"] = self._break_down(d, kept)
            except Exception as e:
                print(f"[plan] {e}")
                self._ask("wishes")
                return "Sorry, I couldn't make a plan just now. Say just plan it to try again."
        if not d["new"] and not kept:
            self._ask("wishes")
            return "I couldn't think of any steps. What has to happen for it? Tell me in a sentence or two."
        return self._summary()

    def _break_down(self, d, kept):
        """The new steps: [{title, hours, goal, milestone}]. The model proposes, and this checks."""
        id = d["goal"]
        goal, groups = self.goals.get(id), self._groups(id)
        have = [t["title"] for t in self.tasks.store.load() if t["goal"] in self.goals.under(id)]
        done = [e["what"] for e in self.evidence.all(id)] if self.evidence else []
        role = "; ".join(self.goals._load()["roles"])[:400]
        most = 4 if len(groups) <= 3 else 3
        step = {"type": "array", "minItems": 0, "maxItems": most, "items": {
            "type": "object", "required": ["step", "hours"], "properties": {"step": {"type": "string"}, "hours": {"type": "integer"}}}}
        told = [f"The goal: {goal['title']}"] + [f"Measured by: {m}" for m in goal["measures"]]
        if role:
            told.append(f"Their role: {role}")
        if have or done:
            told.append("Already done or already on their list, so leave these out: " + "; ".join(dict.fromkeys(done + have)))
        if d["wishes"]:
            told.append(f"What they said about it: {d['wishes']}")
        if groups:
            told.append("Its parts:\n" + "\n".join(f"{g['id']}: {g['title']}" + "".join(f" (measured by: {m})" for m in g["measures"]) for g in groups))
            ask = f"Break each part into 1 to {most} steps, in the order to do them. A part that they said is done gets no steps."
            schema = {"type": "object", "required": [g["id"] for g in groups], "properties": {g["id"]: step for g in groups}}
        else:
            ask = f"Give 2 to 4 milestones, and break each into 1 to {most} steps, in the order to do them."
            schema = {"type": "object", "required": ["milestones"], "properties": {"milestones": {
                "type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "object", "required": ["name", "steps"], "properties": {
                    "name": {"type": "string"}, "steps": step}}}}}
        prompt = ("You help someone plan a goal from their yearly appraisal. They work on it next to their normal project work.\n\n"
                  + "\n".join(told) + f"\n\n{ask} A step is one concrete thing that they do themselves and that can be finished, "
                  "in 3 to 9 words, starting with a verb. Say what it's about, so that it's clear on its own in a to-do list. "
                  "Don't put dates in it. hours is how many hours of their own work it takes, from 1 to 40.")
        answer = self.ask_model(prompt, schema)
        found = ([(g["id"], g["title"], answer.get(g["id"])) for g in groups] if groups else
                 [(id, str(m.get("name") or ""), m.get("steps")) for m in answer.get("milestones") or [] if isinstance(m, dict)])
        out, seen = [], {_key(t) for t in have}
        for goal_id, milestone, steps in found:
            for s in steps if isinstance(steps, list) else []:
                title = re.sub(r"\s+", " ", str(s.get("step") or "")).strip(" .-")
                if not title or _key(title) in seen or len(out) >= MOST_STEPS:
                    continue
                seen.add(_key(title))
                title = title[0].lower() + title[1:] if title[1:2].islower() else title
                try:
                    hours = min(MOST_HOURS, max(1, int(s.get("hours"))))
                except (TypeError, ValueError):
                    hours = 4
                out.append({"title": title, "hours": hours, "goal": goal_id, "milestone": milestone})
        return out

    def _lay_out(self):
        """The whole plan with dates: what's open already, and then the new steps."""
        d = self.draft
        kept = [{"title": t["title"], "hours": t["hours"], "goal": t["goal"], "project": t["project"], "old": t["due"],
                 "milestone": t.get("milestone")} for t in self.steps(d["goal"]) if (t["title"], t["project"]) not in d["removed"]]
        steps = kept + d["new"]
        whole = self._deadline(d["goal"], d)
        limits = [(s["hours"], self._deadline(s["goal"], d) or whole) for s in steps]
        # an item that's overdue can only be done as soon as possible: it has no say in the pace
        late = {s["goal"] for s, (_, limit) in zip(steps, limits) if limit and limit <= self.today()}
        days, pace, fits, needs = schedule([(h, whole if limit and limit <= self.today() else limit) for h, limit in limits],
                                           d["weekly"], self.today())
        for s, day in zip(steps, days):
            s["due"] = day
        return sorted(steps, key=lambda s: s["due"]), pace, fits, needs, late

    def _summary(self):
        """The proposal in words, ending with a question."""
        d, today = self.draft, self.today()
        steps, pace, fits, needs, late = self._lay_out()
        if not steps:
            self._ask("save")
            return "There are no steps left in it. Tell me what to add."
        self._write_outline()
        total, end, deadline = sum(s["hours"] for s in steps), steps[-1]["due"], self._deadline(d["goal"], d)
        said = [f"Here's a plan for {self.goals.name(d['goal'])}: {_count(len(steps), 'step')}, about {spoken_hours(total)}."]
        groups = {}
        for s in steps:
            groups.setdefault(s.get("milestone") or self.goals.name(s["goal"]), []).append(s)
        if self.typed:
            said.append("\n\n" + self._list(steps) + "\n\n")
        else:
            said.append(" ".join(f"{shorten(name, 60)}, {_count(len(own), 'step')}, by {spoken_day(own[-1]['due'], today)}."
                                 for name, own in list(groups.items())[:5]))
        if fits:
            others = sum(p["pace"] for id, p in self.plans().items() if id != self.goals.objective_of(d["goal"]) and self.steps(id))
            said.append(f"That's about {spoken_hours(pace)} a week, and it's done before {spoken_day(deadline, today)}."
                        + (f" With your other plans it's {spoken_hours(pace + others)} a week." if others else ""))
        else:
            misses = [s for s in steps if (limit := self._deadline(s["goal"], d)) and s["due"] > limit and s["goal"] not in late]
            what = "it" if end > deadline else self.goals.name(misses[0]["goal"]) if misses else "it"
            day = end if end > deadline else misses[0]["due"] if misses else end
            said.append(f"But that isn't realistic: with {spoken_hours(d['weekly'])} a week, {what} is done on {spoken_day(day, today)}, "
                        f"and it's due {spoken_day(deadline if end > deadline or not misses else self._deadline(misses[0]['goal'], d), today)}. "
                        + (f"It would take {spoken_hours(math.ceil(needs * 2) / 2)} a week. " if needs <= 60 else "")
                        + "You can give it more hours, a later date, or leave something out.")
        self._ask("save")
        said.append("The hours are my guess." + ("" if self.typed else " The steps are in goal plans, in my folder.")
                    + ((" Shall I add them to your tasks?" if d["new"] else " Shall I set these dates?") if fits else " Or shall I save it as it is?"))
        return re.sub(r" ?\n\n ?", "\n\n", " ".join(said))

    # ---- changes to the proposal
    def _step(self, words):
        """The step of the proposal that's meant, or None."""
        words = re.sub(r"\s*\([\d.]+ hours?\)\W*$", "", words or "")  # as it's listed in context()
        wanted = _content(words)
        steps = self._lay_out()[0] if self.draft else []
        fits = [s for s in steps if _key(s["title"]) == _key(words)]
        if not fits and wanted:
            fits = [s for s in steps if all(any(_same_word(w, v) for v in _content(s["title"])) for w in wanted)]
        return fits[0] if len(fits) == 1 else None

    def remove_step(self, step=None):
        if not self.draft:
            return None
        if not (found := self._step(step)):
            return self._unclear()
        self.draft["new"] = [s for s in self.draft["new"] if s["title"] != found["title"]]
        if "project" in found:
            self.draft["removed"].append((found["title"], found["project"]))
        return f"Okay, without {found['title']}. " + self._summary()

    def _unclear(self):
        self._ask("save")
        return "I'm not sure which step you mean, so I haven't changed anything. Say a few of its words."

    def add_step(self, step=None, hours=None):
        title = (_given(step) or "").strip(" .")
        if not self.draft or not title:
            return None
        said = hours_in(self.asked)
        near = self._groups(self.draft["goal"])
        words = _content(title)
        best = max(near, key=lambda g: sum(any(_same_word(w, v) for v in _content(g["title"])) for w in words), default=None)
        fits = best and any(_same_word(w, v) for w in words for v in _content(best["title"]))
        self.draft["new"].append({"title": title, "hours": min(MOST_HOURS, max(1, round(said))) if said else 4,
                                  "goal": best["id"] if fits else self.draft["goal"], "milestone": best["title"] if fits else "Other steps"})
        return f"Okay, with {title}, {'' if said else 'I guess '}{spoken_hours(said or 4)}. " + self._summary()

    def estimate_step(self, step=None, hours=None):
        if not self.draft or not (said := hours_in(self.asked)):
            return None  # the number has to come from you
        if not (found := self._step(step)):
            return self._unclear()
        for s in self.draft["new"]:
            if s["title"] == found["title"]:
                s["hours"] = min(MOST_HOURS, max(1, round(said)))
        if "project" in found:
            self._edit_tasks({(found["title"], found["project"]): {"hours": min(MOST_HOURS, max(1, round(said)))}}, f"the hours of {found['title']}")
        return f"Okay, {spoken_hours(said)} for {found['title']}. " + self._summary()

    # ================================================================ saving
    def _edit_tasks(self, changes, name):
        """changes: {(title, project): fields} for open tasks."""
        with self.tasks.store.lock:
            items = self.tasks.store.load()
            for t in items:
                if t["status"] != "done" and (t["title"], t["project"]) in changes:
                    t.update(changes[(t["title"], t["project"])])
            self.tasks._save(items, name)

    def save(self):
        """Puts the proposal in the task list, as one change that can be undone."""
        d = self.draft
        if not d or datetime.now() - self.draft_at > KEEP_DRAFT:
            return "There's no plan to save. Say, let's plan goal 1, to make one."
        steps, pace, _, _, _ = self._lay_out()
        if not steps:
            return "There are no steps in the plan yet."
        name = self.goals.name(d["goal"])
        with self.tasks.store.lock:
            items = self.tasks.store.load()
            items = [t for t in items if t["status"] == "done" or (t["title"], t["project"]) not in d["removed"]]
            moved = {(s["title"], s["project"]): s["due"] for s in steps if "project" in s}
            for t in items:
                if t["status"] != "done" and (t["title"], t["project"]) in moved:
                    t["due"] = moved[(t["title"], t["project"])].isoformat()
            new = [s for s in steps if "project" not in s]
            items += [{"title": s["title"], "project": None, "priority": "normal", "status": "todo", "due": s["due"].isoformat(),
                       "created": self.today().isoformat(), "done_on": None, "goal": s["goal"], "hours": s["hours"],
                       "milestone": s["milestone"]} for s in new]
            self.tasks._save(items, f"the plan for {name}")
        plans = self.plans()
        plans[self.goals.objective_of(d["goal"])] = {"weekly": d["weekly"], "dues": d["dues"], "pace": round(pace, 1),
                                                     "made": self.today().isoformat()}
        self._store(plans)
        self.draft = self.open = None
        self.fresh = True
        self._write_outline()
        first = steps[0]
        return (f"Great, {'I added ' + _count(len(new), 'step') + ' to your tasks' if new else 'the steps have new dates'}. "
                f"The first one is {first['title']}, by {spoken_day(first['due'], self.today())}.")

    # ================================================================ what slipped
    def slipped(self):
        """The planned steps that are late, by goal: {objective ID: [task]}."""
        today, out = self.today().isoformat(), {}
        for id in self.plans():
            if self.goals.get(id) and (late := [t for t in self.steps(id) if t["due"] and t["due"] < today]):
                out[id] = late
        return out

    def replan(self, goal=None):
        """New dates for what's left of a plan, without new steps."""
        id = self.goals.find(self.asked)
        id = self.goals.objective_of(id) if id else None
        if not id:
            plans = [p for p in self.plans() if self.steps(p)]
            late = list(self.slipped())
            if len(late or plans) != 1:
                if not plans:
                    return self.plan_goal(goal)
                self._ask("which")
                return f"Which plan shall I give new dates? There's one for {_join(self.goals.name(p) for p in plans)}."
            id = (late or plans)[0]
        if not self.steps(id):
            return self._begin(id)
        return self.move(id)

    def move(self, id, weekly=None):
        """Proposes new dates for the open steps of a goal."""
        plan = self.plans().get(id, {})
        self.draft = {"goal": id, "dues": dict(plan.get("dues", {})), "weekly": weekly or hours_a_week(self.asked) or plan.get("weekly") or 2,
                      "wishes": "", "new": [], "removed": []}
        self.draft_at = datetime.now()
        deadline = self._deadline(id, self.draft)
        return self._next() if not deadline or deadline <= self.today() else self._summary()

    def catch_up(self):
        """Offers new dates for a plan that slipped, the goal with the highest weightage first. '' if none did."""
        slipped = self.slipped()
        if not slipped:
            return ""
        id = max(slipped, key=self.weight)
        late, plan, today = slipped[id], self.plans()[id], self.today()
        summary = self.move(id, plan["weekly"])
        said = f"In the plan for {self.goals.name(id)}, {_join(t['title'] for t in late[:3])} {'is' if len(late) == 1 else 'are'} late"
        said += f", and {len(late) - 3} more. " if len(late) > 3 else ". "
        if self.open["what"] != "save":
            return said + summary  # the goal itself is overdue: it asks for a new date first
        steps, pace, fits, _, _ = self._lay_out()
        if not fits:
            return said + summary.replace("Here's a plan", "Here's what new dates would look like", 1)
        self._ask("move")
        return said + (f"That happens. With new dates it's all done by {spoken_day(steps[-1]['due'], today)}, at about "
                       f"{spoken_hours(pace)} a week, still in time. Shall I set them?")

    def offer(self):
        """Offers to plan the goal with the highest weightage that has no plan. '' if they all have one."""
        today = self.today().isoformat()
        without = [g["id"] for g in self.goals.objectives() if not self.steps(g["id"]) and not self.steps(g["id"], done=True)
                   and not (g["due"] and g["due"] <= today)]
        if not without:
            return ""
        self.offered = max(without, key=self.weight)
        self._ask("offer")
        return f"{self.goals.name(self.offered)} has no plan yet. Shall we make one?"

    def weight(self, id):
        goal = self.goals.get(self.goals.objective_of(id) or "") or {}
        return goal.get("final_weight") or goal.get("weight") or 0

    # ================================================================ goal-plans.md
    def _list(self, steps):
        out, now = [], None
        for s in sorted(steps, key=lambda s: (min(x["due"] for x in steps if x.get("milestone") == s.get("milestone")), s.get("milestone") or "", s["due"])):
            if s.get("milestone") != now:
                now = s.get("milestone")
                out.append(f"**{now or 'Other steps'}**")
            out.append(f"- {s['due']:%Y-%m-%d}: {s['title']} ({spoken_hours(s['hours'])})")
        return "\n".join(out)

    def outline(self):
        out = []
        if self.draft:
            steps, pace, _, _, _ = self._lay_out()
            out.append(f"## Proposal for {self.goals.name(self.draft['goal'])}\n\nNot saved yet. Say \"save the plan\" if it's right.\n\n{self._list(steps)}\n")
        for id, plan in self.plans().items():
            left = [{**t, "due": date.fromisoformat(t["due"])} for t in self.steps(id) if t["due"]]
            if self.goals.get(id) and (left or self.steps(id, done=True)):
                out.append(f"## {self.goals.name(id)}\n\n{self.status(id)}. {spoken_hours(plan['weekly'])} a week.\n\n{self._list(left)}\n")
        return "\n".join(out)

    def _write_outline(self):
        try:
            tmp = self.outline_path.with_suffix(".tmp")
            tmp.write_text("# Plans for your goals\n\nThis file is written again each time a plan changes. The steps are in your task list, "
                           "so change them there, by voice.\n\n" + self.outline(), encoding="utf-8")
            os.replace(tmp, self.outline_path)
        except OSError as e:  # open in another program: it's only for reading
            print(f"[plan] couldn't write {self.outline_path.name}: {e}")

    def show_plan(self, goal=None):
        id = self.goals.find(self.asked)
        id = self.goals.objective_of(id) if id else None
        plans = [p for p in self.plans() if self.goals.get(p) and (self.steps(p) or self.steps(p, done=True))]
        if id and id not in plans:
            return f"There's no plan for {self.goals.name(id)} yet. Say, let's plan goal {id[1:]}, to make one."
        if not plans:
            return "There are no plans yet. Say, let's plan goal 1, to make one."
        self._write_outline()
        if self.typed:
            return self.outline()
        said = []
        for p in [id] if id else plans:
            left = self.steps(p)
            following = "; ".join(f"{t['title']}, {spoken_day(date.fromisoformat(t['due']), self.today())}" for t in left[:3 if id else 1] if t["due"])
            said.append(f"{self.goals.name(p)}: {self.status(p)}." + (f" Next: {following}." if following else ""))
        return " ".join(said)

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.asked = text
        self.turn += 1
        fresh, self.fresh = self.fresh, False
        if fresh and _UNDO.match(text) and (undone := self.tasks.store.undo()):
            self._write_outline()
            return f"Okay, I took back {undone}."
        if answer := self._answer(text):
            return answer
        if self.draft and _SAVE.match(text):
            return self.save()
        if _REPLAN.search(text) and any(self.steps(id) for id in self.plans()):
            return self.replan()
        return None

    def drop_question(self):
        if self.open and self.open["turn"] != self.turn:  # one asked just now belongs to the answer
            self.open = None  # the draft stays, for 'save the plan'

    def _proposing(self):
        return bool(self.draft and self.open and self.open["what"] in ("save", "move") and self.open["typed"] == self.typed)

    def about(self, text):
        return self.goals.ready and (bool(_PLAN.search(text)) or self._proposing() and text.startswith(self.asked) and not _ORDER.search(text))

    def instead_of(self, text):
        """While a proposal is open, 'remove the workshop' is about the plan, not about the task list."""
        return ["add_task", "remove_task", "update_task", "complete_task"] if self._proposing() and not _ORDER.search(text) else []

    def context(self, text="", now=None):
        self.asked = text or self.asked
        out = "The user's goals:\n" + self.goals.list_lines()
        if self._proposing():
            out += (f"\n\nYou just proposed this plan for {self.goals.name(self.draft['goal'])}, and it isn't saved yet:\n"
                    + "\n".join(f"- {s['title']} ({s['hours']} hours)" for s in self._lay_out()[0])
                    + "\nIf the user wants a change in it, call the function for that. If they talk about something else, don't.")
        elif plans := [p for p in self.plans() if self.goals.get(p)]:
            out += f"\nThere's a plan for {_join(plans)}."
        return out

    @property
    def tools(self):
        if self._proposing():
            which = ("string", "Which step: its words, copied from the plan", True)
            return [
                Tool("remove_step", "Leave a step out of the proposed plan.", self.remove_step, {"step": which}),
                Tool("add_step", "Put another step in the proposed plan.", self.add_step, {
                    "step": ("string", "The step, short, starting with a verb", True)}),
                Tool("estimate_step", "Change how many hours a step of the proposed plan takes.", self.estimate_step, {"step": which})]
        goal = ("string", "The ID of the goal, like G2, if they name one", False)
        return [
            Tool("plan_goal", "Make a plan for a goal: break it down into milestones and steps with dates. Not for advice in "
                 "general.", self.plan_goal, {"goal": goal}),
            Tool("replan", "Give an existing plan new dates, when the user is behind or wants to reschedule it.", self.replan, {"goal": goal}),
            Tool("show_plan", "Tell what the plan for a goal is and how it's going, when the user asks about a plan.", self.show_plan, {"goal": goal})]
