"""Conversations kept as a document each: one page with what the talk came to so far (document.py), and the last
few messages word for word. That goes to the model, instead of everything that was said.

    conversation.md      the page of the talk that's going on, to read along
    conversations/*.md   the pages of earlier talks. Yours to read; the model doesn't get them, unless you say
                         "let's continue about the trip"

A talk is over after 10 quiet minutes. Working on the page takes a model call, so it's done at quiet moments,
every few exchanges, and the page is a little behind. If you talk on without a pause, it's done while an answer
is being read out. The messages it's behind with go to the model as they
were said, so nothing is missing.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import json
import re
import threading
import time
from datetime import datetime

import document
from conversation import MAX_HISTORY, Conversation
from document import Document
from home import write_safely
from memory import plain_words, same_word
from ollama_client import Interrupted, context_room, ollama_json
from toolbox import Tool
from wording import is_recital

KEEP = 6                 # the last messages stay word for word, or "make it shorter" is about nothing
NOTE_AT = 4              # this many new messages are worked into the page at a quiet moment
BEHIND_AT = 6            # with this many, it isn't put off until it's quiet: it's done as soon as the model is free
NOTE_AFTER = 60          # seconds of quiet after which it's done for fewer
NOTED_AT_ONCE = 8
JOURNAL_AT = 6           # messages that are on the page and no longer sent go in the journal this many at a time
OVER_AFTER = 600         # seconds of quiet that end a talk
TRY_AGAIN = 60           # seconds, after the model failed
TRIES = 3
OFFERED = 15             # earlier talks to choose from

_CONTINUE = re.compile(r"\b(?:continue|carry on|go(?:ing)? on|pick(?:ing)? up|resume|re-?open|(?:go|get|going|getting|come|coming) back to|back to|"
                       r"where (?:we|were we|did we)|left off|earlier (?:talk|conversation|chat|document)|(?:last|previous) (?:talk|conversation|chat|document))\b", re.I)
_SHOW = re.compile(r"^\W*(?:(?:please|can you|could you|jarvis)\W+)*(?:open|show(?: me)?|let me see|display)\b.{0,20}\b"
                   r"(?:conversation|talk|chat)(?:'s)? (?:document|page|notes)\b", re.I)


# Words that don't say what a question is about
_SMALL_WORDS = frozenset("""a an the and or of in on at to for with from by about into as is are was were be been being has have had do does did
    it its this that these those he she they his her their him them i me my we us our you your who what which when where why how much many
    long far old often time day date kind part place now again there here not no can could will would should shall may get got getting going go
    doing done tell know say said please""".split())


class Talk:
    """One conversation: its page, and the messages that aren't in the journal yet. A message is marked
    "noted" when it's on the page, and "old" when it isn't sent word for word any more."""

    def __init__(self, turns=(), page="", file=None, started=None, last=0.0, lists=None):
        self.turns, self.doc, self.file = list(turns), Document.parse(page), file
        if lists is not None:
            self.doc.lists = set(lists)
        self.started, self.last, self.failed = started or time.time(), last, 0

    def saved(self):
        return {"turns": self.turns, "page": self.doc.markdown() if self.doc else "", "file": self.file,
                "started": self.started, "last": self.last, "lists": sorted(self.doc.lists)}

    def markdown(self):
        def day(t):
            t = datetime.fromtimestamp(t)
            return f"{t:%B} {t.day}, {t.year} at {t:%H:%M}"
        return self.doc.markdown(f"Started {day(self.started)}. Last updated {day(self.last or time.time())}.")

    def waiting(self):
        """The messages that aren't on the page yet."""
        return [t for t in self.turns if not t.get("noted")]


class Talks(Conversation):
    """The conversation that's going on, and the ones that still have to be put away."""

    def __init__(self, home, model, presence, name, on_change=None, on_over=None):
        """on_change(): the page is different now. on_over(): a talk has ended."""
        self.talk, self.closing, self.try_at, self.count = Talk(), [], 0.0, 0
        self.on_change, self.on_over, self.listed = on_change, on_over, []
        self.sent = 8000  # characters of the page that go to the model; the page itself can be longer
        super().__init__(home, model, presence, name)
        self.lock = threading.RLock()
        self._load()

    @property
    def turns(self):
        return self.talk.turns

    @turns.setter
    def turns(self, turns):
        self.talk.turns = turns

    def _load(self):
        try:
            data = json.loads(self.home.conversation_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if "last" in data:
            self.talk = Talk(data["turns"], data.get("page", ""), data.get("file"), data.get("started"), data["last"], data.get("lists"))
            self.closing = [Talk(d["turns"], d.get("page", ""), d.get("file"), d.get("started"), d.get("last") or 0.0, d.get("lists"))
                            for d in data.get("closing", [])]
        # (from before there were pages: there's no "last", so that conversation is over. Its summary stays in
        # the file, for if you go back to that)

    def save(self):
        with self.lock:
            data = {"summary": self.summary, **self.talk.saved(), "closing": [t.saved() for t in self.closing]}
            write_safely(self.home.conversation_path, json.dumps(data, indent=1, ensure_ascii=False))

    def _show(self):
        """Writes the page of the talk that's going on, to read along."""
        text = self.talk.markdown() if self.talk.doc else ""
        try:
            if text:
                write_safely(self.home.page_path, text)
            else:
                self.home.page_path.unlink(missing_ok=True)
        except OSError as e:  # it's open in another program, for example
            self.presence.note(f"[conversation] couldn't write {self.home.page_path.name}: {e}")
        if self.on_change:
            self.on_change()

    # ---- during a talk
    def add(self, user, assistant, bar=False):
        """bar: from the quick bar, which keeps its own messages and journal. They're only for the page."""
        now = datetime.now()
        stamp = {"time": f"{now:%a %H:%M}", "date": f"{now:%Y-%m-%d}", **({"bar": True} if bar else {})}
        with self.lock:
            if not self.talk.turns and not self.talk.doc:
                self.talk.started = time.time()
            self.talk.turns += [{"role": "user", "content": user, **stamp}, {"role": "assistant", "content": assistant, **stamp}]
            self.talk.last = time.time()
        self.save()

    def waiting(self):
        with self.lock:
            return self.talk.waiting()

    def _spoken(self, talk):
        return [t for t in talk.turns if not t.get("bar") and not t.get("old")]

    def messages(self):
        """What the model gets word for word: the last few messages, and all that aren't on the page yet. The first
        one stays the same until the page changes, so Ollama can reuse what it has read (see Conversation)."""
        with self.lock:
            turns = self._spoken(self.talk)[-MAX_HISTORY:]
        out = []
        for t in turns:
            if t["role"] == "assistant" and is_recital(t["content"]):
                if out and out[-1]["role"] == "user":
                    out.pop()
                continue
            out.append({"role": t["role"], "content": t["content"]})
        return out

    def so_far(self, keep=None):
        """The page, for the model. keep(lines): the ones to use."""
        doc = self.talk.doc
        text = document.fitted(doc, self.sent).markdown(keep=keep) if doc else ""
        return text if "\n- " in text else ""

    def came_up(self, text):
        """How much of what this question is about came up in this talk, from 0 to 1."""
        asked = {w for w in plain_words(text) if w not in _SMALL_WORDS}
        there = set(plain_words(" ".join([self.so_far(), *(m["content"] for m in self.messages())])))
        return sum(any(same_word(w, t) for t in there) for w in asked) / len(asked) if asked else 0.0

    def not_journaled(self, day):
        with self.lock:
            return [t for talk in [*self.closing, self.talk] for t in talk.turns if t.get("date") == day and not t.get("bar")]

    def forget(self, about):
        """Leaves out the exchanges and the lines of the page that about(text) is true for: what you asked to forget
        must not come back from here, nor get into the journal. Pages that were put away stay as they are."""
        with self.lock:
            for talk in [*self.closing, self.talk]:
                keep, i = [], 0
                while i < len(talk.turns):
                    n = 2 if [t["role"] for t in talk.turns[i:i + 2]] == ["user", "assistant"] else 1
                    if not any(about(t["content"]) for t in talk.turns[i:i + n]):
                        keep += talk.turns[i:i + n]
                    i += n
                talk.turns = keep
                if any(about(ln) for ln in talk.doc.lines()):
                    talk.doc = talk.doc.without(about)
        self.save()
        self._show()

    # ---- the end of a talk
    def rest(self, now=False):
        """Ends the talk if it has been quiet for long enough, or in any case with now. The page goes to the
        earlier ones at once; what it's behind with is added at a quiet moment. True if a talk ended."""
        with self.lock:
            talk = self.talk
            if not talk.turns and not talk.doc or not now and time.time() - talk.last < OVER_AFTER:
                return False
            self._put_away(talk)
            self.closing.append(talk)
            self.talk = Talk()
            self.count += 1
        self.save()
        self._show()
        if self.on_over:
            self.on_over()
        return True

    def _put_away(self, talk):
        if not talk.doc:
            return
        if not talk.file:
            title = re.sub(r"[^\w\s,&()+'-]", "", talk.doc.title or "Conversation")
            name = f"{datetime.fromtimestamp(talk.started):%Y-%m-%d} {' '.join(title.split())[:60].strip()}"
            talk.file, n = f"{name}.md", 2
            while (self.home.pages / talk.file).exists():
                talk.file, n = f"{name} ({n}).md", n + 1
        try:
            write_safely(self.home.pages / talk.file, talk.markdown())
        except OSError as e:
            self.presence.note(f"[conversation] couldn't write {talk.file}: {e}")

    # ---- the work for quiet moments
    def _from_you(self, turns):
        return any(t["role"] == "user" and not self._unasked(t) for t in turns)

    def _unasked(self, turn):
        return turn["role"] == "user" and turn["content"].startswith(f"({self.name} spoke up on its own")

    def needs_compaction(self):
        if time.time() < self.try_at:
            return False
        with self.lock:
            if self.closing:
                return True
            waiting = self.talk.waiting()
            return (self._from_you(waiting) and (len(waiting) >= NOTE_AT or time.time() - self.talk.last > NOTE_AFTER)
                    or sum(bool(t.get("old")) for t in self.talk.turns) >= JOURNAL_AT)

    def behind(self):
        """Is so much not on the page yet that it shouldn't wait for a quiet moment? Without one, the messages
        would pile up, and the oldest would be left out of what the model gets."""
        if time.time() < self.try_at:
            return False
        with self.lock:
            waiting = self.talk.waiting()
        return len(waiting) >= BEHIND_AT and self._from_you(waiting)

    def compact(self, cancel=None, catch_up=False):
        """One step: a few messages worked into a page, or into the journal. An interruption changes nothing.
        catch_up: only the page of the talk that's going on."""
        with self.lock:
            over = bool(self.closing) and not catch_up
            talk = self.closing[0] if over else self.talk
            waiting = talk.waiting()
        try:
            if self._from_you(waiting):
                self._note_down(talk, waiting[:NOTED_AT_ONCE], cancel)
            elif over or any(t.get("old") for t in talk.turns):
                self._journal(talk, over, cancel)
            talk.failed = 0
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[conversation] the page wasn't updated: {e}")
            talk.failed += 1
            if over and talk.failed >= TRIES:
                with self.lock:
                    self.closing.remove(talk)  # its page is there, without the last few messages
                self.save()
            else:
                self.try_at = time.time() + TRY_AGAIN

    def _note_down(self, talk, turns, cancel):
        user = self.home.user_name()
        said = [(user if t["role"] == "user" else self.name, t["content"]) for t in turns
                if not self._unasked(t) and not (t["role"] == "assistant" and is_recital(t["content"]))]

        def ask(prompt, schema):
            return ollama_json(self.model, prompt, schema, cancel)
        doc = before = talk.doc
        if self._from_you(turns):  # what the assistant brings up itself is known already
            doc = document.grouped(ask, document.update(ask, doc, said, user, self.name))
            room = context_room(self.model)  # in a small window, the page mustn't take the place of the answer
            self.sent = min(document.LONGEST, room) if room else document.LONGEST
            doc = document.shorten(ask, doc, self.sent)
        with self.lock:
            if talk.doc is not before or not all(any(t is x for x in talk.turns) for t in turns):
                return  # you had something forgotten meanwhile: it's done again without that
            talk.doc = doc
            for t in turns:
                t["noted"] = True
            for t in self._spoken(talk)[:-KEEP]:
                if t.get("noted"):
                    t["old"] = True
            talk.turns = [t for t in talk.turns if not (t.get("bar") and t.get("noted"))]
            current = talk is self.talk
            if not current:
                self._put_away(talk)
        self.save()
        if current:
            self._show()
        self.presence.note(f"[conversation] page updated: {doc.title}, {len(doc.lines())} lines")

    def _journal(self, talk, over, cancel):
        with self.lock:
            turns = [t for t in talk.turns if over or t.get("old")][:NOTED_AT_ONCE]
        entries = self._journal_entries([t for t in turns if not t.get("bar")], cancel)
        with self.lock:
            talk.turns = [t for t in talk.turns if not any(t is done for done in turns)]
            if over and not talk.turns:
                self._put_away(talk)
                if talk in self.closing:  # (not if you've just gone on with it)
                    self.closing.remove(talk)
        self.save()
        for when, entry in entries:
            self.home.add_journal(entry, when)
            self.presence.note(f"[journal] + {entry}")

    # ---- going on with an earlier talk
    def earlier(self):
        """[(file, title, its headings)], newest first."""
        out = []
        files = sorted(self.home.pages.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files[:OFFERED]:
            try:
                doc = Document.parse(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
            if doc:
                out.append((path, doc.title or path.stem, [h for h, _ in doc.sections]))
        return out

    def go_on_with(self, number=0):
        try:
            path, title, _ = self.listed[int(number) - 1] if int(number) > 0 else None
        except (TypeError, ValueError, IndexError):
            return None  # it wasn't about an earlier talk after all
        if self.talk.doc and self.talk.doc.title.lower() == title.lower():
            return None  # that's what it's about now
        self.rest(now=True)
        with self.lock:
            talk = next((t for t in self.closing if t.file == path.name), None)
            if talk:
                self.closing.remove(talk)
                for t in talk.turns:
                    t.pop("old", None)
            else:
                try:
                    page = path.read_text(encoding="utf-8")
                except OSError:
                    return f"I can't open the page about {title}."
                talk = Talk(page=page, file=path.name)
                if m := re.match(r"\d{4}-\d\d-\d\d", path.name):
                    talk.started = datetime.strptime(m[0], "%Y-%m-%d").timestamp()
                if m := re.search(r"^_Started (\w+ \d+, \d{4} at \d\d:\d\d)", page, re.M):
                    talk.started = datetime.strptime(m[1], "%B %d, %Y at %H:%M").timestamp()
            talk.last = time.time()
            self.talk = talk
        self.save()
        self._show()
        return f"Okay, back to {title}. I have the page in front of me."


class EarlierTalks:
    """For the toolbox (toolbox.py says what each of these is for)."""

    def __init__(self, talks, show):
        """show() opens the page of the talk that's going on. True if it could."""
        self.talks, self.show = talks, show

    def command(self, text, now=None):
        if _SHOW.search(text) and len(text.split()) <= 10:
            return "Here it is." if self.show() else "I can't show it without the quick bar. It's conversation.md in my folder."
        return None

    def about(self, text):
        return bool(_CONTINUE.search(text)) and bool(self.talks.earlier())

    def context(self, text="", now=None):
        self.talks.listed = self.talks.earlier()
        listed = "\n".join(f"{i}. {title} (from {path.name[:10]}): {', '.join(heads[:6])}"
                           for i, (path, title, heads) in enumerate(self.talks.listed, 1))
        current = self.talks.talk.doc.title if self.talks.talk.doc else ""
        return (f"Earlier conversations, newest first:\n{listed}\n" + (f"The conversation now is about: {current}\n" if current else "") +
                "Call continue_conversation when the user wants to go on with one of these earlier conversations ('let's continue "
                "about the trip', 'back to where we left off'). Not when they go on with what the conversation is about now, and "
                "not when none of them fits.")

    @property
    def tools(self):
        return [Tool("continue_conversation", "Go on with an earlier conversation, from the list.", self.talks.go_on_with,
                     {"number": ("integer", "its number in the list", True)})]
