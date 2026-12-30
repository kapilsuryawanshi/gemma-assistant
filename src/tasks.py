"""A light task list for the assistant, kept in tasks.json in its folder.

The model decides what you want and calls one of the tools at the bottom (Tasks.tools; toolbox.py
explains how). The code here decides which task you mean, makes the change, and words the answer from
what was really done. So a wrong guess by the model can't turn into "Okay, done" when nothing
happened, and when it isn't clear which task is meant, nothing changes and you're asked.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from dates import parse_due, spoken_day
from phrases import (COMMON, FILLER, ORDINALS, POLITE, after_no, argument, content_words, counted, joined,
                     plain_words, said_no, said_yes, same_word, says_undo)
from questions import OpenQuestion
from store import JsonStore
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
_LATEST = frozenset("it this that one last latest recent same just added".split())

# Could this be about tasks? Broad on purpose: the model decides (see 'about').
TASK_TALK = re.compile(r"\b(?:tasks?|to-?dos?|to do list|(?:my|the|that|this) list|backlog|overdue|priorit\w+|"
                        r"projects?|(?:have|need|got|left) to do|what should i (?:do|work on)|what(?:'s| is) (?:next|due|pending|left))\b", re.I)
# Said just like this, there's nothing for the model to work out.
_LIST_ALL = re.compile(POLITE + r"(?:(?:what are|what's on|what is on|list|show(?: me)?|read(?: out)?|tell me) (?:all )?"
                       r"my (?:open |pending )?(?:tasks|to-?dos|(?:to-?do|to do|task) list))(?: please)?[\s.?!]*$", re.I)
# Otherwise 'forget ...' is about the assistant's memory.
_FORGET_TASK = re.compile(POLITE + r"forget (?:about )?(?:the |my )(?P<task>.+?) (?:task|to-?do)[\s.!]*$", re.I)
_CHANGE = re.compile(r"\b(?:change|update|edit|modify|adjust|rename|move)\b", re.I)
_VERBS = ("complete", "finish", "remove", "delete", "change")   # what a question about a task offers to do
_ABOUT = ("task",)
_NO_GOAL = re.compile(r"\b(?:no|not|isn't|doesn't|none|nothing|without|unrelated)\b.*\b(?:goals?|objectives?)\b(?! ?(?:\d|one|two|three|four|five|six|"
                      r"seven|eight|nine|ten)\b)", re.I)
_LINK_ANSWER = re.compile(r"^(?:no|nope|yes|yeah|actually|rather|it|its|it's|that|that's|for|to|towards?|goal|objective|g ?\d+)\b[^?]*$", re.I)
_NOT_THAT = re.compile(r"^(?:no,? )?(?:it|that) (?:doesn't|does not|isn't|is not)(?: count| really| it)*[\s.!]*$", re.I)
_COUNTS = re.compile(r"^(?:(?:yes|yeah|yep|sure|right),? )?(?:it|that|they) (?:does|do|counts?|is)(?: indeed)?[\s.!]*$", re.I)



# ================================================================ understanding the arguments

def _choice(value, allowed, synonyms):
    """'In progress' -> 'in_progress', 'urgent' -> 'high'. None if it's neither."""
    text = re.sub(r"[\s_-]+", " ", value.lower()).strip()
    text = re.sub(r"\s+(?:priority|status)$", "", text)
    if text.replace(" ", "_") in allowed:
        return text.replace(" ", "_")
    return synonyms.get(text)


def due_day_of(task):
    return date.fromisoformat(task["due"]) if task.get("due") else None


# ================================================================ the list on disk

class TaskStore:
    """tasks.json: a list of {title, project, priority, status, due, created, done_on, goal}. goal is the ID
    of the goal that the task counts towards (see goals.py), NO_GOAL or None."""

    def __init__(self, path):
        self.path = Path(path)
        self.file = JsonStore(self.path, kind=list)
        self.lock = self.file.lock
        self._undo = []  # (what was changed, the list before it)

    def load(self):
        return [self._complete(t) for t in self.file.load() if isinstance(t, dict) and t.get("title")]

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
            due_day_of(task)
        except (TypeError, ValueError):
            task["due"] = None
        return task

    def save(self, items, change):
        """Writes the list. `change` names what was done, for undo ('adding buy milk')."""
        with self.lock:
            before = self.load()
            self.file.save(items)
            self._undo = (self._undo + [(change, before)])[-UNDO_STEPS:]

    def undo(self):
        """Puts the list back as it was before the last change. Returns what was undone, or None."""
        with self.lock:
            if not self._undo:
                return None
            change, before = self._undo[-1]
            self.file.save(before)
            self._undo.pop()
            return change

    def add_quietly(self, task):
        """Adds a task that nobody asked for just now (see emails.py). 'Undo that' is still about your own last change,
        and doesn't take this one away."""
        with self.lock:
            self.file.save(self.load() + [task])
            self._undo = [(change, before + [dict(task)]) for change, before in self._undo]

    def remove_quietly(self, fits):
        """Takes away the tasks for which fits(task) is true, also from what 'undo that' would bring back."""
        with self.lock:
            items = self.load()
            if any(fits(t) for t in items):
                self.file.save([t for t in items if not fits(t)])
            self._undo = [(change, [t for t in before if not fits(t)]) for change, before in self._undo]

    @property
    def can_undo(self):
        return bool(self._undo)


# ================================================================ what the model can call

class Tasks:
    """The task commands. Each one takes what the model filled in and returns the sentence to say."""

    linking = OpenQuestion(ANSWER_WITHIN)   # (tasks, the goal it suggested) after 'does that count towards ...?'
    waiting = OpenQuestion(ANSWER_WITHIN)   # (tasks, what to do with the chosen one) after 'which one?'

    def __init__(self, path, today=None, goals=None):
        self.store = TaskStore(path)
        self.goals = goals   # goals.Goals, or None: tasks work without goals too
        if goals:
            goals.progress = self._progress
        self.evidence = None  # evidence.Evidence sets this: finished tasks can be evidence for a goal
        self.today = today or date.today
        self.latest = None   # (title, project) of the task talked about last, for 'that one'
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
        words = content_words(target)
        if not words or all(w in _LATEST for w in words):
            hits = [t for t in items if self.latest == (t["title"], t["project"])]
            return hits, bool(hits)
        same = [t for t in among if plain_words(t["title"]) == plain_words(target)]
        if same:
            return same, True

        def score(task):
            title, project = content_words(task["title"]), content_words(task["project"] or "")
            in_title = [w for w in words if any(same_word(w, v) for v in title)]
            rest = [w for w in words if w not in in_title and not any(same_word(w, v) for v in project)]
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
        self.waiting = (hits[:4], act)
        named = [self._name(t) for t in hits[:4]]
        if len(hits) == 1:
            return f"Do you mean {named[0]}? I haven't changed anything yet."
        more = f", and {len(hits) - 4} more" if len(hits) > 4 else ""
        return f"That could be {'; '.join(named)}{more}. Which one should I {verb}?"

    def _rivals(self, found, among, items):
        """The model gives one task even when what was said ('finish the call task') fits several.
        Adds the tasks that it fits just as well, so that you're asked."""
        def fits(task):
            words = content_words(task["title"]) + content_words(task["project"] or "")
            return {w for w in self._said() if any(same_word(w, v) for v in words)}
        if len(found) != 1 or self.latest == (found[0]["title"], found[0]["project"]):
            return found
        reasons = fits(found[0])
        return found + [t for t in items if reasons and t is not found[0] and t["status"] in among
                        and reasons <= fits(t)]

    def _said(self):
        """The words of what was said that could tell which task is meant."""
        return content_words(re.sub(r"\b(?:yes|yeah|yep|sure|okay|ok|please|go ahead|do)\b", " ", self.asked or "", flags=re.I))

    def _mentioned(self, task):
        """Does what was said fit the task the model picked? If not, it may have guessed."""
        words = self._said()
        if not words or self.latest == (task["title"], task["project"]):
            return True
        return any(same_word(w, v) for w in words for v in content_words(task["title"]))

    def _do(self, task, act):
        with self.store.lock:
            items = self.store.load()
            if task not in items:
                return "That task isn't on your list any more."
            return act(items, items[items.index(task)])

    def _answer(self, text):
        """The answer to 'which one?' or 'do you mean ...?', or None if this isn't one."""
        waiting, self.waiting = self.waiting, None
        if not waiting:
            return None
        hits, act = waiting
        text = text.strip()
        rest = "" if said_no(text, verbs=_VERBS, about=_ABOUT) else after_no(text)
        if rest == "":
            return "Okay, I left it as it is."
        text = rest or text
        if said_yes(text, _VERBS, _ABOUT):
            if len(hits) == 1:
                return self._do(hits[0], act)
            self.waiting = waiting  # 'yes' doesn't say which
            return f"Which one: {'; '.join(self._name(t) for t in hits)}?"
        words = [w for w in plain_words(text) if w not in FILLER | {"thanks", "thank"} and not said_yes(w, _VERBS)]
        if not words or len(plain_words(text)) > 10:
            return None
        if len(words) == 1 and words[0] in ORDINALS:
            n = ORDINALS[words[0]]
            return self._do(hits[n], act) if n < len(hits) else None
        # every word must fit the title or the project: 'the bank one', 'the one in Website'
        fits = [t for t in hits if all(any(same_word(w, v) for v in content_words(self._name(t))) for w in words)]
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
        if not (goal := argument(goal)):  # the model tends to leave out that there is none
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
        said = [f"{counted(len(done), 'finished task')}: {'; '.join(done[-5:])}"] if done else []
        said += [f"{counted(len(left), 'open task')}: {'; '.join(left[:5])}"] if left else []
        return ". ".join(said)

    def _suggest_goal(self, added):
        """Asks whether new tasks count towards the goal that they seem to fit. '' if they fit none."""
        titles = joined(t["title"] for t in added)
        project = added[0]["project"]
        id = self.goals.suggest(titles + (f" (project {project})" if project else ""))
        if not id:
            return ""
        self.linking = ([(t["title"], t["project"]) for t in added], id)
        return f" Does {'that' if len(added) == 1 else 'it all'} count towards {self.goals.name(id)}?"

    def _answer_goal(self, text):
        """The answer to 'does that count towards G2?', or None if this isn't one."""
        linking, self.linking = self.linking, None
        if not linking or len(text.split()) > 12:
            return None
        keys, id = linking
        no = after_no(text)
        if _NO_GOAL.search(text):
            id = NO_GOAL
        elif named := self.goals.mentioned(text) if re.search(r"\d|\bgoal\b", text) or no is not None else []:
            if _LINK_ANSWER.match(text) is None:
                return None  # about a goal, but something else
            id = named[0]["id"]
        elif no == "" or _NOT_THAT.match(text):
            return "Okay, I left it without a goal. If it counts towards another one, tell me which."
        elif not (said_yes(text, ("count", "count it")) or _COUNTS.match(text)):
            return None
        with self.store.lock:
            items = self.store.load()
            found = [t for t in items if (t["title"], t["project"]) in keys and t["status"] != "done"]
            if not found:
                return "That task isn't on your list any more."
            for t in found:
                t["goal"] = id
            self._save(items, f"the goal of {joined(t['title'] for t in found)}")
        return "Okay, it serves no goal." if id == NO_GOAL else f"Okay, it counts towards {self.goals.name(id)}."

    def _read(self, priority, status, due):
        """Checks these arguments. Returns (values, problem); with a problem, nothing may change."""
        out = {}
        if priority := argument(priority):
            out["priority"] = _choice(priority, PRIORITIES, _PRIORITY_WORDS)
            if not out["priority"]:
                return {}, f"I didn't understand the priority {priority}. It can be high, normal or low."
        if status := argument(status):
            out["status"] = _choice(status, STATUSES, _STATUS_WORDS)
            if not out["status"]:
                return {}, f"I didn't understand the status {status}. It can be {joined(STATUSES.values())}."
        if due := argument(due):
            day = parse_due(due, self.today())
            if not day:
                return {}, f"I didn't understand the due date {due}. Try something like Friday, or January 5."
            out["due"] = day.isoformat()
        return out, None

    # ---- the commands
    def add_task(self, titles=None, project=None, priority=None, due=None, goal=None):
        titles = [titles] if isinstance(titles, str) else titles if isinstance(titles, list) else []
        titles = [t for x in titles if (t := (argument(x) or "").strip(" ."))]
        if not titles:
            return "What should the task be?"
        values, problem = self._read(priority, None, due)
        if problem:
            return problem + f" I haven't added {joined(titles)} yet."
        with self.store.lock:
            items = self.store.load()
            project = self._project(project, items) if (project := argument(project)) else None
            goal, added, there = self._goal(goal), [], []
            for title in titles:
                same = [t for t in items if t["status"] != "done" and plain_words(t["title"]) == plain_words(title)
                        and project in (None, t["project"])]
                if same:
                    there.append(same[0])
                    continue
                task = {"title": title, "project": project, "priority": "normal", "status": "todo", "due": None,
                        "created": self.today().isoformat(), "done_on": None, "goal": goal, **values}
                items.append(task)
                added.append(task)
            if added:
                self._save(items, f"adding {joined(t['title'] for t in added)}")
            self._touch((added or there)[-1])
        said = f"Added {joined(t['title'] for t in added)}{self._details(added[0])}." if added else ""
        for t in there:
            said += f" {t['title']} is already on your list{self._details(t)}."
        if added and not goal and self._has_goals:
            said += self._suggest_goal(added)
        return said.strip()

    def add_from_email(self, title, due, email):
        """A suggested task from an email that you accepted (see emails.py). due: 'YYYY-MM-DD' or None. email: how emails.py knows that email."""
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
                self._save([t for t in items if t not in gone], f"removing {joined(t['title'] for t in gone)}")
                self.latest = None
            return [t["title"] for t in gone]

    def update_task(self, task=None, title=None, project=None, priority=None, status=None, due=None, goal=None, clear=None):
        values, problem = self._read(priority, status, due)
        if problem:
            return problem + " I haven't changed anything."
        if title := (argument(title) or "").strip(" ."):
            values["title"] = title
        if goal := self._goal(goal):
            values["goal"] = goal
        project = argument(project)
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

        return self._choose(argument(task), "change", [_OPEN, {"done"}], act)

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
            said.append(f"is now due {spoken_day(due_day_of(task), self.today())}" if task["due"]
                        else "no longer has a due date")
        if "goal" in changed:
            said.append("serves no goal" if task["goal"] == NO_GOAL else f"counts towards {self.goals.name(task['goal'])}")
        return joined(said)

    def complete_task(self, task=None):
        return self._choose(argument(task), "mark as done", [_OPEN, {"done"}], self._finish)

    def _finish(self, items, found):
        self._touch(found)
        if found["status"] == "done":
            return f"{found['title']} was already done."
        found.update(status="done", done_on=self.today().isoformat())
        self._save(items, f"completing {found['title']}")
        left = sum(t["status"] != "done" for t in items)
        return f"Nice, {found['title']} is done. " + (
            f"{counted(left)} left." if left else "That was the last one.") + self._as_evidence(found)

    def remove_task(self, task=None):
        return self._choose(argument(task), "remove", [_OPEN, {"done"}], self._drop)

    def _drop(self, items, found):
        items.remove(found)
        self._save(items, f"removing {found['title']}")
        self.latest = None
        return f"Okay, I removed {found['title']}. Say undo that to bring it back."

    # ---- for one that you point at, in the overview (tracked.py)
    def finish(self, task):
        return self._do(task, self._finish)

    def drop(self, task):
        return self._do(task, self._drop)

    def reopen(self, task):
        """It isn't done after all. What it was logged as today goes too."""
        def act(items, found):
            found.update(status="todo", done_on=None)
            self._save(items, f"reopening {found['title']}")
            if self.evidence:
                self.evidence.tasks_changed(items)
            return f"{found['title']} is on your list again."
        return self._do(task, act)

    def list_tasks(self, project=None, priority=None, status=None, due=None, group_by=None, goal=None):
        today = self.today()
        items = self.store.load()
        about = []  # how the filter is said: 'high priority', 'in Website', 'due today'
        status_text = (argument(status) or "").lower()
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
        if project := argument(project):
            known = {t["project"] for t in self.store.load() if t["project"]}
            project = self._project(project, self.store.load())
            if project not in known:
                have = f" Your projects are {joined(sorted(known))}." if known else ""
                return f"You don't have any tasks in a project called {project}.{have}"
            items = [t for t in items if t["project"] == project]
            about.append(f"in {project}")
        if self._has_goals and (wanted := argument(goal)):
            items, said = self._for_goal(items, wanted)
            about += said
        if when := (argument(due) or "").lower():
            items, said = self._due_in(items, when, today)
            if not said:
                return f"I didn't understand the due date {due}. Try today, this week or overdue."
            about.append(said)
        what = (kind + "task{}" + (" " + " ".join(about) if about else ""))
        if not items:
            return f"You don't have any {what.format('s')}."
        items.sort(key=self._order)
        self.show(items)
        intro = f"You have {len(items)} {what.format('' if len(items) == 1 else 's')}"
        group_by = self._grouping(argument(group_by) or "")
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

    def _for_goal(self, items, wanted):
        """(those for this goal, how that's said)"""
        if re.search(r"\b(?:un|not )linked\b|\bno[ _]goal\b|\bwithout\b", wanted, re.I):
            return [t for t in items if t["goal"] in (None, NO_GOAL)], ["without a goal"]
        if id := self._goal(wanted):
            return [t for t in items if t["goal"] in self.goals.under(id)], [f"for {self.goals.name(id)}"]
        return items, []

    @staticmethod
    def _due_in(items, when, today):
        """(those due then, how that's said) for 'overdue', 'next week' or a day. The second is empty if it isn't a time."""
        if "overdue" in when or "late" in when.split():
            return [t for t in items if t["due"] and due_day_of(t) < today and t["status"] != "done"], "overdue"
        if "week" in when and not re.search(r"\bin\b", when):
            monday = today - timedelta(days=today.weekday()) + timedelta(days=7 if "next" in when else 0)
            first = monday if "next" in when else date.min  # 'this week' includes what's overdue
            return [t for t in items if t["due"] and first <= due_day_of(t) <= monday + timedelta(days=6)], "due next week" if "next" in when else "due this week"
        if day := parse_due(when, today):
            # 'what's due today' includes what's overdue
            return [t for t in items if t["due"] and (due_day_of(t) == day or (day == today and due_day_of(t) < day))], f"due {spoken_day(day, today)}"
        return items, ""

    def _grouping(self, said):
        """'project', 'priority', 'status', 'due' or 'goal', or None."""
        if self._has_goals and re.search(r"\b(?:goals?|objectives?)\b", said, re.I):
            return "goal"
        return _choice(said, GROUPINGS, {"due date": "due", "projects": "project", "priorities": "priority", "statuses": "status"})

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
            parts.append(f"due {spoken_day(due_day_of(task), self.today())}")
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
            late = due_day_of(task) < self.today()
            if late or group_by != "due":
                said.append(("was due " if late else "due ") + spoken_day(due_day_of(task), self.today()))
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
        if due_day_of(task) < self.today():
            return ("", "Overdue")
        day = spoken_day(due_day_of(task), self.today())
        return (task["due"], day[:1].upper() + day[1:])

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.asked, (fresh, self.fresh) = None, (self.fresh, False)
        if answer := self._answer_goal(text):
            return answer
        if answer := self._answer(text):
            return answer
        if fresh and says_undo(text):
            return self.undo_task_change()
        if _LIST_ALL.match(text):
            return self.list_tasks()
        if m := _FORGET_TASK.match(text):
            return self.remove_task(m["task"])
        return None

    def drop_question(self):
        self.waiting = self.linking = None
        self.fresh = False

    sounds_like = ("add a task to my to-do list", "I finished that task", "what do I still have to do?", "move this task to next week",
                   "note down that I have to call the bank", "what should I do first?")

    def about(self, text):
        if TASK_TALK.search(text) or (self.store.can_undo and re.search(r"\bundo\b", text, re.I)):
            return True
        words = [w for w in content_words(text) if len(w) > 2]
        for t in self.store.load():
            if t["status"] != "done":
                if any(v not in COMMON and len(v) > 2 and v in words for v in content_words(t["project"] or "")):
                    return True
                hits = {v for v in content_words(t["title"]) if len(v) > 2 and any(same_word(w, v) for w in words)}
                if hits - COMMON or len(hits) > 1:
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
