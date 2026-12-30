"""What the model can use in its programs (steps.py) for your tasks: 'mark all tasks from my emails as done'."""

import re
from datetime import date, datetime

from dates import parse_due, spoken_day
from phrases import counted, joined
from steps import Copy, Item, Wrong
from tasks import PRIORITIES, STATUSES, TASK_TALK, due_day_of

SHOWN = 12               # changes shown before it asks to go ahead
_CHANGES = re.compile(r"\b(?:add|put|mark|tick|check|move|remove|delete|clear|cancel|change|set|make|create|complete|finish(?:ed)?|close|done|push|postpone|reschedule|rename|give|start|reopen)\b", re.I)

_DUE = re.compile(r"\b(?:due|deadlines?|overdue|finish(?:ed)?|completed?|postpone|to do|priority)\b", re.I)
_WHICH = re.compile(r"\b(?:which|how many) (?:of )?(?:my |the )?(?:open |finished )?(?:tasks|to-?dos)\b", re.I)


class TaskKit:
    items = "tasks"
    offers = f"""tasks: a list of the open tasks on the user's to-do list. Each task has
  .title, .project (a text, or '' for none), .priority ({', '.join(map(repr, PRIORITIES))}), .status ({', '.join(map(repr, STATUSES))}),
  .due (a date, or None), .created (a date), .from_email (True if it was made from an email), .sender and .subject (of that email, or '')
done_tasks: a list of the finished tasks, with the same fields
complete(task): marks a task as done
set_status(task, status), set_priority(task, priority), set_due(task, day), set_project(task, project), set_title(task, title): day is a date, or None for no due date
remove_task(task): takes a task off the list
add_task(title, project='', priority='normal', due=None): puts a new task on the list
All tasks are the user's own: they can't be given or sent to somebody else."""
    examples = [
        ("Set everything in the Website project to high priority", "# All tasks in the project Website: high priority.\nfor t in tasks:\n    if t.project.lower() == 'website':\n        set_priority(t, 'high')"),
        ("Which tasks are more than a week late?", "# All tasks that were due more than 7 days ago: say which.\nfound = [t for t in tasks if t.due and t.due < date.today() - timedelta(days=7)]\nsay('\\n'.join(t.title for t in found) or 'None.')"),
        ("I did everything Anna asked for, except the slides", "# All tasks from Anna that aren't about the slides: done.\nfor t in tasks:\n    if 'anna' in t.sender.lower() and 'slides' not in t.title.lower():\n        complete(t)"),
        ("Pay the bills on my list", "cannot(\"I can't pay bills.\")"),
    ]

    def __init__(self, tasks, mail=lambda key: None):
        """mail(key) gives {"who", "subject"} of the email that a task came from."""
        self.tasks = self.owner = tasks
        self.mail = mail

    def why_nothing(self, copy, program):
        return None

    def about(self, text):
        return self.tasks.about(text)

    def names_some(self, text):
        return bool(_DUE.search(text))

    def check(self, copy, program):
        return None

    def wants(self, text):
        return bool(TASK_TALK.search(text) and _CHANGES.search(text) or _WHICH.search(text))

    @property
    def shown_at(self):
        return self.tasks.shown[0]

    def sight(self):
        open_ones = sorted((t for t in self.tasks.store.load() if t["status"] != "done"), key=self.tasks._order)
        lines = []
        for t in open_ones[:20]:
            mail = t.get("email") and self.mail(t["email"])
            about = ", ".join(filter(None, [t["project"] and f"project {t['project']!r}", t["due"] and f"due {t['due']}", mail and f"from an email, sender {mail['who']!r}"]))
            lines.append(f"- title {t['title']!r}" + (f" ({about})" if about else ""))
        return "The open tasks:\n" + ("\n".join(lines) or "(none)") + (f"\n(and {len(open_ones) - 20} more)" if len(open_ones) > 20 else "")

    def copy(self):
        there, items, new, gone = self.tasks.store.load(), [], [], []
        for t in sorted(there, key=self.tasks._order):
            mail = (t.get("email") and self.mail(t["email"])) or {}
            item = Item("task", title=t["title"], name=t["title"], project=t["project"] or "", priority=t["priority"], status=t["status"], due=due_day_of(t), created=_day(t["created"]),
                        from_email=bool(t.get("email")), sender=mail.get("who") or "", subject=mail.get("subject") or "")
            item._task, item._was = t, dict(item._fields)
            items.append(item)

        def need(task):
            if not isinstance(task, Item) or task._sort != "task":
                raise Wrong("this needs one task from tasks, not a " + (task._sort if isinstance(task, Item) else type(task).__name__))
            return task

        def one_of(value, allowed):
            value = str(value).lower().replace(" ", "_")
            if value not in allowed:
                raise Wrong(f"{value!r} isn't one of {', '.join(map(repr, allowed))}")
            return value

        def day(value):
            if value is None or value == "":
                return None
            value = value.date() if isinstance(value, datetime) else value if isinstance(value, date) else parse_due(str(value), self.tasks.today())
            if not value:
                raise Wrong("the day has to be a date, such as date.today() + timedelta(days=1)")
            return value

        def setter(field, read):
            def do(task, value=None):
                need(task)._fields[field] = read(value)
            return do

        def title(value):
            if not str(value).strip():
                raise Wrong("a title can't be empty")
            return str(value).strip()

        def remove_task(task):
            if need(task) not in gone:
                gone.append(task)

        def add_task(title, project="", priority="normal", due=None):
            if str(title).strip():
                new.append({"title": str(title).strip(), "project": str(project or "") or None, "priority": one_of(priority, PRIORITIES), "due": day(due)})
        names = {"tasks": [i for i in items if i._task["status"] != "done"], "done_tasks": [i for i in items if i._task["status"] == "done"],
                 "complete": lambda task: need(task)._fields.update(status="done"), "set_status": setter("status", lambda v: one_of(v, STATUSES)),
                 "set_priority": setter("priority", lambda v: one_of(v, PRIORITIES)), "set_due": setter("due", day),
                 "set_project": setter("project", lambda v: str(v or "").strip()), "set_title": setter("title", title), "remove_task": remove_task, "add_task": add_task}
        by_key = {(i._task["title"], i._task["project"]): i for i in reversed(items)}
        copy = Copy(names, lambda: bool(gone or new) or any(i._fields != i._was for i in items), [by_key[k] for k in self.tasks.shown[1] if k in by_key])
        copy.gone, copy.new = gone, new
        copy.changed = lambda: [(i, {k: v for k, v in i._fields.items() if v != i._was[k] and k != "name"}) for i in items if i not in gone and i._fields != i._was]
        return copy

    def _groups(self, copy):
        """[(what's done, the titles)], with the same change to several tasks together."""
        out = {}
        for i, new in copy.changed():
            said = []
            for k, v in new.items():
                said.append("mark as done" if (k, v) == ("status", "done") else f"set to {STATUSES[v]}" if k == "status" else f"make {v} priority" if k == "priority" else f"rename to {v}" if k == "title"
                            else (f"put in {v}" if v else "take out of its project") if k == "project" else f"make due {spoken_day(v, self.tasks.today())}" if v else "take off the due date")
            out.setdefault(joined(said), []).append(i._task["title"])
        if copy.gone:
            out["remove"] = [i._task["title"] for i in copy.gone]
        if copy.new:
            out["add"] = [t["title"] for t in copy.new]
        return list(out.items())

    def preview(self, copy, program):
        groups = self._groups(copy)
        if self.tasks.typed:
            lines = [f"**{what[:1].upper() + what[1:]}** ({counted(len(titles))}):\n" + "\n".join(f"- {t}" for t in titles[:SHOWN]) + (f"\n- and {len(titles) - SHOWN} more" if len(titles) > SHOWN else "")
                     for what, titles in groups]
            return "This is what I'd do:\n\n" + "\n\n".join(lines)
        return "I'd " + joined(f"{what} {counted(len(titles))}: {'; '.join(titles[:4])}{f' and {len(titles) - 4} more' if len(titles) > 4 else ''}" for what, titles in groups) + "."

    def carry_out(self, copy):
        """All of it is one step for undo, and finished tasks don't each ask if they're evidence for a goal."""
        tasks, gone = self.tasks, [i._task for i in copy.gone]
        with tasks.store.lock:
            items, lost, n = tasks.store.load(), 0, 0
            for i, new in copy.changed():
                if i._task not in items:  # it was changed in the meantime
                    lost += 1
                    continue
                t = items[items.index(i._task)]
                new = {k: v.isoformat() if isinstance(v, date) else tasks._project(v, items) if k == "project" and v else v or None if k == "project" else v for k, v in new.items()}
                if "status" in new:
                    new["done_on"] = tasks.today().isoformat() if new["status"] == "done" else None
                t.update(new)
                n += 1
            before = len(items)
            items = [t for t in items if t not in gone]
            n += before - len(items)
            for t in copy.new:
                items.append({"status": "todo", "created": tasks.today().isoformat(), "done_on": None, "goal": None, **t, "due": t["due"].isoformat() if t["due"] else None,
                              "project": tasks._project(t["project"], items) if t["project"] else None})
                n += 1
            if not n:
                return "Those tasks have changed in the meantime, so I left them as they are."
            tasks._save(items, f"the change to {counted(n)}")
            if tasks.evidence:
                tasks.evidence.tasks_changed(items)
        tasks.latest = None
        left = sum(t["status"] != "done" for t in items)
        return (f"Done: {counted(n)} changed. {counted(left, 'open task') if left else 'No open tasks'} left." + (f" {counted(lost)} had changed in the meantime, so I left {'it' if lost == 1 else 'them'}." if lost else "")
                + " Say undo that to go back.")


def _day(text):
    try:
        return date.fromisoformat(text) if text else None
    except (TypeError, ValueError):
        return None
