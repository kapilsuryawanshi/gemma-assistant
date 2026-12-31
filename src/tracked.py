"""Everything the assistant keeps and does for you, as short lists: what the overview in the sidebar shows (overview.py).

Tracked.page(tab) gives the sections of one tab, read from the features themselves, so nothing is kept twice. Each
entry brings along what you can do with it. An action runs outside the window's thread, because it may read or write a
file or ask the model. It returns what to say, or (what to say, how to take it back).

To show something new: add a method to Tracked and a line to TABS. Nothing in here needs a window.

ShowOverview opens it when you ask for it, out loud or typed.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable

from dates import spoken_day
from goals import shorten
from home import RULES_SECTION
from memory import CORE_KEPT, STAMP as NOTED, details, fact_text, is_done
from phrases import capital, counted
from reminders import reminder_time
from routines import STAMP, is_reminder, spoken_clock, spoken_schedule
from tasks import NO_GOAL, STATUSES, due_day_of
from toolbox import Tool

TABS = (("overview", "Overview"), ("tasks", "Tasks"), ("reminders", "Reminders"), ("jobs", "Jobs"), ("goals", "Goals"),
        ("memory", "Memory"), ("soul", "Soul"))
COMING_UP = 6         # most things in "Coming up"
AHEAD = timedelta(days=2)
DONE_DAYS = 7         # how long a finished task is still shown
MOST_PROOF = 5        # pieces of evidence shown under a goal


@dataclass
class Action:
    label: str
    run: Callable = field(default=None, compare=False)
    wait: str = ""      # what to show meanwhile, when it can take a while
    fill: str = ""      # instead of doing something: this goes in the text box, for you to finish


@dataclass
class Item:
    title: str
    detail: str = ""
    right: str = ""       # a time or a number, at the end of the line
    late: bool = False    # it needs attention
    off: bool = False     # paused, or done
    actions: tuple = ()
    tick: Action = None   # the box in front of it, ticked when it's off
    tab: str = ""         # a click opens this tab
    link: Action = None   # where it comes from, in a line of its own: a click opens it
    buttons: tuple = ()   # what to decide about it, always in sight
    about: dict = None    # what it's made from, so that a change that doesn't show is noticed too: the actions need the newest


@dataclass
class Section:
    title: str
    items: list
    detail: str = ""
    folded: bool = False   # closed until you click it
    links: tuple = ()      # actions for all of it, such as opening its file
    key: str = ""          # what tells it from the others, when its title can change


def clock(at):
    return spoken_clock(f"{at:%H:%M}")


def short_day(day, today):
    """'Today', 'Friday', 'Mon, Dec 28'."""
    if -1 <= (day - today).days < 7:
        return capital(spoken_day(day, today))
    return f"{day:%a}, {day:%b} {day.day}" + (f", {day.year}" if day.year != today.year and abs((day - today).days) > 180 else "")


def moment(at, now):
    """The time today, else the day too."""
    return clock(at) if at.date() == now.date() else f"{short_day(at.date(), now.date())}, {clock(at)}"


def _joined(*parts):
    return " \u00b7 ".join(filter(None, parts))


class Tracked:
    def __init__(self, app, now=datetime.now):
        """app: the Assistant, which has the features."""
        self.app, self.now = app, now
        self.mails = None    # the emails that are known, once a page has asked for them

    def page(self, tab):
        """The sections of a tab. A part that can't be read says so, and the others are still there."""
        out, self.mails = [], None
        for part in {"overview": (self._coming_up, self._counts), "tasks": (self._suggested, self._tasks, self._waiting_for, self._drafts, self._done),
                     "reminders": (self._reminders,), "jobs": (self._jobs, self._always_on), "goals": (self._goals,),
                     "memory": (self._projects, self._notes, self._care), "soul": (self._rules, self._soul)}[tab]:
            try:
                out += part()
            except Exception as e:
                self.app.presence.note(f"[overview] {part.__name__.strip('_')}: {type(e).__name__}: {e}")
                out.append(Section("", [Item("This can't be read right now.", late=True)], key=part.__name__))
        return out

    def _file(self, label, path):
        def show():
            from page import open_outside
            try:
                open_outside(path)
            except OSError as e:
                return f"Couldn't open {path.name}: {e.strerror or e}"
        return Action(label, show)

    # ================================================================ the first tab
    def _coming_up(self):
        now, found = self.now(), []
        last = now + AHEAD
        for r in self.app.reminders.pending():
            found.append((reminder_time(r), Item(r["what"], right="Reminder", tab="reminders")))
        for r in self.app.routines.store.load():
            if r["active"]:
                found.append((datetime.strptime(r["next"], STAMP), Item(capital(r["name"]), right="Reminder" if is_reminder(r) else "Job",
                                                                       tab="reminders" if is_reminder(r) else "jobs")))
        for day in (now.date(), now.date() + timedelta(days=1)) if self.app.meetings else ():
            for e in self.app.meetings.known_on(day, now) or ():
                if not e.all_day and e.start >= now:
                    found.append((e.start, Item(e.title, right="Meeting")))
        found = sorted(((at, i) for at, i in found if at <= last), key=lambda x: x[0])[:COMING_UP]
        for at, item in found:
            item.right, item.late = _joined(item.right, moment(at, now)), at < now - timedelta(minutes=5)
        return [Section("Coming up", [i for _, i in found] or [Item("Nothing in the next two days", off=True)])]

    def _counts(self):
        """One line for each of the other tabs."""
        now, lines = self.now(), []
        open_tasks = self._open_tasks()
        late = sum(1 for t in open_tasks if t["due"] and due_day_of(t) < now.date())
        owed, new = (len(self.app.emails.follow_ups()), len(self.app.emails.suggested())) if self.app.emails else (0, 0)
        lines.append(("tasks", _joined(f"{len(open_tasks)} open", f"{late} overdue" if late else "", f"{new} suggested" if new else "", f"{owed} with others" if owed else ""), late))
        routines = self.app.routines.store.load()
        lines.append(("reminders", f"{len(self.app.reminders.pending()) + sum(map(is_reminder, routines))} set", 0))
        jobs = [r for r in routines if not is_reminder(r)]
        paused = sum(not r["active"] for r in jobs)
        lines.append(("jobs", _joined(f"{len(jobs)} scheduled", f"{paused} paused" if paused else ""), 0))
        goals = self.app.goals.objectives()
        lines.append(("goals", _joined(counted(len(goals), "goal"), counted(len(self.app.evidence.all()), "piece") + " of evidence") if goals else "None yet", 0))
        core, topics = self.app.home.read_index()
        lines.append(("memory", _joined(counted(len(core) + sum(len(self.app.home.topic_facts(t)) for t in topics), "note"), counted(len(topics), "topic")), 0))
        lines.append(("soul", counted(len(self.app.home.rules()), "rule") + " from you", 0))
        names = dict(TABS)
        return [Section("What I keep track of", [Item(names[tab], right=text, late=bool(late), tab=tab) for tab, text, late in lines])]

    # ================================================================ tasks
    def _open_tasks(self):
        return sorted((t for t in self.app.tasks.store.load() if t["status"] != "done"), key=self.app.tasks._order)

    def _email(self, key):
        """The email that something comes from, as a link that opens it in Outlook. None when there's none."""
        if not key or not self.app.emails:
            return None
        if self.mails is None:
            self.mails = self.app.emails.mails()
        m = self.mails.get(key)
        return m and Action(f"Email {'from' if m['box'] == 'in' else 'to'} {m['who']}: {m['subject']}", lambda: self.app.emails.open(key), wait="Opening the email in Outlook\u2026 If you've moved it, finding it can take up to a minute.")

    def _suggested(self):
        """What it found in your emails, for you to accept or dismiss."""
        emails, today, items = self.app.emails, self.now().date(), []
        for s in emails.suggested() if emails else ():
            due = date.fromisoformat(s["due"]) if s["due"] else None
            items.append(Item(s["title"], "\n".join([*(f"\u2022 {p}" for p in s["points"]), *(["You wrote back already"] if s["replied"] else [])]), short_day(due, today) if due else "",
                              late=bool(due and due < today), link=self._email(s["key"]), about=s,
                              buttons=(Action("Accept", lambda s=s: emails.accept([s["key"]])), Action("Dismiss", lambda s=s: emails.dismiss([s["key"]])))))
        return [Section("Suggested from your emails", items)] if items else []

    def _tasks(self):
        today, groups = self.now().date(), {"Overdue": [], "Today": [], "Next 7 days": [], "Later": [], "No due date": []}
        for t in self._open_tasks():
            due = due_day_of(t) if t["due"] else None
            groups["No due date" if not due else "Overdue" if due < today else "Today" if due == today else
                   "Next 7 days" if due <= today + timedelta(days=7) else "Later"].append(self._task(t, due, today))
        out = [Section(name, items) for name, items in groups.items() if items]
        return out or [Section("Tasks", [Item("Your list is empty. Say or type a task to add one.", off=True)])]

    def _task(self, t, due, today, goals=True):
        goal = self.app.goals.get(t["goal"]) if goals and t["goal"] not in (None, NO_GOAL) else None
        return Item(t["title"], capital(_joined(t["project"], f"{t['priority']} priority" if t["priority"] != "normal" else "",
                                        STATUSES[t["status"]] if t["status"] != "todo" else "", goal and f"{goal['id']} {shorten(goal['title'], 40)}")),
                    short_day(due, today) if due and due != today else "", late=bool(due and due < today), about=t, tick=Action("Done", lambda: self._finish(t)), link=self._email(t.get("email")),
                    actions=(Action("Change\u2026", fill=f"Change the task \u201c{t['title']}\u201d: "), Action("Remove", lambda: self._drop(t))))

    def _finish(self, task):
        there = task in self.app.tasks.store.load()
        said = self.app.tasks.finish(task)
        done = next((t for t in self.app.tasks.store.load() if t["title"] == task["title"] and t["status"] == "done"), None)
        return (said, lambda: self.app.tasks.reopen(done)) if there and done else said

    def _drop(self, task):
        def back():
            self.app.tasks.store.add_quietly(task)
            return f"{task['title']} is on your list again."
        there = task in self.app.tasks.store.load()
        said = self.app.tasks.drop(task)
        return (f"Removed: {task['title']}", back) if there else said

    def _waiting_for(self):
        emails, today, items = self.app.emails, self.now().date().isoformat(), []
        for w in sorted(emails.follow_ups(), key=lambda w: w["by"]) if emails else ():
            def close(w=w):
                taken = emails.take_follow_up(w["id"])
                if not taken:
                    return "I wasn't waiting for that any more."

                def back():
                    emails.wait_again(taken)
                    return f"Waiting for {w['who']} again."
                return f"No longer waiting for {w['who']}: {w['what']}", back
            by = short_day(date.fromisoformat(w["by"]), self.now().date())
            items.append(Item(w["what"], _joined(w["who"], f"asked {spoken_day(date.fromisoformat(w['at'][:10]), self.now().date())}", w["source"]), by, late=w["by"] < today,
                              link=self._email(w["email"]), actions=(Action("I have it", close),)))
        return [Section("Waiting for others", items)] if items else []

    def _drafts(self):
        def copy(text):
            self.app.presence.face.copy_text(text)
            return "Copied. Paste it in your reply."
        drafts = self.app.sorter.drafts() if self.app.sorter else []
        return [Section("Drafts to send", [Item(f"To {d['to']}", " ".join(d["text"].split())[:160], actions=(Action("Copy", lambda d=d: copy(d["text"])),)) for d in drafts])] if drafts else []

    def _done(self):
        today = self.now().date()
        since = (today - timedelta(days=DONE_DAYS)).isoformat()
        done = sorted((t for t in self.app.tasks.store.load() if t["status"] == "done" and (t["done_on"] or "") > since), key=lambda t: t["done_on"], reverse=True)
        items = [Item(t["title"], t["project"] or "", short_day(date.fromisoformat(t["done_on"]), today), off=True,
                      link=self._email(t.get("email")), about=t, tick=Action("Not done", lambda t=t: self.app.tasks.reopen(t))) for t in done]
        return [Section("Finished in the last 7 days", items, folded=True)] if items else []

    # ================================================================ reminders and scheduled jobs
    def _reminders(self):
        now, items = self.now(), []
        for r in self.app.reminders.pending():
            def remove(r=r):
                if not self.app.reminders.remove([r]):
                    return "That reminder is gone already."
                return f"Removed: {r['what']}", lambda: self._remind_again(r)
            at = reminder_time(r)
            items.append(Item(r["what"], right=moment(at, now), late=at < now - timedelta(minutes=5), about=r,
                              actions=(Action("Change\u2026", fill=f"Change the reminder \u201c{r['what']}\u201d to "), Action("Remove", remove))))
        out = [Section("Once", items)] if items else []
        if repeating := [self._routine(r, now) for r in self._routines() if is_reminder(r)]:
            out.append(Section("Repeating", repeating))
        return out or [Section("Reminders", [Item("There are none. Say or type \u201cremind me at 3 to call Tom\u201d.", off=True)])]

    def _remind_again(self, r):
        self.app.reminders.add(reminder_time(r), r["what"])
        return f"The reminder is back: {r['what']}"

    def _routines(self):
        return sorted(self.app.routines.store.load(), key=lambda r: (not r["active"], r["next"]))

    def _jobs(self):
        now, jobs = self.now(), [r for r in self._routines() if not is_reminder(r)]
        return [Section("Scheduled", [self._routine(r, now) for r in jobs] or
                        [Item("There are none. Say or type \u201cevery weekday at 9, go through my tasks\u201d.", off=True)])]

    def _routine(self, r, now):
        store, on = self.app.routines.store, r["active"]

        def remove():
            with store.lock:
                store.save([x for x in store.load() if x["id"] != r["id"]])
            return f"Removed: {r['name']}", back

        def back():
            with store.lock:
                store.save([x for x in store.load() if x["id"] != r["id"]] + [r])
            return f"{capital(r['name'])} is back."
        said = f"Last said: {shorten(r['said'][-1], 120)}" if r["said"] else ""
        what = [capital(spoken_schedule(r["schedule"])), "" if is_reminder(r) else r["skill"].replace("-", " ") + " skill" if r.get("skill") else ""]
        activity = "" if r["activity"].strip(" .").lower() == r["name"].lower() else r["activity"]
        return Item(capital(r["name"]), "\n".join(filter(None, [_joined(*what), activity, said])),
                    moment(datetime.strptime(r["next"], STAMP), now) if on else "Paused", off=not on, about=r, actions=(
                        Action("Pause" if on else "Resume", lambda: self._switch(r, not on)), Action("Run now", lambda: self._run(r)),
                        Action("Change\u2026", fill=f"Change the routine \u201c{r['name']}\u201d: "), Action("Remove", remove)))

    def _switch(self, r, on):
        done = self.app.routines.switch(r["id"], on, self.now())
        return f"{capital(r['name'])} is {'on again' if on else 'paused'}." if done else "That routine is gone already."

    def _run(self, r):
        self.app.routines.run(r["id"])
        return f"Doing it now: {r['name']}"

    def _always_on(self):
        """What it does by itself, without a schedule of yours."""
        app, now = self.app, self.now()
        quiet = "Do not disturb is on" if app.dnd else ""
        items = []
        if app.checkins:
            soon = datetime.fromtimestamp(app.next_checkin)
            items.append(Item("Check-ins", quiet or "What matters today, and how it's going", "" if quiet or soon < now else f"After {clock(soon)}", off=bool(quiet)))
        if app.emails and app.emails.reads:
            state = "Off" if not app.emails.on else "Stopped" if app.emails.paused else ""
            items.append(Item("Reading your emails", "Suggested tasks and follow-ups from new ones", state, off=not app.emails.on, late=bool(app.emails.on and app.emails.paused)))
        if app.meetings:
            read = app.meetings.known
            items.append(Item("Watching your calendar", "Briefings before meetings" if app.meetings.briefings else "Briefings are off",
                              f"Read at {clock(read[0])}" if read else "Not read yet", late=bool(app.meetings.trouble)))
        if app.debriefs and app.meetings:
            items.append(Item("Asking after meetings", "What was decided, and who does what", "" if app.debriefs.asks else "Off", off=not app.debriefs.asks))
        if app.filing and app.filing.folders:
            items.append(Item("Managing your folders", "\n".join(map(str, app.filing.folders))))
        return [Section("Always on", items)] if items else []

    # ================================================================ goals
    def _goals(self):
        goals, today = self.app.goals, self.now().date()
        links = (self._file("Open goals.md", goals.path),)
        if not goals.ready:
            return [Section("Goals", [Item("There are none yet. Paste them in goals.md, then say \u201cread my goals\u201d.", off=True)], links=links)]
        tasks, out = self.app.tasks.store.load(), [Section("Goals", [], links=links)]
        for g in goals.objectives():
            ids = goals.under(g["id"])
            mine = [t for t in tasks if t["goal"] in ids]
            left, proof = [t for t in mine if t["status"] != "done"], self.app.evidence.all(g["id"])
            items = [Item(x["title"], x["id"]) for x in goals.all() if x["parent"] == g["id"]]
            items += [self._task(t, due_day_of(t) if t["due"] else None, today, goals=False) for t in sorted(left, key=self.app.tasks._order)]
            items += [Item(e["what"], _joined("Evidence", e["result"]), short_day(date.fromisoformat(e["date"]), today), off=True) for e in reversed(proof[-MOST_PROOF:])]
            facts = goals._facts(g).replace("counts for ", "").replace(" of the appraisal", "").replace(", ", " \u00b7 ", 1)
            detail = _joined(facts, f"{len(mine) - len(left)} of {counted(len(mine))} done" if mine else "No tasks yet",
                             counted(len(proof), "piece") + " of evidence" if proof else "No evidence yet")
            out.append(Section(f"{g['id']}  {g['title']}", items or [Item("No steps, tasks or evidence yet", off=True)], detail, folded=True, key=g["id"]))
        return out

    # ================================================================ memory
    def _projects(self):
        """The pages that it keeps, one for each project that comes up often (projectpages.py)."""
        pages = self.app.project_pages.all() if self.app.project_pages else ()
        return [Section("Projects", [Item(name, page.stands, right=short_day(day, self.now().date()), actions=(self._file("Open the page", path),), link=self._file("Open the page", path))
                                     for name, page, path, day in pages])] if pages else []

    def _notes(self):
        core, topics = self.app.home.read_index()
        out = [Section("Always in mind", [self._note(None, f) for f in core[:CORE_KEPT]] or [Item("Nothing yet.", off=True)],
                       links=(self._file("Open memory.md", self.app.home.index_path),))]
        rest = [("More about you", None, core[CORE_KEPT:])] + [(capital(t[:-3].replace("-", " ")), t, self.app.home.topic_facts(t)) for t in sorted(topics)]
        return out + [Section(name, [self._note(topic, f) for f in reversed(facts)], counted(len(facts), "note"), folded=True, key=topic or "core")
                      for name, topic, facts in rest if facts]

    def _note(self, topic, line):
        def forget():
            text = fact_text(line)
            if not self.app.memory.drop_note(topic, line):
                return "That note is gone already."

            def back():
                self.app.memory.unforget()
                return f"I remember it again: {text}"
            return f"Forgotten: {text}", back
        noted = NOTED.match(line)
        day = date.fromisoformat(noted[1]) if noted else None
        more = details(line)
        return Item(fact_text(line), capital(_joined(", ".join(filter(None, [more.kind, more.status])), more.source and f"from \u201c{more.source}\u201d")), off=is_done(line), right=(f"{day:%b} {day.day}" + (f", {day.year}" if day.year != self.now().year else "")) if day else "", actions=(Action("Forget", forget),))

    def _care(self):
        care, items = self.app.memory.care, []
        for it in care.open_items():
            def stop(about=it["about"]):
                closed = care.close(about, "asked")

                def back():
                    care.reopen(closed)
                    return f"I may ask about it again: {about}"
                return f"I won't ask about it any more: {about}", back
            items.append(Item(it["about"], it.get("ask", ""), actions=(Action("Don't ask about it", stop),)))
        return [Section("What I may ask you about", items)] if items else []

    # ================================================================ soul
    def _rules(self):
        def drop(rule):
            said = self.app.behaviour.drop_rule(rule)
            return said if rule in self.app.home.rules() or rule not in rules else (said, self.app.behaviour.undo)
        rules = self.app.home.rules()
        return [Section("Rules you gave me", [Item(r, actions=(Action("Drop this rule", lambda r=r: drop(r)),)) for r in rules] or
                        [Item("There are none. Say or type \u201cfrom now on, ...\u201d to add one.", off=True)])]

    def _soul(self):
        """soul.md without those rules: a section for each heading, an entry for each paragraph or point."""
        out, new, text = [], True, RULES_SECTION.sub("", self.app.home.soul(self.app.name))
        for line in text.splitlines():
            if line.startswith("## ") or not out:
                out.append(Section(line.lstrip("# ") or "Soul", []))
            elif line.startswith("- ") or line.strip() and (not out[-1].items or new):
                out[-1].items.append(Item(line.removeprefix("- ").strip()))
            elif line.strip():  # the paragraph or point goes on
                out[-1].items[-1].title += " " + line.strip()
            new = not line.strip()
        out[0].links = (self._file("Open soul.md", self.app.home.soul_path),)
        return [s for s in out if s.items or s.links]


class ShowOverview:
    """For the toolbox (toolbox.py says what each of these is for)."""

    def __init__(self, show):
        """show(tab) opens the overview. True if it could."""
        self.show = show

    sounds_like = ("show me everything you keep track of", "open the overview", "what are you doing for me in the background?",
                   "let me see the list of my tasks on the screen", "open the tab with my reminders", "show me your soul")

    def about(self, text):
        return bool(re.search(r"\b(?:overview|dashboard)\b", text, re.I))

    def command(self, text, now=None):
        return None

    def context(self, text="", now=None):
        return ("There is an overview on the screen of what the app keeps for the user, with the tabs tasks, reminders, jobs (what runs on a schedule or "
                "in the background), goals, memory and soul (your character and rules). Call show_overview when they want to open or see that on the screen. "
                "Not when they ask a question about it, want it read out, or want something added or changed.")

    @property
    def tools(self):
        return [Tool("show_overview", "Open the overview on the screen.", self.open,
                     {"tab": ({"type": "string", "enum": [id for id, _ in TABS]}, "The tab to show; overview for all of it", True)})]

    def open(self, tab=None):
        tab = tab if tab in dict(TABS) else TABS[0][0]
        return "Here it is." if self.show(tab) else "I can't show that without the sidebar."
