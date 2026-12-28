"""What's going on in your life that it asks about later (a sick child, an exam), kept in care.json, and
making sure that something you've closed stays closed.

Two descriptions of the same thing are recognized by meaning (Likeness in recall.py), so there's one entry
for each thing, however it's worded. An entry you've closed stays in the file for a while on purpose: it's
how the assistant knows not to bring the same thing up again, from here or from its other notes.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import json
import os
import re
import shutil
import threading
from datetime import datetime, timedelta

from recall import Likeness, about_someone, words
from wording import QUESTION

CARE_KEEP_DAYS = 21           # something to follow up on (a sick child, an exam) is kept at most this long
CARE_MAX_ASKS = 3             # ... and asked about at most this many times, never twice in one day
CLOSED_KEEP_DAYS = 30         # then an entry that's over, or that it stopped asking about, is deleted
CARE_MOST = 40                # entries in the file
JUST_ASKED = timedelta(minutes=15)  # how long "forget about it" can mean what it asked you about
SAME = 0.775                  # this alike, two descriptions are about the same thing (measured: tests/eval_care.py)
TOUCHES = 0.7                 # this alike, a note or a line of the journal is about it too

CARE_ITEM_SCHEMA = {"type": "array", "items": {
    "type": "object", "required": ["about", "said", "ask", "offer", "importance"],
    "properties": {"about": {"type": "string"}, "said": {"type": "string"}, "ask": {"type": "string"},
                   "offer": {"type": "string"}, "importance": {"type": "integer"}, "noted": {"type": "string"}}}}


def care_instructions(user, open_items):
    """The part of a learning prompt that finds things worth following up on."""
    listing = "\n".join(f"{i}. {it['about']}" for i, it in enumerate(open_items, 1)) or "(none)"
    out = (
        f"Also give 'care': things going on in {user}'s life that a close friend would remember and "
        "check on later: someone unwell or hurt (them, their family, a pet), stress or a worry, an "
        "upcoming exam, interview, deadline, appointment, trip or big event. A person alone ('Wife') is "
        "not one: something has to be going on. For each: 'about', a "
        f"short note of who and what (e.g. 'Son is sick with a fever.'); 'said', the words of {user} "
        "that show it, copied exactly; 'ask', the warm question to "
        f"ask {user} about it next time, spoken to them as 'you' (e.g. 'How is your son feeling "
        "today? Is the fever coming down?'); 'offer', one concrete way you, a voice assistant on "
        "their computer, could help, spoken to them (e.g. 'I can remind you when his next dose is "
        "due, or look up what helps a fever.'); 'importance' 1 to 3 (3 = health, family or "
        "something big). Leave out what only the assistant said, what is over or better, and anything "
        "already on the open list below. Return an empty list if there's nothing.\n"
    )
    return out + f"\nOpen care items:\n{listing}"


_YOURS = re.compile(r"\b(?:my|our|i|i'm|i've|we)\b", re.I)


def was_said(quote, said):
    """Are these words, or nearly all of them, in one of the things you said? "What helps against a fever?"
    doesn't say that anybody has one."""
    if QUESTION.match(quote) and not _YOURS.search(quote.replace("\u2019", "'")):
        return False
    quote = words(quote)
    return bool(quote) and any(len(quote & words(s)) >= 0.7 * len(quote) for s in said)


def _when(stamp):
    try:
        return datetime.strptime(str(stamp)[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def _stamp(now=None):
    return f"{now or datetime.now():%Y-%m-%d %H:%M}"


class Care:
    """Things going on in your life that a friend would ask about later: someone who's unwell, an
    exam, an interview, a trip, a worry. Kept in care.json (yours to read and edit).

    They're found while memory is learned. The daily greeting asks about the most important open
    one and offers to help; a check-in may ask about another. Each is asked about at most once a
    day, and it's closed when you say it's over or better, or that you don't want to be asked about it.
    It also stops after CARE_MAX_ASKS asks, or after CARE_KEEP_DAYS days."""

    def __init__(self, home, likeness=None):
        self.path = home.care_path
        self.likeness = likeness or Likeness()
        self.lock = threading.RLock()

    # ---- the file
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["items"] = [it for it in data.get("items") or [] if isinstance(it, dict) and it.get("about")]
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

    def tidy(self, now=None):
        """One entry for each thing: merges the ones about the same thing, and drops the ones with nothing
        to ask about ('Wife') and the ones that ended long ago. If any of the merged ones was closed, so is
        what's left. The first time something is merged, the file as it was is kept as
        care.before-merge.json. Returns how many entries went."""
        now = now or datetime.now()
        with self.lock:
            data = self._load()
            kept = []
            for it in data["items"]:
                if (about_someone(it["about"]) and not it.get("done")) or self._expired(it, now):
                    continue
                same = self._same(it["about"], kept)
                if not same:
                    kept.append(dict(it))
                    continue
                old = same[0]
                newer = it if str(it.get("noted", "")) >= str(old.get("noted", "")) else old
                merged = {**old, **newer, "asks": max(int(old.get("asks", 0)), int(it.get("asks", 0))),
                          "last_asked": max(str(old.get("last_asked", "")), str(it.get("last_asked", "")))}
                for key in ("done", "why"):
                    if value := old.get(key) or it.get(key):
                        merged[key] = value
                old.clear()
                old.update(merged)
            gone = len(data["items"]) - len(kept)
            if gone:
                backup = self.path.with_name("care.before-merge.json")
                if not backup.exists():
                    shutil.copy(self.path, backup)
                data["items"] = kept
                self._store(data)
        return gone

    # ---- which entries
    @staticmethod
    def _live(it, now):
        noted = _when(it.get("noted", "")) or now
        return (not it.get("done") and int(it.get("asks", 0)) < CARE_MAX_ASKS
                and now - noted <= timedelta(days=CARE_KEEP_DAYS))

    def _expired(self, it, now):
        """Can it be deleted? What you asked not to be asked about is kept, so that it stays that way."""
        if it.get("why") == "asked" or self._live(it, now):
            return False
        last = max(filter(None, (_when(it.get(k) or "") for k in ("done", "noted", "last_asked"))), default=now)
        return now - last > timedelta(days=CLOSED_KEEP_DAYS)

    def _same(self, about, items, least=SAME):
        """The items that are about this too, the closest first."""
        scores = self.likeness.scores([about], [it["about"] for it in items])[0] if items else []
        return [it for score, it in sorted(zip(scores, items), key=lambda x: -x[0]) if score >= least]

    def open_items(self, now=None):
        now = now or datetime.now()
        with self.lock:
            return [it for it in self._load()["items"] if self._live(it, now)]

    def closed_items(self):
        with self.lock:
            return [it for it in self._load()["items"] if it.get("done")]

    def not_closed(self, texts):
        """The texts (notes, lines of the journal, sentences) that aren't about something you've closed:
        what's left to start a conversation with."""
        texts = list(texts)
        closed = [it["about"] for it in self.closed_items()]
        if not closed or not texts:
            return texts
        # a line of the journal can be about several things, so its parts count as well
        parts = [(i, part) for i, t in enumerate(texts) for part in {t, *re.split(r"[,;.] |\band\b", t)} if len(part.split()) > 1]
        scores = self.likeness.scores([part for _, part in parts], closed) if parts else []
        about_it = {i for (i, _), score in zip(parts, scores) if max(score) >= TOUCHES}
        return [t for i, t in enumerate(texts) if i not in about_it]

    def matching(self, text):
        """The 'about' of each open entry that this is about."""
        return [it["about"] for it in self._same(text, self.open_items())]

    def alike(self, notes, abouts):
        """The notes that say the same thing as one of these."""
        if not notes or not abouts:
            return []
        return [n for n, score in zip(notes, self.likeness.scores(notes, abouts)) if max(score) >= SAME]

    def comes_from(self, item, said):
        """Did you say this yourself? The model also gives things it only saw in its own notes, or that the
        assistant asked about, and those used to come back as new. said: what you said."""
        if str(item.get("said", "")).strip():
            return was_said(str(item["said"]), said)
        told = [s for s in said if was_said(s, [s])]  # it forgot to quote you
        return any(max(score) >= TOUCHES for score in self.likeness.scores(told, [str(item.get("about", ""))]))

    # ---- changes
    def add(self, items, seeded=None, again=None):
        """items: dicts {about, ask, offer, importance, noted?}. The same thing mentioned again is refreshed
        rather than added twice. Something you've closed stays closed, unless again(what it was, what it is
        now) says that it started again or that something new happened. Returns the 'about' of each new item."""
        added = []
        for it in items:
            about = str(it.get("about", "")).strip()
            if len(about) < 4 or about_someone(about):
                continue
            try:
                importance = max(1, min(3, int(it.get("importance") or 2)))
            except (TypeError, ValueError):
                importance = 2
            entry = {"about": about, "ask": str(it.get("ask", "")).strip(),
                     "offer": str(it.get("offer", "")).strip(), "importance": importance,
                     "noted": it.get("noted") or _stamp()}
            with self.lock:
                known = self._load()["items"]
                same = self._same(about, known)
                near = self._same(about, [o for o in known if o.get("done")], TOUCHES)
            old = next((o for o in same if not o.get("done")), None) or next(iter(same), None)
            # "Son is well after school" isn't the same as "Son is sick", but no reason to ask about him again
            # either. Asked outside the lock, because it's a call to the chat model.
            if near and (not old or old.get("done")) and not (again and again(near[0]["about"], about)):
                continue
            with self.lock:
                data = self._load()
                now_there = next((o for o in data["items"] if old and o["about"] == old["about"]), None)
                if now_there and (not now_there.get("done") or old.get("done")):
                    now_there.update({k: v for k, v in entry.items() if v})
                    if old.get("done"):
                        for key in ("done", "why"):
                            now_there.pop(key, None)
                        now_there.update(asks=0, last_asked="")
                        added.append(about)
                elif not now_there:
                    data["items"].append({**entry, "asks": 0, "last_asked": ""})
                    added.append(about)
                self._store(data)
        with self.lock:
            data = self._load()
            if seeded is not None:
                data["seeded"] = seeded
            data["items"] = data["items"][-CARE_MOST:]
            self._store(data)
        return added

    def close(self, about, why="over", create=False):
        """Stops asking about this. why: 'over', or 'asked' when you don't want to be asked about it.
        create: also when it isn't in the file, so that it isn't picked up from the notes or the journal.
        Returns the 'about' of what's closed."""
        about = str(about).strip()
        if not about:
            return []
        with self.lock:
            data = self._load()
            found = self._same(about, [o for o in data["items"] if not o.get("done")])
            if why == "asked":  # it may have been over already: then it's kept for good from now on
                found += self._same(about, [o for o in data["items"] if o.get("done")])
            for o in found:
                o["done"] = o.get("done") or _stamp()
                if why == "asked":
                    o["why"] = "asked"
            closed = [o["about"] for o in found]
            if create and not found and not about_someone(about):
                data["items"].append({"about": about, "noted": _stamp(), "asks": 0, "last_asked": "",
                                      "done": _stamp(), "why": why})
                closed = [about]
            if closed:
                self._store(data)
        return closed

    def reopen(self, abouts):
        """Takes back a close(). An entry that was only made to keep something closed goes."""
        with self.lock:
            data = self._load()
            data["items"] = [o for o in data["items"] if o["about"] not in abouts or "ask" in o]
            for o in data["items"]:
                if o["about"] in abouts:
                    o.pop("done", None)
                    o.pop("why", None)
            self._store(data)

    # ---- asking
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
                    o["last_asked"] = _stamp()
            self._store(data)

    def meant(self, recent=(), now=None):
        """What "forget about it" is about: the open item that came up in what was just said, or that it
        asked about in the last minutes. None if there isn't one. recent: the last messages, oldest first."""
        now = now or datetime.now()
        # (also one that has now been asked about for the last time)
        with self.lock:
            items = [it for it in self._load()["items"] if not it.get("done")]
        if not items or not recent:
            return None
        for score in reversed(self.likeness.scores(recent, [it["about"] for it in items])):
            best = max(range(len(items)), key=score.__getitem__)
            if score[best] >= TOUCHES:
                return items[best]
        asked = [it for it in items if (when := _when(it.get("last_asked", ""))) and now - when <= JUST_ASKED]
        return max(asked, key=lambda it: it["last_asked"], default=None)
