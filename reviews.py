"""The weekly review: what the week did for your goals, what slipped, and what's next.

On Friday afternoon, or on Monday morning when that didn't happen, a check-in starts it (checkins.py). You can
also ask for it: 'let's do my weekly review'. The code here counts and words everything, from the tasks, the
evidence and the plans, so that it only says what's real. It ends with at most one question, which
planning.py asks and handles: new dates for a plan that slipped, or a plan for a goal without one.
"""

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from tasks import _count, _join, spoken_day
from toolbox import Tool

FRIDAY_FROM_HOUR = 15   # when the review of the week is offered
MONDAY_UNTIL_HOUR = 12  # and until when on Monday, if it wasn't done
QUIET_WEEKS = 4         # a goal without anything for this long is worth a mention

_REVIEW = re.compile(r"\bweek(?:ly|'?s)? (?:goals? )?(?:review|check-?in|retro\w*|summary|overview)\b|\breview (?:of )?(?:my|the|this|last) (?:week|goals|progress|plans?)\b|"
                     r"\bhow (?:was|did|is|has) (?:my|the|this) week\b|\b(?:look (?:back )?at|go over|wrap up|sum up) (?:my|the|this|last) week\b", re.I)


class Reviews:
    def __init__(self, path, goals, tasks, evidence, planner, today=None):
        self.path, self.goals, self.tasks, self.evidence, self.planner = Path(path), goals, tasks, evidence, planner
        self.today = today or date.today

    # ---- reviews.json: the day of the last review
    def _last(self):
        try:
            return date.fromisoformat(json.loads(self.path.read_text(encoding="utf-8"))["last"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _done(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"last": self.today().isoformat()}), encoding="utf-8")
        os.replace(tmp, self.path)

    def due(self, now=None):
        """Is it time for the review, and hasn't it been done?"""
        now = now or datetime.now()
        if not self.goals.ready:
            return False
        if now.weekday() == 4 and now.hour >= FRIDAY_FROM_HOUR:
            since = now.date() - timedelta(days=1)  # one asked for on Thursday counts
        elif now.weekday() == 0 and now.hour < MONDAY_UNTIL_HOUR:
            since = now.date() - timedelta(days=4)
        else:
            return False
        last = self._last()
        return not last or last < since

    def weekly_review(self):
        """The review, in words."""
        if not self.goals.ready:
            return "I need your goals first. Paste them into goals dot M D, in my folder, and tell me to read my goals."
        today, last = self.today(), self._last()
        since = max(last, today - timedelta(days=14)) if last and last < today else today - timedelta(days=7)
        tasks, logged = self.tasks.store.load(), self.evidence.all()
        said = [self._what_moved(tasks, logged, since)]
        if quiet := self._quiet(tasks, logged, today - timedelta(weeks=QUIET_WEEKS)):
            said.append(quiet)
        in_plan = {(t["title"], t["project"]) for late in self.planner.slipped().values() for t in late}
        late = [t for t in tasks if t["status"] != "done" and t["due"] and t["due"] < today.isoformat()
                and self.goals.get(t["goal"] or "") and (t["title"], t["project"]) not in in_plan]
        if late:
            said.append(f"{_join(t['title'] for t in late[:3])} {'is' if len(late) == 1 else 'are'} past the due date"
                        + (f", and {len(late) - 3} more" if len(late) > 3 else "") + ".")
        if ahead := self._ahead(tasks, today):
            said.append(ahead)
        said.append(self.planner.catch_up() or self.planner.offer())
        self._done()
        return " ".join(filter(None, said))

    def _what_moved(self, tasks, logged, since):
        """What was done for the goals after that day, by goal. A finished task is evidence too: it counts once."""
        moved = {}
        for e in logged:
            if e["date"] > since.isoformat():
                for id in dict.fromkeys(self.goals.objective_of(i) for i in e["goals"] if self.goals.get(i)):
                    moved.setdefault(id, []).append(e["what"])
        for t in tasks:
            if t["status"] == "done" and (t["done_on"] or "") > since.isoformat() and self.goals.get(t["goal"] or ""):
                own = moved.setdefault(self.goals.objective_of(t["goal"]), [])
                if t["title"] not in own:
                    own.append(t["title"])
        if not moved:
            return "I have nothing noted for your goals this week. If you did something, tell me, and I'll log it."
        parts = [f"for {self.goals.name(id)}, {_join(done[-2:])}" + (f", and {len(done) - 2} more" if len(done) > 2 else "")
                 for id, done in sorted(moved.items(), key=lambda m: -self.planner.weight(m[0]))[:3]]
        return f"You moved {_count(len(moved), 'goal')} forward this week: {'; '.join(parts)}."

    def _quiet(self, tasks, logged, since):
        """The goal with the highest weightage that nothing was done for in a while, or ''."""
        def done(id):
            ids = self.goals.under(id)
            return [e["date"] for e in logged if ids & set(e["goals"])] + [
                t["done_on"] for t in tasks if t["goal"] in ids and t["status"] == "done" and t["done_on"]]
        quiet = [g["id"] for g in self.goals.objectives() if max(done(g["id"]), default="") < since.isoformat()]
        if not quiet or not logged:  # when nothing is logged at all, naming one goal says little
            return ""
        id = max(quiet, key=self.planner.weight)
        weight = self.planner.weight(id)
        dates = done(id)
        return (f"{self.goals.name(id)}" + (f", which counts for {weight:g} percent," if weight else "")
                + (f" has had nothing since {spoken_day(date.fromisoformat(max(dates)), self.today())}." if dates else " has no evidence yet."))

    def _ahead(self, tasks, today):
        last = (today + timedelta(days=9 if today.weekday() >= 4 else 7)).isoformat()
        coming = sorted((t for t in tasks if t["status"] != "done" and self.goals.get(t["goal"] or "") and t["due"]
                         and today.isoformat() <= t["due"] <= last), key=lambda t: (t["due"], -self.planner.weight(t["goal"])))
        if not coming:
            return ""
        return "Coming up: " + "; ".join(f"{t['title']}, {spoken_day(date.fromisoformat(t['due']), today)}" for t in coming[:3]) + "."

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        return None

    def about(self, text):
        return self.goals.ready and bool(_REVIEW.search(text))

    def context(self, text="", now=None):
        return ""

    @property
    def tools(self):
        return [Tool("weekly_review", "Go over the user's week for their goals: what was done, what slipped and what's next, when "
                     "they ask for their review or how their week was.", self.weekly_review, {})]
