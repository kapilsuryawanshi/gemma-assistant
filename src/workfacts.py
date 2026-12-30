"""What you did in some days, from everything the assistant knows, and how many hours went where. reports.py fills your
reports with it.

    Projects    projects.md: your projects, their codes and what belongs to them. Yours to edit
    WorkFacts   collects the facts of a period: finished tasks, documents, meetings, decisions, what's stuck and what's next
    spread      the hours for each day and project

Hours come from three places, and the first one that's there wins: what you said yourself, the meetings in your calendar, and
an estimate. What's left of a working day after the meetings is divided over what you worked on that day, and marked as an
estimate. A day of which nothing is known stays empty: it's never filled up with a guess.

Everything in here is plain code. Nothing needs the model, the microphone, the voice or assistant.py.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

from home import write_safely
from meetings import AWAY, NOT_ANSWERED, TENTATIVE, UNSURE
from phrases import content_words, plain_words, same_word
from tasks import NO_GOAL

NOT_WORK = "Not work"      # what belongs to this 'project' is left out of every report
ESTIMATE_STEP = 0.5        # hours: an estimate isn't more exact than this
KINDS = {  # the kinds of facts, as the model gets them explained
    "done": "what was finished or achieved",
    "worked_on": "documents and other work that went on, without being finished",
    "decision": "decisions taken in meetings",
    "meeting": "the meetings that took place",
    "in_progress": "tasks that are in progress now",
    "blocked": "tasks that are stuck",
    "late": "tasks that are past their due date",
    "owed": "what the user is waiting for from other people",
    "asked": "what other people are waiting for from the user",
    "next": "what's planned or due in the time after the report",
}


@dataclass
class Fact:
    kind: str
    text: str
    day: date = None
    project: str = None
    who: str = ""
    due: date = None
    goal: str = None
    more: str = ""         # what goes with it: the result, or the meeting that it's from


@dataclass
class Row:
    """The hours for one project on one day."""
    day: date
    project: str           # None when that isn't known
    hours: float
    what: list = field(default_factory=list)
    guessed: float = 0.0   # how many of the hours are an estimate
    told: bool = False     # you said so yourself

    @property
    def estimated(self):
        return self.guessed > 0


@dataclass
class Work:
    """What's known about some days."""
    first: date
    last: date
    facts: list
    rows: list
    unknown: list          # [(day, hours)]: working hours that nothing is known about
    away: list             # days that you were out of the office
    no_hours: list         # days that you worked on something, but no hours are counted for, such as a Saturday
    left_out: float = 0.0  # hours of blocks in your calendar that are no meetings and fit no project
    trouble: str = ""      # why the calendar isn't in it


def is_in(phrase, text):
    """Are all words of a name or title in this text?"""
    words, there = content_words(phrase) or plain_words(phrase), plain_words(re.sub(r"[_\W]+", " ", text))
    return bool(words) and all(any(same_word(w, t) for t in there) for w in words)


# ================================================================ your projects

_LINE = re.compile(r"^\s*[-*]\s+(?P<name>[^:(\n]+?)\s*(?:\((?:code:?\s*)?(?P<code>[^)]*)\))?\s*(?::\s*(?P<words>.*))?$", re.I)
_HEAD = f"""# Projects

One line for each project, with its code in brackets, and after a colon what belongs to it: words from meetings, tasks or
documents. You can edit this, or tell me: "the code for Northwind is 4711", "the vendor call belongs to Northwind".
What belongs to "{NOT_WORK}" is left out of reports. An example, without the dash in front that makes it count:

Northwind (4711): billing platform, vendor call
"""


class Projects:
    def __init__(self, path):
        self.path = Path(path)

    def all(self):
        """[{"name", "code", "words": [...]}] in the order of the file"""
        try:
            lines = self.path.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, ValueError):
            return []
        found = [m for line in lines if (m := _LINE.match(line))]
        return [{"name": m["name"].strip(), "code": (m["code"] or "").strip(), "words": [w.strip() for w in re.split(r"[,;]", m["words"] or "") if w.strip()]} for m in found]

    def save(self, projects):
        """Changes the lines of the projects. Whatever else you wrote in the file stays."""
        try:
            lines = self.path.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, ValueError):
            lines = _HEAD.splitlines()
        new = {p["name"].lower(): "- " + p["name"] + (f" ({p['code']})" if p["code"] else "") + (f": {', '.join(p['words'])}" if p["words"] else "") for p in projects}
        out = []
        for line in lines:
            if m := _LINE.match(line):
                if m["name"].strip().lower() in new:
                    out.append(new.pop(m["name"].strip().lower()))
            else:
                out.append(line)
        if new and out and out[-1].strip() and not _LINE.match(out[-1]):
            out.append("")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_safely(self.path, "\n".join([*out, *new.values()]).rstrip() + "\n")

    def set(self, name, code=None, words=()):
        """Adds a project, or what's new about it. What belongs to it doesn't belong to another one any more."""
        projects, words = self.all(), [re.sub(r"[,;\n]+", " ", w).strip() for w in words]
        mine = next((p for p in projects if p["name"].lower() == name.lower()), None)
        if mine is None:
            projects.append(mine := {"name": re.sub(r"[:()\n]+", " ", name).strip(), "code": "", "words": []})
        mine["code"] = re.sub(r"[()\n]+", " ", code).strip() if code else mine["code"]
        taken = {w.lower() for w in words}
        for p in projects:
            p["words"] = [w for w in p["words"] if w.lower() not in taken]
        mine["words"] += [w for w in words if w]
        self.save(projects)
        return mine["name"]

    def code(self, name):
        return next((p["code"] for p in self.all() if name and p["name"].lower() == name.lower()), "")

    def find(self, text, project=None, others=()):
        """The project that something belongs to, or None. project: the one it was put in. others: names of projects that
        aren't in the file, such as those of your tasks. What you said belongs somewhere comes first, then the longest name."""
        known = self.all()
        told = [(len(w), p["name"]) for p in known for w in p["words"] if is_in(w, text)]
        if told:
            return max(told)[1]
        if project:
            return next((p["name"] for p in known if _key(p["name"]) == _key(project)), project)
        named = [n for n in dict.fromkeys([*(p["name"] for p in known), *others]) if n and n != NOT_WORK and is_in(n, text)]
        return max(named, key=len, default=None)


def _key(name):
    return re.sub(r"[\W_]+|\bproject\b|\bthe\b", "", name.lower())


# ================================================================ the hours

def _rounded(hours, step):
    return max(step, round(hours / step) * step) if hours > 0 else 0.0


def _divide(hours, shares, step):
    """Divides hours over [(key, share)] in whole steps, so that together they're still the same number."""
    units = round(hours / step)
    total = sum(s for _, s in shares)
    exact = [(key, units * s / total) for key, s in shares]
    out = {key: int(x) for key, x in exact}
    for key, x in sorted(exact, key=lambda e: int(e[1]) - e[1])[:units - sum(out.values())]:
        out[key] += 1
    return {key: n * step for key, n in out.items() if n}


def spread(day, meetings, work, told, expected, step):
    """The rows of one day, and the working hours that nothing is known about.

    meetings: [(project, title, hours)]. work: [(project, what)], what you worked on besides them. told: [{"project", "hours",
    "what"}], which replaces everything about that project on that day; 0 hours means that it wasn't there. expected: the hours
    of a working day, 0 for a day off. step: hours are rounded to this."""
    said = {t["project"]: t for t in told if t["project"]}
    rows = [Row(day, t["project"], t["hours"], [t["what"]] if t.get("what") else
                list(dict.fromkeys([m for p, m, _ in meetings if p == t["project"]] + [w for p, w in work if p == t["project"]])), told=True) for t in told if t["hours"]]
    in_meetings, done = {}, {}
    for project, title, hours in meetings:
        if project not in said:
            in_meetings.setdefault(project, []).append((title, hours))
    for project, what in work:
        if project not in said and what not in done.setdefault(project, []):
            done[project].append(what)
    fixed = {p: _rounded(sum(h for _, h in of), step) for p, of in in_meetings.items()}
    left = max(0.0, expected - sum(fixed.values()) - sum(r.hours for r in rows))
    guess = _divide(left, [(p, len(of)) for p, of in done.items()], max(step, ESTIMATE_STEP)) if done and left else {}
    for project in dict.fromkeys([*fixed, *guess]):
        what = [t for t, _ in in_meetings.get(project, [])] + (done.get(project, []) if project in guess else [])
        rows.append(Row(day, project, fixed.get(project, 0) + guess.get(project, 0), list(dict.fromkeys(what)), guess.get(project, 0)))
    return rows, 0.0 if done else left


# ================================================================ collecting it all

def _cap(text):
    text = re.sub(r"\s+", " ", str(text)).strip(" .")
    return text[:1].upper() + text[1:]


def _day(text):
    try:
        return date.fromisoformat(str(text)[:10]) if text else None
    except ValueError:
        return None


class WorkFacts:
    def __init__(self, projects, tasks, evidence=None, goals=None, meetings=None, debriefs=None, finished=None, emails=None, doing=None, today=None):
        """doing(day) gives what you said you were doing. The others are the parts of the assistant by those names; all but
        projects and tasks may be None."""
        self.projects, self.tasks, self.evidence, self.goals, self.meetings = projects, tasks, evidence, goals, meetings
        self.debriefs, self.finished, self.emails, self.doing, self.today = debriefs, finished, emails, doing or (lambda day: []), today or date.today

    def project_names(self):
        """All projects that are known by name: from projects.md and from your tasks."""
        names = [p["name"] for p in self.projects.all()] + [t["project"] for t in self.tasks.store.load() if t["project"]]
        return list({_key(n): n for n in reversed(names) if n != NOT_WORK}.values())[::-1]

    def collect(self, first, last, told=(), expected=8.0, step=0.25):
        """What's known about these days, both included. told: [{"day", "project", "hours", "what"}], what you said yourself."""
        documents = self.finished.works(first, last) if self.finished else []
        folders = {w: re.sub(r"[_-]+", " ", w.folder.split("/")[0]).strip() for w in documents}
        names = [*self.project_names(), *folders.values()]

        def project(text, own=None):
            return self.projects.find(text, own, names)
        facts, work = [], {}  # work: {day: [(project, what)]}

        def add(kind, text, own=None, worked=(), **more):
            fact = Fact(kind, _cap(text), project=project(f"{text} {more.get('more', '')}", own), **more)
            if fact.project != NOT_WORK:
                facts.append(fact)
                for day in worked:
                    work.setdefault(day, []).append((fact.project, fact.text))

        def within(day):
            return bool(day) and first <= day <= last
        tasks, finished = self.tasks.store.load(), []
        for t in tasks:
            goal = t["goal"] if t["goal"] != NO_GOAL else None
            day, due = _day(t["done_on"]), _day(t["due"])
            if t["status"] == "done":
                if within(day):
                    add("done", t["title"], t["project"], [day], day=day, goal=goal)
                    finished.append(t["title"].lower())
                continue
            if t["status"] in ("in_progress", "blocked"):
                add(t["status"], t["title"], t["project"], due=due, goal=goal)
            if due and due <= min(last, self.today() - timedelta(days=1)):
                add("late", t["title"], t["project"], due=due, goal=goal)
            if due and last < due <= last + max(last - first + timedelta(days=1), timedelta(days=7)):
                add("next", t["title"], t["project"], due=due, goal=goal)
            if t.get("asked_by") or t.get("email"):
                add("asked", t["title"], t["project"], who=t.get("asked_by") or "", due=due, goal=goal)
        logged = [e for e in self.evidence.all() if within(_day(e["date"]))] if self.evidence else []
        proofs = {str(e["where"] or "").lower() for e in logged}
        for e in logged:
            if e["what"].lower() not in finished:
                add("done", e["what"], None, [_day(e["date"])], day=_day(e["date"]), goal=next(iter(e["goals"]), None), more=e["result"] or "")
        for w in documents:
            days = [d for d in w.days if within(d)]
            own = self.projects.find(f"{w.title} {w.folder}", None, names) or folders[w] or None
            if w.path.lower() not in proofs:
                add("worked_on", w.title, own, days, day=days[-1] if days else None)
        n, day = 0, first
        while day <= min(last, self.today()):
            for d in self.debriefs.told_on(day) if self.debriefs else []:
                for text in d["decisions"]:
                    add("decision", text, day=day, more=d["title"])
                for text in d["done"]:
                    if text.lower() not in finished:
                        add("done", text, None, [day], day=day, more="")
            for text in self.doing(day):
                add("worked_on", text, None, [day], day=day)
            day += timedelta(days=1)
        for w in self.emails.follow_ups() if self.emails else []:
            add("owed", w["what"], who=w["who"], due=_day(w["by"]))
        events, trouble = self.meetings.between(first, min(last, self.today())) if self.meetings else ([], "")
        by_day, own_blocks, away = self._calendar(events, first, min(last, self.today()), project)
        for day, held in by_day.items():
            for own, title, _ in held:
                facts.append(Fact("meeting", title, day, own))
        rows, unknown, no_hours = [], [], []
        for n in range((min(last, self.today()) - first).days + 1):
            day = first + timedelta(days=n)
            blocked = own_blocks.get(day, 0.0)
            hours = 0.0 if day.weekday() > 4 or day in away else max(0.0, expected - blocked)
            here, open_ = spread(day, by_day.get(day, []), work.get(day, []), [t for t in told if t["day"] == day.isoformat()], hours, step)
            rows += here
            if work.get(day) and not here:
                no_hours.append(day)
            if open_ >= max(step, ESTIMATE_STEP):
                unknown.append((day, open_))
        return Work(first, last, _once(facts), rows, unknown, sorted(away), no_hours, sum(own_blocks.values()), trouble)

    def _calendar(self, events, first, last, project):
        """({day: [(project, title, hours)]}, {day: hours of your own blocks}, the days that you were away)"""
        held, own, away = {}, {}, set()
        for n in range((last - first).days + 1):
            day = first + timedelta(days=n)
            opens = at = datetime.combine(day, time())
            closes = opens + timedelta(days=1)
            for e in sorted((e for e in events if not e.calendar and e.start < closes and e.end > opens), key=lambda e: e.start):
                if e.all_day:
                    if e.busy == AWAY:
                        away.add(day)
                    continue
                if not e.takes_time or e.busy == TENTATIVE or e.meeting and e.answer in (UNSURE, NOT_ANSWERED):
                    continue
                start, end = max(e.start, at), min(e.end, closes)  # two at once don't count twice
                belongs = project(e.title)
                if belongs == NOT_WORK or not belongs and not e.meeting or e.busy == AWAY:
                    from_, to = (opens + timedelta(hours=h) for h in self.meetings.hours)  # one in the evening takes no working time
                    start, end = max(start, from_), min(end, to)
                    if end > start:
                        own[day], at = own.get(day, 0.0) + (end - start).total_seconds() / 3600, end
                elif end > start:
                    hours, at = (end - start).total_seconds() / 3600, end
                    held.setdefault(day, []).append((belongs, e.title, hours))
        return held, own, away


def _once(facts):
    """Without doubles: a document that you worked on and also finished is only finished."""
    out, done = {}, {f.text.lower() for f in facts if f.kind == "done"}
    for f in facts:
        if f.kind == "worked_on" and f.text.lower() in done:
            continue
        key = (f.kind, f.text.lower(), f.who, f.day if f.kind == "meeting" else None)
        if key not in out:
            out[key] = replace(f)
    return list(out.values())
