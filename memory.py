"""What it remembers about you: learning notes from conversations, finding the ones a question needs,
tidying, forgetting and restoring them (Memory), and what to ask you about later (Care).

The files themselves are read and written by home.py. Nothing in here needs the microphone, the voice
or assistant.py.
"""

import difflib
import json
import os
import re
import threading
from datetime import datetime, timedelta

from ollama_client import Interrupted, ollama_chat, ollama_json
from recall import NoteSearch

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
CARE_KEEP_DAYS = 21           # something to follow up on (a sick child, an exam) is kept at most this long
CARE_MAX_ASKS = 3             # ... and asked about at most this many times, never twice in one day

# A "fact" that's only the state of a reminder ("The reminder for eating fruit is set for today").
REMINDER_NOTE = re.compile(r"\b(?:the|an?|this|that) (?:\w+ ){0,3}reminder\b|"
                           r"\breminders? (?:is|are|was|were|to|for|about|set|at)\b", re.I)


def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower().replace(".md", "")).strip("-")[:40]
    return s or "general"


def norm(fact):
    return re.sub(r"[^a-z0-9 ]", "", fact.lower()).strip()


# Every memory note is stored with when it was noted: "- [2026-12-23 01:02] Has a sister named Priya."
# (Notes without a date, from older versions or added by hand, still work.)
STAMP = re.compile(r"^\[(\d{4}-\d{2}-\d{2})(?: (\d{2}:\d{2}))?\]\s*")


def stamp_now():
    return f"{datetime.now():%Y-%m-%d %H:%M}"


def stamped(text, when=None):
    return f"[{when or stamp_now()}] {text}"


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
    """A note as the model sees it: '(noted 2026-12-23) Has a sister named Priya.'"""
    when, text = split_fact(line)
    return f"(noted {when[:10]}) {text}" if when else text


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


def plain_words(text):
    """The words of a text in lower case, without punctuation or a possessive 's. (The ranges keep
    accents and Indian vowel signs, which \\w leaves out, inside their word.)"""
    words = re.split(r"[^\w'\u0300-\u036f\u0900-\u0dff]+", text.lower().replace("\u2019", "'"))
    return [w for w in (re.sub(r"'s$", "", w.strip("'_")) for w in words) if w]


def same_word(a, b):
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
    return bool(words) and all(any(same_word(w, h) for h in have) for w in words)


CARE_ITEM_SCHEMA = {"type": "array", "items": {
    "type": "object", "required": ["about", "ask", "offer", "importance"],
    "properties": {"about": {"type": "string"}, "ask": {"type": "string"}, "offer": {"type": "string"},
                   "importance": {"type": "integer"}, "noted": {"type": "string"}}}}


def care_instructions(user, open_items, with_done=True):
    """The part of a learning prompt that finds things worth following up on."""
    listing = "\n".join(f"- {it['about']}" for it in open_items) or "- (none)"
    out = (
        f"Also give 'care': things going on in {user}'s life that a close friend would remember and "
        "check on later: someone unwell or hurt (them, their family, a pet), stress or a worry, an "
        "upcoming exam, interview, deadline, appointment, trip or big event. For each: 'about', a "
        "short note of who and what (e.g. 'Son is sick with a fever.'); 'ask', the warm question to "
        f"ask {user} about it next time, spoken to them as 'you' (e.g. 'How is your son feeling "
        "today? Is the fever coming down?'); 'offer', one concrete way you, a voice assistant on "
        "their computer, could help, spoken to them (e.g. 'I can remind you when his next dose is "
        "due, or look up what helps a fever.'); 'importance' 1 to 3 (3 = health, family or "
        "something big). Leave out anything already on the open list below. Return an empty list "
        "if there's nothing.\n"
    )
    if with_done:
        out += ("Also give 'care_done': open items that the conversation shows are over or better "
                "(e.g. 'he's fine now'), copied exactly from the list; otherwise an empty list.\n")
    return out + f"\nOpen care items:\n{listing}"


class Care:
    """Things going on in your life that a friend would ask about later: someone who's unwell, an
    exam, an interview, a trip, a worry. Kept in care.json (yours to read and edit).

    They're found while memory is learned. The daily greeting asks about the most important open
    one and offers to help; a check-in may ask about another. Each is asked about at most once a
    day, and it's dropped when you say it's over or better, after CARE_MAX_ASKS asks, or after
    CARE_KEEP_DAYS days."""

    def __init__(self, home):
        self.path = home.care_path
        self.lock = threading.Lock()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("items", [])
                return data
        except (OSError, ValueError):
            pass
        return {"seeded": False, "items": []}

    def _store(self, data):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    @property
    def seeded(self):
        """Have the notes from before care.json existed been looked through once?"""
        with self.lock:
            return bool(self._load().get("seeded"))

    def mark_seeded(self):
        with self.lock:
            data = self._load()
            data["seeded"] = True
            self._store(data)

    @staticmethod
    def _live(it, now):
        try:
            noted = datetime.strptime(str(it.get("noted", ""))[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            noted = now
        return (not it.get("done") and int(it.get("asks", 0)) < CARE_MAX_ASKS
                and now - noted <= timedelta(days=CARE_KEEP_DAYS))

    def open_items(self, now=None):
        now = now or datetime.now()
        with self.lock:
            return [it for it in self._load()["items"] if self._live(it, now)]

    def add(self, items, seeded=None):
        """items: dicts {about, ask, offer, importance, noted?}. The same worry mentioned again is
        refreshed rather than added twice. Returns the 'about' of each new item."""
        added = []
        with self.lock:
            data = self._load()
            for it in items:
                about = str(it.get("about", "")).strip()
                if len(about) < 4:
                    continue
                try:
                    importance = max(1, min(3, int(it.get("importance") or 2)))
                except (TypeError, ValueError):
                    importance = 2
                entry = {"about": about, "ask": str(it.get("ask", "")).strip(),
                         "offer": str(it.get("offer", "")).strip(), "importance": importance,
                         "noted": it.get("noted") or stamp_now(), "asks": 0, "last_asked": ""}
                same = next((o for o in data["items"]
                             if not o.get("done") and similar(o["about"], about) >= 0.75), None)
                if same:
                    same.update({k: entry[k] for k in ("about", "ask", "offer", "importance", "noted")
                                 if entry[k]})
                    continue
                data["items"].append(entry)
                added.append(about)
            if seeded is not None:
                data["seeded"] = seeded
            data["items"] = data["items"][-40:]
            self._store(data)
        return added

    def resolve(self, abouts):
        """Mark items as over ('he's better now'). Returns how many."""
        n = 0
        with self.lock:
            data = self._load()
            for a in abouts:
                for o in data["items"]:
                    if not o.get("done") and similar(o["about"], str(a)) >= 0.75:
                        o["done"] = stamp_now()
                        n += 1
            if n:
                self._store(data)
        return n

    def pick(self, now=None):
        """The open item to ask about now: not yet asked today, most important, then newest."""
        now = now or datetime.now()
        today = f"{now:%Y-%m-%d}"
        items = [it for it in self.open_items(now) if not str(it.get("last_asked", "")).startswith(today)]
        if not items:
            return None
        return max(items, key=lambda it: (it.get("importance", 2), str(it.get("noted", ""))))

    def mark_asked(self, about):
        with self.lock:
            data = self._load()
            for o in data["items"]:
                if o["about"] == about:
                    o["asks"] = int(o.get("asks", 0)) + 1
                    o["last_asked"] = stamp_now()
            self._store(data)


class Memory:
    """Skill-style memory: an index that's always read, topic files loaded only when relevant."""

    def __init__(self, home, model, presence, name):
        self.home, self.model, self.presence = home, model, presence
        self.lock = threading.RLock()
        self.care = Care(home)   # things to ask about later (a sick child, an exam)
        self.recent_topics = {}  # the notes chosen last time, by topic (check-ins use them too)
        self.search = NoteSearch(self._searchable, lambda: self.model, presence)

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
                if fact_text(f) in wanted and len(for_prompt(f)) <= budget:
                    notes.insert(0, for_prompt(f))
                    budget -= len(notes[0]) + 1
            if notes:
                out.append(" ".join([line, *notes]))
        return "\n".join(out)

    # ---- saving
    @staticmethod
    def _merge(lines, fact, replaces, stamp):
        """Add a note (dated) to a list of notes. Returns (new list, what happened):
        'new'; 'updated' (it replaced an outdated note, which is removed); 'confirmed' (an old note
        says the same thing: that note gets today's date instead of a copy); or None (nothing to do)."""
        out, dropped = list(lines), False
        if replaces:  # the one note closest to what the model named is the outdated one
            scores = [similar(fact_text(ln), replaces) for ln in out]
            best = max(range(len(out)), key=scores.__getitem__, default=None)
            if best is not None and scores[best] >= 0.85:
                out.pop(best)
                dropped = True
        for i, ln in enumerate(out):
            if same_note(fact, fact_text(ln)):
                out.pop(i)
                out.append(stamped(fact_text(ln), stamp))  # confirmed again: newer date, at the end
                return out, ("updated" if dropped else "confirmed")
        out.append(stamped(fact, stamp))
        return out, ("updated" if dropped else "new")

    def save(self, items, cancel=None, tidy=True):
        """items: list of dicts {fact, topic, topic_description, core, replaces}. Every note is
        stored with the date and time it was noted. A note that's already there (even reworded a
        little) isn't added twice; its date is refreshed. 'replaces' names an outdated note to
        remove. Returns the notes that are new or updated."""
        saved, stamp = [], stamp_now()
        with self.lock:
            core, topics = self.home.read_index()
            touched = set()
            for it in items:
                fact = str(it.get("fact", "")).strip().lstrip("-• ").strip()
                if len(fact) < 4:
                    continue
                replaces = str(it.get("replaces") or "").strip()
                replaces = re.sub(r"^[-\s]*\([^)]*\)\s*", "", replaces)  # without a copied "(topic, date)"
                if it.get("core"):
                    core, what = self._merge(core, fact, replaces, stamp)
                    if what in ("new", "updated"):
                        saved.append(fact)
                    continue
                if any(same_note(fact, fact_text(c)) for c in core):
                    continue  # already a core fact
                topic_file = slugify(str(it.get("topic") or "general")) + ".md"
                facts, what = self._merge(self.home.topic_facts(topic_file), fact, replaces, stamp)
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

    def _fact_schema(self, care=False):
        schema = {"type": "object", "required": ["facts"], "properties": {"facts": {"type": "array", "items": {
            "type": "object", "required": ["fact", "topic", "core"],
            "properties": {"fact": {"type": "string"}, "topic": {"type": "string"},
                           "topic_description": {"type": "string"}, "core": {"type": "boolean"},
                           "replaces": {"type": "string"}}}}}}
        if care:  # also: things to follow up on, and ones that are over
            schema["required"] = ["facts", "care", "care_done"]
            schema["properties"]["care"] = CARE_ITEM_SCHEMA
            schema["properties"]["care_done"] = {"type": "array", "items": {"type": "string"}}
        return schema

    def _known_block(self, leave_out=None):
        """What's already known, newest first, so the learner doesn't note anything twice."""
        core, topics = self.home.read_index()
        notes = [(split_fact(c)[0], "core", fact_text(c)) for c in core]
        for t in topics:
            notes += [(split_fact(f)[0], t[:-3], fact_text(f)) for f in self.home.topic_facts(t) if fact_text(f) != leave_out]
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
            "(e.g. 'Has a sister named Priya.'); 'topic' as one existing topic name when it fits, "
            "otherwise a new short lowercase topic name like 'health', 'travel', 'hobbies'; "
            "'topic_description' as one line describing a NEW topic's contents (empty for existing); "
            "'core' true only for a few fundamental identity facts (name, where they live, "
            "occupation, closest family), otherwise false; 'replaces' as the text of an already-known "
            "fact that this one updates or contradicts (a new job, a move, a changed plan), copied "
            "exactly as listed above, otherwise an empty string. Never list a fact that's already "
            "known, even in other words."
        )

    def learn_from(self, exchanges, cancel=None):
        """exchanges: list of (user_text, reply). One model call for the whole batch."""
        convo = "\n".join(f"User: {u}\nAssistant: {a}" for u, a in exchanges)
        intro = (
            "You maintain long-term memory about the user of a voice assistant.\n\n"
            f"Recent exchanges:\n{convo}\n\n"
            "List NEW, lasting facts about the user that the USER stated or clearly implied: "
            "people in their life, pets, work, projects, preferences, routines, goals, health, "
            "plans, important dates. Skip questions, small talk, temporary moods and things only "
            "the assistant said. The assistant likes to joke and exaggerate: never take its jokes as facts. "
            "Return an empty list if there is nothing new."
        )
        try:
            prompt = (self._classify_prompt(intro) + "\n\n" +
                      care_instructions(self.home.user_name(), self.care.open_items()))
            out = ollama_json(self.model, prompt, self._fact_schema(care=True), cancel)
            added = self.care.add(out.get("care", [])[:3])
            if added:
                self.presence.note("[care] will check in about: " + " | ".join(added))
            done = self.care.resolve(out.get("care_done", []))
            if done:
                self.presence.note(f"[care] {done} thing{'s' if done != 1 else ''} resolved")
            # reminders are kept in reminders.json; a note about one is soon wrong
            facts = [f for f in out.get("facts", []) if not REMINDER_NOTE.search(str(f.get("fact", "")))]
            return self.save(facts[:8], cancel)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[memory] skipped: {e}")
            return []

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
                  care_instructions(user, self.care.open_items(), with_done=False) +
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

    def forget(self, phrase):
        """Remove the notes that contain every meaningful word of the phrase, and return them. A
        phrase that names nothing ("it", "everything") removes nothing. The notes are saved to
        forgotten.json first, so unforget() can put them back; if that fails, nothing is removed."""
        words = forget_words(phrase)
        if not words:
            return []
        with self.lock:
            core, topics = self.home.read_index()
            files = {None: core, **{t: self.home.topic_facts(t) for t in topics}}  # None = core facts
            gone = [{"topic": t, "description": topics.get(t, ""), "position": i, "note": f}
                    for t, facts in files.items() for i, f in enumerate(facts) if note_matches(words, f)]
            if not gone:
                return []
            self._store_forgotten(self._load_forgotten() +
                                  [{"when": stamp_now(), "phrase": phrase.strip(), "notes": gone}])
            for t in {g["topic"] for g in gone}:
                keep = [f for f in files[t] if not note_matches(words, f)]
                if t is None:
                    core = keep
                elif keep:
                    self.home.write_topic(t, keep)
                else:
                    (self.home.memories / t).unlink(missing_ok=True)
                    topics.pop(t)
            self.home.write_index(core, topics)
        return [g["note"] for g in gone]

    def unforget(self):
        """Put back the notes removed by the latest forget(), where they were. Asking again goes one
        request further back. Returns the notes it put back."""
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
        return restored

    def forgot_just_now(self):
        """Was something forgotten in the last few minutes? (Then a bare "undo" means that.)"""
        since = f"{datetime.now() - timedelta(minutes=UNDO_FORGET_MINUTES):%Y-%m-%d %H:%M}"
        with self.lock:
            return any(b["when"] >= since for b in self._load_forgotten()[-1:])

    def _load_forgotten(self):
        """The forget requests that can still be undone, oldest first."""
        cutoff = f"{datetime.now() - timedelta(days=FORGOTTEN_KEEP_DAYS):%Y-%m-%d %H:%M}"
        try:
            data = json.loads(self.home.forgotten_path.read_text(encoding="utf-8"))
            return [b for b in data if b["when"] >= cutoff and b["notes"]]
        except FileNotFoundError:
            return []
        except (ValueError, TypeError, KeyError) as e:
            self.presence.note(f"[memory] ignoring {self.home.forgotten_path.name} ({e})")
            return []

    def _store_forgotten(self, batches):
        path = self.home.forgotten_path
        if not batches:
            path.unlink(missing_ok=True)
            return
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(batches, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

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
            dates = [split_fact(facts[i - 1])[0] for i in n.get("from", []) if 1 <= i <= len(facts)]
            if text:
                merged.append((max(dates, default=""), text))  # '' = no date known (an older note)
        # Safety: a model that returns nothing, or throws most notes away, is ignored.
        if not merged or len(merged) > len(facts) or len(merged) < len(facts) // 3:
            return False
        merged.sort(key=lambda n: n[0])  # oldest first, as in the file
        new = [stamped(text, when) if when else text for when, text in merged]
        if [fact_text(f) for f in new] == [fact_text(f) for f in facts]:
            return False  # nothing to merge
        with self.lock:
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
