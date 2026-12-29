"""The end of your workday: what got done, what's still open, and the three things that come first on the next one.

It's offered once on weekdays, half an hour before your working hours end (checkins.py), and you can ask for it: 'let's wrap
up my day'. It takes the place of the question about evidence, which comes at its end, and on a day with the weekly review
(reviews.py) it isn't offered. After it, the check-ins stop until the next morning, which starts with the three that you
agreed on.

The code here counts, picks and words everything from what the other parts have, so that it only says what's real. Lists are
cut short on purpose: what others want from you is counted, not read out (triage.py goes through that). The model only works
out what you'd change about the three.

What you agreed on is kept in wrapup.json. Nothing in here needs the microphone, the voice or assistant.py.
"""

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from meetings import clock, span
from tasks import _NO, _YES, _YES_START, _content, _count, _join, _same_word, spoken_day
from toolbox import Tool

BEFORE_END = timedelta(minutes=30)     # offered this long before your working hours end
COUNTS_FROM_HOUR = 13                  # one that you ask for earlier doesn't end the day
ANSWER_WITHIN = timedelta(minutes=5)   # how long the question about the three stays open
TOP = 3
NAMED = 3                              # most things named of one kind
AHEAD = timedelta(days=7)              # a task that's due this soon may be one of the three

# Could this be about the end of the day, or about the three? Broad on purpose: the model decides (see 'about').
_DAY = r"(?:(?:my|the|this|our|today'?s) )?(?:work ?)?(?:day|today|work)\b"
_WRAP = re.compile(rf"\b(?:wrap(?:ping)?|sum(?:ming)?|clos(?:e|ing)|finish(?:ing)?)(?: (?:things|it|this|everything))? ?(?:up|off|out|down)?(?: for| with)? {_DAY}|"
                   rf"\bwrap(?:ping)? {_DAY}[ -]up\b|\b(?:day|daily|evening)[ -]?(?:end )?(?:wrap[ -]?up|summary|review|recap)\b|\bwrap[ -]?ups?\b|"
                   r"\b(?:end|close)[ -]of[ -](?:the[ -]|my[ -])?(?:work ?)?day\b|\bcall(?:ing)? it a day\b|\b(?:done|finished) (?:working )?for (?:today|the day)\b|"
                   r"\bhow (?:was|did|is) my (?:work ?)?day\b", re.I)
_THREE = re.compile(r"\btop[ -](?:three|3|two|2|priorit\w+|tasks?)\b|\b(?:three|3|priorit\w+) (?:\w+ ){0,3}(?:for )?(?:tomorrow|monday)\b|"
                    r"\b(?:first|matters?|focus)\b.*\b(?:tomorrow|monday)\b|\btomorrow\b.*\b(?:first|matters?|focus)\b", re.I)
_WEEK = re.compile(r"\bweek(?:ly|end|'s)?\b", re.I)
_LATER = re.compile(r"^(?:no[, ]+)?(?:not now|later|skip(?: (?:it|this|that))?|nothing|stop|that's (?:all|it)|no,? thanks?(?: you)?)[\s.!]*$", re.I)
_ONLY = re.compile(r"\b(?:only|just|nothing else)\b", re.I)
_DISAGREES = re.compile(r"\b(?:no|not|don'?t|isn'?t|nope|different|differently|change|other|another|instead|swap|wrong|hmm)\b", re.I)
_EDITS = re.compile(r"\b(?:due|priority|status|renam\w*|blocked|stuck|project|postpone|(?:mon|tues|wednes|thurs|fri|satur|sun)day|next week)\b", re.I)
_DELETES = re.compile(r"\b(?:delete|tasks?|to-?dos?|to do list|altogether|completely|entirely)\b", re.I)
_SWITCH = re.compile(r"\b(?:stop|don'?t|do not|never|no more|turn|start|again|off|on|every|always)\b", re.I)


def next_workday(day):
    day += timedelta(days=1)
    while day.weekday() > 4:
        day += timedelta(days=1)
    return day


def _named(items):
    """'a, b and c', with a number for what's left."""
    items = list(items)
    more = len(items) - NAMED
    return ", ".join(items[:NAMED]) + f" and {more} more" if more > 0 else _join(items)


def _cap(text):
    return text[:1].upper() + text[1:]


class WrapUp:
    typed = False   # the answer is shown in the quick bar, so it may have a layout

    def __init__(self, path, tasks, goals=None, evidence=None, reviews=None, meetings=None, emails=None, sorter=None, debriefs=None,
                 finished=None, doing=None, talked_about=None, ends=17):
        """doing(day) gives what you said you were doing, talked_about(day) the names of the conversations. ends: the hour at
        which your work ends. The others are the parts of the assistant by those names; all but tasks may be None."""
        self.path, self.tasks, self.goals, self.evidence, self.reviews = Path(path), tasks, goals, evidence, reviews
        self.meetings, self.emails, self.sorter, self.debriefs, self.finished = meetings, emails, sorter, debriefs, finished
        self.doing, self.talked_about, self.ends = doing or (lambda day: []), talked_about or (lambda day: []), ends
        self.heard, self.now = "", None
        self.open = None    # the question about the three: {"day", "top": [titles], "until", "ends_day"}

    # ================================================================ wrapup.json
    def _load(self):
        """{"done": the last day that was wrapped up, "for": day, "top": [titles you agreed on], "off": bool}"""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        top = data.get("top")
        return {**data, "top": [t for t in top if isinstance(t, str)] if isinstance(top, list) else []}

    def _keep(self, **values):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({**self._load(), **values}, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    # ================================================================ when (see checkins.py)
    def has_the_day(self, now=None):
        """Is a wrap-up offered today? Then the check-in about evidence isn't needed."""
        now = now or datetime.now()
        if now.weekday() > 4 or self._load().get("off"):
            return False
        return not (self.reviews and (self.reviews.due(now) or self.reviews.done_on(now.date())))

    def due(self, now=None):
        now = now or datetime.now()
        ends = datetime.combine(now.date(), datetime.min.time()) + timedelta(hours=self.ends)
        return now >= ends - BEFORE_END and not self.over(now) and self.has_the_day(now)

    def over(self, now=None):
        """Has this day been wrapped up? Then the check-ins wait until tomorrow."""
        return self._load().get("done") == f"{now or datetime.now():%Y-%m-%d}"

    def agreed(self, day):
        """The open tasks that you agreed to start this day with, in that order."""
        data = self._load()
        if data.get("for") != day.isoformat():
            return []
        left = {t["title"]: t for t in self.tasks.store.load() if t["status"] != "done"}
        return [left[title] for title in data["top"] if title in left]

    # ================================================================ the wrap-up
    def wrap_up(self, now=None):
        """All of it, in words. It ends with one question: are these the right three?"""
        now = now or self.now or datetime.now()
        first = not self.over(now)
        items = self.tasks.store.load()
        day = next_workday(now.date())
        top = self._suggest(items, day, now.date())
        parts = [("Done today", self._done(items, now)), ("Still open", self._open(items, top, now.date())),
                 (_cap(spoken_day(day, now.date())), self._ahead(day, now.date()))]
        ends_day = now.hour >= COUNTS_FROM_HOUR
        if ends_day:
            self._keep(done=now.date().isoformat())
        self._ask(day, [t["title"] for t in top], ends_day and first)
        return self._laid_out(parts, top, day, now.date())

    def _laid_out(self, parts, top, day, today):
        when = spoken_day(day, today)
        reasons = [t["title"] + self._reason(t, today) for t in top]
        question = "Do you agree?" if top else f"You have no open tasks for {when}. What should come first?"
        if not self.typed:
            order = [r if len(top) == 1 else f"{n}, {r}" for n, r in zip(("first", "second", "third"), reasons)]
            three = f"For {when}, I suggest {'this' if len(top) == 1 else 'these ' + ('two' if len(top) == 2 else 'three')}: {'; '.join(order)}." if top else ""
            return " ".join(filter(None, [*(line for _, lines in parts for line in lines), three, question]))
        blocks = [f"**{name}**\n\n" + "\n".join(f"- {line}" for line in lines) for name, lines in parts if lines]
        if top:
            blocks.append(f"**First {'on ' if when not in ('tomorrow', 'today') else ''}{when}**\n\n" + "\n".join(f"{n}. {r}" for n, r in enumerate(reasons, 1)))
        return "\n\n".join([*blocks, question])

    def _reason(self, task, today):
        due = task["due"] and date.fromisoformat(task["due"])
        said = f", {'was due' if due <= today else 'due'} {spoken_day(due, today)}" if due else ", in progress" if task["status"] == "in_progress" else ""
        return said + (f", for {self.goals.name(task['goal'])}" if self._goal(task) else "")

    def _goal(self, task):
        return bool(self.goals and self.goals.ready and self.goals.get(task["goal"] or ""))

    # ---- what got done
    def _done(self, items, now):
        today = now.date().isoformat()
        done, said = [t["title"] for t in items if t["status"] == "done" and t["done_on"] == today], []
        if done:
            said.append(f"Today you finished {_count(len(done))}: {_named(done)}.")
        data = self._load()
        if data.get("for") == today and data["top"]:
            hit = len(set(data["top"]) & set(done))
            said.append(f"{hit or 'None'} of the {len(data['top'])} you planned to do first {'is' if hit < 2 else 'are'} done.")
        logged = [e["what"] for e in self.evidence.all() if e["date"] == today and e["what"] not in done] if self.evidence else []
        if logged:
            said.append(f"Logged for your goals: {_named(logged)}.")
        attended = len(self.meetings.attended(now)) if self.meetings else 0
        decisions = sum(len(d["decisions"]) for d in self.debriefs.told_on(now.date())) if self.debriefs else 0
        if attended:
            said.append(f"You had {_count(attended, 'meeting')}" + (f" and noted {_count(decisions, 'decision')}" if decisions else "") + ".")
        elif decisions:
            said.append(f"You noted {_count(decisions, 'decision')} from your meetings.")
        if self.finished and (files := self.finished.worked_on(now.date(), now.date())):
            said.append(re.sub(r"\s*\n+(?:- )?", " ", files).replace("**", ""))
        if not done and not logged:
            doing = list(dict.fromkeys(self.doing(now.date())))
            if doing:
                said.append(f"You told me you were {_named(doing)}.")
            elif not said and (names := list(dict.fromkeys(self.talked_about(now.date())))):
                said.append(f"No task was finished today. Our conversations were about {_named(names)}.")
        return said or ["I have nothing noted as done today."]

    # ---- what's still open
    def _undecided(self, task):
        """Something that others want from you, which you haven't decided about."""
        return bool(self.sorter and self.sorter.undecided(task))

    def _open(self, items, top, today):
        said = []
        due = [t for t in items if t["status"] not in ("done", "blocked") and t["due"] and t["due"] <= today.isoformat()]
        if due:
            rest = [t["title"] for t in due if t not in top]  # the others are named with the three
            said.append(f"{_count(len(due))} that {'was' if len(due) == 1 else 'were'} due {'is' if len(due) == 1 else 'are'} still open"
                        + (f"{':' if len(rest) == len(due) else ', including'} {_named(rest)}" if rest else "") + ".")
        waiting = len(self.sorter.actions()) if self.sorter else 0
        if waiting:
            said.append(f"{_count(waiting, 'action')} from others {'waits' if waiting == 1 else 'wait'} for your decision.")
        late = self.sorter.owed() if self.sorter else []
        if late:
            owing = "; ".join(f"{w['who'] or 'someone'} still owes you {w['title']}" for w in late[:2])
            said.append(_cap(owing) + (f"; and {len(late) - 2} more late answers" if len(late) > 3 else "; and 1 more late answer" if len(late) == 3 else "") + ".")
        if self.sorter and (drafts := len(self.sorter.drafts())):
            said.append(f"{_count(drafts, 'draft')} {'is' if drafts == 1 else 'are'} ready for your review.")
        return said or ["Nothing that was due is left open."]

    # ---- the next day
    def _ahead(self, day, today):
        """The calendar of that day in a sentence, if it's known."""
        events = self.meetings.known_on(day) if self.meetings else None
        if events is None:
            return []
        when, busy = spoken_day(day, today), [e for e in events if e.takes_time]
        if not busy:
            return [f"Your calendar is free {'' if when == 'tomorrow' else 'on '}{when}."]
        said = f"{'Tomorrow' if when == 'tomorrow' else 'On ' + when} you have {len(busy)} calendar {'entry' if len(busy) == 1 else 'entries'}, " + (
            f"{'at' if len(busy) == 1 else 'the first at'} {clock(max(busy[0].start, datetime.combine(day, datetime.min.time())))}")
        free = self.meetings.longest_free(day)
        return [said + (f", and your longest free time is {span(*free)}" if free else ", and no free hour") + "."]

    def _weight(self, task):
        goal = self._goal(task) and self.goals.get(self.goals.objective_of(task["goal"]))
        return (goal["final_weight"] or goal["weight"] or 0) if goal else 0

    def _rank(self, task, day, before):
        """How much it belongs at the top of that day, 0 being the most. None: it doesn't."""
        soon, due, high = day.isoformat(), task["due"], task["priority"] == "high"
        if task["status"] in ("done", "blocked"):
            return None
        if due and due <= soon:
            return 0 if high else 1
        if self._undecided(task):
            return None  # it may not be yours to do at all
        if (task.get("sorted") or {}).get("choice") == "schedule":
            return None  # you gave it a later day
        if task["title"] in before:
            return 1
        if task["status"] == "in_progress":
            return 2
        near = bool(due) and due <= (day + AHEAD).isoformat()
        if high or near and self._goal(task):
            return 3
        return 4 if near else 5 if self._goal(task) else 6 if not due else None

    def _suggest(self, items, day, today):
        """The three for that day. At least one is for a goal, if there's such a task and the others leave room."""
        data = self._load()
        before = data["top"] if data.get("for") == today.isoformat() else []
        ranked = [(rank, -self._weight(t), t["due"] or "9999", n, t) for n, t in enumerate(items) if (rank := self._rank(t, day, before)) is not None]
        ranked.sort(key=lambda r: r[:4])
        top, rest = ranked[:TOP], ranked[TOP:]
        if len(top) == TOP and top[-1][0] > 0 and not any(self._goal(r[4]) for r in top) and (for_goal := next((r for r in rest if self._goal(r[4])), None)):
            top[-1] = for_goal
        return [r[4] for r in top]

    # ================================================================ agreeing on the three
    def _ask(self, day, top, ends_day=False):
        self.open = {"day": day, "top": top, "until": datetime.now() + ANSWER_WITHIN, "ends_day": ends_day}

    def _is_open(self):
        return bool(self.open) and datetime.now() < self.open["until"]

    def _settle(self, day, top):
        """Keeps the three, and goes on to the last question of the day."""
        ends_day, self.open = bool(self.open and self.open["ends_day"]), None
        self._keep(**{"for": day.isoformat(), "top": top})
        return f"Noted for {spoken_day(day, self._today())}: {_join(top)}." + self._evidence(ends_day)

    def _evidence(self, ends_day):
        if not (ends_day and self.evidence and self.goals and self.goals.ready):
            return ""
        self.evidence.expect()
        return " Did anything today move a goal forward that isn't logged yet?"

    def _today(self):
        return (self.now or datetime.now()).date()

    def _current(self):
        """(day, titles) that a change is about: those in the question, those you agreed on, or what it would suggest."""
        if self._is_open():
            return self.open["day"], self.open["top"]
        data, today = self._load(), self._today()
        days = {today: "today", next_workday(today): "next"}
        for day in days:
            if data.get("for") == day.isoformat() and data["top"] and not (day == today and re.search(r"\btomorrow\b", self.heard, re.I)):
                return day, [t["title"] for t in self.agreed(day)]
        day = next_workday(today)
        return day, [t["title"] for t in self._suggest(self.tasks.store.load(), day, today)]

    def _said(self, title):
        """Were most words of this title said just now?"""
        words, said = set(_content(title)), _content(self.heard)
        return bool(words) and sum(any(_same_word(w, v) for v in said) for w in words) >= 0.5 * len(words)

    def _touched(self, title):
        return any(_same_word(w, v) for w in _content(title) for v in _content(self.heard) if len(v) > 3)

    def set_top_three(self, tasks=None):
        """tasks: the new list, in order. Titles that aren't on the to-do list become tasks, if you said them."""
        given = [tasks] if isinstance(tasks, str) else tasks if isinstance(tasks, list) else []
        day, before = self._current()
        items = [t for t in self.tasks.store.load() if t["status"] != "done"]
        titles, top, new, guessed = {t["title"].lower(): t["title"] for t in items}, [], [], False
        for title in given:
            title = re.sub(r"\s+", " ", str(title)).strip(" .")
            known = titles.get(title.lower())
            if not known and title and (fits := [t["title"] for t in items if (words := _content(title)) and all(
                    any(_same_word(w, v) for v in _content(t["title"])) for w in words)]):
                known = fits[0] if len(fits) == 1 else None
                if not known:
                    return f"Which one do you mean: {'; '.join(fits[:NAMED])}?"
            if known and known not in top and (known in before or self._touched(known)):
                top.append(known)
            elif not known and title and self._said(title) and title not in new:
                new.append(title)
                top.append(title)
            elif known not in top:
                guessed = True  # nobody talked about this one
        if guessed and not any(map(self._touched, top)):
            top = []  # 'no, I don't like that': the model made up a list
        removed = top == [t for t in before if t in top] and not any(map(self._touched, top))  # 'leave out the second one'
        if top and not removed and not _ONLY.search(self.heard):  # the model also leaves out what wasn't talked about
            top += [t for t in before if t not in top and not self._touched(t)][:max(0, TOP - len(top))]
        top = top[:TOP]
        if not top or top == before and (not self._is_open() or _DISAGREES.search(self.heard)):  # 'sounds good' gives the same three
            if self._is_open():
                self.open["until"] = datetime.now() + ANSWER_WITHIN
            return "I'm not sure what to change. Name the tasks in the order you want them."
        for title in new:
            if title in top:
                self.tasks.add_task(titles=[title], due=day.isoformat())
                self.tasks.linking = None  # that question isn't asked here
        return self._settle(day, top)

    def show_top_three(self):
        day, top = self._current()
        if self._load().get("for") == day.isoformat() and top:
            return f"First {spoken_day(day, self._today())}: {_join(top)}."
        self._ask(day, top)
        return self._laid_out([], [t for title in top for t in self.tasks.store.load() if t["title"] == title][:TOP], day, self._today())

    def daily_wrap_up(self, on=None):
        """Whether it's offered by itself at the end of the day."""
        if not isinstance(on, bool):
            return None
        self._keep(off=not on)
        self.open = None
        return "Okay, I'll go over your day with you at the end of each workday." if on else (
            "Okay, I won't start that by myself any more. Say, wrap up my day, when you want it.")

    # ================================================================ for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.heard, self.now = text.replace("\u2019", "'"), now or datetime.now()
        if not self._is_open():
            self.open = None
            return None
        text, question = self.heard, self.open
        if _LATER.match(text):
            self.open = None
            return ("Okay." + self._evidence(question["ends_day"])).strip()
        if question["top"] and _YES.match(text) and _YES_START.match(text):
            return self._settle(question["day"], question["top"])
        if (no := _NO.match(text)) and not text[no.end():].strip(" .!"):
            question["until"] = datetime.now() + ANSWER_WITHIN
            return f"What should come first {spoken_day(question['day'], self._today())}?"
        return None

    def drop_question(self):
        self.open = None

    def _answers(self, text):
        return self._is_open() and bool(self.heard) and text.replace("\u2019", "'").startswith(self.heard)

    def about(self, text):
        if self._answers(text):
            return True
        return bool(_WRAP.search(text) and not _WEEK.search(text) or _THREE.search(text))

    def instead_of(self, text):
        if self._is_open():
            # 'drop the login page' takes it out of the three, not off the to-do list
            return ({"add_task", "list_tasks", "log_activity", "todays_focus"} | (set() if _DELETES.search(text) else {"remove_task"})
                    | (set() if _EDITS.search(text) else {"update_task"}))
        if _WRAP.search(text) and not _WEEK.search(text):
            return {"what_i_did", "todays_focus", "list_tasks", "weekly_review", "week_of_work"}
        return {"add_task", "list_tasks", "todays_focus"} if _THREE.search(text) else set()

    def context(self, text="", now=None):
        day, top = self._current()
        when = spoken_day(day, self._today())
        out = f"The top three are the tasks that the user starts with {when}. In order now:\n" + ("\n".join(f"{n}. {t}" for n, t in enumerate(top, 1)) or "(none)")
        others = [t["title"] for t in self.tasks.store.load() if t["status"] != "done" and t["title"] not in top]
        if others:
            out += "\nOther open tasks:\n" + "\n".join(f"- {t}" for t in others[:30])
        if self._is_open():
            out += ("\nYou just asked the user whether they agree with this top three. If they want other tasks or another order, call set_top_three "
                    "with the complete new list. If they talk about something else, don't.")
        return out

    @property
    def tools(self):
        change = Tool("set_top_three", "Change the user's top three: put a task first, add one, leave one out, swap them, or replace them all.", self.set_top_three, {
            "tasks": ({"type": "array", "items": {"type": "string"}, "maxItems": TOP},
                      "The complete new top three in order: the titles, copied from the lists, or in the user's words for something new", True)})
        switch = [Tool("daily_wrap_up", "Turn the offer to wrap up the day, which comes by itself at the end of each workday, on or off.", self.daily_wrap_up, {
            "on": ("boolean", "False to turn it off", True)})] if not self.heard or _SWITCH.search(self.heard) else []
        if self._is_open():
            return [change, *switch]
        return [Tool("wrap_up_day", "Go over the user's workday when they want to end it or ask how it went: what got done, what's still open, and what comes "
                                    "first tomorrow.", self.wrap_up, {}),
                change, Tool("show_top_three", "Tell the user what their top three for the next workday is.", self.show_top_three, {}), *switch]
