"""Conversations kept as a document each: one page with what the talk came to so far (document.py), and the last
few messages word for word. That goes to the model, instead of everything that was said.

    conversations/*.md             the pages, one for each conversation. Yours to read and edit
    conversations/messages/*.json  the last messages of each, and what's on its page already
    conversations/attachments/     the texts and pictures attached to each
    conversations/deleted/         what you deleted or merged, for 30 days
    conversations/to-learn.json    what you said and typed that nothing was learned from yet

Pinning one, or putting it in a folder, only changes where it is in the list: the files stay where they are.

You choose the conversation: the one you used last goes on, however long ago that was, until you pick another one
or start a new one. What the assistant brings up by itself, and what you ask in the speech bubble, is together in
the conversation of the day ("Thursday, December 31"). The next day has a new one, so it never gets long. A new bubble
goes on with the day's page, and not with all that was said.

What you said is learned from soon after (background.py). What's left of a day, such as what you typed, waits in
to-learn.json until that day is over, or was wrapped up.

Working on a page takes a model call, so it's done at quiet moments, every few exchanges, and the page is a little
behind. If you talk on without a pause, it's done while an answer is being read out. The messages it's behind with
go to the model as they were said, so nothing is missing.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import json
import re
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta

import document
from activity import Activity, short
from document import Document
from memory import surely_same_word
from ollama_client import Interrupted, context_room, ollama_json
from phrases import plain_words
from store import JsonStore, patiently, write_safely
from toolbox import Tool
from wording import is_recital

MAX_HISTORY = 24         # most messages sent at once, if the page falls behind
KEEP = 6                 # the last messages stay word for word, or "make it shorter" is about nothing
NOTE_AT = 4              # this many new messages are worked into the page at a quiet moment
BEHIND_AT = 6            # with this many, it isn't put off until it's quiet: it's done as soon as the model is free
NOTE_AFTER = 60          # seconds of quiet after which it's done for fewer
NOTED_AT_ONCE = 8
LEFT_AFTER = 600         # seconds after which what it brought up by itself won't be answered any more
SHOWN = 40               # messages that are kept to look back at in the quick bar
STILL_TO_ANSWER = 12 * 3600  # seconds that what it asked can be answered in the conversation it was asked in
SHOWN_OF_DAY = 200       # the same, for the conversation of a day
TRY_AGAIN = 60           # seconds, after the model failed
TRIES = 3
OFFERED = 15             # conversations to choose from by voice
DELETED_DAYS = 30        # how long what you deleted is still there
DAY = "day"              # the kind of conversation that a day has
DAY_STARTS = 4           # o'clock: what you say after midnight still goes with the day before
LEARN_TRIES = 3          # how often it's tried to learn from something of an earlier day
_ONCE = {"checkins": "Check-ins", "quick": "Quick chats"}  # the kinds that older versions had, one conversation of each
NEW = "New conversation"
EARLIER = "Earlier conversations"  # the page made of the summary that older versions kept

_BY_ITSELF = re.compile(r"\([^()\n]{1,60} spoke up on its own\b")  # (with any name: it may have had another one then)

_CONTINUE = re.compile(r"\b(?:continue|carry on|go(?:ing)? on|pick(?:ing)? up|resume|re-?open|(?:go|get|going|getting|come|coming) back to|back to|"
                       r"where (?:we|were we|did we)|left off|(?:switch|change|go|open)\b.{0,40}\b(?:conversation|talk|chat)|"
                       r"earlier (?:talk|conversation|chat|document)|(?:last|previous) (?:talk|conversation|chat|document))\b", re.I)
_PLEASE = r"^\W*(?:(?:please|can you|could you|let's|okay|ok|gemma|jarvis|now)\W+)*"
_SHOW = re.compile(_PLEASE + r"(?:open|show(?: me)?|let me see|display)\b.{0,20}\b"
                   r"(?:conversation|talk|chat)(?:'s)? (?:document|page|notes)\b", re.I)
_THREAD = r"(?:conversation|chat|talk|thread)"
_NEW = re.compile(_PLEASE + rf"(?:(?:start|open|begin|create|make|have)\s+)?(?:a |an )?(?:new|fresh|another|separate) {_THREAD}"
                  r"(?:\s+(?:about|on|for|called|named)\s+(?P<about>.{2,80}?))?(?:\s*,?\s*please)?\W*$", re.I)
_MOVE = re.compile(_PLEASE + rf"(?:move|put|take) (?:that|this|it|(?:my |the )?last (?:question|one|message))\b.{{0,20}}\b(?:to|into|in) "
                   rf"(?:a |its own |an? own )?(?:new |separate |own )?{_THREAD}(?:\s*,?\s*please)?\W*$", re.I)
_RENAME = re.compile(_PLEASE + rf"(?:(?:re)?name|call) (?:this|the) {_THREAD}(?: to| as)?\s+(?P<name>.{{2,80}}?)\W*$", re.I)


# Words that don't say what a question is about
_SMALL_WORDS = frozenset("""a an the and or of in on at to for with from by about into as is are was were be been being has have had do does did
    it its this that these those he she they his her their him them i me my we us our you your who what which when where why how much many
    long far old often time day date kind part place now again there here not no can could will would should shall may get got getting going go
    doing done tell know say said please""".split())
_GOING_ON = frozenset("""let lets back continue carry pick resume reopen open left off switch change come coming want last previous earlier
    conversation conversations talk talks chat document more go work start okay ok""".split())


def said_at(turn):
    """When a message was said. Now, if it's from before the date was kept."""
    try:
        return datetime.strptime(f"{turn['date']} {turn['time'][-5:]}", "%Y-%m-%d %H:%M")
    except (KeyError, ValueError):
        return datetime.now()


def _short(text, longest=48):
    text = " ".join(str(text or "").split())
    return text if len(text) <= longest else text[:longest].rsplit(" ", 1)[0].rstrip(",;:-") + "\u2026"


def _named(about):
    """'the trip to Lisbon' as the name of a conversation."""
    about = re.sub(r"^(?:the|my|our|a|an)\s+", "", " ".join(about.split()).strip(" .,!?\"'"), flags=re.I)
    return about[:1].upper() + about[1:]


def today():
    """The day that what you say now belongs to."""
    return (datetime.now() - timedelta(hours=DAY_STARTS)).date()


class Talk:
    """One conversation: its page, and its last messages. A message is marked "noted" when it's on the page (or
    doesn't belong there), and "old" when it isn't sent word for word any more. "aside": a command, such
    as a reminder, which is no part of the page."""

    def __init__(self, turns=(), page="", file=None, started=None, last=0.0, lists=None, id=None, title="", kind="", folder="", day=""):
        """title: the name you gave it. kind: DAY, or nothing. folder: the one it's in, in the list. day: 2026-12-31, for
        the conversation of a day."""
        self.turns, self.doc, self.file = list(turns), Document.parse(page), file
        if lists is not None:
            self.doc.lists = set(lists)
        self.started, self.last, self.failed = started or time.time(), last, 0
        self.id, self.title, self.kind, self.day = id, title, kind, day
        self.pinned, self.folder = False, folder
        self.undo = None        # the page as it was before the last piece was added (see Talks.move_last)
        self.untidy = False     # two pages were put together: its headings and introduction need another look
        self.on_disk = None     # its page, as it was written last

    @classmethod
    def loaded(cls, data):
        talk = cls(data.get("turns") or (), data.get("page", ""), data.get("file"), data.get("started"), data.get("last") or 0.0,
                   data.get("lists"), data.get("id"), data.get("title") or "", data.get("kind") or "", data.get("folder") or "", data.get("day") or "")
        talk.pinned = bool(data.get("pinned"))
        talk.undo, talk.untidy, talk.on_disk = data.get("undo"), bool(data.get("untidy")), data.get("on_disk")
        return talk

    def saved(self):
        """Without the pictures: those are only for as long as it runs."""
        turns = [{**{k: v for k, v in t.items() if k != "images"}, "content": t["content"] + PICTURE_WAS} if t.get("images") else t
                 for t in self.turns]
        return {"id": self.id, "title": self.title, "kind": self.kind, "day": self.day, "pinned": self.pinned, "folder": self.folder, "file": self.file, "started": self.started, "last": self.last,
                "page": self.doc.markdown() if self.doc else "", "lists": sorted(self.doc.lists), "undo": self.undo,
                "untidy": self.untidy, "on_disk": self.on_disk, "turns": turns}

    @property
    def name(self):
        if self.title:
            return self.title
        if self.kind:
            day = date.fromisoformat(self.day)
            return f"{day:%A, %B} {day.day}" + (f", {day.year}" if day.year != today().year else "")
        if self.doc.title:
            return self.doc.title
        return _short(next((t.get("shown") or t["content"] for t in self.turns if t["role"] == "user" and not t.get("aside")), "")) or NEW

    def __bool__(self):
        return bool(self.turns or self.doc or self.title)

    def markdown(self):
        def day(t):
            t = datetime.fromtimestamp(t)
            return f"{t:%B} {t.day}, {t.year} at {t:%H:%M}"
        if self.title or self.kind:
            self.doc.title = self.name
        return self.doc.markdown(f"Started {day(self.started)}. Last updated {day(self.last or time.time())}.")

    def waiting(self):
        """The messages that aren't on the page yet."""
        return [t for t in self.turns if not t.get("noted")]


PICTURE_WAS = "\n(A picture was attached here.)"


class Talks:
    """All conversations, and which one is going on."""

    def __init__(self, home, model, presence, name, on_change=None):
        """on_change(): a page, a name or the conversation that's going on is different now."""
        self.home, self.model, self.presence, self.name = home, model, presence, name
        self.on_change, self.listed = on_change, []
        self.sent = 8000  # characters of the page that go to the model; the page itself can be longer
        self.try_at = 0.0
        self.handled = False  # what you said was about the conversations themselves (see EarlierTalks)
        self.back_to = None  # after the conversation of the day, it goes on with this one (see _visit)
        self.picked_on = None  # the day on which the conversation that's going on was picked
        self.asked_in = None  # the conversation with what it brought up last
        self.before_bubble = None  # the last message when the speech bubble opened
        self.to_learn = JsonStore(home.pages / "to-learn.json", presence.note, kind=list)
        self.lock = threading.RLock()
        self.folder, self.deleted = home.pages / "messages", home.pages / "deleted"
        self.attachments, self.sent_now = home.pages / "attachments", set()   # (the ids of what was attached since it started)
        for d in (self.folder, self.deleted, self.attachments):
            d.mkdir(parents=True, exist_ok=True)
        self.all, self.talk = [], Talk()
        self.activity = Activity(home.root / "activity")
        self._load()

    @property
    def turns(self):
        return self.talk.turns

    @turns.setter
    def turns(self, turns):
        self.talk.turns = turns

    # ---- the files
    def _load(self):
        for path in sorted(self.folder.glob("*.json")):
            try:
                self.all.append(Talk.loaded(json.loads(patiently(lambda path=path: path.read_text(encoding="utf-8")))))
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                self.presence.note(f"[conversation] couldn't read {path.name}: {e}")
        try:
            data = json.loads(patiently(lambda: self.home.conversation_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            data = {}
        came = self._from_before(data)
        self._from_summary(data.get("summary"))
        self._from_one_of_each()
        known = {t.file for t in self.all}
        for path in self.home.pages.glob("*.md"):
            if path.name not in known and (talk := self._from_page(path)):
                self._keep(talk)
        for talk in self.all:
            self._read_page(talk)
        self.talk = came or self.find(data.get("current")) or Talk()
        self.back_to = data.get("back_to")
        if self.back_to is not None:  # it was closed with the bubble open
            self.talk, self.back_to = self.find(self.back_to) or Talk(), None
        elif self.talk.kind and self.talk.day != f"{today()}":
            self.talk = self.of_today()
        self.save()
        if came or data.get("turns") is not None:
            self.home.page_path.unlink(missing_ok=True)  # (each page has one file now)
        self._clear_deleted()
        if not self.activity.folder.exists():
            self._first_log()

    def _first_log(self):
        """From before there was an activity log: what's on a page already, but didn't get into the journal any more."""
        self.activity.folder.mkdir(parents=True)
        for talk in self.all:
            self.log_words(talk.id, talk.name, [(said_at(t), t.get("shown") or t["content"]) for t in talk.turns if t["role"] == "user" and
                                                t.get("noted") and not t.get("journaled") and not t.get("aside") and not self._unasked(t)])

    def _from_before(self, data):
        """From before you could choose a conversation: the one that went on, and the ones it was putting away."""
        found = [Talk.loaded(d) for d in [*data.get("closing", []), data] if d.get("turns") or d.get("page")]
        for talk in found:
            for t in talk.turns:
                if t.pop("bar", None):
                    t["journaled"] = True  # the quick bar wrote its own lines in the journal there was (see _first_log)
            talk.last = talk.last or (said_at(talk.turns[-1]).timestamp() if talk.turns else time.time())
            if talk.file and (same := next((t for t in self.all if t.file == talk.file), None)):
                self.all.remove(same)
            self._write_page(talk)
            self._keep(talk)
        return found[-1] if found and (data.get("turns") or data.get("page")) else None

    def _from_summary(self, summary):
        """From before there were pages: the summary of all that was said becomes a page of its own, the oldest one."""
        lines = [f"- {s}" for s in re.split(r"(?<=[.!?])\s+", summary or "") if s.strip()]
        if lines:
            when = min((min(t.started, t.last or t.started) for t in self.all), default=time.time()) - 1
            talk = Talk(page="\n".join([f"# {EARLIER}", "", "## Summary", "", *lines, ""]), started=when, last=when)
            self._write_page(talk)
            self._keep(talk)

    def _from_one_of_each(self):
        """From before each day had a conversation: the one with all check-ins, and the one with all quick chats, are
        like the others now. What was typed in the quick chats was never learned from."""
        for talk in self.all:
            if talk.kind in _ONCE:
                if talk.kind == "quick":
                    for p in _pairs(talk.turns):
                        if len(p) == 2 and not p[0].get("aside") and not p[0].get("attached"):
                            self.learn_later(p[0].get("shown") or p[0]["content"], p[1]["content"], talk, said_at(p[0]))
                talk.title, talk.kind = talk.title or _ONCE[talk.kind], ""
                self._save(talk)

    def _from_page(self, path):
        """A page without messages, such as one from before, or one that you put there."""
        try:
            page = path.read_text(encoding="utf-8")
            last = path.stat().st_mtime
        except (OSError, UnicodeDecodeError):
            return None
        talk = Talk(page=page, file=path.name, last=last, started=last)
        if m := re.match(r"\d{4}-\d\d-\d\d", path.name):
            try:
                talk.started = datetime.strptime(m[0], "%Y-%m-%d").timestamp()
            except ValueError:
                pass
        for what, pattern in (("started", r"^_Started (\w+ \d+, \d{4} at \d\d:\d\d)"), ("last", r"^_.*Last updated (\w+ \d+, \d{4} at \d\d:\d\d)")):
            if m := re.search(pattern, page, re.M):
                try:
                    setattr(talk, what, datetime.strptime(m[1], "%B %d, %Y at %H:%M").timestamp())
                except ValueError:
                    pass
        if not talk.doc.title:
            talk.title = re.sub(r"^\d{4}-\d\d-\d\d\s*", "", path.stem)
        talk.on_disk = page
        return talk if talk.doc else None

    def _keep(self, talk):
        """Adds a conversation to the list, with an id of its own."""
        if not talk.id:
            taken, n = {t.id for t in self.all}, 2
            talk.id = first = f"{datetime.fromtimestamp(talk.started):%Y%m%d-%H%M%S}"
            while talk.id in taken or (self.folder / f"{talk.id}.json").exists():
                talk.id, n = f"{first}-{n}", n + 1
        if not any(t is talk for t in self.all):
            self.all.append(talk)
        self._save(talk)

    def _save(self, talk):
        with self.lock:
            if not any(t is talk for t in self.all):
                return  # you deleted it
            data = json.dumps(talk.saved(), indent=1, ensure_ascii=False)
            write_safely(self.folder / f"{talk.id}.json", data)

    def save(self):
        """Which conversation is going on."""
        with self.lock:
            data = {"current": self.talk.id, "back_to": self.back_to}
            write_safely(self.home.conversation_path, json.dumps(data, indent=1, ensure_ascii=False))

    def _read_page(self, talk):
        """Takes over what you changed in the file of its page."""
        if not talk.file:
            return
        try:
            text = (self.home.pages / talk.file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return
        if text != talk.on_disk:
            doc = Document.parse(text)
            if doc.title and talk.on_disk and not talk.kind and doc.title != talk.name:
                talk.title = doc.title
            talk.doc, talk.on_disk, talk.undo = doc, text, None

    def _write_page(self, talk):
        """Puts its page in its file, which is named after the day it started and what it's about."""
        path = self.home.pages / talk.file if talk.file else None
        try:
            if not talk.doc:
                if path:
                    path.unlink(missing_ok=True)
                talk.file = talk.on_disk = None
                return
            if not talk.file:
                talk.file = self._free_name(talk)
            text = talk.markdown()
            write_safely(self.home.pages / talk.file, text)
            talk.on_disk = text
        except OSError as e:  # it's open in another program, for example. It's in the messages file too
            self.presence.note(f"[conversation] couldn't write {talk.file}: {e}")

    def _free_name(self, talk, old=None):
        title = re.sub(r"[^\w\s,&()+'-]", "", talk.name)
        first = f"{datetime.fromtimestamp(talk.started):%Y-%m-%d} {' '.join(title.split())[:60].strip() or 'Conversation'}"
        file, n = f"{first}.md", 2
        while file != old and (self.home.pages / file).exists():
            file, n = f"{first} ({n}).md", n + 1
        return file

    def _put_away(self, talk):
        """Out of the list. Its files stay in the deleted folder for a while."""
        self.all = [t for t in self.all if t is not talk]
        for path in [self.folder / f"{talk.id}.json", self._attached_file(talk.id), *([self.home.pages / talk.file] if talk.file else [])]:
            try:
                if path.exists():
                    path.replace(self.deleted / path.name)
                    (self.deleted / path.name).touch()  # the 30 days start now
            except OSError as e:
                self.presence.note(f"[conversation] couldn't move {path.name}: {e}")

    def _clear_deleted(self):
        for path in self.deleted.iterdir():
            try:
                if path.is_file() and time.time() - path.stat().st_mtime > DELETED_DAYS * 86400:
                    path.unlink()
            except OSError:
                pass

    # ---- what's attached to a conversation
    def _attached_file(self, id):
        return self.attachments / f"{id}.attached.json"

    def attach(self, id, texts, images):
        """Keeps what's attached to this conversation. texts: [{"text", "name", "size", "sent"}], images: [[label, base64, sent]]"""
        with self.lock:
            if self.find(id) is None:
                return  # you deleted it
            self.sent_now.add(id)
            path = self._attached_file(id)
            try:
                if texts or images:
                    write_safely(path, json.dumps({"texts": texts, "images": images}, ensure_ascii=False))
                else:
                    path.unlink(missing_ok=True)
            except OSError as e:
                self.presence.note(f"[conversation] couldn't keep the attachments: {e}")

    def attached(self, id):
        """(texts, images), as they were given to attach. The messages don't keep their pictures when it's closed, so
        after that they count as not sent, and go along with your next question."""
        try:
            data = json.loads(self._attached_file(id).read_text(encoding="utf-8")) if id else {}
            return data.get("texts") or [], [[label, b64, sent and id in self.sent_now] for label, b64, sent in data.get("images") or []]
        except FileNotFoundError:
            return [], []
        except (OSError, ValueError, AttributeError, TypeError) as e:
            self.presence.note(f"[conversation] couldn't read the attachments: {e}")
            return [], []

    def _attach_more(self, id, texts, images):
        """Adds these to what's attached to it already."""
        if texts or images:
            old, seen = self.attached(id)
            self.attach(id, old + [t for t in texts if t["name"] not in [o["name"] for o in old]],
                        seen + [im for im in images if im[1] not in [s[1] for s in seen]])

    def page_file(self):
        """The file with the page of this conversation, or None when it has no page yet."""
        return self.home.pages / self.talk.file if self.talk.file and self.talk.doc else None

    def _changed(self):
        if self.on_change:
            self.on_change()

    # ---- choosing a conversation
    def find(self, id):
        return next((t for t in self.all if t.id == id), None) if id else None

    def listing(self):
        """The conversations, the one you used last at the top."""
        with self.lock:
            talks = sorted((t for t in self.all if t or not t.kind), key=lambda t: t.last, reverse=True)
            return talks if any(t is self.talk for t in talks) else [self.talk, *talks]

    def select(self, id):
        """Goes on with this one. False if it isn't there."""
        with self.lock:
            talk = self.find(id)
            if talk is None:
                return False
            if talk is not self.talk:
                self._read_page(talk)
                talk.failed = 0
                self.talk = talk
            self.back_to, self.picked_on = None, today()
        self.save()
        self._changed()
        return True

    def new(self, title="", folder=""):
        with self.lock:
            if self.talk or self.talk.kind or title or folder != self.talk.folder:
                self.talk = Talk(title=title, last=time.time() if title else 0.0, folder=folder)
                if title:
                    self._keep(self.talk)
            self.back_to = None
        self.save()
        self._changed()

    def rename(self, id, title):
        title = " ".join(title.split())[:80]
        with self.lock:
            talk = self.talk if id is None else self.find(id)
            if talk is None or not title:
                return False
            talk.title = title
            if talk.doc:
                old, talk.file = talk.file, self._free_name(talk, talk.file)
                self._write_page(talk)
                if old and old != talk.file and (self.home.pages / talk.file).exists():
                    try:
                        (self.home.pages / old).unlink(missing_ok=True)
                    except OSError as e:
                        self.presence.note(f"[conversation] couldn't remove {old}: {e}")
            self._keep(talk)
        self.save()
        self._changed()
        return True

    def pin(self, id, on=True):
        """Keeps it at the top of the list."""
        with self.lock:
            if (talk := self.find(id)) is None:
                return False
            talk.pinned = bool(on)
            self._save(talk)
        return True

    def put_in(self, id, folder):
        """In this folder, which needn't be there yet; "" for none. A folder is there as long as something is in it."""
        with self.lock:
            if (talk := self.find(id)) is None:
                return False
            talk.folder = self._folder(folder)
            self._save(talk)
        return True

    def rename_folder(self, old, new):
        """With new="", there's no such folder any more, and what was in it is in the list again. With the name of
        another folder, they become one."""
        with self.lock:
            inside = [t for t in {id(t): t for t in (*self.all, self.talk)}.values() if t.folder == old]
            name = self._folder(new, but=old)
            for talk in inside:
                talk.folder = name
                self._save(talk)
        return bool(inside)

    def _folder(self, name, but=None):
        """The name as you typed it, or as it's written already."""
        name = " ".join((name or "").split())[:40]
        return next((t.folder for t in self.all if t.folder != but and t.folder.lower() == name.lower()), name)

    def search(self, text):
        """[(id, the piece it's in, or "")] of the conversations that have all these words in their name, on their page
        or in their last messages. The ones with that name are first, and then the one you used last."""
        words, found = _plain(text).split(), []
        with self.lock:
            for talk in self.listing() if words else []:
                if not talk.id:
                    continue
                name = _plain(talk.name)
                lines = [ln for h, some in talk.doc.sections for ln in (h, *some)] if talk.doc else []
                for t in talk.turns:
                    if not (t["role"] == "user" and self._unasked(t)):
                        lines += (t.get("shown") or t["content"]).splitlines()
                hits = [sum(w in ln for w in words) for ln in map(_plain, lines)]
                there = f"{name}\n" + _plain("\n".join(lines))
                if all(w in there for w in words):
                    best = max(hits, default=0)
                    found.append((not all(w in name for w in words), talk.id, _piece(lines[hits.index(best)], words) if best else ""))
        return [(id, piece) for _, id, piece in sorted(found, key=lambda f: f[0])]

    def delete(self, id):
        with self.lock:
            talk = self.find(id)
            if talk is None:
                return False
            self._put_away(talk)
            if talk is self.talk:
                self.talk = Talk()
            if self.back_to == id:
                self.back_to = None
            self._change_to_learn(lambda items: [i for i in items if i["talk"] != id])
        self.save()
        self._changed()
        return True

    def merge(self, id, into):
        """Adds everything in one conversation to another one, and goes on with that. Nothing on the two pages is
        lost; at a quiet moment, the model puts it all under fewer headings and writes one introduction."""
        with self.lock:
            talk, other = self.find(id), self.find(into)
            if talk is None or other is None or talk is other:
                return False
            self._read_page(talk)
            self._read_page(other)
            if talk.doc:
                other.doc = together(other.doc, talk.doc)
                other.untidy = True
            older, newer = sorted((talk, other), key=lambda t: t.last)
            pairs = sorted(_pairs(older.turns) + _pairs(newer.turns), key=lambda p: said_at(p[0]))
            other.turns = [t for p in pairs for t in p]
            other.started, other.last = min(talk.started, other.started), max(talk.last, other.last)
            other.undo = None
            other.pinned, other.folder = other.pinned or talk.pinned, other.folder or talk.folder
            self._age(other)
            self._write_page(other)
            self._save(other)
            self._attach_more(other.id, *self.attached(talk.id))
            self._put_away(talk)
            self._change_to_learn(lambda items: [{**i, "talk": into} if i["talk"] == id else i for i in items])
            self.log(self.activity.merged, id, into)
        return self.select(into)

    def last_exchange(self):
        """Your last question in this conversation and the answer, if they can be moved to another one."""
        pairs = [p for p in _pairs(self.talk.turns) if len(p) == 2 and not p[0].get("aside") and not self._unasked(p[0])]
        return pairs[-1] if pairs else None

    def move_last(self, to=None):
        """Your last question and its answer go to another conversation (to: its id, or None for a new one), which
        goes on from there. If they're on the page here, the page goes back to how it was, and the rest of what was
        added then is added again."""
        with self.lock:
            pair, talk = self.last_exchange(), self.talk
            other = self.find(to)
            if not pair or to and (other is None or other is talk):
                return False
            batch = pair[0].get("batch")
            if pair[0].get("noted") and talk.undo and talk.undo.get("batch") == batch:
                talk.doc = Document.parse(talk.undo["page"])
                talk.doc.lists = set(talk.undo["lists"])
                if talk.undo.get("logged"):
                    self.log(self.activity.put_back, talk.id, talk.undo["logged"])
                for t in talk.turns:
                    if t.get("batch") == batch and not t.get("aside"):
                        for mark in ("noted", "old", "batch"):
                            t.pop(mark, None)
                self._write_page(talk)
            elif pair[0].get("noted"):
                self.presence.note("[conversation] the page can't be put back, so what it says about that stays")
            talk.undo = None
            texts, images = self.attached(talk.id)  # what came with this question goes along
            texts = [t for t in texts if pair[0].get("attached") and t["name"] in pair[0]["content"]]
            images = [im for im in images if im[1] in (pair[0].get("images") or ())]
            talk.turns = [t for t in talk.turns if not any(t is p for p in pair)]
            for t in pair:
                for mark in ("noted", "old", "batch"):
                    t.pop(mark, None)
            if talk:
                self._save(talk)
            else:
                self._put_away(talk)  # there was nothing else in it
            self.talk = Talk() if other is None else other
            self.talk.turns += pair
            self.talk.last, self.talk.failed, self.back_to = time.time(), 0, None
            self._keep(self.talk)
            self._attach_more(self.talk.id, texts, images)
            asked = pair[0].get("shown") or pair[0]["content"]
            self._change_to_learn(lambda items: [{**i, "talk": self.talk.id} if (i["talk"], i["said"]) == (talk.id, asked) else i for i in items])
        self.save()
        self._changed()
        return True

    # ---- the conversation of the day: what the assistant brings up by itself, and quick exchanges in the speech bubble
    def of_today(self):
        """The conversation of today. It's in the list from the first thing that's said in it."""
        day = f"{today()}"
        talk = next((t for t in self.all if t.kind and t.day == day), None)
        return Talk(kind=DAY, day=day) if talk is None else talk  # (an empty one is falsy)

    def add_own(self, kind, text, sources=""):
        """What it said by itself."""
        self.asked_in = self.of_today()
        self.add(f"({self.name} spoke up on its own: {kind})", text, talk=self.asked_in, sources=sources)

    def answer_checkins(self):
        """What you say next answers what it brought up: that goes with it, and after that it goes back to the
        conversation you were in. True if that's another one than now."""
        with self.lock:
            asked = self.asked_in
            talk = asked if asked is not None and self.find(asked.id) and time.time() - asked.last < STILL_TO_ANSWER else self.of_today()
            if talk is self.talk or not talk:
                return False
            self._visit(talk)
        return True

    def leave_checkins(self, after):
        """Goes back to the conversation you were in, when the answer to a check-in was more than this many seconds
        ago. Not when you chose the one of the day yourself. True if it did."""
        with self.lock:
            return bool(self.talk.kind) and time.time() - self.talk.last >= after and self.go_back()

    def is_over(self):
        """Are you in the conversation of an earlier day, that you didn't pick today and aren't still talking in?"""
        return bool(self.talk.kind) and self.talk.day < f"{today()}" and self.picked_on != today() and time.time() - self.talk.last > LEFT_AFTER

    def new_day(self):
        """You were in the conversation of a day that's over: it goes on in today's. Not when you picked it today."""
        with self.lock:
            if self.back_to is None and self.is_over():
                self._keep(talk := self.of_today())
                self.select(talk.id)

    def _visit(self, talk):
        """Goes to one that isn't yours, and remembers which one to go back to."""
        if talk is self.talk:
            return
        back = self.back_to if self.talk.kind and self.back_to is not None else self.talk.id
        self.select(talk.id)
        self.back_to = back or ""
        self.save()

    def go_back(self):
        """From the conversation of the day to the one you were in. Not when you chose it yourself. True if it did."""
        with self.lock:
            if not self.talk.kind or self.back_to is None:
                return False
            if not self.select(self.back_to):
                self.new()
            return True

    def start_quick(self):
        """You say something in a new bubble. That goes on with the page of the day and its last few messages, but not
        with what you attached: a long text from this morning would go along with every question."""
        with self.lock:
            talk = self.of_today()
            for t in talk.turns:
                if t.get("noted") and t.get("attached"):
                    t["old"] = True
            self.before_bubble = talk.turns[-1] if talk.turns else None
            self._keep(talk)
            self.attach(talk.id, [], [])
            self._visit(talk)

    def keep_quick(self, answering=False):
        """You go on with it in the quick bar: then you stay in the conversation of the day. answering: an answer is
        still coming. If nothing was said in the bubble, it goes back to the one you were in."""
        with self.lock:
            if not self.talk.kind:
                return
            if not answering and (self.turns[-1] if self.turns else None) is self.before_bubble:
                self.go_back()
                return
            self.back_to = None
        self.save()
        self._changed()

    # ---- what nothing was learned from yet
    def _change_to_learn(self, change):
        """change(the list) returns the new one."""
        with self.to_learn.lock:
            items = self.to_learn.load()
            if (new := change(items)) != items:
                try:
                    self.to_learn.save(new)
                except OSError as e:
                    self.presence.note(f"[memory] couldn't keep what's still to learn: {e}")

    def learn_later(self, said, answer, talk=None, when=None, command=False):
        """You said or typed this: it's kept until something was learned from it, also when it's switched off before that.
        command: it added a task, for instance, which is kept already (see Memory.learn_from)."""
        talk = self.talk if talk is None else talk
        self._change_to_learn(lambda items: [*items, {"said": said, "answer": answer, "talk": talk.id, "at": f"{when or datetime.now():%Y-%m-%d %H:%M}", "command": command, "tries": 0}])

    def learned(self, said):
        """These things you said were learned from."""
        said = set(said)
        self._change_to_learn(lambda items: [i for i in items if i["said"] not in said])

    def left_to_learn(self, wrapped_up=False, most=6):
        """What's left of the oldest day that's over, or of today when you've wrapped that up: a few things from one
        conversation, all commands or none."""
        with self.to_learn.lock:
            items = [i for i in self.to_learn.load() if wrapped_up or i["at"][:10] < f"{today()}"]
        first = min(items, key=lambda i: i["at"], default=None)
        return [i for i in items if all(i[k] == first[k] for k in ("talk", "command")) and i["at"][:10] == first["at"][:10]][:most] if first else []

    def not_learned(self, tried):
        """The model didn't answer. After a few times, these are given up."""
        said = {i["said"] for i in tried}
        self._change_to_learn(lambda items: [i for i in ({**i, "tries": i["tries"] + (i["said"] in said)} for i in items) if i["tries"] < LEARN_TRIES])

    # ---- during a talk
    def add(self, user, assistant, talk=None, aside=False, attached=False, images=None, shown=None, sources=""):
        """talk: the conversation it belongs to, if that may not be the one going on any more. aside: it's a command,
        and not for the page. attached: a text or a picture came with it. shown: your words without that text.
        sources: where the answer came from, only to look at."""
        now = datetime.now()
        stamp = {"time": f"{now:%a %H:%M}", "date": f"{now:%Y-%m-%d}", **({"aside": True, "noted": True} if aside else {}),
                 **({"attached": True} if attached else {})}
        with self.lock:
            talk = self.talk if talk is None else talk
            if talk.id and not any(t is talk for t in self.all):
                return  # you deleted it meanwhile
            if not talk:
                talk.started = time.time()
            if images:  # only the newest: sending every one each time is slow
                for t in talk.turns:
                    if t.pop("images", None):
                        t["content"] += PICTURE_WAS
            talk.turns += [{"role": "user", "content": user, **stamp, **({"images": list(images)} if images else {}),
                            **({"shown": shown} if shown and shown != user else {})},
                           {"role": "assistant", "content": assistant, **stamp, **({"shown": f"{assistant}\n\n{sources}"} if sources else {})}]
            talk.last, talk.failed = time.time(), 0
            if talk is self.asked_in and not self._unasked(talk.turns[-2]):
                self.asked_in = None  # that's the answer
            first = not talk.id
            self._keep(talk)
        if first and talk is self.talk:
            self.save()

    def waiting(self):
        with self.lock:
            return self.talk.waiting()

    def messages(self, talk=None, pictures=False):
        """What the model gets word for word: the last few messages, and all that aren't on the page yet. The first
        one stays the same until the page changes: with a window that slides forward each turn, Ollama would have to
        read the whole conversation again before every answer. Replies that recited the background note are left
        out, with the message each answered, so that the model doesn't copy that."""
        with self.lock:
            turns = [t for t in (self.talk if talk is None else talk).turns if not t.get("old")][-MAX_HISTORY:]
        out = []
        for t in turns:
            if t["role"] == "assistant" and is_recital(t["content"]):
                if out and out[-1]["role"] == "user":
                    out.pop()
                continue
            out.append({"role": t["role"], "content": t["content"], **({"images": t["images"]} if pictures and t.get("images") else {})})
        return out

    def just_now(self, n=4, minutes=30):
        """The last messages, if you're still talking: 'search for it' isn't about something from yesterday."""
        if not self.turns or datetime.now() - said_at(self.turns[-1]) > timedelta(minutes=minutes):
            return []
        return self.messages()[-n:]

    def exchanges(self):
        """[(what you said, or "" if it spoke up by itself, the answer)] in this conversation, to look back at."""
        with self.lock:
            pairs = _pairs(self.talk.turns)
        return [("" if self._unasked(p[0]) else p[0].get("shown") or p[0]["content"], p[1].get("shown") or p[1]["content"])
                for p in pairs if len(p) == 2]

    def so_far(self, keep=None):
        """The page, for the model. keep(lines): the ones to use."""
        doc = self.talk.doc
        text = document.fitted(doc, self.sent).markdown(keep=keep) if doc else ""
        return text if "\n- " in text else ""

    def came_up(self, text):
        """How much of what this question is about came up in this talk, from 0 to 1."""
        asked = {w for w in plain_words(text) if w not in _SMALL_WORDS}
        there = set(plain_words(" ".join([self.so_far(), *(m["content"] for m in self.messages())])))
        return sum(any(surely_same_word(w, t) for t in there) for w in asked) / len(asked) if asked else 0.0

    def only_here(self, text):
        """Is this about something on the page of this conversation, and on no other page? ("Let's get back to the tomatoes.")"""
        asked = {w for w in plain_words(text) if w not in _SMALL_WORDS and w not in _GOING_ON}

        def on(talk):
            there = set(plain_words(f"{talk.name} {talk.doc.markdown() if talk.doc else ''}"))
            return any(surely_same_word(w, t) for w in asked for t in there)
        return bool(self.talk is not None and on(self.talk)) and not any(on(t) for t in self.earlier())

    def _unasked(self, turn):
        """Is this a note for something it said by itself, and not your words?"""
        return turn["role"] == "user" and bool(_BY_ITSELF.match(turn["content"]))

    def log_words(self, id, name, said):
        """What you asked, in the activity log, when there's no page to see what's new. said: [(when, words)]."""
        days = {}
        for when, words in said:
            days.setdefault(when.date(), []).append((when, f'{self.home.user_name()} said: "{short(words, 160)}"'))
        for some in days.values():
            self.log(self.activity.add, some[0][0], some[-1][0], id, name, [ln for _, ln in some])

    def log(self, change, *args):
        """Changes the activity log: change is one of its methods. A file that can't be written stops nothing."""
        try:
            return change(*args)
        except OSError as e:
            self.presence.note(f"[activity] not written down: {e}")
            return None

    def not_logged(self, day):
        """What was said on a day (YYYY-MM-DD) and isn't in the activity log yet."""
        with self.lock:
            turns = [t for talk in self.all for t in talk.turns if t.get("date") == day and not t.get("noted")]
        return sorted(turns, key=said_at)

    def day(self, day):
        """The conversations of a day (see activity.py), with the names they have now."""
        try:
            entries = self.activity.day(day)
        except OSError as e:
            self.presence.note(f"[activity] couldn't be read: {e}")
            return []
        return [{**e, "name": talk.name} if (talk := self.find(e["id"])) else e for e in entries]

    def subjects(self, day):
        """What the conversations of a day were about: their names, and for the one of the day itself its headings."""
        out = []
        for e in self.day(day):
            talk = self.find(e["id"])
            out += [h for h, _ in talk.doc.sections if h] if talk is not None and talk.kind else [e["name"]]
        return out

    def forget(self, about):
        """Leaves out the exchanges that about(text) is true for, in all conversations, and the lines on the
        pages of this one and of today: what you asked to forget must not come back from here, nor from the activity log. Other pages
        stay as they are."""
        with self.lock:
            day = self.of_today()
            for talk in self.all:
                pairs = _pairs(talk.turns)
                kept = [t for p in pairs if not any(about(t["content"]) for t in p) for t in p]
                lines = (talk is self.talk or talk is day) and any(about(ln) for ln in talk.doc.lines())
                if len(kept) == len(talk.turns) and not lines and not (talk.undo and about(f"{talk.undo['page']} {talk.undo.get('logged')}")):
                    continue
                talk.turns, talk.undo = kept, None
                if lines:
                    talk.doc = talk.doc.without(about)
                    self._write_page(talk)
                self._save(talk)
            self._change_to_learn(lambda items: [i for i in items if not about(i["said"]) and not about(i["answer"])])
            self.log(self.activity.forget, about)
        self._changed()

    # ---- the work for quiet moments
    def _from_you(self, turns):
        return any(t["role"] == "user" and not self._unasked(t) for t in turns)

    def _work(self, only=None):
        """(a conversation, what there is to do for it), or None. The one that's going on is first."""
        quiet = time.time() - self.talk.last > NOTE_AFTER
        for talk in [only] if only else [self.talk, *(t for t in self.all if t is not self.talk)]:
            if talk.failed < TRIES:
                waiting = talk.waiting()
                if self._from_you(waiting) and (only or talk is not self.talk or quiet or len(waiting) >= NOTE_AT):
                    return talk, "note"
                if talk.untidy and talk.doc and not only:
                    return talk, "tidy"
                if waiting and not self._from_you(waiting) and not only and time.time() - talk.last > LEFT_AFTER:
                    return talk, "left"
        return None

    def needs_compaction(self):
        if time.time() < self.try_at:
            return False
        with self.lock:
            return self._work() is not None

    def behind(self):
        """Is so much not on the page yet that it shouldn't wait for a quiet moment? Without one, the messages
        would pile up, and the oldest would be left out of what the model gets."""
        if time.time() < self.try_at:
            return False
        with self.lock:
            waiting = self.talk.waiting()
        return len(waiting) >= BEHIND_AT and self._from_you(waiting)

    def compact(self, cancel=None, catch_up=False):
        """One step: a few messages worked into a page. An interruption changes nothing.
        catch_up: only the page of the talk that's going on."""
        with self.lock:
            talk, what = self._work(self.talk if catch_up else None) or (None, None)
            waiting = talk.waiting() if talk else []
        try:
            if what == "note":
                day = waiting[0].get("date")  # (one day at a time, for the activity log)
                turns = next((waiting[:i] for i, t in enumerate(waiting) if t.get("date") != day), waiting)
                self._note_down(talk, turns[:NOTED_AT_ONCE], cancel)
            elif what == "tidy":
                self._tidy(talk, cancel)
            elif what == "left":
                self._left(talk, waiting)
            if talk:
                talk.failed = 0
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[conversation] the page wasn't updated: {e}")
            talk.failed += 1
            self.try_at = time.time() + TRY_AGAIN

    def _asks(self, cancel):
        return lambda prompt, schema: ollama_json(self.model, prompt, schema, cancel)

    def _note_down(self, talk, turns, cancel):
        user, ask = self.home.user_name(), self._asks(cancel)
        said = [(user if t["role"] == "user" else self.name, t["content"]) for t in turns
                if not self._unasked(t) and not (t["role"] == "assistant" and is_recital(t["content"]))]
        doc = before = talk.doc
        new, gone = [], []
        if self._from_you(turns):  # what the assistant brings up itself is known already
            doc = document.update(ask, doc, said, user, self.name)
            new, gone = document.news(before, doc)
            doc = document.grouped(ask, doc)
            room = context_room(self.model)  # in a small window, the page mustn't take the place of the answer
            self.sent = min(document.LONGEST, room) if room else document.LONGEST
            doc = document.shorten(ask, doc, self.sent)
        with self.lock:
            if talk.doc is not before or not all(any(t is x for x in talk.turns) for t in turns):
                return  # you had something forgotten or moved meanwhile: it's done again without that
            batch = max((t.get("batch", 0) for t in talk.turns), default=0) + 1
            talk.undo = {"page": before.markdown() if before else "", "lists": sorted(before.lists), "batch": batch}
            talk.doc = doc
            for t in turns:
                t.update(noted=True, batch=batch)
            self._age(talk)
            self._write_page(talk)
            if self._from_you(turns) and (new or doc):
                talk.undo["logged"] = self.log(self.activity.add, said_at(turns[0]), said_at(turns[-1]), talk.id, talk.name, new, gone)
            self._save(talk)
        self._changed()
        self.presence.note(f"[conversation] page updated: {talk.name}, {len(doc.lines())} lines")

    def _age(self, talk):
        """What's on the page needn't go along word for word, apart from the last few messages and the newest text
        or picture you attached. What isn't needed for anything any more goes."""
        newest = max((i for i, t in enumerate(talk.turns) if t.get("attached")), default=-2)
        for i, t in enumerate(talk.turns[:-KEEP]):
            if t.get("noted") and i not in (newest - 1, newest):
                t["old"] = True
        most = SHOWN_OF_DAY if talk.kind else SHOWN
        talk.turns = [t for t in talk.turns[:-most] if not t.get("old")] + talk.turns[-most:]

    def _tidy(self, talk, cancel):
        """After two pages were put together: fewer headings, and one introduction."""
        ask, before = self._asks(cancel), talk.doc
        doc = document.introduced(ask, document.grouped(ask, before), "")
        with self.lock:
            if talk.doc is not before:
                return
            talk.doc, talk.untidy, talk.undo = doc, False, None
            self._write_page(talk)
            self._save(talk)
        self._changed()

    def _left(self, talk, turns):
        """It spoke up and you didn't answer: that's nothing for the page."""
        with self.lock:
            for t in turns:
                t["noted"] = True
            self._age(talk)
            self._save(talk)

    # ---- going on with another one by voice
    def earlier(self):
        """The conversations besides this one, newest first."""
        return [t for t in self.listing() if t is not self.talk and not t.kind][:OFFERED]

    def go_on_with(self, number=0):
        try:
            talk = self.listed[int(number) - 1] if int(number) > 0 else None
        except (TypeError, ValueError, IndexError):
            talk = None
        if not talk or talk is self.talk or talk.name.lower() == self.talk.name.lower() or not self.select(talk.id):
            return None  # it wasn't about another conversation after all, or that's what it's about now
        self.handled = True
        return f"Okay, back to {talk.name}."


def _plain(text):
    """To compare with: without capitals and accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


def _piece(line, words):
    """The line, from just before the first of these words, without formatting."""
    parts = re.sub(r"^\s*(?:[-*#>]+|\d+[.)])\s+|\*\*|`", "", line or "").split()
    at = next((i for i, p in enumerate(parts) if any(w in _plain(p) for w in words)), 0)
    return ("\u2026" if at > 2 else "") + " ".join(parts[at - 2 if at > 2 else 0:])[:200]


def _pairs(turns):
    """The messages, two by two: what you said with its answer."""
    out, i = [], 0
    while i < len(turns):
        n = 2 if [t["role"] for t in turns[i:i + 2]] == ["user", "assistant"] else 1
        out.append(turns[i:i + n])
        i += n
    return out


def together(doc, other):
    """One page with all that's on these two: the points under a heading they both have are together. A line that's
    in both is there once."""
    new = Document(doc.title or other.title, doc.sections, doc.lists)
    for heading, lines in other.sections:
        same = next((some for h, some in new.sections if h and h.lower() == heading.lower()), None)
        if same is None:
            if heading:  # (each has its own introduction: the first one stays, until there's a new one)
                new.sections.append((heading, list(lines)))
                if other.is_list(heading):
                    new.lists.add(heading)
            elif not doc.intro():
                new.sections.insert(0, ("", list(lines)))
            continue
        for i, ln in enumerate(lines):
            if not document.depth(ln):
                piece = lines[i:document.block(lines, i)]
                if not any(same[j:j + len(piece)] == piece for j in range(len(same))):
                    same += piece
    return new


class EarlierTalks:
    """For the toolbox (toolbox.py says what each of these is for)."""

    def __init__(self, talks, show):
        """show() opens the page of the talk that's going on. True if it could."""
        self.talks, self.show = talks, show

    def command(self, text, now=None):
        answer = self._command(text)
        self.talks.handled = bool(answer)
        return answer

    def _command(self, text):
        if _SHOW.search(text) and len(text.split()) <= 10:
            return "Here it is." if self.show() else "I can't show it without the quick bar. It's in the conversations folder."
        if m := _NEW.match(text):
            name = _named(m["about"] or "")
            self.talks.new(name)
            return f"Okay, a new conversation: {name}." if name else "Okay, this is a new conversation."
        if _MOVE.match(text):
            return "Okay, that's in a new conversation now." if self.talks.move_last() else "There's no question here that I can move."
        if (m := _RENAME.match(text)) and self.talks.talk:
            self.talks.rename(self.talks.talk.id, _named(m["name"]))
            return f"Okay, it's called {self.talks.talk.name} now."
        return None

    sounds_like = ("let's continue our conversation about the trip", "go back to what we talked about yesterday")

    def rules_out(self, text):
        return not self.talks.earlier() or bool(self.talks.only_here(text))

    def about(self, text):
        return bool(_CONTINUE.search(text)) and not self.rules_out(text)

    def context(self, text="", now=None):
        self.talks.listed = self.talks.earlier()
        listed = "\n".join(f"{i}. {t.name} (from {datetime.fromtimestamp(t.started):%Y-%m-%d}): {', '.join([h for h, _ in t.doc.sections if h][:6])}"
                           for i, t in enumerate(self.talks.listed, 1))
        current = self.talks.talk.name if self.talks.talk else ""
        return (f"Earlier conversations, newest first:\n{listed}\n" + (f"The conversation now is about: {current}\n" if current else "") +
                "Call continue_conversation when the user wants to go on with one of these earlier conversations ('let's continue "
                "about the trip', 'back to where we left off'). Not when they go on with what the conversation is about now, and "
                "not when none of them fits.")

    @property
    def tools(self):
        return [Tool("continue_conversation", "Go on with an earlier conversation, from the list.", self.talks.go_on_with,
                     {"number": ("integer", "its number in the list", True)})]
