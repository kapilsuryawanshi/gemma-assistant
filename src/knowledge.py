"""Everything it has collected about your work, searched together: what was decided in meetings, the pages of your
conversations, what came up on which day, tasks, what others owe you, evidence, emails and files.

Each of those is kept by the feature it belongs to, and that stays so: nothing is copied. This file reads them as
short pieces of text that know where they come from and from which day they are, and finds the ones that a question
is about, by meaning and by words (see recall.py). They go along with the question, so one answer can put a decision
from a meeting next to what came up in a conversation, and the code says where it came from. No extra call to the
chat model is needed for that.

    Source       where pieces come from. A new kind of knowledge is one more Source in collected()
    Knowledge    finds the pieces for a question, and says which of them an answer used
    LookBack     lets the model choose this when a request could also be for another feature (see toolbox.py)

The vectors of the pieces are kept in knowledge.npz, with a fingerprint of each text instead of the text. New ones are
read at quiet moments, on the processor. Until then a piece is found by its words. Emails are only known by
who they're from, their subject and their day, and files by their name: that's all that is kept of them.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import hashlib
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime
from functools import cached_property
from math import log
from typing import Callable

import numpy as np

import document
from dates import MONTHS, WEEKDAYS
from ollama_client import Interrupted
from recall import BATCH, LEANS_BACK, QUESTION, words
from store import JsonStore, patiently, write_safely
from toolbox import Tool

LEAST = 0.45         # below this score, a piece isn't about the question
SURE = 0.55          # from here on, what it collected is about this for certain, so it's no question for the internet
MARGIN = 0.17        # the other pieces must come this close to the best one
WORD_BONUS = 0.3     # for a piece that has all the words of the question
IN_TIME = 0.08       # for a piece from the days that the question names
FOUND = 8            # pieces that fit the question itself
JOINED = 6           # ... and pieces that belong to those, such as the reason for a decision
BELONGS = 0.50       # how close these must be to what was found
SAME_NAME = 0.15     # what a name that they share counts for, such as the project's
FROM_ONE = 5         # at most so many from one meeting or conversation
FROM_ONE_MORE = 2    # ... and so many more of what belongs to it: what other sources say is worth more
MOST_CHARS = 2400    # of all pieces together: they share the context window with the conversation
LONGEST_PIECE = 300  # characters
MOST_FILES = 3000    # the files that changed last; the others are found by asking for a file
MOST_SOURCES = 4     # named under an answer
PAGE_CHARS = 1800    # of the page of a project (projectpages.py), when the question is about one. Then there are fewer loose pieces
WITH_PAGE = 1200     # characters of those
TRY_AGAIN = 600      # seconds, when the embedding model didn't answer while it was reading
ASK_AGAIN = 60       # and when it didn't in time for a question, which can be because the computer was busy


_DAYS = words(" ".join([*WEEKDAYS, *MONTHS]))


@dataclass(frozen=True)
class Piece:
    kind: str            # meeting, conversation, day, task, owed, evidence, email or file
    title: str           # the meeting, the conversation, the project
    text: str
    day: str = ""        # "2026-12-28": when it was said or decided, or last changed
    key: str = ""        # of an email, so that it can be opened
    group: str = ""      # what it's a part of: the pieces of one meeting belong together

    @cached_property
    def id(self):
        """Tells it from the others, without saying what it says."""
        return hashlib.sha1(f"{self.title}\n{self.text}".encode()).hexdigest()[:16]

    @cached_property
    def words(self):
        return words(f"{self.title} {self.text}")

    @cached_property
    def names(self):
        """Names and codes in it: words with a capital that don't start it, and all in its title that have one."""
        text = self.text.split(": ", 1)[-1]
        found = re.findall(r"(?<=[\w,;)] )[A-Z][\w-]+", text) + re.findall(r"\b[A-Z][\w-]+", self.title)
        return {w for name in found for w in words(name)} - _DAYS

    @property
    def to_embed(self):
        return f"title: {self.title or 'none'} | text: {self.text}"

    def when(self, today=None):
        try:
            d = date.fromisoformat(self.day[:10])
        except ValueError:
            return ""
        return f"{d:%B} {d.day}" + (f", {d.year}" if d.year != (today or date.today()).year else "")

    def source(self, today=None):
        """Where it comes from, as it's shown to you."""
        what = {"meeting": f"meeting \u201c{self.title}\u201d" if self.title else "a meeting", "conversation": f"conversation \u201c{self.title}\u201d",
                "day": f"conversation \u201c{self.title}\u201d" if self.title else "earlier conversations", "task": "your tasks", "owed": "what others owe you", "evidence": "your evidence",
                "email": f"email \u201c{self.title}\u201d", "file": f"file {self.title}", "note": "my notes about you"}.get(self.kind, self.title)
        return ", ".join(filter(None, [what, self.when(today) if self.kind not in ("task", "owed", "note") else ""]))

    def line(self, today=None):
        """The piece as the model gets it."""
        return f"- ({self.source(today)}) {self.text}"


@dataclass
class Source:
    name: str
    version: Callable    # version() is different when there may be something new
    pieces: Callable     # pieces() gives a list of Piece
    embed: bool = True   # by meaning too, or only by words
    seen: object = None
    known: list = None

    def read(self):
        now = self.version()
        if self.known is None or now != self.seen:
            self.known, self.seen = self.pieces(), now
        return self.known


def short(text, longest=LONGEST_PIECE):
    text = " ".join(str(text or "").split())
    return text if len(text) <= longest else text[:longest].rsplit(" ", 1)[0].rstrip(",;:-") + "\u2026"


def _flat(text):
    """To see whether two pieces say the same. (The activity log keeps only the start of a long point.)"""
    return re.sub(r"\W+", " ", text).strip().lower()[:200]


def _stamp(*paths):
    out = []
    for p in paths:
        try:
            s = p.stat()
            out.append((s.st_mtime_ns, s.st_size))
        except OSError:
            out.append(None)
    return out


# ================================================================ where it comes from

def collected(app):
    """The sources, for the assistant with all its features."""
    def of_file(name, feature, pieces):
        return [Source(name, lambda: _stamp(feature.path), lambda: pieces(feature))] if feature else []
    talks = app.convo
    return [
        *of_file("meetings", app.debriefs, from_meetings),
        Source("conversations", lambda: ([(t.id, t.name, t.kind, t.last, t.doc) for t in talks.all], _stamp(*sorted(talks.activity.folder.glob("*.json")))),
               lambda: from_talks(talks)),
        Source("journal", lambda: _stamp(app.home.journal), lambda: from_journal(app.home)),
        Source("tasks", lambda: _stamp(app.home.tasks_path), lambda: from_tasks(app.tasks)),
        *of_file("emails", app.emails, from_emails),
        *of_file("evidence", app.evidence, from_evidence),
        *([Source("files", lambda: _files_version(app.filing), lambda: from_files(app.filing), embed=False)] if app.filing else []),
    ]


def from_meetings(debriefs):
    out = []
    for d in debriefs._load()["debriefs"]:
        title, day, group = d["title"], (d["start"] or d["at"])[:10], f"meeting {d['id']}"
        said = [f"Decided: {x}" for x in d["decisions"]] + [f"Achieved: {x}" for x in d["done"]]
        said += [f"To do for you: {x}" for x in d["mine"]] + [f"{w['who']} promised {w['what']}" for w in d["theirs"]]
        out += [Piece("meeting", title, short(x), day, group=group) for x in said]
    return out


def from_talks(talks):
    """The pages as they are now, and from the activity log what isn't on a page any more: that's what was true before."""
    with talks.lock:
        of_day = {t.id for t in talks.all if t.kind}  # the conversation of a day has many subjects: only what's under one heading belongs together
        pages = [(t.id, t.name, t.last, document.points(t.doc)) for t in talks.all if t.doc]
    logged = []
    for path in sorted(talks.activity.folder.glob("????-??.json")):
        for day, entries in sorted(talks.activity._month(path.stem).load().items()):
            logged += [(day, e, ln) for e in entries for ln in e["lines"]]
    came_up = {}
    for day, _, ln in logged:
        came_up.setdefault(_flat(ln.rstrip("\u2026")), day)
    out, there = [], set()
    for id, name, last, points in pages:
        for heading, text in points:
            there.add(_flat(text))
            day = came_up.get(_flat(text)) or f"{datetime.fromtimestamp(last):%Y-%m-%d}"
            out.append(Piece("conversation", name, short(f"{heading}: {text}" if heading else text), day, group=f"talk {id}" + (f" / {heading}" if id in of_day else "")))
    return out + [Piece("day", e["name"], short(ln), day, group=f"talk {e['id']}" + (f" / {short(ln)}" if e["id"] in of_day else "")) for day, e, ln in logged if _flat(ln.rstrip("\u2026")) not in there]


def in_talk(piece, id):
    """Is this piece from the conversation with this id?"""
    return bool(id) and piece.group.split(" / ")[0] == f"talk {id}"


def from_journal(home):
    out = []
    for path in sorted(home.journal.glob("????-??-??.md")) if home.journal.is_dir() else ():
        out += [Piece("day", "", short(re.sub(r"^\d\d:\d\d ", "", ln)), path.stem, group=f"day {path.stem}") for ln in home.read_journal(date.fromisoformat(path.stem))]
    return out


def from_tasks(tasks):
    out = []
    for t in tasks.store.load():
        facts = [f"project {t['project']}" if t["project"] else "", {"todo": "still to do", "done": f"done on {t['done_on']}" if t["done_on"] else "done"}.get(t["status"], t["status"].replace("_", " ")),
                 f"due {t['due']}" if t["due"] and t["status"] != "done" else "", f"from {t['meeting']}" if t.get("meeting") else ""]
        out.append(Piece("task", t["project"] or "", short(f"Task: {t['title']} ({', '.join(filter(None, facts))})"), t["done_on"] or t["created"] or "",
                         t.get("email") or "", f"meeting {t['debrief']}" if t.get("debrief") else ""))
    return out


def from_emails(emails):
    data = emails._load()
    out = [Piece("owed", "", short(f"{w['who']} still owes you {w['what']}, asked on {w['at'][:10]}, due {w['by']}"), w["at"][:10], w["key"]) for w in data["waiting"]]
    out += [Piece("email", "", short(f"{w['who']} answered about {w['what']}"), str(w.get("on") or w["at"])[:10], w["key"]) for w in data["answered"]]
    return out + [Piece("email", m["subject"], f"Email {'from' if m['box'] == 'in' else 'you sent to'} {m['who']} about {m['subject']}", m["at"][:10], key,
                        f"mail {m['conversation']}" if m["conversation"] else "") for key, m in data["mails"].items() if not m.get("bulk")]


def from_evidence(evidence):
    return [Piece("evidence", "", short(e["what"] + (f". Result: {e['result']}" if e["result"] else "")), e["date"]) for e in evidence.all()]


def _index(filing):
    return filing.folder.index if filing.folder else None


def _files_version(filing):
    return (str(filing.folders), index.version) if (index := _index(filing)) else str(filing.folders)


def from_files(filing):
    """Only the names, of the files that changed last."""
    files = [e for e in (_index(filing).entries(wait=False) if _index(filing) else ()) if not e.is_folder]
    files.sort(key=lambda e: -e.changed)
    return [Piece("file", e.name, f"File in {e.folder or 'your folder'}, last changed then", f"{datetime.fromtimestamp(e.changed):%Y-%m-%d}") for e in files[:MOST_FILES]]


# ================================================================ finding what a question is about

class Found:
    """The pieces for one question, the oldest first."""

    def __init__(self, question, pieces, score, today=None, page=()):
        """page: the lines of the project's page, as pieces."""
        self.question, self.pieces, self.score, self.today, self.page = question, pieces, score, today, list(page)
        self.wanted = not (pieces or page)   # you asked for what was collected, and not only for something that it's about

    @property
    def sure(self):
        return bool(self.pieces or self.page) and self.score >= SURE

    def block(self):
        """For the model, with the question."""
        def lines(pieces):
            return "\n".join(p.line(self.today).replace("[", "(").replace("]", ")") for p in pieces)
        page = f"What is known about the project {self.page[0].group}, kept up to date:\n{lines(self.page)}" if self.page else ""
        return "\n".join(filter(None, [page, "What was collected about the user's work that may be about this, oldest first (where it's from is in front):\n"
                                       + lines(self.pieces) if self.pieces else ""]))

    def used(self, answer):
        """The pieces that the answer took something from: those that have the words in it that weren't in the question. A piece
        that only has what a better one has already isn't named."""
        new, out = words(answer) - words(self.question), []
        left = [*self.pieces, *self.page]

        def adds(p):
            own = p.words & new
            return len(own) + sum(any(c.isdigit() for c in w) for w in own), len(own) / max(len(p.words), 1)
        while left:
            best = max(left, key=adds)
            if adds(best)[0] < 2:
                break
            out.append(best)
            new -= best.words
            left.remove(best)
        return out

    def sources(self, answer, link=None):
        """What goes under the answer, only to look at. link(piece) gives a link for an email. '' when it used none."""
        lines = []
        for p in self.used(answer):
            line = link and p.key and link(p) or p.source(self.today)
            line = re.sub(rf"(?<=\d), {(self.today or date.today()).year}\b", "", line)   # (a project's page has the year with each day)
            if line not in lines:
                lines.append(line)
        return "Sources:\n" + "\n".join(f"- {ln[:1].upper() + ln[1:]}" for ln in lines[:MOST_SOURCES]) if lines else ""


# how a question can begin: that says nothing about what to look for
_ASKING = re.compile(r"^\W*(?:(?:can|could|would|will) you |please )*(?:remind|tell) me (?:again\b\s*)?(?:please\b\s*)?(?:about )?[,:]?\s*(?=\w+\W+\w)", re.I)


class Knowledge:
    def __init__(self, folder, sources, search, note=print, days=lambda text: None, going_on=lambda: ""):
        """folder: where knowledge.npz goes. sources: a list of Source. search: recall.NoteSearch, which has the embedding model
        and knows whether it can be used. days(text): the first and last day that a question names, or None. going_on(): the id
        of the conversation that's going on. Its page goes along by itself."""
        self.path, self.sources, self.search, self.note, self.days, self.going_on = folder / "knowledge.npz", sources, search, note, days, going_on
        self.hidden = JsonStore(folder / "knowledge-forgotten.json", note=note, kind=list)
        self.lock = threading.RLock()
        self.vectors = self._load()
        self.again = 0.0       # when to try the embedding model again
        self.trouble = {}      # what went wrong with a source, so that it's said once
        self.page_about = lambda question, pieces: []   # the page of the project that a question is about (see projectpages.py)
        self.last = None       # (the question, what came before it, what was found)

    # ---------------------------------------------------------- the pieces
    def _read(self):
        """[(piece, by meaning too?)], without what you had it forget. A source that can't be read is left out for now."""
        out, seen = [], set(self._hidden())
        for s in self.sources:
            try:
                some = s.read()
                self.trouble.pop(s.name, None)
            except Exception as e:
                some = s.known or []
                if self.trouble.get(s.name) != str(e):
                    self.trouble[s.name] = str(e)
                    self.note(f"[knowledge] {s.name}: {type(e).__name__}: {e}")
            for p in some:
                if p.id not in seen:
                    seen.add(p.id)
                    out.append((p, s.embed))
        return out

    def _hidden(self):
        return [id for batch in self.hidden.load() for id in batch["pieces"]]

    # ---------------------------------------------------------- the vectors
    def _load(self):
        try:
            with patiently(lambda: np.load(self.path, allow_pickle=False)) as data:
                if str(data["model"]) == self.search.model:
                    return dict(zip(data["ids"].tolist(), data["vectors"]))
        except FileNotFoundError:
            pass
        except Exception as e:  # it's made again from the texts
            self.note(f"[knowledge] {self.path.name} is made again ({type(e).__name__}: {e})")
        return {}

    def _save(self):
        import io
        ids = list(self.vectors)
        data = io.BytesIO()
        np.savez(data, model=self.search.model, ids=np.array(ids, dtype=str), vectors=np.stack([self.vectors[i] for i in ids]) if ids else np.zeros((0, 1)))
        write_safely(self.path, data.getvalue())

    def _unread(self):
        return [p for p, embed in self._read() if embed and p.id not in self.vectors]

    def due(self):
        """Is there something that can't be found by its meaning yet?"""
        return self.search.ready and time.time() >= self.again and bool(self._unread())

    def prepare(self, cancel=None):
        """Reads what's new, at a quiet moment. cancel: set when you start talking. What was read by then is kept."""
        there = {p.id for p, embed in self._read() if embed}
        new, read = self._unread(), 0
        try:
            for i in range(0, len(new), BATCH):
                if cancel is not None and cancel.is_set():
                    raise Interrupted()
                some = new[i:i + BATCH]
                vectors = self.search._embed([p.to_embed for p in some], timeout=120).astype(np.float16)
                with self.lock:
                    self.vectors.update(zip((p.id for p in some), vectors))
                read += len(some)
        except Interrupted:
            raise
        except Exception as e:
            self.again = time.time() + TRY_AGAIN
            self.note(f"[knowledge] only by words for now: {type(e).__name__}: {e}")
        finally:
            if read:
                with self.lock:
                    self.vectors = {i: v for i, v in self.vectors.items() if i in there}
                    self._save()
                self.note(f"[knowledge] read {read} new pieces")
        return read

    # ---------------------------------------------------------- finding
    def find(self, said, before=""):
        """The pieces that what you said is about, as Found, or None. before: what you said just before it."""
        if self.last and self.last[:2] == (said, before):
            return self.last[2]
        found = self._find(said, before) if len(words(said)) else None
        self.last = said, before, found
        return found

    def _find(self, said, before):
        now = self.going_on()
        read = [(p, e) for p, e in self._read() if not in_talk(p, now)]
        if not read:
            return None
        pieces = [p for p, _ in read]
        said = _ASKING.sub("", said)
        questions = [said[:1500]]
        if before and LEANS_BACK.search(said):
            questions.append(before[-500:] + " " + said[:1500])
        meaning, matrix, there = np.zeros(len(pieces)), None, None
        if self.search.ready and time.time() >= self.again:
            with self.lock:
                there = np.array([p.id in self.vectors for p in pieces])
                if there.any():
                    matrix = np.stack([self.vectors[p.id] for p, t in zip(pieces, there) if t]).astype(np.float32)
            if matrix is not None:
                try:
                    with self.search.keeping_chat_model():
                        asked = self.search._embed([QUESTION + q for q in questions], timeout=5)
                    meaning[there] = (matrix @ asked.T).max(axis=1)
                except Exception as e:
                    self.again, matrix = time.time() + ASK_AGAIN, None
                    self.note(f"[knowledge] only by words for now: {type(e).__name__}: {e}")
        covered = self._covered(pieces, words(questions[-1] if len(questions) > 1 else said))
        # what has no vector is judged by its words alone: a file by its name, or anything until it has been read
        by_words = np.ones(len(pieces), dtype=bool) if matrix is None else ~there
        scores = np.where(by_words, covered * (1 if matrix is None else 0.75), meaning + WORD_BONUS * covered)
        if days := self.days(said):
            first, last = (d.isoformat() for d in days)
            scores = scores + IN_TIME * np.array([first <= p.day <= last for p in pieces]) * (scores > 0.2)
        best = float(scores.max())
        if best < LEAST:
            page = self._page(said, [])
            return Found(said, [], SURE, page=page) if page else None
        picked, per_group = [], {}
        for i in np.argsort(-scores):
            if len(picked) == FOUND or scores[i] < max(LEAST, best - MARGIN):
                break
            if self._room_in(per_group, pieces[i], FROM_ONE):
                picked.append(int(i))
        if matrix is not None:
            picked += self._belonging(pieces, picked, matrix, there, asked[0])
        page = self._page(said, [pieces[i] for i in picked])
        return Found(said, self._fitting(pieces, picked, WITH_PAGE if page else MOST_CHARS), best, page=page)

    def near(self, pieces, others, least):
        """Which of the others are close in meaning to one of the pieces, as far as they have been read."""
        with self.lock:
            rows = [[(p, self.vectors[p.id]) for p in some if p.id in self.vectors] for some in (pieces, others)]
        if not all(rows):
            return []
        these, those = (np.stack([v for _, v in some]).astype(np.float32) for some in rows)
        return [p for (p, _), close in zip(rows[1], (those @ these.T).max(axis=1) >= least) if close]

    def _page(self, said, pieces):
        """The lines of a project's page that go along: what it says about the question first, and then the newest."""
        try:
            page = self.page_about(said, pieces)
        except Exception as e:
            self.note(f"[knowledge] project page: {type(e).__name__}: {e}")
            return []
        asked, room, picked = words(said), PAGE_CHARS, set()
        order = sorted(range(1, len(page)), key=lambda i: (-len(asked & page[i].words), -i))
        for i in [0, *order] if page else ():
            size = len(page[i].line()) + 1
            if size <= room:
                picked.add(i)
                room -= size
        return [page[i] for i in sorted(picked)]

    @staticmethod
    def _covered(pieces, asked):
        """0 to 1 for each piece: how much of what's asked it has, where a rare word counts most."""
        count = {w: sum(w in p.words for p in pieces) for w in asked}
        weight = {w: log(1 + len(pieces) / (1 + n)) for w, n in count.items()}
        whole = sum(weight.values()) or 1
        return np.array([sum(weight[w] for w in asked & p.words) / whole for p in pieces])

    @staticmethod
    def _room_in(per_group, piece, most):
        group = piece.group or piece.id
        per_group[group] = per_group.get(group, 0) + 1
        return per_group[group] <= most

    def _belonging(self, pieces, picked, matrix, there, asked):
        """Pieces that don't look like the question, but belong to the best ones: what was found says what else to look for.
        'Why was it postponed?' finds the decision, and that finds the delivery that was late."""
        row = dict(zip(np.flatnonzero(there).tolist(), range(len(matrix))))
        best = [row[i] for i in picked[:3] if i in row]
        if not best:
            return []
        towards = matrix[best].mean(axis=0) + asked
        which = np.flatnonzero(there)
        names = set().union(*(pieces[i].names for i in picked[:3]))
        near = matrix @ (towards / np.linalg.norm(towards)) + SAME_NAME * np.array([bool(names & pieces[i].words) for i in which])
        out, per_group = [], {}
        for r in np.argsort(-near):
            i = int(which[r])
            if len(out) == JOINED or near[r] < BELONGS:
                break
            if i not in picked and self._room_in(per_group, pieces[i], FROM_ONE_MORE):
                out.append(i)
        return out

    @staticmethod
    def _fitting(pieces, picked, room=MOST_CHARS):
        """As many as may go along, the best first, and then in order of time."""
        out = []
        for i in picked:
            size = len(pieces[i].line()) + 1
            if size <= room:
                out.append(pieces[i])
                room -= size
        return sorted(out, key=lambda p: p.day)

    # ---------------------------------------------------------- forgetting
    def forget(self, about, phrase):
        """What you had it forget doesn't come back from here either, also where the feature itself keeps it, such as on
        the page of an older conversation. about(text): is it about that? (That's slow, so only the likely ones are asked.)"""
        asked = words(phrase)
        likely = [p for p, _ in self._read() if asked & p.words]
        if found := self._find(phrase, ""):
            likely += [p for p in found.pieces if p not in likely]
        gone = [p.id for p in likely if about(p.text)]
        with self.hidden.lock:
            self.hidden.save([*self.hidden.load(), {"of": self._name(phrase), "pieces": gone}])
        with self.lock:
            for id in gone:
                self.vectors.pop(id, None)
        self.last = None

    def unforget(self, phrase):
        """Takes back the last forget() of this."""
        with self.hidden.lock:
            batches = self.hidden.load()
            for i in reversed(range(len(batches))):
                if batches[i]["of"] == self._name(phrase):
                    self.hidden.save(batches[:i] + batches[i + 1:])
                    break
        self.last = None

    @staticmethod
    def _name(phrase):
        """What was forgotten isn't written down here."""
        return hashlib.sha1(phrase.strip().lower().encode()).hexdigest()[:16]


# ================================================================ asking for it

class LookBack:
    """For the toolbox (toolbox.py says what each of these is for). What was found about a question goes along by itself, so
    this does nothing but choose: when a request could also be for the tasks or the emails, say, the model picks."""

    def __init__(self):
        self.wanted = False   # what was said last asks for what was collected

    sounds_like = ("why did we postpone that?", "why did we choose this one?", "what's the background of this project?", "bring me up to speed on the project",
                   "where does the project stand?", "what do we know about the vendor?", "how did we end up with that?", "what happened with the migration?",
                   "what's holding this up?", "why is that taking so long?")

    def about(self, text):
        return False   # (by its words: they could be about anything)

    def command(self, text, now=None):
        self.wanted = False
        return None

    def context(self, text="", now=None):
        return ("Everything the user's past work left behind is collected: decisions, conversations, tasks, emails and evidence. Call look_back when they ask "
                "why or how something came about, why it's late or stuck, what is known about a project, a person at work or a supplier, or where a project stands. For one list, such "
                "as only their tasks or only their emails, call the function for that.")

    @property
    def tools(self):
        return [Tool("look_back", "Answer a question about the user's past work, projects and decisions from everything that was collected about it.", self.look, {})]

    def look(self):
        self.wanted = True
        return None
