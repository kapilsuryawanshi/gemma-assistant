"""A page for each project that keeps coming up: where it stands, what was decided and why, and who does what.

The search in knowledge.py finds loose pieces, and a small model is weak at putting many of those together while you wait
for an answer. So that is done beforehand, at quiet moments: the model gets the page with a number for each line and a few
new pieces, and says what to add and which lines don't hold any more, as with the page of a conversation (document.py). The
code does the changing, and guards what a small model gets wrong:

    - a line is never written again: when it could do that, it mixed up old and new plans. One that doesn't hold any more
      gets the day on which it was replaced behind it, so the page also shows how things came about
    - a line with a number or a name that isn't in its pieces isn't taken
    - a decision that the model left out is put on the page as it was written down, and so is the main thing from a
      conversation about it
    - the code writes behind each line where it comes from
    - what's open comes from your tasks and from what others owe you, without the model

    Assistant/projects/<name>.md   the pages, yours to change. A page that you delete isn't made again
    Assistant/projects.json        which pieces are on a page already (only their fingerprints)

A project is one that your tasks or reports/projects.md name, or a name that keeps coming up and that the model says is a
project. Nothing in here needs the microphone, the voice or assistant.py.
"""

import re
import time
from datetime import date, datetime, timedelta

from dates import MONTHS, WEEKDAYS
from knowledge import Piece, in_talk, short
from ollama_client import Interrupted
from phrases import content_words
from recall import words
from skillbook import BOOK
from store import JsonStore, write_safely
from workfacts import NOT_WORK, is_in

SKILL = "project-page"
MOST_PAGES = 12        # projects with a page, the ones with the newest pieces
ACTIVE = 60            # days: a project that nothing came up about since then isn't updated
LEAST_PIECES = 4       # before a project of yours gets a page ...
LEAST_DAYS = 2         # ... from at least so many days
OFTEN = 6              # and for a name that the model has to judge first
OFTEN_DAYS = 3
LEADS_TO = 0.55        # a conversation this close in meaning to a decision of the project belongs to it, also without its name ...
BEFORE = 45            # ... when it was at most so many days before
AT_ONCE = 10           # new pieces in one call
AGAIN = 3600           # seconds before a page that was up to date is looked at again
LONGEST_LINE = 260
MOST_LINES = {"decision": 14, "reason": 14, "person": 8}   # the oldest go first. The pieces they came from can still be found
MOST_REASONS = 2       # lines from a conversation that the model left out
MOST_OPEN = 8
HEADINGS = {"decision": "Decisions", "reason": "What happened, and why", "person": "People"}
OPEN = "Open"
READS = ("meeting", "conversation", "day", "email", "evidence")   # tasks and what's owed change too often: see open_points()

_FROM = re.compile(r"\s*_\((?P<source>[^_]*)\)_\s*$")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")
_MEASURES = words("decided first last next new old one two three four five six seven eight nine ten day week month quarter year hour percent euro") | words(" ".join([*WEEKDAYS, *MONTHS]))
_REPLACED = re.compile(r"\(replaced [^()]*\)$")
_NAME = re.compile(r"(?<=[\w,;)] )[A-Z][\w-]+")


def _source(piece):
    """Where it's from, with the year: a page is read for longer than an answer."""
    return piece.source(date.min).replace("_", " ")


class Page:
    """A page as it's in the file. lines: {section: [(text, where it's from)]}"""

    def __init__(self, name, stands="", lines=None):
        self.name, self.stands = name, stands
        self.lines = {k: list((lines or {}).get(k, ())) for k in HEADINGS}

    @classmethod
    def parse(cls, name, text):
        """Also when you changed it: a heading that isn't known counts as what happened."""
        page, section, stands = cls(name), None, []
        kinds = {h.lower(): k for k, h in HEADINGS.items()}
        for raw in text.splitlines():
            ln = raw.strip()
            if ln.startswith("##"):
                heading = ln.strip("# ").lower()
                section = OPEN if heading == OPEN.lower() else kinds.get(heading, "reason")
            elif not ln or ln.startswith("#") or re.fullmatch(r"_[^_]*_", ln):
                continue
            elif section is None:
                stands.append(ln)
            elif section != OPEN:
                ln = re.sub(r"^[-*\u2022]\s+", "", ln)
                m = _FROM.search(ln)
                page.lines[section].append((_FROM.sub("", ln), m["source"] if m else ""))
        page.stands = " ".join(stands)
        return page

    def __bool__(self):
        return any(self.lines.values())

    def numbered(self):
        """(the text for the model, [(section, index)] by number)"""
        out, places = [f"Where it stands: {self.stands}"] if self.stands else [], []
        for kind, some in self.lines.items():
            if some:
                out.append(f"## {HEADINGS[kind]}")
            for i, (text, _) in enumerate(some):
                places.append((kind, i))
                out.append(f"[{len(places)}] {text}")
        return "\n".join(out) or "(empty)", places

    def markdown(self, open_points=(), today=None):
        today = today or date.today()
        parts = [f"# {self.name}", f"_Kept up to date from your meetings, conversations and emails. You can change it. Last updated {today:%B} {today.day}, {today.year}._"]
        parts += [self.stands] if self.stands else []
        parts += [f"## {HEADINGS[k]}\n\n" + "\n".join(f"- {t}" + (f" _({source})_" if source else "") for t, source in some) for k, some in self.lines.items() if some]
        parts += [f"## {OPEN}\n\n" + "\n".join(f"- {t}" for t in open_points)] if open_points else []
        return "\n\n".join(parts) + "\n"


def _plain(text):
    """One line without what would break the page."""
    text = re.sub(r"[_*#\[\]]+", " ", str(text or ""))
    text = re.sub(r"\s*\((?:meeting|conversation|email|your evidence)\b[^()]*\)|^\s*where it stands:\s*", "", text, flags=re.I)  # (the code says that)
    return short(text, LONGEST_LINE)


def _loose(text):
    """What it's about: its words, where 'go-live' is the same as 'go live', and without how long or how many."""
    return {w for w in words(text.replace("-", " ")) if not w[0].isdigit()} - _MEASURES


def made_up(text, known):
    """Is there a number or a name in it that what it's made from doesn't have?"""
    low, there, numbers = known.lower(), words(known), set(_NUMBER.findall(known))
    return any(n not in numbers for n in _NUMBER.findall(text)) or any(n.lower() not in low and not words(n) <= there for n in _NAME.findall(text))


class ProjectPages:
    def __init__(self, folder, pieces, tasks, owed, projects, user, note=print, going_on=lambda: "", near=lambda pieces, others, least: []):
        """pieces(): everything that was collected (knowledge.Piece). tasks: tasks.Tasks. owed(): what others owe you, as in
        emails.json. projects: workfacts.Projects. user(): your name. going_on(): the id of the conversation that's going on,
        which isn't used until it's over. near: Knowledge.near."""
        self.folder, self.pieces, self.tasks, self.owed, self.projects = folder / "projects", pieces, tasks, owed, projects
        self.user, self.note, self.going_on, self.near = user, note, going_on, near
        self.store = JsonStore(folder / "projects.json", note=note, kind=dict)

    # ---------------------------------------------------------- which projects
    def _state(self):
        return {"pages": {}, "kinds": {}, **self.store.load()}

    def _named(self):
        """The projects that you named yourself, with the words that belong to them."""
        out = {p["name"].lower(): (p["name"], p["words"]) for p in self.projects.all()}
        for t in self.tasks.store.load():
            if t["project"]:
                out.setdefault(t["project"].lower(), (t["project"], []))
        out.pop(NOT_WORK.lower(), None)
        return out

    def _all(self, state):
        """{name: its words}: yours, and the names that turned out to be projects."""
        named = self._named()
        out = {name: also for name, also in named.values()}
        for name, kind in state["kinds"].items():
            if kind == "project" and name.lower() not in named:
                out[name] = []
        return out

    @staticmethod
    def _about(name, also, pieces):
        """The pieces of one project: with its name in it or in their title, or with something that belongs to it."""
        wanted = [w for w in map(words, (name, *also)) if w]
        return [p for p in pieces if any(w <= p.words for w in wanted)]

    def _with_reasons(self, mine, pieces):
        """The pieces of a project, and the conversations that led to its decisions: 'which sign-in service?' doesn't
        name the project that it was for."""
        decided = [p for p in mine if p.text.startswith("Decided: ") and p.day]
        there = {p.id for p in mine}
        talks = [p for p in pieces if p.kind in ("conversation", "day") and p.group and p.id not in there]
        groups = set()
        for d in decided:
            first = (date.fromisoformat(d.day[:10]) - timedelta(days=BEFORE)).isoformat()
            groups.update(p.group for p in self.near([d], [p for p in talks if first <= p.day <= d.day], LEADS_TO))
        return sorted([*mine, *(p for p in talks if p.group in groups)], key=lambda p: p.day) if groups else mine

    def _readable(self):
        now = self.going_on()
        return sorted((p for p in self.pieces() if p.kind in READS and not p.text.startswith("To do for you: ") and not in_talk(p, now)), key=lambda p: p.day)

    @staticmethod
    def _enough(pieces, least, days, today):
        there = {p.day[:10] for p in pieces if p.day}
        return len(pieces) >= least and len(there) >= days and max(there) >= (today - timedelta(days=ACTIVE)).isoformat()

    def _unknown_name(self, state, pieces, today):
        """(a name that keeps coming up, its pieces) that the model hasn't judged yet, or None."""
        known = [*self._all(state), *state["kinds"], self.user()]
        taken = set().union(*(words(n) for n in known if n))
        count = {}
        for p in pieces:
            for w in p.names - taken:
                count.setdefault(w, []).append(p)
        for w, some in sorted(count.items(), key=lambda x: (-len(x[1]), x[0])):
            if len(some) >= OFTEN and self._enough(some, OFTEN, OFTEN_DAYS, today) and len({p.group or p.id for p in some}) >= OFTEN_DAYS:
                spelled = [n for p in some for n in re.findall(r"\b[A-Z][\w-]+", f"{p.title} {p.text}") if words(n) == {w}]
                if spelled:
                    return max(set(spelled), key=spelled.count), some
        return None

    # ---------------------------------------------------------- what there is to do
    def _next(self, today=None):
        """What to do now: ("page", name, its new pieces) or ("judge", name, its pieces), or None."""
        today, state, pieces = today or date.today(), self._state(), self._readable()
        waiting = []
        for name, also in self._all(state).items():
            page = state["pages"].get(name, {})
            if page.get("off") or page and not page.get("behind") and time.time() < page["at"] + AGAIN:
                continue
            mine = self._about(name, also, pieces)
            if page and page["read"] and not self._path(name).exists():
                self._change(name, off=True)   # you deleted it
                continue
            mine = self._with_reasons(mine, pieces)
            new = [p for p in mine if p.id not in set(page.get("read", ()))]
            if new and self._enough(mine, LEAST_PIECES, LEAST_DAYS, today):
                waiting.append((mine[-1].day, name, new))
        waiting.sort(key=lambda x: x[0], reverse=True)
        there = {n for n, p in state["pages"].items() if p.get("read") and not p.get("off")}
        for _, name, new in waiting:
            if name in there or len(there) < MOST_PAGES:
                return "page", name, new
        if found := self._unknown_name(state, pieces, today):
            return ("judge", *found)
        return None

    def due(self):
        return self._next() is not None

    def work(self, ask):
        """One call to the model: about a name, or for a page. ask(prompt, schema) returns parsed JSON."""
        todo = self._next()
        if todo is None:
            return
        what, name, pieces = todo
        if what == "judge":
            self._judge(ask, name, pieces)
        else:
            self._update(ask, name, pieces)

    def _judge(self, ask, name, pieces):
        examples = "\n".join(p.line() for p in pieces[-6:])
        kinds = ["project", "person", "tool", "other"]
        out = ask(BOOK.fill(SKILL, "kind.md", name=name, user=self.user() or "the user", examples=examples),
                  {"type": "object", "required": ["kind"], "properties": {"kind": {"type": "string", "enum": kinds}}})
        kind = out.get("kind") if out.get("kind") in kinds else "other"
        with self.store.lock:
            state = self._state()
            state["kinds"][name] = kind
            self.store.save(state)
        self.note(f"[projects] a name that keeps coming up is {'a project' if kind == 'project' else 'no project'}")

    def _change(self, name, **new):
        with self.store.lock:
            state = self._state()
            page = state["pages"].setdefault(name, {"read": [], "at": 0})
            page.update(new)
            self.store.save(state)

    # ---------------------------------------------------------- the pages
    def _path(self, name):
        return self.folder / (re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name).strip(" .")[:80] + ".md")

    def page(self, name):
        try:
            return Page.parse(name, self._path(name).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return Page(name)

    def all(self):
        """[(name, page, its file, the day it was last changed)] of the projects that have one, the newest first."""
        out = []
        for name, state in self._state()["pages"].items():
            path = self._path(name)
            if state.get("off") or not path.exists():
                continue
            if page := self.page(name):
                out.append((name, page, path, datetime.fromtimestamp(path.stat().st_mtime).date()))
        return sorted(out, key=lambda x: x[3], reverse=True)

    def open_points(self, name):
        """What's still to do for it, from your tasks and from what others owe you, as they are now."""
        also = self._all(self._state()).get(name, [])
        mine = [t for t in self.tasks.store.load() if t["status"] != "done" and ((t["project"] or "").lower() == name.lower() or not t["project"] and any(is_in(w, t["title"]) for w in (name, *also)))]
        mine.sort(key=lambda t: t["due"] or "9999")
        out = [t["title"] + (f" ({', '.join(facts)})" if (facts := [f for f in (t["status"].replace("_", " ") if t["status"] != "todo" else "", f"due {t['due']}" if t["due"] else "") if f]) else "") for t in mine]
        out += [f"{w['who']} still owes you {w['what']} (due {w['by']})" for w in self.owed() if any(is_in(x, f"{w['what']} {w.get('source') or ''}") for x in (name, *also))]
        return out[:MOST_OPEN]

    def _update(self, ask, name, new):
        """Works the oldest new pieces into the page."""
        some, page = new[:AT_ONCE], self.page(name)
        text, places = page.numbered()
        first = len(places) + 1    # the pieces go on counting where the lines stop, so that each number means one thing
        numbers = list(range(first, first + len(some)))
        which = {"type": "array", "items": {"type": "integer", "enum": numbers}, "maxItems": 4}
        schema = {"type": "object", "required": ["new", "replaced", "stands"], "properties": {
            "new": {"type": "array", "maxItems": 8, "items": {"type": "object", "required": ["section", "text", "from"], "properties": {
                "section": {"type": "string", "enum": list(HEADINGS)}, "text": {"type": "string"}, "from": which}}},
            "replaced": {"type": "array", "maxItems": 4, "items": {"type": "object", "required": ["old", "by"], "properties": {
                "old": {"type": "integer", "enum": [*range(1, first), *numbers]}, "by": {"type": "integer", "enum": numbers}}}},
            "stands": {"type": "string"}}}
        pieces = "\n".join(f"[{i}] {p.line()[2:]}" for i, p in zip(numbers, some))
        out = ask(BOOK.fill(SKILL, "update.md", name=name, user=self.user() or "the user", page=text, pieces=pieces), schema)
        page = self.worked_in(page, places, some, out)
        if self._path(name).exists() and self.page(name).numbered()[0] != text:
            raise Interrupted()   # you changed it meanwhile: again, with your version
        with self.store.lock:
            state = self._state()
            if state["pages"].get(name, {}).get("off"):
                return            # you had it forgotten meanwhile
            read = {*state["pages"].get(name, {}).get("read", ()), *(p.id for p in some)}
            self.folder.mkdir(parents=True, exist_ok=True)
            write_safely(self._path(name), page.markdown(self.open_points(name)))
            there = {p.id for p in self.pieces()}
            state["pages"][name] = {"read": sorted(read & there), "at": time.time(), "behind": len(new) > len(some)}
            self.store.save(state)
        self.note(f"[projects] worked {len(some)} pieces into a page")

    @staticmethod
    def worked_in(page, places, some, out):
        """A new page, with what the model said, as far as that's right."""
        done = Page(page.name, page.stands, page.lines)
        by_number = dict(enumerate(some, len(places) + 1))
        known = f"{page.name}\n{page.numbered()[0]}\n" + "\n".join(p.line() for p in some)
        covered = {}     # {the id of a piece: the lines that come from only that one}
        for e in out.get("new") or ():
            kind, text = e.get("section"), _plain(e.get("text"))
            from_ = [by_number[i] for i in dict.fromkeys(e.get("from") or ()) if i in by_number]
            if kind not in HEADINGS or not text or not from_ or made_up(text, known) or _there(text, done):
                continue
            if kind == "decision" and not any(p.text.startswith("Decided: ") for p in from_):
                kind = "reason"     # an option or a wish: decided is what you said was decided
            done.lines[kind].append((text, "; ".join(dict.fromkeys(_source(p) for p in sorted(from_, key=lambda p: p.day)))))
            for p in from_:
                covered.setdefault(p.id, []).extend([(kind, len(done.lines[kind]) - 1)] if len(from_) == 1 else [])
        for p in some:  # what was decided can't get lost
            if p.text.startswith("Decided: ") and p.id not in covered and not _there(p.text[9:], done):
                done.lines["decision"].append((_plain(p.text[9:10].upper() + p.text[10:]), _source(p)))
                covered[p.id] = [("decision", len(done.lines["decision"]) - 1)]
        decided = set().union(*(_loose(t) for t, _ in done.lines["decision"]))
        talks = {}
        for p in some:
            if p.kind == "conversation" and p.group:
                talks.setdefault(p.group, []).append(p)
        for talk in talks.values():  # nor what a conversation said about it, when the model took nothing from that
            if any(p.id in covered for p in talk):
                continue
            for p in sorted(talk, key=lambda p: -len(_loose(p.text) & decided))[:MOST_REASONS]:
                if _loose(p.text) & decided and not _there(p.text, done):
                    done.lines["reason"].append((_plain(p.text), _source(p)))
        for e in out.get("replaced") or ():
            old, by = e.get("old"), by_number.get(e.get("by"))
            if by is None or old == e.get("by") or old in by_number and by_number[old].day > by.day:
                continue
            for kind, i in [places[old - 1]] if isinstance(old, int) and 0 < old <= len(places) else covered.get(by_number[old].id, ()) if old in by_number else ():
                text, source = done.lines[kind][i]
                if _loose(text) & _loose(by.text) - _loose(page.name) and not _REPLACED.search(text) and by.when(date.min):  # (or it's about something else)
                    done.lines[kind][i] = (f"{text.rstrip('.')} (replaced {by.when(date.min)})", source)
        for kind, most in MOST_LINES.items():
            done.lines[kind] = done.lines[kind][-most:]
        stands = _plain(out.get("stands"))
        done.stands = stands if stands and not made_up(stands, known) else page.stands
        return done

    # ---------------------------------------------------------- for a question
    def about(self, question, pieces):
        """The page that a question is about, as pieces, or []. pieces: what was found for it."""
        pages = {name: page for name, page, *_ in self.all()}
        if not pages:
            return []
        every = self._all(self._state())
        named = [n for n in pages if any(is_in(w, question) for w in (n, *every.get(n, ())))]
        if len(named) != 1:  # most of what was found is about one project
            count = {n: len(self._about(n, every.get(n, ()), pieces)) for n in pages}
            best = max(count, key=count.get)
            if named or count[best] <= len(pieces) / 2:
                return []
            named = [best]
        name = named[0]
        page = pages[name]
        out = [Piece("page", f"page \u201c{name}\u201d", f"Where {name} stands: {page.stands}", group=name)] if page.stands else []
        out += [Piece("page", source or f"page \u201c{name}\u201d", text, group=name) for some in page.lines.values() for text, source in some]
        return out + [Piece("page", "your tasks" if "still owes you" not in t else "what others owe you", f"Open: {t}", group=name) for t in self.open_points(name)]

    # ---------------------------------------------------------- forgetting
    def forget(self, about, phrase):
        """Takes out the lines about it, and the whole page when that's what the phrase names."""
        for name, page, path, _ in self.all():
            if words(phrase) and words(phrase) - {"project"} == words(name) - {"project"}:
                path.unlink(missing_ok=True)
                self._change(name, off=True, read=[])
                continue
            kept = Page(name, "" if page.stands and about(page.stands) else page.stands, {k: [x for x in some if not about(x[0])] for k, some in page.lines.items()})
            if (kept.stands, kept.lines) != (page.stands, page.lines):
                write_safely(path, kept.markdown(self.open_points(name)))
        there = {p.id for p in self.pieces()}   # without what was forgotten, so that it's new when it comes back
        with self.store.lock:
            state = self._state()
            for page in state["pages"].values():
                page["read"] = [i for i in page["read"] if i in there]
            self.store.save(state)

    def unforget(self, phrase):
        """What comes back is worked in again at the next quiet moment, because its pieces are new again."""
        with self.store.lock:
            state = self._state()
            for name, page in state["pages"].items():
                if page.get("off") and words(phrase) - {"project"} == words(name) - {"project"}:
                    state["pages"][name] = {"read": [], "at": 0}
                else:
                    page["at"] = 0
            self.store.save(state)


def _there(text, page):
    """Does the page say this already?"""
    new, exact = set(content_words(text)), {w for w in words(text) if w[0].isdigit() or w in _MEASURES}
    return bool(new) and any(len(new & set(content_words(old))) >= 0.8 * len(new) and exact <= words(old) and not _REPLACED.search(old)
                             for some in page.lines.values() for old, _ in some)
