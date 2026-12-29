"""Check-ins that help you run your day: what the assistant raises on its own, and what you answer.

Every check-in is about one thing. The code here picks it from your tasks, your reminders, your
memory notes, what's going on in your life and what you said you were doing. It also words the
question, so a check-in never mentions a task or a date that isn't real. The model does two things:

    scan()       once a day it reads the memory notes and picks the ones that matter today. It
                 answers with note numbers, so it can't make one up
    the tools    when you answer, it decides what to record (toolbox.py explains how)

What was asked, and what you said you were doing, is kept in checkins.json in the assistant's folder.
Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import hashlib
import json
import os
import random
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from tasks import parse_due, spoken_day
from toolbox import Tool

ANSWER_WITHIN = timedelta(minutes=3)      # how long what you say may be the answer to a check-in
FOLLOW_UP_AFTER = timedelta(minutes=40)   # when to ask how the thing you're doing is going
ASK_DOING_AFTER = timedelta(hours=2)      # ask what you're doing when it hasn't heard for this long
URGENT_AGAIN = timedelta(hours=3)         # an urgent task due today may be raised again after this
SCAN_AGAIN = timedelta(hours=3)           # new notes are looked through at most this often
KEEP_DAYS = 14                            # how long the log of what you did is kept
BRIEF_ITEMS = 3                           # most things in the first check-in of the day
AHEAD_DAYS = 7                            # with room left in it, tasks for a goal that are due this soon
SCAN_NOTES = 30                           # most notes the model looks through
FRESH_DAYS = 7                            # a note without a day in it can matter for this long
MOST_IMPORTANT = 5                        # most notes kept as important for one day
DOCUMENT_FROM_HOUR = 13                   # when to ask about a document you finished (Monday to Friday)
EVIDENCE_FROM_HOUR = 16                   # when to ask what moved a goal forward today (Monday to Friday)
FROM_HOUR = 5                             # the day starts here, as for the daily greeting

_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
_FIXED_DAY = re.compile(rf"\b\d{{4}}-\d{{1,2}}-\d{{1,2}}\b|\b{_MONTH}\.? \d{{1,2}}(?:st|nd|rd|th)?\b(?:,? \d{{4}}\b)?|"
                        rf"\b\d{{1,2}}(?:st|nd|rd|th)? (?:of )?{_MONTH}\b(?:,? \d{{4}}\b)?", re.I)
_RELATIVE_DAY = re.compile(rf"\b(?:day after tomorrow|today|tonight|tomorrow|(?:next )?{_WEEKDAY}|"
                           r"in (?:\d+|a|two|three|four|five|six) (?:days?|weeks?))\b", re.I)
_EVERY_WEEK = re.compile(rf"\b(?:every|each) ({_WEEKDAY})\b|\b({_WEEKDAY})s\b", re.I)
_EVERY_YEAR = re.compile(r"\b(?:birthday|anniversary)\b", re.I)
_NUMBER_OR_DAY = re.compile(rf"\d+|\b(?:{_WEEKDAY}|{_MONTH}|today|tonight|tomorrow|yesterday)\b", re.I)

# Could this be about your day? Broad on purpose: the model decides (see 'about').
_DAY_TALK = re.compile(
    r"\b(?:i'm|i am|i've been|i have been|i was) (?:now |currently |still |just |about to )*"
    r"(?:work|do|start|writ|read|prepar|review|fix|clean|cook|study|focus|debug|test)\w*|"
    r"\bwhat (?:did|have|had|was) i (?:\w+ )?(?:do|done|doing|work\w*|get|gotten|accomplish\w*|achieve\w*)\b|"
    r"\b(?:focus|priorities|agenda|matters|my day|the day)\b|\bimportant\b.*\btoday\b|\btoday\b.*\bimportant\b", re.I)
_STOP_ASKING = re.compile(r"\b(?:stop|never|quit|forget|don'?t (?:ever )?(?:ask|bring|mention|remind)|any ?more|again)\b", re.I)
_LEAVE_IT = re.compile(r"^(?:please |no,? |ok(?:ay)?,? )*(?:stop|don't|do not|never) (?:ever )?(?:ask|remind|bother|nag)(?:ing)? me"
                       r"(?: about (?:it|this|that))?(?: (?:again|any ?more|ever))*(?:,? please)?[\s.!]*$|"
                       r"^(?:(?:please|no|ok(?:ay)?|just|you can|so)[, ]+)*forget (?:about )?(?:it|this|that)"
                       r"(?:,? (?:now|please|okay|all))*[\s.!]*$", re.I)
# 'He's fine, you can forget about this now', 'no need to keep asking about it': for good, whatever the model says
_ASKING = (r"(?:ask(?:ing)?|bring(?:ing)? (?:\w+ ){0,3}up|mention(?:ing)?|check(?:ing)? (?:in|up|on)|talk(?:ing)? about|"
           r"hear(?:ing)? about|nag(?:ging)?|bother(?:ing)?)\b")
_FOR_GOOD = re.compile(rf"(?<!\bi )(?<!always )(?<!to )(?<!'ll )(?<!might )(?<!often )\bforget (?:about\b|it\b|this\b|that\b)|\byou to forget\b|"
                       rf"\b(?:stop|quit|no more)\b(?: \w+){{0,2}} {_ASKING}|"
                       rf"(?:(?<!\bi )\b(?:don'?t|do not|never)|\b(?:don'?t|do not) (?:want|need|like)|\bno need|\bneedn'?t|\bno longer|\bwithout)\b"
                       rf"(?: \w+){{0,3}} {_ASKING}|"
                       r"\b(?:drop|leave|close) (?:this|that|the) (?:subject|topic|matter)\b|\blet (?:it|this|that) go\b", re.I)
_FOR_NOW = re.compile(r"\b(?:today|tonight|later|tomorrow|right now|for now|at the moment|until|till|yet)\b|"
                      r"\b(?:don'?t|do not|never|not) (?:let me |ever |you )?forget\b", re.I)
_NOT_TODAY = re.compile(r"^(?:no,? |nope,? )?(?:not (?:today|now|right now)|maybe later|leave it)(?:,? (?:leave it|please|thanks|thank you|"
                        r"maybe tomorrow))*[\s.!]*$", re.I)
# 'What's the weather like?' is a new subject; 'how about tomorrow?' and 'what was it about?' may not be.
_NEW_SUBJECT = re.compile(r"^(?!(?:how|what) about\b)(?!.*\b(?:i|i'm|i'll|i've|my|it|that|this|them)\b)"
                          r"(?:what|who|when|where|why|how|which|is|are|does|did|do)\b", re.I)
_TODAY = re.compile(r"\b(?:today|now|day|matters?|priorit\w+|should i|tonight|morning|afternoon|agenda)\b", re.I)
_PLACEHOLDER = {"", "none", "null", "n/a", "unknown", "nothing", "something", "it", "that", "this"}
_SMALL = frozenset("""a an the i i'm my me you your it its to of in on at for with and or is are was be been has have
    had do did does will would that this about from by as he she they his her their not kapil's user""".split())


@dataclass
class Topic:
    """One thing to raise. key: what it's about, to not ask twice. text: what's said."""
    kind: str
    key: str
    score: int
    text: str
    task: dict = None      # the task it's about
    about: str = ""        # what it's about in a few words, for the model and the log
    care: dict = None      # something going on in your life: assistant.py words these with the model


def _join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _cap(text):
    return text[:1].upper() + text[1:]


def _words(text):
    return {w for w in re.findall(r"[^\W_][\w'-]*", text.lower().replace("\u2019", "'")) if w not in _SMALL}


def _when(stamp):
    return datetime.strptime(stamp, "%Y-%m-%d %H:%M")


def note_day(text, noted, today):
    """The day a memory note is about, or None. 'The review is tomorrow' noted on the 22nd is about
    the 23rd: worked out here, because small models get dates wrong. noted: a date, or None."""
    if m := _FIXED_DAY.search(text):
        day = parse_due(m.group(0), noted or today)
        if day and _EVERY_YEAR.search(text):
            for year in (today.year, today.year + 1):
                try:
                    if (this := day.replace(year=year)) >= today:
                        return this
                except ValueError:  # February 29
                    pass
        return day
    if m := _EVERY_WEEK.search(text):
        name = (m.group(1) or m.group(2)).lower()
        return today if f"{today:%A}".lower() == name else parse_due(name, today)
    if noted and (m := _RELATIVE_DAY.search(text)):
        return parse_due(m.group(0), noted)
    return None


class Checkins:
    def __init__(self, path, tasks, reminders=None, care=None, notes=None, personalize=None, spoken_today=None,
                 goals=None, evidence=None, reviews=None, recent=None, meetings=None, emails=None, sorter=None):
        """notes() gives the memory notes as (day noted 'YYYY-MM-DD' or '', text), newest last.
        personalize(text) turns 'Kapil's' into 'your'. spoken_today() gives (time, name, text) for
        what the scheduled jobs said today. recent() gives the last messages of the
        conversation. meetings: your calendar (meetings.py). emails: what your emails ask of you (emails.py).
        sorter: what to do with what others want from you (triage.py)."""
        self.path, self.goals, self.evidence, self.reviews = Path(path), goals, evidence, reviews
        self.tasks, self.reminders, self.care = tasks, reminders, care
        self.notes = notes or (lambda: [])
        self.personalize = personalize or (lambda text: text)
        self.spoken_today = spoken_today or (lambda: [])
        self.recent = recent or (lambda: [])
        self.meetings, self.emails, self.sorter = meetings, emails, sorter
        self.finished = None   # documents that may be evidence (finished.py)
        self.wrapup = None     # the end of your workday (wrapup.py)
        self.lock = threading.RLock()
        self.asked = None      # (topic, what was said, when) until you answer
        self.answering = None  # the same, while your answer is handled
        self.heard = ""        # that answer

    # ================================================================ checkins.json
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        for key, kind in (("asked", dict), ("quiet", dict), ("mentions", dict), ("log", list), ("important", list),
                          ("answers", dict)):
            if not isinstance(data.get(key), kind):
                data[key] = kind()
        return data

    def _change(self, change):
        """change(data) edits what's stored."""
        with self.lock:
            data = self._load()
            change(data)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)

    # ================================================================ what memory says about today
    def _notes_to_judge(self, today):
        """The notes that could matter today: [(text, day noted, day it's about)], newest last. Those are
        about the next two days, or are from the last week and name no day. An old note without a day
        ('works with Kafka') is a fact, and a small model would call it important anyway."""
        out = []
        for noted, text in self.notes():
            try:
                noted = date.fromisoformat(noted[:10]) if noted else None
            except ValueError:
                noted = None
            day = note_day(text, noted, today)
            if (0 <= (day - today).days <= 2) if day else (noted and (today - noted).days <= FRESH_DAYS):
                out.append((text, noted, day))
        return out[-SCAN_NOTES:]

    def _signature(self):
        return hashlib.md5("\n".join(text for _, text in self.notes()).encode()).hexdigest()

    def scan_due(self, now=None):
        """Should the notes be looked through (again)? True on a new day, and when notes were added."""
        now = now or datetime.now()
        if now.hour < FROM_HOUR:
            return False
        data = self._load()
        last = data.get("scanned", "")
        if not last.startswith(f"{now:%Y-%m-%d}"):
            return True
        return now - _when(last) >= SCAN_AGAIN and data.get("signature") != self._signature()

    def scan(self, ask_model, name="the user", now=None):
        """Finds the notes that matter today. ask_model(prompt, schema) returns parsed JSON."""
        now = now or datetime.now()
        today, signature = now.date(), self._signature()
        notes = self._notes_to_judge(today)
        picked = {}
        if notes:
            lines = []
            for i, (text, noted, day) in enumerate(notes, 1):
                hints = [f"noted {spoken_day(noted, today)}"] if noted else []
                if day:
                    hints.append("about TODAY" if day == today else f"about {spoken_day(day, today)}")
                lines.append(f"{i}. {text}" + (f" ({', '.join(hints)})" if hints else ""))
            prompt = (
                f"You help {name} run their day. Today is {now:%A, %B %d, %Y}.\n\n"
                f"Notes about {name}:\n" + "\n".join(lines) + "\n\n"
                "Sort every note into one kind:\n"
                f"- to_do: {name} still has to do, attend, finish, prepare or decide this\n"
                "- finished: it already happened, or it's done\n"
                "- fact: a fact, preference, habit, interest or something they talked or asked about\n"
                "For each note give 'note', its number, 'kind', and 'ask': for a to_do, one short, friendly question "
                "about how it's going or whether it's ready, spoken to them as 'you', that names the thing; "
                "otherwise an empty text.")
            schema = {"type": "object", "required": ["notes"], "properties": {"notes": {
                "type": "array", "minItems": len(notes), "maxItems": len(notes), "items": {
                    "type": "object", "required": ["note", "kind", "ask"], "properties": {
                        "note": {"type": "integer"}, "kind": {"type": "string", "enum": ["to_do", "finished", "fact"]},
                        "ask": {"type": "string"}}}}}}
            for item in ask_model(prompt, schema).get("notes", []):
                n = item.get("note")
                if item.get("kind") == "to_do" and isinstance(n, int) and 1 <= n <= len(notes):
                    picked.setdefault(n, str(item.get("ask", "")).strip())
        # a note from before that's about today counts even if the model missed it
        for i, (text, noted, day) in enumerate(notes, 1):
            weekly = _EVERY_WEEK.search(text) and not _FIXED_DAY.search(text)  # often just a habit
            if day == today and noted and noted < today and not weekly:
                picked.setdefault(i, "")
        important = []
        for n, ask in picked.items():
            text, _, day = notes[n - 1]
            if self._known_elsewhere(text):
                continue
            important.append({"note": text, "day": day.isoformat() if day else None,
                              "ask": self._checked(ask, text, day, today)})
        important = sorted(self._not_closed(important), key=lambda i: i["day"] or "9999")[:MOST_IMPORTANT]

        def change(data):
            data.update(important=important, scanned=f"{now:%Y-%m-%d %H:%M}", signature=signature)
        self._change(change)
        return important

    def _not_closed(self, items):
        """Without the notes about something you've closed: it's over, or you don't want to be asked about it."""
        if not self.care or not items:
            return items
        left = set(self.care.not_closed(i["note"] for i in items))
        return [i for i in items if i["note"] in left]

    def _known_elsewhere(self, note):
        """Is it already a task, a reminder or something it's keeping an eye on?"""
        words = _words(note)
        others = [t["title"] for t in self.tasks.store.load()]
        others += [r["what"] for r in self._reminders()]
        others += [c["about"] for c in (self.care.open_items() if self.care else [])]
        for other in others:
            theirs = _words(other)
            if theirs and len(theirs & words) >= max(1, round(0.7 * len(theirs))):
                return True
        return False

    def _checked(self, ask, note, day, today):
        """The model's question, if it fits the note; otherwise one made from the note itself."""
        ask = self.personalize(re.sub(r"\s+", " ", ask)).strip()
        true = note.lower() + " " + (f"{day.isoformat()} {spoken_day(day, today)}".lower() if day else "")
        made_up = [w for w in _NUMBER_OR_DAY.findall(ask) if w.lower() not in true]
        names_it = any(w[:5] == v[:5] for w in _words(ask) for v in _words(note) if len(v) > 3)
        if ask.endswith("?") and len(ask.split()) <= 30 and names_it and not made_up:
            return ask
        return f"I have this in my notes: {self.personalize(note).rstrip('.')}. How is that going?"

    # ================================================================ picking what to raise
    def _reminders(self, now=None):
        """The pending reminders, or with a time, the ones for the rest of that day."""
        pending = self.reminders.pending() if self.reminders else []
        return [r for r in pending if not now or (_when(r["when"]) > now and r["when"][:10] == f"{now:%Y-%m-%d}")]

    def _quiet(self, data, key, now):
        """Did you ask not to hear about this (today, or ever)?"""
        until = data["quiet"].get(key)
        return bool(until) and (until == "always" or until >= f"{now:%Y-%m-%d}")

    def _due_tasks(self, today):
        """Open tasks that are overdue or due today, the most pressing first. Between tasks with the same
        priority, the weightage of their goal decides."""
        order = {"high": 0, "normal": 1, "low": 2}
        due = [t for t in self.tasks.store.load() if t["status"] != "done" and t["due"] and t["due"] <= today.isoformat()]
        return sorted(due, key=lambda t: (order[t["priority"]], -self._weight(t), t["due"]))

    def _weight(self, task):
        """The weightage of the goal that a task counts towards, or 0."""
        goal = self.goals and self.goals.ready and self.goals.get(self.goals.objective_of(task["goal"] or "") or "")
        return (goal["final_weight"] or goal["weight"] or 0) if goal else 0

    def _coming_up(self, today):
        """Open tasks for a goal that are due within a week: the ones to do on a day with room for them."""
        if not (self.goals and self.goals.ready):
            return []
        last = (today + timedelta(days=AHEAD_DAYS)).isoformat()
        coming = [t for t in self.tasks.store.load() if t["status"] not in ("done", "blocked") and self.goals.get(t["goal"] or "")
                  and t["due"] and today.isoformat() < t["due"] <= last]
        return sorted(coming, key=lambda t: (t["due"], -self._weight(t)))

    def _last_activity(self, data, now):
        """What you last said you're doing today, or None."""
        today = [e for e in data["log"] if e["at"][:10] == f"{now:%Y-%m-%d}"]
        return today[-1] if today else None

    def _candidates(self, data, now):
        today, out = now.date(), []
        for key, m in data["mentions"].items():
            out.append(Topic("mention", f"mention:{key}", 95, m))
        if self.care and (care := self.care.pick(now)):
            out.append(Topic("care", f"care:{care['about']}", 72 if care.get("importance", 2) >= 3 else 50, "",
                             about=care["about"], care=care))
        if self.goals and self.goals.pending():  # worded in pick()
            out.append(Topic("goals", f"goals:{self.goals.fingerprint()[:8]}", 85, ""))
        if self.evidence and self.goals.ready and now.hour >= EVIDENCE_FROM_HOUR and today.weekday() < 5 and not (
                self.wrapup and self.wrapup.has_the_day(now)):  # that asks it at its end
            out.append(Topic("evidence", "evidence", 78, self.evidence.check_in()))
        if self.finished and now.hour >= DOCUMENT_FROM_HOUR and today.weekday() < 5 and self.finished.due():  # worded in pick()
            out.append(Topic("document", "document", 79, ""))
        if self.reviews and self.reviews.due(now):  # worded in pick()
            out.append(Topic("review", "review", 82, ""))
        out += self.emails.topics(now) if self.emails else []
        out += self.sorter.topics(now) if self.sorter else []
        asked = {t.key for t in out}
        for t in self.tasks.store.load():
            if t["status"] == "done" or f"task:{t['title']}" in asked or self.sorter and self.sorter.with_others(t):
                continue
            title, high = _cap(t["title"]), t["priority"] == "high"
            due = date.fromisoformat(t["due"]) if t["due"] else None
            if t["status"] == "blocked":
                score, text = 45, (f"{title} was blocked. Is it moving again?", f"Is {t['title']} still blocked?")
            elif due and due < today:
                late = spoken_day(due, today)
                score, text = 90 if high else 65, (f"{title} was due {late}. Have you done it yet?",
                                                   f"I still have {t['title']} on your list, due {late}. Is it done?")
            elif due == today:
                score, text = 90 if high else 75, (f"{title} is due today. How is it going?",
                                                   f"How is {t['title']} coming along? It's due today.")
            elif t["status"] == "in_progress":
                score, text = 55, (f"How is {t['title']} going?", f"You started on {t['title']}. How is it coming along?")
            elif due == today + timedelta(days=1) and now.hour >= 12:
                score, text = 40, (f"{title} is due tomorrow. Will you get to it today?",)
            elif high:
                score, text = 38, (f"{title} is high priority. Will you get to it today?",)
            else:
                continue
            out.append(Topic("task", f"task:{t['title']}", score, random.choice(text), task=t, about=t["title"]))
        if data.get("scanned", "").startswith(today.isoformat()):
            for item in self._not_closed(data["important"]):
                score = 70 if item["day"] == today.isoformat() else 42
                out.append(Topic("note", f"note:{item['note']}", score, item["ask"], about=item["note"]))
        last = self._last_activity(data, now)
        since = now - _when(last["at"]) if last else None
        if last and not last.get("followed") and since >= FOLLOW_UP_AFTER:
            out.append(Topic("follow", f"follow:{last['at']}", 80, random.choice(
                (f"Earlier you were {last['text']}. How did that go?",
                 f"Are you still {last['text']}, or is it done?")), about=last["text"]))
        elif not last or since >= ASK_DOING_AFTER:
            out.append(Topic("doing", "doing", 60, random.choice(
                ("What are you working on right now?", "What has your attention right now?"))))
        return out

    def _may_ask(self, data, topic, now):
        if self._quiet(data, topic.key, now):
            return False
        words = _words(topic.about)
        if words and any(words <= _words(text) for _, _, text in self.spoken_today()):
            return False  # a scheduled job already brought it up today
        last = data["asked"].get(topic.key)
        if not last:
            return True
        gap = now - _when(last)
        if topic.kind == "doing":
            return gap >= ASK_DOING_AFTER
        if topic.kind == "task" and topic.score >= 90:
            return gap >= URGENT_AGAIN
        return last[:10] != f"{now:%Y-%m-%d}"

    def brief_due(self, now=None):
        """Is the first check-in of the day still to come?"""
        now = now or datetime.now()
        return now.hour >= FROM_HOUR and self._load().get("briefed") != f"{now:%Y-%m-%d}"

    def _brief(self, data, now):
        """The first check-in of the day: what matters today, and what you'll start with."""
        today, items = now.date(), []
        for t in self._due_tasks(today):
            if not self._quiet(data, f"task:{t['title']}", now):
                late = t["due"] < today.isoformat()
                items.append(f"{t['title']}, which {'was' if late else 'is'} due "
                             + spoken_day(date.fromisoformat(t["due"]), today))
        chosen = [t["title"] for t in self.wrapup.agreed(today)] if self.wrapup else []
        if chosen:  # what you agreed on yesterday comes first
            others = [t for t in self._due_tasks(today) if t["title"] not in chosen and not self._quiet(data, f"task:{t['title']}", now)]
            items = []
        left = len(items) - BRIEF_ITEMS
        for t in self._coming_up(today):
            if not chosen and len(items) < BRIEF_ITEMS and not self._quiet(data, f"task:{t['title']}", now):
                day = spoken_day(date.fromisoformat(t["due"]), today)
                items.append(f"{t['title']}, for {self.goals.name(t['goal'])}, due {day}")
        said = [line] if self.meetings and (line := self.meetings.day_line(now)) else []
        if self.emails and (new := self.emails.new_tasks_line()):
            said.append(new)
        if chosen:
            said.append(f"You planned to start today with {_join(chosen)}." + (
                f" Also due: {_join(t['title'] for t in others[:2])}" + (f", and {len(others) - 2} more" if len(others) > 2 else "") + "." if others else ""))
        if items:
            said.append(f"Here's what matters today: {'; '.join(items[:BRIEF_ITEMS])}"
                        + (f"; and {left} more that {'is' if left == 1 else 'are'} due" if left > 0 else "") + ".")
        if reminders := self._reminders(now)[:2]:
            said.append("I'll remind you " + _join(
                f"at {_when(r['when']):%I:%M %p} to {r['what']}".replace("at 0", "at ") for r in reminders) + ".")
        notes = [i for i in self._not_closed(data["important"]) if i["day"] == today.isoformat()
                 and not self._quiet(data, f"note:{i['note']}", now)]
        if data.get("scanned", "").startswith(today.isoformat()) and notes and len(items) < BRIEF_ITEMS:
            said.append(f"I also have this in my notes: {self.personalize(notes[0]['note']).rstrip('.')}.")
        if said:
            said.append("What will you start with?")
        else:
            said.append("What's the main thing you want to get done today?")
        return Topic("brief", "brief", 100, " ".join(said))

    def pick(self, now=None):
        """What to raise now: a Topic, or None when there's nothing worth asking."""
        now = now or datetime.now()
        data = self._load()
        if self.wrapup and self.wrapup.due(now):
            return Topic("wrapup", "wrapup", 100, self.wrapup.wrap_up(now))
        if self.wrapup and self.wrapup.over(now):
            return None
        if self.brief_due(now):
            return self._brief(data, now)
        topics = [t for t in self._candidates(data, now) if self._may_ask(data, t, now)]
        for t in topics:  # not the same kind of question twice in a row, unless it's pressing
            if t.kind == data.get("last_kind") and t.score < 90:
                t.score -= 30
        best = max(topics, key=lambda t: t.score, default=None)
        if best and best.kind == "goals":
            best.text = "I've read your goals file. " + self.goals.propose()
        if best and best.kind == "document":
            best.text = self.finished.ask()
        if best and best.kind == "review":
            best.text = "It's time for a look at your week. " + self.reviews.weekly_review()
        return best

    def raised(self, topic, said, now=None):
        """It was said aloud: remember that, and take what you say next as the answer."""
        now = now or datetime.now()

        def change(data):
            data["asked"] = {k: v for k, v in data["asked"].items() if now - _when(v) < timedelta(days=KEEP_DAYS)}
            data["asked"][topic.key] = f"{now:%Y-%m-%d %H:%M}"
            data["last_kind"] = topic.kind
            if topic.kind == "brief":
                data["briefed"] = f"{now:%Y-%m-%d}"
            if topic.kind == "mention":
                data["mentions"].pop(topic.key.split(":", 1)[1], None)
            if topic.kind == "follow":
                for entry in data["log"]:
                    if f"follow:{entry['at']}" == topic.key:
                        entry["followed"] = True
        self._change(change)
        if self.reviews and topic.kind != "review":
            self.reviews.planner.open = None  # 'yes' is now about this
        if self.emails:
            self.emails.raised(topic, now)
        if self.sorter:
            self.sorter.raised(topic, now)
        if self.finished and topic.kind not in ("document", "review"):
            self.finished.open = None
        if self.wrapup and topic.kind != "wrapup":
            self.wrapup.open = None
        if topic.kind not in ("mention", "goals", "review", "mail", "sort", "document", "wrapup"):  # goals.py, planning.py, emails.py, triage.py, finished.py and wrapup.py wait for the answer themselves
            self.asked = (topic, said, now)
        if topic.kind == "evidence":
            self.evidence.expect()
        if topic.task:  # 'yes, it's done' is about this one
            self.tasks.latest = (topic.task["title"], topic.task["project"])

    def mention(self, key, text):
        """Something to say, as it is, at the next check-in. The same key replaces what was there."""
        self._change(lambda data: data["mentions"].update({key: text}))

    def doing_on(self, day):
        """What you said you were doing on a day."""
        return [e["text"] for e in self._load()["log"] if e["at"][:10] == day.isoformat()]

    # ================================================================ your day, in words
    def facts(self, now=None):
        """What's going on today, as plain lines. Worked out here, so it's safe to give to the model."""
        now = now or datetime.now()
        today, data, out = now.date(), self._load(), []
        for t in self._due_tasks(today):
            late = t["due"] < today.isoformat()
            out.append(f"Task {'overdue' if late else 'due today'}: {t['title']}" + (
                f" (was due {spoken_day(date.fromisoformat(t['due']), today)})" if late else ""))
        due = {t["title"] for t in self._due_tasks(today)}
        for t in self.tasks.store.load():
            if t["status"] in ("in_progress", "blocked") and t["title"] not in due:
                out.append(f"Task {t['status'].replace('_', ' ')}: {t['title']}")
        out += [f"Reminder at {_when(r['when']):%H:%M}: {r['what']}" for r in self._reminders(now)]
        if data.get("scanned", "").startswith(today.isoformat()):
            out += [f"From memory: {i['note']}" for i in self._not_closed(data["important"])]
        out += [f"Said at {e['at'][11:]} they were doing: {e['text']}" for e in data["log"]
                if e["at"][:10] == today.isoformat()]
        return out

    # ================================================================ the tools
    def _log(self, text, now=None):
        now = now or datetime.now()

        def change(data):
            first = f"{now - timedelta(days=KEEP_DAYS):%Y-%m-%d}"
            data["log"] = [e for e in data["log"] if e["at"][:10] >= first]
            data["log"].append({"at": f"{now:%Y-%m-%d %H:%M}", "text": text})
        self._change(change)

    def log_activity(self, activity=None, task=None):
        activity = re.sub(r"\s+", " ", str(activity or "")).split(", ")[0].strip(" .")
        activity = self.personalize(re.sub(r"^(?:i'm|i am)\s+", "", activity, flags=re.I))
        if activity.lower() in _PLACEHOLDER or re.match(r"(?:none|nothing|not|no|feeling)\b", activity, re.I):
            return None
        said = _words(self.heard + (" " + self.answering[1] if self.answering else ""))
        if not any(w[:4] == v[:4] for w in _words(activity) for v in said):
            return None  # not what was said: the model made it up
        if _NEW_SUBJECT.search(self.heard):
            return None
        if activity[1:2].islower():
            activity = activity[0].lower() + activity[1:]
        if not re.match(r"(?!meeting|morning|evening|thing)\w+ing\b|on\b|in\b|at\b", activity):
            activity = f"working on {activity}"  # so 'you were ...' always fits
        self._log(activity)
        tasks = [t for t in self.tasks.store.load() if t["status"] != "done"]
        found = [t for t in tasks if t["title"] == task and any(
            w[:4] == v[:4] for w in _words(activity) for v in _words(task))]  # 'emails, then the deck' is about emails
        found, exact = (found, True) if found else self.tasks._find(activity, tasks, tasks)
        started = ""
        if exact and len(found) == 1 and found[0]["status"] != "in_progress":
            self.tasks.asked = None
            self.tasks.update_task(task=found[0]["title"], status="in_progress")
            started = f" I've marked {found[0]['title']} as in progress."
        return f"Got it, {activity}.{started} I'll ask you later how it went."

    def not_now(self, how_long=None):
        if not self.answering:
            return None
        topic = self.answering[0]
        # the model says always too easily, so the words have to say it as well
        always = self._for_good() or (str(how_long).lower() == "always" and bool(_STOP_ASKING.search(self.heard)))
        self._change(lambda data: data["quiet"].update({topic.key: "always" if always else f"{datetime.now():%Y-%m-%d}"}))
        if always:
            self._close(topic, "asked")
        return "Okay, I won't bring that up again." if always else "Okay, I'll leave that for today."

    def note_answer(self, state=None, summary=None):
        """Records how something is going. Returns None, so the assistant answers in its own words."""
        if self.answering:
            topic, state = self.answering[0], str(state or "").lower()

            def change(data):
                data["answers"][topic.key] = {"at": f"{datetime.now():%Y-%m-%d %H:%M}", "state": state, "said": self.heard}
                if state == "finished":
                    data["quiet"][topic.key] = "always"
            self._change(change)
            good = self._for_good()
            if state == "finished" or good:
                self._close(topic, "asked" if good else "over")
            if good:
                return "Good to hear. I won't ask about it again." if state == "finished" else "Okay, I won't bring that up again."
        return None

    def _for_good(self):
        """Did you say, whatever else you said, that it can stop asking?"""
        return bool(_FOR_GOOD.search(self.heard.replace("\u2019", "'"))) and not _FOR_NOW.search(self.heard.replace("\u2019", "'"))

    def _close(self, topic, why):
        """The same thing, in other words, isn't raised again either."""
        if self.care and topic.about and topic.kind in ("care", "note"):
            self.care.close(topic.about, why, create=True)

    def stop_asking(self, about=None):
        """You don't want to be asked about something, or it's over, without having been asked just now."""
        if not self.care or not self._for_good():
            return None
        about = re.sub(r"\s+", " ", str(about or "")).strip(" .")
        talk = [m["content"] for m in self.recent()]
        said = _words(" ".join([self.heard, *talk]))
        known = self.care.matching(about) if about.lower() not in _PLACEHOLDER else []
        if known:
            about = known[0]
        elif item := self.care.meant([self.heard]) or (not _words(about) & _words(self.heard) and self.care.meant([*talk, self.heard])):
            about = item["about"]
        elif about.lower() in _PLACEHOLDER or not _words(about) & said:
            return None  # not something you said: the model made it up
        if not self.care.close(about, "asked", create=True):
            return None
        return f"Okay, I won't bring that up again: {self.personalize(about).rstrip('.')}."

    def not_yet(self):
        return self.note_answer("not_started")

    def what_i_did(self, day=None):
        now = datetime.now()
        day = now.date() - timedelta(days=1) if "yesterday" in str(day).lower() else now.date()
        name = "Yesterday" if day < now.date() else "Today"
        doing = [f"{e['text']} at {_when(e['at']):%I:%M %p}".replace("at 0", "at ") for e in self._load()["log"]
                 if e["at"][:10] == day.isoformat()]
        done = [t["title"] for t in self.tasks.store.load() if t["done_on"] == day.isoformat()]
        said = []
        if done:
            said.append(f"{name} you finished {_join(done)}.")
        if doing:
            said.append(f"{'You also' if done else name + ' you'} told me you were {_join(doing)}.")
        return " ".join(said) or None  # nothing noted: the activity log may know

    def todays_focus(self):
        if self.heard and not _TODAY.search(self.heard):
            return None  # 'how do I focus better at work?'
        now = datetime.now()
        data, today = self._load(), now.date()
        brief = self._brief(data, now).text
        if brief.startswith("What's the main"):
            started = [t["title"] for t in self.tasks.store.load() if t["status"] == "in_progress"]
            return "Nothing is due today." + (f" You're in the middle of {_join(started)}." if started else "")
        return brief.rsplit(" What will you", 1)[0]

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        now = now or datetime.now()
        self.heard, self.answering = text, None
        if _NEW_SUBJECT.search(text):
            return None  # the check-in can still be answered after this
        asked, self.asked = self.asked, None
        self.answering = asked if asked and now - asked[2] <= ANSWER_WITHIN else None
        if self.answering and _LEAVE_IT.match(text):  # or it would be taken for cancelling a reminder
            return self.not_now("always")
        if self.answering and _NOT_TODAY.match(text):
            return self.not_now("today")
        if not self.answering and self.care and _LEAVE_IT.match(text) and (
                item := self.care.meant([m["content"] for m in self.recent()], now)):
            self.care.close(item["about"], "asked")
            return f"Okay, I won't bring that up again: {self.personalize(item['about']).rstrip('.')}."
        return None

    def drop_question(self):
        self.asked = self.answering = None

    def question(self):
        """The check-in that's being answered, as conversation history for the model. Empty if none."""
        return [{"role": "assistant", "content": self.answering[1]}] if self.answering else []

    def about(self, text):
        # only what was said just now can be the answer, not the assistant's own reply to it
        return (bool(self.answering and self.heard and text.startswith(self.heard)) or bool(_DAY_TALK.search(text))
                or self._stops(text))

    def _stops(self, text):
        """Could this ask to stop asking about something? Reminders have their own way to stop."""
        return bool(self.care and not self.answering and self.heard and text.startswith(self.heard) and self._for_good()
                    and not re.search(r"\bremind", text, re.I))

    def context(self, text="", now=None):
        self.heard = text or self.heard
        if not self.answering:
            if not self._stops(self.heard):
                return ""
            things = [it["about"] for it in self.care.open_items()]
            return ("If the user wants you to stop asking about something, or to forget about it because it's over, call "
                    "stop_asking.\nWhat you ask them about now and then:\n" + ("\n".join(f"- {t}" for t in things) or "- (nothing)"))
        topic = self.answering[0]
        out = ("You just asked the user a question to check in with them (your last message). What they say now is "
               "probably the answer: call the function that records it. If it's about something else, call no function.")
        if topic.kind == "task":
            out += (f"\nThe question was about the task '{topic.about}'. Always pass that title as task. Which function "
                    "fits the answer:\n"
                    "- it's finished: complete_task\n"
                    "- they're working on it, or it's partly done: update_task, status in_progress\n"
                    "- they're stuck or waiting for something: update_task, status blocked\n"
                    "- they give a new day: update_task, due\n"
                    "- no, not yet, not started, or they'll do it later today: the function not_yet, without a status")
        elif topic.kind in ("doing", "brief"):
            out += ("\nIf they say what they're doing or will do now: log_activity, also when it's on the to-do list. It "
                    "isn't finished then. If they say they already did a task, that one is finished: complete_task.")
        elif topic.about:
            out += f"\nThe question was about: {topic.about}"
        return out

    @property
    def tools(self):
        kind = self.answering[0].kind if self.answering else ""
        out = [Tool("log_activity", "Note what the user says they're doing now, or will start with now. "
                    + ("" if kind else " Use this when it isn't a task on the to-do list."), self.log_activity, {
                        "activity": ("string", "What they're doing, in a few of their own words, starting with a verb: "
                                               "'working on the budget slides', 'writing emails'", True),
                        "task": ("string", "Its title copied from the to-do list, only if it's one of those", False)})] if kind not in ("task", "note", "care", "evidence") else []
        out += [
            Tool("what_i_did", "Tell the user what they worked on and finished today or yesterday, when they ask.",
                 self.what_i_did, {"day": ({"type": "string", "enum": ["today", "yesterday"]}, "Which day", True)}),
            Tool("todays_focus", "Tell the user what matters today, when they ask what is important or what to focus "
                 "on today.", self.todays_focus, {})]
        if self._stops(self.heard):
            out.append(Tool("stop_asking", "The user doesn't want to be asked about something any more, or says to forget "
                            "about it because it's over.", self.stop_asking, {
                                "about": ("string", "What it is, copied from the list if it's there, otherwise in a few words "
                                                    "that say who and what: 'son is sick'", True)}))
        if self.answering:
            out.append(Tool("not_now", "The user doesn't want to talk about this now, or never wants to be asked "
                            "about it again.", self.not_now, {
                                "how_long": ({"type": "string", "enum": ["today", "always"]},
                                             "always only if they say to stop asking", True)}))
            if kind == "task":
                out.append(Tool("not_yet", "The user says no, or not yet: the task you asked about isn't done, or isn't "
                                "started. Nothing about it changes.", self.not_yet, {}))
            if kind in ("note", "care", "follow"):
                out.append(Tool("note_answer", "Record how the thing you asked about is going.", self.note_answer, {
                    "state": ({"type": "string", "enum": ["finished", "going_on", "not_started"]},
                              "finished only if they say it's done or over", True)}))
        return out
