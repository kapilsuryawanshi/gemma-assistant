"""What it remembers about you: learning notes from conversations, finding the ones a question needs,
tidying, forgetting and restoring them.

The files themselves are read and written by home.py. Nothing in here needs the microphone, the voice
or assistant.py.
"""

import difflib
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from care import CARE_ITEM_SCHEMA, Care, care_instructions
from dates import MONTHS, WEEKDAYS
from ollama_client import Interrupted, ollama_chat, ollama_json
from phrases import plain_words
from recall import KIN, Likeness, NoteSearch, about_someone, relatives, words
from store import JsonStore

MAX_TOPICS_PER_TURN = 3       # memory files loaded for one question when the chat model has to pick them
NOTES_PER_TOPIC = 25          # ... and the newest notes from each
CORE_KEPT = 8                 # core facts that always go along: the first ones in memory.md. The rest is searched
MORE_CORE = "about-you.md"    # stands for that rest among the topic files; there's no such file
TOPIC_TIDY_AT = 40            # facts in one topic file before it gets merged/tidied (besides the weekly tidy)
DUP_SIMILARITY = 0.9          # a new note this close to an old one is the same note (its date is refreshed)
KNOWN_CHARS_FOR_LEARNING = 4000  # how much of what's already known the learner sees, newest first
MEMORY_CHARS_PER_TURN = 3000  # cap on topic notes sent with one question (keeps prompts small)
FORGOTTEN_KEEP_DAYS = 30      # notes you asked it to forget can be restored for this long
UNDO_FORGET_MINUTES = 10      # a bare "undo that" restores them for this long after forgetting

# A "fact" that's only the state of a reminder ("The reminder for eating fruit is set for today").
REMINDER_NOTE = re.compile(r"\b(?:the|an?|this|that) (?:\w+ ){0,3}reminder\b|"
                           r"\breminders? (?:is|are|was|were|to|for|about|set|at)\b", re.I)


def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower().replace(".md", "")).strip("-")[:40]
    return s or "general"


def norm(fact):
    return re.sub(r"[^a-z0-9 ]", "", fact.lower()).strip()


# Every memory note is stored with when it was noted: "- [2026-12-23 01:02] Has a sister named Priya."
# (Notes without a date, from older versions or added by hand, still work.) What kind of note it is and where it's from go behind
# the date, when that's known: "- [2026-12-23 01:02 | plan, open | from Trip to Lisbon] Flies to Lisbon on May 4."
STAMP = re.compile(r"^\[(\d{4}-\d{2}-\d{2})(?: (\d{2}:\d{2}))?((?:\s*\|[^|\]]*)*)\]\s*")
KINDS = ("fact", "preference", "plan", "promise")   # a fact is just a note: that isn't written down
_WHEN = words(" ".join([*WEEKDAYS, *MONTHS]) + " today tomorrow morning afternoon evening week month year")
OPEN, DONE, CONFIRMED = "open", "done", "confirmed"  # a plan or promise is open until it's done. What you said twice is confirmed
LONGEST_SOURCE = 60


@dataclass(frozen=True)
class Details:
    """What's known about a note, next to its words and its date. Each can be ''."""
    kind: str = ""
    status: str = ""
    source: str = ""     # the conversation that it's from

    def __str__(self):
        source = re.sub(r"[\[\]|\s]+", " ", self.source).strip()[:LONGEST_SOURCE].strip()
        return "".join(f" | {part}" for part in (", ".join(filter(None, [self.kind, self.status])), source and f"from {source}") if part)


def details(line):
    """The Details of a note, also when you changed it by hand."""
    m, kind, status, source = STAMP.match(line), "", "", ""
    for part in (m[3].split("|") if m else ()):
        part = part.strip()
        if part.startswith("from "):
            source = part[5:].strip()
            continue
        for word in re.findall(r"\w+", part.lower()):
            kind = word if word in KINDS[1:] else kind
            status = word if word in (OPEN, DONE, CONFIRMED) else status
    return Details(kind, status, source)


def stamp_now():
    return f"{datetime.now():%Y-%m-%d %H:%M}"


def stamped(text, when=None, about=Details()):
    return f"[{when or stamp_now()}{about}] {text}"


def split_fact(line):
    """'[2026-12-23 01:02] Has a sister named Priya.' -> ('2026-12-23 01:02', 'Has a sister named
    Priya.'). A note without a date gives ('', the note)."""
    m = STAMP.match(line)
    if not m:
        return "", line.strip()
    return m.group(1) + (f" {m.group(2)}" if m.group(2) else ""), line[m.end():].strip()


def fact_text(line):
    return split_fact(line)[1]


def for_prompt(line):
    """A note as the model sees it: '(noted 2026-12-23) Has a sister named Priya.' With 'plan, done' it knows not to bring it up as
    something to come, and with the conversation it can say where it knows it from."""
    (when, text), more = split_fact(line), details(line)
    plan = f", {more.kind}, {more.status or OPEN}" if more.kind in ("plan", "promise") else ""
    source = f" in \u201c{more.source}\u201d" if more.source else ""
    return f"(noted {when[:10]}{source}{plan}) {text}" if when else text


def is_done(line):
    """Is it about a plan or a promise that's over?"""
    return details(line).status == DONE


def similar(a, b):
    """How alike two notes are, 0..1, ignoring case and punctuation."""
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def _key_words(text):
    """The words that carry the facts: numbers, and names (capitalized words after the first)."""
    words = re.findall(r"[A-Za-z0-9][\w'-]*", text)
    return {w.lower() for i, w in enumerate(words) if w[0].isdigit() or (i > 0 and w[0].isupper())}


def same_note(a, b):
    """True when two notes say the same thing in nearly the same words ('named' vs 'called').
    Names and numbers must match exactly: 'March 3' and 'March 13' are different notes."""
    return _key_words(a) == _key_words(b) and similar(a, b) >= DUP_SIMILARITY


# ---- "forget ...": which notes are meant
# Words that don't say which note is meant. Never matched against the notes.
FILLER_WORDS = frozenset("""a an the i i'm i've me my mine you your it its this that these those
    he she they him her his hers them their we us our is am are was were be been do does did
    have has had of in on at to for with from and or about regarding please now then thanks""".split())
# A request made of nothing but these and fillers ("the last thing I said") names no note either.
VAGUE_WORDS = frozenset("""everything anything something nothing all what whatever thing things stuff last
    just said say saying told tell asked mentioned know memory memories note notes ever again mind
    never okay ok""".split())
# "everything you know about Priya" -> "Priya"
FORGET_LEAD = re.compile(r"^\s*(?:everything|anything|all|what(?:ever)?|the\s+(?:things?|stuff|notes?|"
                         r"memory|memories))\b[^.,;!?]*?\babout\s+", re.I)


def surely_same_word(a, b):
    """The same word, allowing for simple endings: work/works, name/named, city/cities."""
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    if len(short) < 3 or not short.isalpha():
        return False
    return (long == short + "s" or
            (len(short) >= 4 and (long in (short + "es", short + "ed") or
                                  (short.endswith("e") and long == short + "d") or
                                  (short.endswith("y") and long == short[:-1] + "ies"))))


def forget_words(phrase):
    """The words that say which notes to forget. Empty when the request is too vague to act on
    ("it", "that", "everything", "what I just said")."""
    words = [w for w in plain_words(FORGET_LEAD.sub("", phrase)) if w not in FILLER_WORDS]
    return [] if all(w in VAGUE_WORDS for w in words) else words


def note_matches(words, note):
    """True when every one of the words is in the note, as a whole word."""
    have = plain_words(fact_text(note))
    return bool(words) and all(any(surely_same_word(w, h) for h in have) for w in words)


# "my uncle's sleeping time": the kind of thing it is, which the note itself often doesn't say
KIND_WORDS = frozenset("""time times timing timings schedule schedules routine habit habits detail details date dates info information
    fact facts when where what's how""".split())
SAME_NOTE = 0.74              # this alike (see Likeness), a note is what "forget ..." is about (measured: tests/eval_forget.py)
MAYBE_NOTE = 0.6              # ... and this alike, it may be: then it asks


def _stem(word):
    """sleeps, sleeping: sleep."""
    for ending in ("ing", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[:-len(ending)]
            break
    return word[:-1] if len(word) > 3 and (word.endswith("e") or word[-1] == word[-2]) else word


def subject_words(phrase):
    """What a phrase is about, in stems: 'the sleeping time of my uncle' is {sleep, uncl}."""
    words = [w for w in forget_words(phrase) if w not in VAGUE_WORDS]
    return {_stem(w) for w in words if w not in KIND_WORDS} or {_stem(w) for w in words}


def says(subject, text):
    """Are all these words (from subject_words) in the text?"""
    return bool(subject) and subject <= {_stem(w) for w in plain_words(text)}


class Memory:
    """Skill-style memory: an index that's always read, topic files loaded only when relevant."""

    def __init__(self, home, model, presence, name):
        self.home, self.model, self.presence = home, model, presence
        self.lock = threading.RLock()
        self.forgotten = JsonStore(home.forgotten_path, note=lambda text: presence.note(f"[memory] {text}"), kind=list)
        self.recent_topics = {}  # the notes chosen last time, by topic (check-ins use them too)
        self.search = NoteSearch(self._searchable, lambda: self.model, presence)
        self.care = Care(home, Likeness(self.search))  # things to ask about later (a sick child, an exam)
        self._tidy_care()

    def prepare(self):
        """Reads all notes, so they can be searched by meaning. Takes a while the first time, so it runs in
        the background. Then the things to ask about can be compared by meaning too."""
        self.search.prepare()
        if self.search.ready:
            self._tidy_care()

    def _tidy_care(self):
        try:
            if gone := self.care.tidy():
                self.presence.note(f"[care] tidied care.json: {gone} double or old entr{'ies' if gone != 1 else 'y'} removed")
        except OSError as e:
            self.presence.note(f"[care] couldn't tidy care.json: {e}")

    # ---- choosing what to load
    def _notes(self, topic_file):
        return self.home.read_index()[0][CORE_KEPT:] if topic_file == MORE_CORE else self.home.topic_facts(topic_file)

    def _searchable(self):
        """{topic file: its notes, without their dates}"""
        return {t: [fact_text(f) for f in self._notes(t)] for t in (MORE_CORE, *self.home.read_index()[1])}

    def select_topics(self, user_text, before="", prefix=None):
        """The notes to send along with what was just said: {topic file: [notes]}, empty if none fit.

        They're found by meaning and by exact words (see recall.py), which takes a few hundredths of a
        second. When that isn't possible (its model isn't in Ollama, or it's still reading the notes), the
        chat model picks whole topics, which takes seconds. What was said before goes along, so follow-ups
        like "and what about her birthday?" still get the right notes.

        before: what you said just before this.
        prefix: the messages the answer will be sent with (system prompt + conversation). The chat
        model is asked right after them, so Ollama reuses what it has already read for both calls."""
        try:
            found = self.search.find(user_text, before)
        except Exception as e:
            self.presence.note(f"[memory] finding notes by meaning failed ({e}); the chat model picks topics")
            found = None
        if found is None:
            found = {t: [fact_text(f) for f in self.home.topic_facts(t)[-NOTES_PER_TOPIC:]]
                     for t in self._ask_for_topics(user_text, before, prefix)}
        self.recent_topics = found
        return found

    @staticmethod
    def describe(picked):
        """For the console: '4 notes (work 3, projects 1)'."""
        n = sum(map(len, picked.values()))
        return f"{n} note{'s' if n != 1 else ''} (" + ", ".join(f"{t[:-3]} {len(ns)}" for t, ns in picked.items()) + ")"

    def _ask_for_topics(self, user_text, before, prefix):
        """The chat model picks the topic files, like picking skills: it reads the index (each topic's
        name, description and two of its newest notes), the recent conversation and what was just said.
        If the call fails, the topics from last time are used."""
        core, topics = self.home.read_index()
        if not topics:
            return []
        listing = []
        for t, desc in topics.items():
            examples = [fact_text(f)[:100] for f in self.home.topic_facts(t)[-2:]]
            listing.append(f"- {t}: {desc}" + (f" (e.g. {'; '.join(examples)})" if examples else ""))
        prompt = (
            "You are choosing which memory files to open before answering the user. Each file holds "
            "notes about the user on one topic.\n\n"
            "Memory files:\n" + "\n".join(listing) + "\n\n"
            + ("The recent conversation is above.\n\n" if prefix else
               f"Recent conversation:\n{before[-600:] or '(none)'}\n\n") +
            f"The user just said: {user_text[:1500]}\n\n"
            f"Pick at most {MAX_TOPICS_PER_TURN} files whose notes could help answer or personalize "
            "the reply, most useful first. Include a file when the message or the recent "
            "conversation is about something it covers, even indirectly (a person, a plan, a "
            "preference). Return an empty list if none would help."
        )
        schema = {"type": "object", "required": ["files"], "properties": {"files": {
            "type": "array", "items": {"type": "string", "enum": list(topics)}}}}
        try:
            if prefix:
                chosen = ollama_chat(self.model, list(prefix) + [{"role": "user", "content": prompt}],
                                     schema=schema).get("files", [])
            else:
                chosen = ollama_json(self.model, prompt, schema).get("files", [])
        except Exception as e:
            self.presence.note(f"[memory] topic choice skipped ({e}); using last time's topics")
            chosen = list(self.recent_topics)
        return [t for i, t in enumerate(chosen) if t in topics and t not in chosen[:i]][:MAX_TOPICS_PER_TURN]

    def core_block(self):
        """The first core facts + list of topics. Changes rarely, so Ollama can reuse its cached prompt.
        The other core facts go along when they fit what was said, like the topic notes (or always, when
        they can't be searched)."""
        core, topics = self.home.read_index()
        always = core[:CORE_KEPT] if self.search.ready else core
        out = ("# What you know about the user\n(Each note shows when it was noted. When notes disagree, "
               "the newer one is right; an old note may be out of date.)\n" +
               ("\n".join(f"- {for_prompt(c)}" for c in always) or "- Nothing yet."))
        if topics:
            out += "\n\nYou also keep notes on these topics (shown to you when relevant): " + \
                   ", ".join(t[:-3].replace("-", " ") for t in topics) + "."
        return out

    def notes_block(self, picked):
        """The selected notes, for this one reply. picked: see select_topics. Notes that were changed or
        forgotten since then are left out."""
        out, budget = [], MEMORY_CHARS_PER_TURN
        for t in picked:
            wanted = set(picked[t])
            line = "More about them:" if t == MORE_CORE else f"Notes on {t[:-3].replace('-', ' ')}:"
            notes = []
            for f in reversed(self._notes(t)):  # if there isn't room for all, the newest matter most
                note = for_prompt(f).replace("Asked to remember:", "In the user's own words:")  # (not sorted yet)
                if fact_text(f) in wanted and len(note) <= budget:
                    notes.insert(0, note)
                    budget -= len(notes[0]) + 1
            if notes:
                out.append(" ".join([line, *notes]))
        return "\n".join(out)

    # ---- saving
    @staticmethod
    def _merge(lines, fact, replaces, stamp, about=Details()):
        """Add a note (dated) to a list of notes. Returns (new list, what happened):
        'new'; 'updated' (it replaced an outdated note, which is removed); 'confirmed' (an old note
        says the same thing: that note gets today's date instead of a copy); or None (nothing to do)."""
        out, dropped = list(lines), False
        if replaces:  # the one note closest to what the model named is the outdated one
            scores = [similar(fact_text(ln), replaces) for ln in out]
            best = max(range(len(out)), key=scores.__getitem__, default=None)
            if best is not None and scores[best] >= 0.85:
                old = details(out.pop(best))
                dropped = True
                if about.status == DONE and old.kind:
                    about = replace(about, kind=old.kind)   # (what's over is still that plan, or that promise)
        for i, ln in enumerate(out):
            if same_note(fact, fact_text(ln)):
                out.pop(i)
                was = details(ln)
                status = about.status if DONE in (was.status, about.status) else was.status if was.status == OPEN else CONFIRMED
                out.append(stamped(fact_text(ln), stamp, Details(was.kind or about.kind, status, was.source or about.source)))  # confirmed again: newer date, at the end
                return out, ("updated" if dropped else "confirmed")
        out.append(stamped(fact, stamp, about))
        return out, ("updated" if dropped else "new")

    def save(self, items, cancel=None, tidy=True, source="", when=None):
        """items: list of dicts {fact, topic, topic_description, core, replaces, kind}. source: the conversation. Every note is
        stored with the date and time it was noted. A note that's already there (even reworded a
        little) isn't added twice; its date is refreshed. 'replaces' names an outdated note to
        remove. when: it was said then, and not now. Returns the notes that are new or updated."""
        saved, stamp = [], f"{when:%Y-%m-%d %H:%M}" if when else stamp_now()
        with self.lock:
            core, topics = self.home.read_index()
            touched = set()
            before = {fact_text(f) for t in topics for f in self.home.topic_facts(t)}
            for it in items:
                fact = str(it.get("fact", "")).strip().lstrip("-• ").strip()
                if len(fact) < 4:
                    continue
                replaces = str(it.get("replaces") or "").strip()
                replaces = re.sub(r"^[-\s]*\([^)]*\)\s*", "", replaces)  # without a copied "(topic, date)"
                kind = str(it.get("kind") or "")
                about = Details("plan", DONE, source) if kind == DONE else Details(kind if kind in KINDS[1:] else "", OPEN if kind in ("plan", "promise") else "", source)
                if it.get("core"):
                    core, what = self._merge(core, fact, replaces, stamp, about)
                    if what in ("new", "updated"):
                        saved.append(fact)
                    continue
                if any(same_note(fact, fact_text(c)) for c in core):
                    continue  # already a core fact
                topic_file = slugify(str(it.get("topic") or "general")) + ".md"
                if about.status == DONE and fact not in before:
                    about = replace(about, kind=self._close(fact, topics) or about.kind)
                facts, what = self._merge(self.home.topic_facts(topic_file), fact, replaces, stamp, about)
                self.home.write_topic(topic_file, facts)
                if topic_file not in topics:
                    desc = str(it.get("topic_description") or "").strip() or \
                        f"Facts about {topic_file[:-3].replace('-', ' ')}."
                    topics[topic_file] = desc
                touched.add(topic_file)
                if what in ("new", "updated"):
                    saved.append(fact)
            self.home.write_index(core, topics)
        for t in touched:
            if tidy and len(self.home.topic_facts(t)) > TOPIC_TIDY_AT:  # (asks the model)
                self.tidy(t, cancel)
        return saved

    def _close(self, fact, topics):
        """Takes out the open plan or promise that this says is over, when it's clear which one that is, by a name and
        another word that both have: a small model often
        doesn't name it, and it can be under another topic. Returns its kind, or None."""
        def subject(text):  # without who and when: 'in May' or your own name doesn't make it the same plan
            return {_stem(w) for w in words(text) if not w[0].isdigit()} - {_stem(w) for w in [*words(self.home.user_name()), *_WHEN]}
        said, found = subject(fact), []
        for t in topics:
            for f in self.home.topic_facts(t):
                both = subject(fact_text(f)) & said
                if details(f).status == OPEN and fact_text(f) != fact and len(both) >= 2 and {_stem(w) for w in _key_words(fact_text(f))} & both:
                    found.append((len(both), t, f))
        found.sort(key=lambda x: -x[0])
        if not found or len(found) > 1 and found[0][0] == found[1][0]:
            return None
        _, topic, old = found[0]
        rest = [f for f in self.home.topic_facts(topic) if f != old]
        self.home.write_topic(topic, rest)
        return details(old).kind

    def _fact_schema(self, care=False):
        schema = {"type": "object", "required": ["facts"], "properties": {"facts": {"type": "array", "items": {
            "type": "object", "required": ["fact", "kind", "topic", "core"],
            "properties": {"fact": {"type": "string"}, "kind": {"type": "string", "enum": [*KINDS, DONE]}, "topic": {"type": "string"},
                           "topic_description": {"type": "string"}, "core": {"type": "boolean"},
                           "replaces": {"type": "string"}}}}}}
        if care:  # also: things to follow up on
            schema["required"] = ["facts", "care"]
            schema["properties"]["care"] = CARE_ITEM_SCHEMA
        return schema

    def _known_block(self, leave_out=None):
        """What's already known, newest first, so the learner doesn't note anything twice."""
        core, topics = self.home.read_index()
        def kind(line):
            return f", {more.kind} {more.status or OPEN}" if (more := details(line)).kind in ("plan", "promise") else ""
        notes = [(split_fact(c)[0], "core", fact_text(c)) for c in core]
        for t in topics:
            notes += [(split_fact(f)[0], t[:-3] + kind(f), fact_text(f)) for f in self.home.topic_facts(t) if fact_text(f) != leave_out]
        notes.sort(key=lambda n: n[0], reverse=True)  # undated (older) notes last
        out, used = [], 0
        for when, topic, text in notes:
            line = f"- ({topic}{', ' + when[:10] if when else ''}) {text}"
            if used + len(line) > KNOWN_CHARS_FOR_LEARNING:
                break
            out.append(line)
            used += len(line)
        return "\n".join(out) or "- (nothing yet)"

    def _classify_prompt(self, intro, leave_out=None):
        core, topics = self.home.read_index()
        listing = "\n".join(f"- {t[:-3]}: {d}" for t, d in topics.items()) or "- (no topics yet)"
        return (
            f"{intro}\n\nWhat you already know about the user (topic, date noted):\n"
            f"{self._known_block(leave_out)}\n\nExisting topics:\n{listing}\n\n"
            "For each fact give: 'fact' as a short third-person sentence without the word 'user' "
            "(e.g. 'Has a sister named Priya.'); 'kind' as 'preference' for what they like or how they want "
            "things, 'plan' for something they are going to do, 'promise' for what they promised somebody, 'done' "
            "for a plan or promise that is finished or cancelled now, otherwise 'fact'; 'topic' as one existing topic name when it fits, "
            "otherwise a new short lowercase topic name like 'health', 'travel', 'hobbies'; "
            "'topic_description' as one line describing a NEW topic's contents (empty for existing); "
            "'core' true only for a few fundamental identity facts (name, where they live, "
            "occupation, closest family), otherwise false; 'replaces' as the text of an already-known "
            "fact that this one updates or contradicts (a new job, a move, a changed plan), copied "
            "exactly as listed above, otherwise an empty string. Never list a fact that's already "
            "known, even in other words."
        )

    def learn_from(self, exchanges, cancel=None, source="", when=None, commands=False):
        """exchanges: list of (user_text, reply). source: the name of the conversation, if it has one. One model call for the whole batch. Returns what was saved,
        or None when that didn't work, so that it can be tried again. when: they were said then, and not just now.
        commands: these added a task or a reminder, for instance. That's kept already, so only what else was said is noted."""
        convo = "\n".join(f"User: {u}\nAssistant: {a}" for u, a in exchanges)
        intro = (
            "You maintain long-term memory about the user of a voice assistant.\n\n"
            f"Recent exchanges:\n{convo}\n\n"
            "List NEW, lasting facts about the user that the USER stated or clearly implied: "
            "people in their life, pets, work, projects, preferences, routines, goals, health, "
            "plans, important dates. Skip questions, small talk, temporary moods and things only "
            "the assistant said. "
            "Return an empty list if there is nothing new."
        )
        try:
            prompt = (self._classify_prompt(intro) + "\n\n" +
                      care_instructions(self.home.user_name(), self.care.open_items()))
            out = ollama_json(self.model, prompt, self._fact_schema(care=True), cancel)
            self._learn_care(out, [u for u, _ in exchanges], cancel, when)
            # reminders are kept in reminders.json; a note about one is soon wrong
            facts = [f for f in out.get("facts", []) if not REMINDER_NOTE.search(str(f.get("fact", "")))]
            if commands:
                facts = [f for f in facts if f.get("kind") in ("fact", "preference")]
            return self.save(facts[:8], cancel, source=source, when=when)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[memory] couldn't learn from this now: {e}")
            return None

    def _learn_care(self, out, said, cancel, when=None):
        """What's over is closed first, so that the same conversation can't bring it back."""
        closed = [a for about in self._over(said, cancel) for a in self.care.close(about)]
        if closed:
            self.presence.note("[care] over, won't ask again: " + " | ".join(closed))
        # only what you said yourself: the assistant's own questions about it aren't news
        new = [it for it in out.get("care", [])[:3] if self.care.comes_from(it, said)]
        if when:
            new = [{**it, "noted": f"{when:%Y-%m-%d %H:%M}"} for it in new]
        added = self.care.add(new, again=lambda old, now: self._worth_asking(old, now, said, cancel))
        if added:
            self.presence.note("[care] will check in about: " + " | ".join(added))

    def _over(self, said, cancel=None):
        """Which of the open things you said are over. A question of its own: next to everything else there is
        to learn, a small model overlooks it."""
        is_open = self.care.open_items()
        if not is_open:
            return []
        user = self.home.user_name()
        prompt = (f"A voice assistant asks {user} about these things now and then:\n"
                  + "\n".join(f"{i}. {it['about']}" for i, it in enumerate(is_open, 1)) +
                  f"\n\n{user} just said:\n" + "\n".join(f"- {s[:600]}" for s in said) + "\n\n"
                  "For each thing, give its 'number' and what these words say about it, as 'state':\n"
                  f"- over: it's better, solved, done or cancelled, or {user} doesn't want to be asked about it any more "
                  "('he's fine now', 'it went well')\n"
                  "- going_on: it's still going on, or still to come\n"
                  "- not_mentioned: the words are about something else")
        schema = {"type": "object", "required": ["things"], "properties": {"things": {
            "type": "array", "minItems": len(is_open), "maxItems": len(is_open), "items": {
                "type": "object", "required": ["number", "state"], "properties": {
                    "number": {"type": "integer"},
                    "state": {"type": "string", "enum": ["over", "going_on", "not_mentioned"]}}}}}}
        things = ollama_json(self.model, prompt, schema, cancel).get("things", [])
        return [is_open[t["number"] - 1]["about"] for t in things
                if t.get("state") == "over" and isinstance(t.get("number"), int) and 1 <= t["number"] <= len(is_open)]

    def _worth_asking(self, old, now, said, cancel=None):
        """Something you've closed came up again, or something close to it. Is there a reason to ask about it?"""
        user = self.home.user_name()
        prompt = (f"A voice assistant used to ask {user} about this: \"{old}\". {user} then said that it's over, or "
                  f"not to ask about it any more.\n\nNow {user} said:\n" + "\n".join(f"- {s[:600]}" for s in said) + "\n\n"
                  f"The assistant noted: \"{now}\". What is that, going by what {user} said?\n"
                  "- happening_again: the old thing has started again or got worse, or there's a new one now\n"
                  "- something_new: another problem, worry or upcoming event, such as an exam, an injury or a trip\n"
                  "- over: it's over, better or done, or they don't want to be asked about it\n"
                  "- nothing: all is well, or they only mention it, talk about how it was, or ask something")
        schema = {"type": "object", "required": ["answer"], "properties": {"answer": {
            "type": "string", "enum": ["happening_again", "something_new", "over", "nothing"]}}}
        return ollama_json(self.model, prompt, schema, cancel).get("answer") in ("happening_again", "something_new")

    def seed_care(self, journal_text="", cancel=None):
        """Once, when care.json is new: look through the last two weeks of notes and journal for
        things to follow up on, so a worry noted before this feature existed isn't missed."""
        cutoff = f"{datetime.now() - timedelta(days=14):%Y-%m-%d}"
        core, topics = self.home.read_index()
        notes = list(core)
        for t in topics:
            notes += self.home.topic_facts(t)
        recent = [f"- ({split_fact(n)[0][:10]}) {fact_text(n)}" for n in notes
                  if split_fact(n)[0][:10] >= cutoff]
        if not recent and not journal_text.strip():
            self.care.mark_seeded()
            return []
        user = self.home.user_name()
        prompt = (f"These are recent notes about {user} (with the date each was noted) and recent "
                  f"journal entries of what {user} talked about with their voice assistant.\n\n"
                  "Notes:\n" + ("\n".join(recent[-60:]) or "- (none)") +
                  "\n\nJournal:\n" + (journal_text[-3000:] or "(none)") + "\n\n" +
                  care_instructions(user, self.care.open_items()) +
                  "\n\nOnly include things that may still be going on. For each, also give 'noted': "
                  "the date (YYYY-MM-DD) of the note or journal day it comes from.")
        schema = {"type": "object", "required": ["care"], "properties": {"care": CARE_ITEM_SCHEMA}}
        try:
            out = ollama_json(self.model, prompt, schema, cancel)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[care] looking through recent notes skipped: {e}")
            return []
        items = []
        for it in out.get("care", [])[:5]:
            when = str(it.get("noted", "")).strip()[:10]
            it["noted"] = f"{when} 09:00" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", when) else None
            items.append(it)
        added = self.care.add(items, seeded=True)
        if added:
            self.presence.note("[care] from recent notes, will check in about: " + " | ".join(added))
        return added

    def remember(self, said):
        """Explicit 'remember that ...': saves it at once, in your words. Returns the note, or None if there
        was one like it. Asking the model for its topic takes seconds, so sort_note() does that later."""
        said = " ".join(said.split())
        core, topics = self.home.read_index()
        known = [fact_text(n) for n in [*core, *(f for t in topics for f in self.home.topic_facts(t))]]
        note = f'Asked to remember: "{said}"'
        if any(same_note(said, n) or same_note(note, n) for n in known):
            return None
        self.save([{"fact": note, "topic": "general", "core": False}], tidy=False)
        return note

    def _drop_general(self, note):
        """Takes a note out of general.md."""
        with self.lock:
            keep = [f for f in self.home.topic_facts("general.md") if fact_text(f) != note]
            if keep:
                self.home.write_topic("general.md", keep)
            else:
                (self.home.memories / "general.md").unlink(missing_ok=True)
                core, topics = self.home.read_index()
                topics.pop("general.md", None)
                self.home.write_index(core, topics)

    def sort_note(self, note, cancel=None):
        """Turns a note from remember() into facts under their topics. When that fails, or the model finds
        nothing in it, the note stays as you said it. Returns the new facts."""
        def there():  # you may have said "forget that" by now
            return any(fact_text(f) == note for f in self.home.topic_facts("general.md"))
        if not there():
            return []
        intro = f"The user asked you to remember this: {note.partition(': ')[2]}. Turn it into one or more facts."
        if (user := self.home.user_name()) != "the user":
            intro += f" 'I' and 'my' are {user}: write whose it is, like \"{user}'s sister ...\", never just \"The sister ...\"."
        try:
            out = ollama_json(self.model, self._classify_prompt(intro, leave_out=note), self._fact_schema(), cancel)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[memory] kept as you said it, not sorted: {e}")
            return []
        facts = [f for f in out.get("facts", []) if len(str(f.get("fact", "")).strip()) >= 4]
        if not facts or not there():
            return []
        saved = self.save(facts, cancel)
        self._drop_general(note)
        return saved

    def _by_meaning(self, subject, notes):
        """For when no note has the words: (the notes that are meant, the ones that may be)."""
        wanted = subject_words(subject)
        if len(wanted) > 1 and (found := {n for n in notes if says(wanted, fact_text(n))}):
            return found, []
        scores = [s[0] for s in self.care.likeness.scores([fact_text(n) for n in notes], [subject])]
        if self.search.ready:
            if found := {n for n, score in zip(notes, scores)
                         if score >= SAME_NOTE and relatives(subject) <= relatives(fact_text(n))}:  # (not your birthday for hers)
                return found, []
            least = MAYBE_NOTE
        else:  # compared by their words only
            least = 0.3
        best = max(scores, default=0)
        return set(), [n for n, score in zip(notes, scores) if score >= max(least, best - 0.03)][:3]

    def notes_about(self, phrase):
        """The notes about exactly this, to read out: it's surer than an answer by a small model, which may say
        there are none, or take a note about somebody else. None: that has to be answered from the notes that fit."""
        wanted, kin = subject_words(phrase), relatives(phrase)
        core, topics = self.home.read_index()
        notes = core + [n for t in topics for n in self.home.topic_facts(t)]
        if not wanted:
            return None
        family = {_stem(w) for w in KIN if KIN[w] in kin}  # (your mum is in the note as mother)
        found = [n for n in notes if says(wanted - family, fact_text(n)) and kin <= relatives(fact_text(n))] if wanted - family \
            else [n for n in notes if kin <= relatives(fact_text(n))]
        if kin and not wanted - family:  # "Sister Clara lives in Madrid": then also what's noted about Clara
            named = "|".join(re.escape(w) for w in KIN if KIN[w] in kin)
            names = {m[1] for n in found for m in re.finditer(
                rf"\b(?i:{named})(?:'s name is| is named| is called| named| called|,)? ([A-Z][a-z]+)\b", fact_text(n))}
            found = [n for n in notes if n in found or names & set(re.findall(r"\w+", fact_text(n)))]
        elif not found:
            sure, maybe = self._by_meaning(phrase, notes)
            found = [n for n in notes if n in sure]
            if not found and any(kin <= relatives(fact_text(n)) for n in maybe):
                return None
        if not found and any(re.search(r"\b(?:kids?|child|children|parents?|siblings?|twins?)\b", n, re.I) for n in notes):
            return None  # "Two kids, Leo and Ada": the son may be in there
        return found if found or kin else None

    def mentions(self, phrase, notes=()):
        """A function that tells whether a text is about what was just forgotten."""
        wanted, notes = subject_words(phrase), [fact_text(n) for n in notes]
        keys = [subject_words(n) - {_stem(w) for w in plain_words(self.home.user_name())} for n in notes]

        def about(text):
            if says(wanted, text) or any(len(k) > 1 and says(k, text) for k in keys):
                return True
            return bool(notes) and len(text) < 300 and max(self.care.likeness.scores([text], notes)[0]) >= SAME_NOTE
        return about

    def forget(self, phrase, notes=None):
        """Remove the notes that contain every meaningful word of the phrase, and return them. A
        phrase that names nothing ("it", "everything") removes nothing. The notes are saved to
        forgotten.json first, so unforget() can put them back; if that fails, nothing is removed.
        What it was going to ask you about it goes too (self.stopped_asking says what), with the notes
        that say the same thing in other words. If no note has the words, it goes by meaning. When that isn't
        certain, nothing is removed and self.maybe has the notes that come close.
        notes: exactly these, after you said yes to them."""
        words, self.stopped_asking, self.maybe = forget_words(phrase), [], []
        if not words:
            return []
        # "my son's fever, he's fine now" is about the fever
        subject = re.split(r"[.,;!?]| (?:because|since) ", FORGET_LEAD.sub("", phrase).strip(), maxsplit=1)[0]
        subject = re.sub(r"(?:[\s,]+(?:now|please|again|any ?more|okay))+$", "", subject, flags=re.I)
        asking = [it["about"] for it in self.care.open_items()
                  if note_matches(forget_words(subject), it["about"])] + self.care.matching(subject)
        exactly = notes
        with self.lock:
            core, topics = self.home.read_index()
            files = {None: core, **{t: self.home.topic_facts(t) for t in topics}}  # None = core facts
            notes = [f for facts in files.values() for f in facts]
            # "forget about my son" when it asks about his fever: not that you have a son, or what he's called
            meant = set() if asking and about_someone(subject) else {f for f in notes if note_matches(words, f)}
            if exactly is not None:
                meant = set(exactly) & set(notes)
            elif not meant and not asking:
                meant, self.maybe = self._by_meaning(subject, notes)
                if self.maybe:
                    return []
            if asking:
                also = set(self.care.alike([fact_text(f) for f in notes], asking))
                meant |= {f for f in notes if fact_text(f) in also}
            gone = [{"topic": t, "description": topics.get(t, ""), "position": i, "note": f}
                    for t, facts in files.items() for i, f in enumerate(facts) if f in meant]
            if not gone and not asking:
                self.care.close(subject, "asked")  # it may be over already: now it's never asked about again
                return []
            # when it only was in the notes, that's written down, so a check-in doesn't find it in the journal
            close = list(dict.fromkeys(asking)) or [subject]
            self._store_forgotten(self._load_forgotten() + [
                {"when": stamp_now(), "phrase": phrase.strip(), "notes": gone, "care": close}])
            closed = [a for about in close for a in self.care.close(about, "asked", create=True)]
            self.stopped_asking = list(dict.fromkeys(closed)) if asking else []
            self._take_out(gone, files, topics)
        return [g["note"] for g in gone]

    def forget_source(self, about):
        """The name of a conversation about what was forgotten goes from the notes that came from there."""
        with self.lock:
            core, topics = self.home.read_index()
            for t in (None, *topics):
                facts = core if t is None else self.home.topic_facts(t)
                new = [stamped(fact_text(f), split_fact(f)[0], replace(details(f), source="")) if details(f).source and about(details(f).source) else f for f in facts]
                if new == facts:
                    continue
                if t is None:
                    self.home.write_index(new, topics)
                else:
                    self.home.write_topic(t, new)

    def _take_out(self, gone, files, topics):
        """Writes the notes without these. gone: as they're kept in forgotten.json. files: {topic file, or None for the
        core facts: its notes}."""
        core = files[None]
        for t in {g["topic"] for g in gone}:
            meant = {g["note"] for g in gone if g["topic"] == t}
            keep = [f for f in files[t] if f not in meant]
            if t is None:
                core = keep
            elif keep:
                self.home.write_topic(t, keep)
            else:
                (self.home.memories / t).unlink(missing_ok=True)
                topics.pop(t)
        self.home.write_index(core, topics)

    def drop_note(self, topic, note):
        """Forgets this one note, which you pointed at (tracked.py), and nothing that's like it. topic: its file, or None
        for a core fact. unforget() brings it back. False when it isn't there any more."""
        with self.lock:
            core, topics = self.home.read_index()
            facts = core if topic is None else self.home.topic_facts(topic)
            if note not in facts:
                return False
            gone = [{"topic": topic, "description": topics.get(topic, ""), "position": facts.index(note), "note": note}]
            self._store_forgotten(self._load_forgotten() + [{"when": stamp_now(), "phrase": fact_text(note), "notes": gone, "care": []}])
            self._take_out(gone, {None: core, topic: facts}, topics)
        return True

    def unforget(self):
        """Put back the notes removed by the latest forget(), where they were. Asking again goes one
        request further back. It may ask you about it again too. Returns the notes it put back, or if there
        were none, what it may ask about again."""
        with self.lock:
            batches = self._load_forgotten()
            if not batches:
                return []
            core, topics = self.home.read_index()
            files, restored = {None: core}, []
            for g in batches[-1]["notes"]:
                t = g["topic"]
                facts = files.setdefault(t, self.home.topic_facts(t) if t else core)
                if g["note"] not in facts:
                    facts.insert(g["position"], g["note"])
                restored.append(g["note"])
                if t and t not in topics:
                    topics[t] = g["description"]
            for t, facts in files.items():
                if t:
                    self.home.write_topic(t, facts)
            self.home.write_index(core, topics)
            self._store_forgotten(batches[:-1])
            asking = batches[-1].get("care", [])
            self.brought_back = batches[-1].get("phrase", "")   # (for knowledge.py)
            self.care.reopen(asking)
        return restored or asking

    def forgot_just_now(self):
        """Was something forgotten in the last few minutes? (Then a bare "undo" means that.)"""
        since = f"{datetime.now() - timedelta(minutes=UNDO_FORGET_MINUTES):%Y-%m-%d %H:%M}"
        with self.lock:
            return any(b["when"] >= since for b in self._load_forgotten()[-1:])

    def _load_forgotten(self):
        """The forget requests that can still be undone, oldest first."""
        cutoff = f"{datetime.now() - timedelta(days=FORGOTTEN_KEEP_DAYS):%Y-%m-%d %H:%M}"
        try:
            return [b for b in self.forgotten.load() if b["when"] >= cutoff and (b["notes"] or b.get("care"))]
        except (TypeError, KeyError) as e:
            self.presence.note(f"[memory] ignoring {self.forgotten.path.name} ({e})")
            return []

    def _store_forgotten(self, batches):
        if batches:
            self.forgotten.save(batches)
        else:
            self.forgotten.remove()

    def tidy(self, topic_file, cancel=None):
        """Merge notes that say the same thing and drop ones a newer note has replaced. Each kept
        note keeps the newest date of the notes it came from. Returns True if anything changed."""
        facts = self.home.topic_facts(topic_file)
        if len(facts) < 2:
            return False
        listing = "\n".join(f"{i}. [{split_fact(f)[0] or 'date unknown'}] {fact_text(f)}"
                            for i, f in enumerate(facts, 1))
        prompt = (
            f"These are notes about the user on the topic '{topic_file[:-3]}', each with the date it "
            "was noted. Merge notes that say the same thing (even in different words) into one, and "
            "drop notes that a newer note has replaced or contradicted. Keep everything else, worded "
            "as it is. For each note you keep, give its 'text' and 'from': the numbers of the "
            "original notes it comes from. Also write a one-line 'description' of what this topic "
            "file covers.\n\n" + listing
        )
        schema = {"type": "object", "required": ["notes", "description"], "properties": {
            "notes": {"type": "array", "items": {"type": "object", "required": ["text", "from"], "properties": {
                "text": {"type": "string"}, "from": {"type": "array", "items": {"type": "integer"}}}}},
            "description": {"type": "string"}}}
        try:
            out = ollama_json(self.model, prompt, schema, cancel)
        except Interrupted:
            return False  # it gets tidied next time
        except Exception as e:
            self.presence.note(f"[memory] tidy of {topic_file} skipped: {e}")
            return False
        merged = []
        for n in out.get("notes", []):
            text = str(n.get("text", "")).strip().lstrip("-• ").strip()
            came = [facts[i - 1] for i in n.get("from", []) if 1 <= i <= len(facts)]
            newest = max(came, key=lambda f: split_fact(f)[0], default="")
            if text:
                merged.append((split_fact(newest)[0], text, details(newest)))  # '' = no date known (an older note)
        # Safety: a model that returns nothing, or throws most notes away, is ignored.
        if not merged or len(merged) > len(facts) or len(merged) < len(facts) // 3:
            return False
        merged.sort(key=lambda n: n[0])  # oldest first, as in the file
        new = [stamped(text, when, about) if when else text for when, text, about in merged]
        if [fact_text(f) for f in new] == [fact_text(f) for f in facts]:
            return False  # nothing to merge
        with self.lock:
            if self.home.topic_facts(topic_file) != facts:
                return False  # a note was added or forgotten meanwhile: it gets tidied next time
            backup = self.home.memories / f"{topic_file[:-3]}.backup.txt"
            backup.write_text("\n".join(facts), encoding="utf-8")
            self.home.write_topic(topic_file, new)
            core, topics = self.home.read_index()
            if out.get("description"):
                topics[topic_file] = out["description"].strip()
            self.home.write_index(core, topics)
        self.presence.note(f"[memory] tidied {topic_file}: {len(facts)} -> {len(new)} notes")
        return True

    def housekeeping(self, cancel=None):
        """The weekly tidy: near-duplicate core facts are merged (the newer one is kept), and every
        topic file is tidied by the model. Raises Interrupted if you start talking meanwhile, so
        the whole pass runs again at the next quiet moment. Returns how many files changed."""
        changed = 0
        with self.lock:
            if self.home.forgotten_path.exists():
                self._store_forgotten(self._load_forgotten())  # the expired ones go for good
            for old in self.home.root.glob("forgotten.unreadable-*.json"):
                if time.time() - old.stat().st_mtime > FORGOTTEN_KEEP_DAYS * 86400:
                    old.unlink()
            core, topics = self.home.read_index()
            kept = []
            for c in core:
                twin = next((i for i, k in enumerate(kept) if same_note(fact_text(c), fact_text(k))), None)
                if twin is None:
                    kept.append(c)
                elif split_fact(c)[0] >= split_fact(kept[twin])[0]:
                    kept[twin] = c
            if len(kept) != len(core):
                self.home.write_index(kept, topics)
                changed += 1
        for t in list(topics):
            if cancel is not None and cancel.is_set():
                raise Interrupted()
            if self.tidy(t, cancel):
                changed += 1
        if cancel is not None and cancel.is_set():
            raise Interrupted()
        return changed
