"""What it does while you don't need it: learning from what was said, the page of the conversation, your emails, and
a look now and then at your goals, notes and documents.

Only one thing at a time uses the model, and only after it has been quiet for a bit, so that this never competes
with a conversation for the graphics card. When you start talking, it stops at once (bg_cancel), and what it was
doing goes on at the next quiet moment. Quitting finishes what was said and still has to be learned.

Something new to look for now and then is one more Look in Background.looks. Nothing in here needs the microphone,
the voice or assistant.py, which hands itself over when it starts this.
"""

import queue
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from memory import stamp_now
from ollama_client import Interrupted, ollama_json

LEARN_AT_ONCE = 6    # exchanges in one model call that learns from them
LEARN_AGAIN = 60     # seconds before what couldn't be learned is tried again ...
LEARN_TRIES = 10     # ... each time a minute later, and how often in a row (about 45 minutes in all)


@dataclass
class Look:
    """Something it looks for now and then, and does when it's there."""
    name: str
    due: Callable        # is there something to do? Called every so many seconds, also when it isn't quiet
    do: Callable         # do(ask): does it, with ask(prompt, schema) for the model
    every: int           # seconds from one due() to the next
    after: int           # seconds until it looks again after do(), also when that failed
    at: float = 0.0      # when it looks again
    found: bool = False  # there's something to do


class Background:
    def __init__(self, app):
        self.app = app
        self.pending = []        # exchanges to learn from: [(what you said, the answer, the id of the conversation)]
        self.again = []          # the ones that couldn't be learned, because the model didn't answer
        self.learn_at = 0.0      # when to try those again
        self.tries = 0           # how often that happened in a row
        self.unsorted = []       # notes that you had it remember, which still need a topic
        self.compact_due = False  # the page of the conversation is behind
        self.results = False     # the results file still needs its drafts
        self.trouble = {}        # what went wrong when it looked whether there's something to do, so that it's said once
        self.tidy_at = self.next_tidy()  # the weekly memory tidy (Sunday 00:00)
        self.goals = Look("goals", self.goals_due, self.sort_goals, 30, 600)
        self.looks = [self.goals,
                      Look("check-in", self.scan_due, self.scan_notes, 60, 600),
                      Look("finished", self.documents_due, self.look_at_documents, 300, 1800, at=time.time() + 120),
                      Look("focus", self.day_due, self.judge_day, 120, 120, at=time.time() + 180),
                      Look("day", self.words_left, self.learn_the_rest, 60, 120, at=time.time() + 60),
                      Look("knowledge", self.knowledge_due, self.read_knowledge, 60, 60, at=time.time() + 30),
                      Look("projects", self.pages_due, self.write_page, 120, 60, at=time.time() + 240)]

    # ---------------------------------------------------------- the thread
    def loop(self):
        while True:
            self.turn()

    def turn(self):
        """Once a second: takes in what's new, and does what there is to do if it's quiet."""
        app = self.app
        self.take_in()
        self.compact_due = self.compact_due or self.check("conversation", app.convo.needs_compaction)
        self.small_jobs()
        if app.running:
            for look in self.looks:
                if time.time() >= look.at:
                    look.at = time.time() + look.every
                    look.found = bool(self.check(look.name, look.due))
        if not (self.has_words() or self.results or self.tidy_due() or any(look.found for look in self.looks)):
            app.bg_idle.set()
            return
        # Cleared before the quiet check: if you start talking a moment later, the event
        # is set again and the model call below stops instead of making you wait.
        app.bg_cancel.clear()
        if not self.may_go_on():
            for look in self.looks:
                if look.found:
                    look.at = 0.0  # it looks again at the next quiet moment
            self.check("conversation", app._catch_up)
            return
        app.bg_idle.clear()
        try:
            self.work()
        except Interrupted:  # you started talking: it goes on at the next quiet moment
            self.compact_due = self.check("conversation", app.convo.needs_compaction)
            for look in self.looks:
                look.at = 0.0
        except Exception as e:
            app.presence.note(f"[memory] {e}")
        app.read_due = True  # it may have changed the notes, or pushed out what was read
        if not self.has_words():
            app.bg_idle.set()

    def take_in(self):
        """What the rest of the assistant put in the queue. Waits a second for it."""
        try:
            job = self.app.background.get(timeout=1)
        except queue.Empty:
            pass
        else:
            if job[0] == "learn":
                self.pending.append((job[1], job[2], self.app.convo.talk.id))
            elif job[0] == "compact":
                self.compact_due = True
            elif job[0] == "results":
                self.results = True
            elif job[0] == "sort":
                self.unsorted.append(job[1])
            elif job[0] == "forget":  # what was said about it before isn't learned any more
                self.pending = [p for p in self.pending if not any(job[1](t) for t in p[:2])]
                self.again = [p for p in self.again if not any(job[1](t) for t in p[:2])]
        if self.again and (time.time() >= self.learn_at or not self.app.running):
            self.pending, self.again = self.again + self.pending, []

    def small_jobs(self):
        """What has its own rules for when it may."""
        app = self.app
        if app._read_ahead_due():
            self.check("read ahead", app._read_ahead)
        if app.choosing.to_prepare() and not app._in_use():
            app.choosing.prepare()
        if app.choosing.due() and app._quiet_for_background():
            self.check("choosing", app.choosing.write)
        if app.emails and self.check("email", app.emails.due) and (not self.pending or app.emails.asked_for):
            self.look_at_emails()
        if app.sorter and app.running and not self.pending and self.check("sort", app.sorter.due):
            self.judge_actions()

    def work(self):
        """All there is to do, the most important first. Raises Interrupted when you start talking."""
        app = self.app
        if self.pending:
            self.learn()
        while self.unsorted and self.may_go_on():
            if saved := app.memory.sort_note(self.unsorted[0], self.cancel()):
                app.presence.note("[memory] sorted: " + " | ".join(saved))
            self.unsorted.pop(0)  # (an interruption keeps it for later)
        if self.compact_due:
            while app.convo.needs_compaction() and self.may_go_on():
                app.convo.compact(self.cancel())
            self.compact_due = app.convo.needs_compaction()
        if self.results and self.free():
            self.draft_results()
        if not app.running:
            self.results = False  # quitting: the file is there, with plain drafts
        for look in self.looks:
            if look.found and self.free():
                look.at, look.found = time.time() + look.after, False
                look.do(self.ask)
        if self.tidy_due() and self.free():
            self.tidy()  # interrupted: it runs again at the next quiet moment

    # ---------------------------------------------------------- when
    def has_words(self):
        """Is there something that was said and still has to be kept? That also happens when quitting."""
        return bool(self.pending or self.compact_due or self.unsorted)

    def may_go_on(self):
        return not self.app.running or self.app._quiet_for_background()  # when quitting, always finish

    def free(self):
        """May it go on with what can also wait until the next start?"""
        return self.app.running and not self.pending and self.app._quiet_for_background()

    def cancel(self):
        return self.app.bg_cancel if self.app.running else None

    def ask(self, prompt, schema):
        return ollama_json(self.app.args.model, prompt, schema, self.cancel())

    def check(self, what, look):
        """look(), which says whether there's something to do. If a file can't be read, for instance, that must not end
        this thread, because then nothing is learned any more until the next start."""
        try:
            found = look()
        except Exception as e:
            if self.trouble.get(what) != str(e):
                self.trouble[what] = str(e)
                self.app.presence.note(f"[{what}] {type(e).__name__}: {e}")
            return False
        self.trouble.pop(what, None)
        return found

    # ---------------------------------------------------------- what was said
    def learn(self):
        """Learns from the next few exchanges, in one call."""
        app = self.app
        batch, self.pending = self.pending[:LEARN_AT_ONCE], self.pending[LEARN_AT_ONCE:]
        try:
            saved = app.memory.learn_from([p[:2] for p in batch], self.cancel(), self.conversation({p[2] for p in batch}))
        except Interrupted:
            self.pending = batch + self.pending
            raise
        if saved is None:  # the model didn't answer: it's kept, but not for ever
            self.tries += 1
            if self.tries < LEARN_TRIES and app.running:
                self.again, self.learn_at = batch + self.again, time.time() + LEARN_AGAIN * self.tries
                return
            app.presence.note(f"[memory] nothing could be learned from {len(batch)} exchange{'s' if len(batch) != 1 else ''}")
        self.tries = 0
        if saved is not None:  # (else it's tried once more when the day is over)
            app.convo.learned(p[0] for p in batch)
        if saved:
            app.presence.note("[memory] + " + " | ".join(saved))

    def words_left(self):
        """Is there something from a day that's over, or that you've wrapped up, that nothing was learned from yet?"""
        return not self.app.args.no_learn and bool(self.left())

    def left(self):
        return self.app.convo.left_to_learn(bool(self.app.wrapup and self.app.wrapup.over()))

    def learn_the_rest(self, _ask):
        """The end of a day: learns from what you typed, and from what it was switched off before."""
        app = self.app
        while (batch := self.left()) and self.free():
            when = datetime.strptime(batch[0]["at"], "%Y-%m-%d %H:%M")
            saved = app.memory.learn_from([(i["said"], i["answer"]) for i in batch], self.cancel(), self.conversation({i["talk"] for i in batch}), when, batch[0]["command"])
            if saved is None:
                app.convo.not_learned(batch)
                return
            app.convo.learned(i["said"] for i in batch)
            app.presence.note(f"[memory] from {when:%A}: " + (" | ".join(saved) or "nothing new"))

    def conversation(self, ids):
        """The name of the conversation, when all of it is from one that has a name by now, and not only your first words."""
        return next((t.title or not t.kind and t.doc.title or "" for t in self.app.convo.all if t.id in ids), "") if len(ids) == 1 else ""

    def draft_results(self):
        self.results = False
        try:
            if self.app.results.write_drafts(self.ask):
                self.app.presence.note(f"[results] the drafts are in {self.app.home.results_path.name}")
        except Interrupted:
            self.results = True
            raise

    # ---------------------------------------------------------- what it looks for
    def goals_due(self):
        """goals.md has lines that weren't there before."""
        goals = self.app.goals
        return goals and goals.settled() and goals.needs_sorting()

    def sort_goals(self, ask):
        self.app.goals.sort_lines(ask)
        self.goals.at = 0.0
        self.app.presence.note('[goals] read goals.md. Say "read my goals" to hear what was found')

    def scan_due(self):
        """The daily look through the notes, for the check-ins."""
        return self.app.checkins and not self.app.args.no_proactive and self.app.checkins.scan_due()

    def scan_notes(self, ask):
        found = self.app.checkins.scan(ask, self.app.home.user_name())
        self.app.presence.note("[check-in] from memory, for today: " + (" | ".join(i["note"] for i in found) or "nothing"))

    def documents_due(self):
        """You finished one that may be evidence for a goal."""
        return self.app.finished and not self.app.args.no_proactive and self.app.finished.look_due()

    def look_at_documents(self, ask):
        self.app.presence.note("[finished] documents that may be evidence: " + (", ".join(self.app.finished.look(ask)) or "none"))

    def day_due(self):
        """Something that today went to, of which it isn't known yet whether it's for a goal (see focus.py)."""
        return self.app.focus and not self.app.args.no_proactive and self.app.focus.due(datetime.now())

    def judge_day(self, ask):
        for p in self.app.focus.work(ask, datetime.now()):
            self.app.presence.note(f"[focus] {p.text}: {p.goal or p.verdict}")

    def knowledge_due(self):
        """Something was collected that can't be found by its meaning yet (see knowledge.py)."""
        return self.app.knowledge and self.app.knowledge.due()

    def read_knowledge(self, ask):
        self.app.knowledge.prepare(self.cancel())

    def pages_due(self):
        """There's something new for the page of a project (see projectpages.py)."""
        return self.app.project_pages and self.app.project_pages.due()

    def write_page(self, ask):
        self.app.project_pages.work(ask)

    # ---------------------------------------------------------- emails, and what others want from you
    def look_at_emails(self):
        def later():
            self.app.emails.try_after = datetime.min
        self.let_work("email", self.app.emails, self.free_for_emails, later)

    def free_for_emails(self):
        """May the model look at an email now? When you've asked for it, that needs no long quiet first."""
        app = self.app
        if not app.running:
            return False
        return app._quiet_for_background() or bool(app.emails.asked_for) and not app._in_use()

    def judge_actions(self):
        """Compares new actions with your goals, so that this is ready when you go through them (see triage.py)."""
        def later():
            self.app.sorter.next_look = datetime.min
        self.let_work("sort", self.app.sorter, self.app._quiet_for_background, later)

    def let_work(self, what, feature, free, later):
        """feature.work() for as long as free() says so. later() makes it due again, when you start talking."""
        app = self.app
        app.bg_cancel.clear()  # (before the check, as in turn)
        if not free():
            later()
            return
        app.bg_idle.clear()
        try:
            feature.work(lambda prompt, schema: ollama_json(app.args.model, prompt, schema, app.bg_cancel), free)
        except Interrupted:
            later()
        except Exception as e:
            app.presence.note(f"[{what}] {e}")
        app.read_due = True

    # ---------------------------------------------------------- the weekly tidy
    def tidy_due(self):
        return self.app.running and time.time() >= self.tidy_at

    def next_tidy(self):
        """When the weekly memory tidy is due (a time.time() value): the most recent Sunday 00:00
        if it hasn't run since then (so a week is never skipped when the computer was off),
        otherwise next Sunday 00:00. It runs at the first quiet moment after that."""
        now = datetime.now()
        sunday = datetime.combine(now.date() - timedelta(days=(now.weekday() + 1) % 7), datetime.min.time())
        try:
            last = datetime.strptime(self.app.home.load_settings().get("memory_housekeeping", ""), "%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            last = None
        if last is None or last < sunday:
            return sunday.timestamp()
        return (sunday + timedelta(days=7)).timestamp()

    def tidy(self):
        app = self.app
        app.presence.note("[memory] weekly tidy: merging duplicates and dropping outdated notes...")
        changed = app.memory.housekeeping(self.cancel())
        try:
            app.home.change_settings(memory_housekeeping=stamp_now())
        except OSError as e:
            app.presence.note(f"[memory] couldn't note when the tidy ran: {e}")
        self.tidy_at = self.next_tidy()
        app.presence.note(f"[memory] weekly tidy done: {changed} file{'s' if changed != 1 else ''} changed")
