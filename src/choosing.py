"""Which features a request could be for, by what it means.

Each feature has its own words that it listens for (about(), see toolbox.py). They're quick and exact, but they
miss what's put differently: "I owe Priya the slides" is for the tasks, and has none of their words. So each
feature also has a few examples of what it's for (sounds_like). The small embedding model of recall.py says
which of those are closest to what you said, and whether small talk is closer still.

For now it only takes notes: nothing it finds is used. After an answer, at a quiet moment, it writes to
choices.json what you said, which features their words chose, which ones this would have added, and which
function was called. That shows whether it would help, before it may. To read them, with what was missed first:

    python src/choosing.py

Nothing in here needs the microphone, the voice or assistant.py.
"""

import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from recall import ALIKE
from store import JsonStore

MOST = 3             # features it chooses at most: a small model chooses better from few functions
LEAST = 0.5          # how close an example must be, from 0 to 1
KEEP_DAYS, KEEP = 30, 500   # how long the notes are kept, and how many
AT_ONCE = 8          # examples per call, so that a question of yours doesn't wait for all of them
TRY_AGAIN = 300      # seconds until it tries again when the embedding model didn't answer
# What no feature is for. One of these closer than any example of a feature: it's just conversation
CHAT = ("that's funny", "thank you, that helps", "I feel a bit tired today", "it was a nice day", "that's interesting", "you're right about that",
        "my brother is a teacher", "I like this song", "how does this work in general?", "explain this concept", "what does this word mean?",
        "what's the difference between these two things?", "what are the pros and cons?", "which of the two is better?", "what do people usually do?",
        "what's a good way to do this?", "how do I get better at this?", "give me some ideas", "write a poem", "write a short text about this",
        "rewrite this sentence", "translate this", "tell me a story", "how much is 12 times 8?")


class Choosing:
    def __init__(self, path, search, toolbox, note=print, on=True):
        """search: the NoteSearch, which has the embedding model and knows whether it can be used. on: may it take notes?"""
        self.search, self.toolbox, self.on = search, toolbox, on
        self.store = JsonStore(path, note=note, kind=list)
        self.waiting = []            # requests that still have to be written down
        self.forgot = False          # was the request about forgetting something?
        self.again = 0.0             # when to try that again, if the model didn't answer
        self.lock = threading.Lock()
        self.examples = None         # (the feature of each example, or None for small talk; their vectors)

    # ---------------------------------------------------------- choosing
    def _read_examples(self):
        listed = [(m, text) for m in self.toolbox.modules for text in getattr(m, "sounds_like", ())] + [(None, text) for text in CHAT]
        texts = [ALIKE + text for _, text in listed]
        vectors = [self.search._embed(texts[i:i + AT_ONCE], timeout=60) for i in range(0, len(texts), AT_ONCE)]
        self.examples = [m for m, _ in listed], np.concatenate(vectors)

    def fits(self, text):
        """[(feature, how close)], the closest first. Empty when it's more like small talk."""
        if self.examples is None:
            self._read_examples()
        whose, vectors = self.examples
        closeness = vectors @ self.search._embed([ALIKE + text[:1000]], timeout=15)[0]
        best = {}
        for module, score in zip(whose, closeness.tolist()):
            best[module] = max(score, best.get(module, 0.0))
        least = max(LEAST, best.pop(None))
        return sorted(((m, s) for m, s in best.items() if s > least), key=lambda x: -x[1])[:MOST]

    # ---------------------------------------------------------- taking notes
    def hear(self, text):
        """Call this before a request is handled, because what a feature listens for can change with it. None when it takes no notes."""
        if not self.on:
            return None
        self.toolbox.called, self.forgot = None, False
        return {"when": datetime.now().isoformat(timespec="seconds"), "said": text[:300], "words": [name(m) for m in self.toolbox.modules if m.about(text)]}

    def handled(self, request):
        """Call this after it, with what hear() returned."""
        if self.forgot:
            return  # it names what you want forgotten
        with self.lock:
            self.waiting = [*self.waiting, {**request, "called": self.toolbox.called}][-KEEP:]

    def due(self):
        return bool(self.waiting) and time.time() >= self.again

    def write(self):
        """Writes down the requests since last time, at a quiet moment."""
        with self.lock:
            requests, self.waiting = self.waiting, []
        if not requests or not self.search.ready:
            return
        try:
            for r in requests:
                r["meaning"] = {name(m): round(score, 2) for m, score in self.fits(r["said"])}
        except Exception:
            with self.lock:
                self.waiting, self.again = requests + self.waiting, time.time() + TRY_AGAIN
            raise
        since = (datetime.now() - timedelta(days=KEEP_DAYS)).isoformat()
        with self.store.lock:
            self.store.save([r for r in self.store.load() + requests if r["when"] >= since][-KEEP:])

    def forget(self, about):
        """What you want forgotten isn't kept here either. about(text): is it about that?"""
        self.forgot = True
        with self.lock:
            self.waiting = [r for r in self.waiting if not about(r["said"])]
        if any(about(r["said"]) for r in self.store.load()):
            self.store.change(lambda notes: notes.__setitem__(slice(None), [r for r in notes if not about(r["said"])]))


def name(module):
    return type(module).__name__


def added(request):
    """The features that only the meaning chose."""
    return [m for m in request.get("meaning", {}) if m not in request["words"]]


def report(notes):
    """The notes as text, for you to read."""
    if not notes:
        return "There are no notes yet. They're made while you use the assistant."
    missed = [r for r in notes if not r["called"] and added(r)]
    extra = [r for r in notes if r["called"] and added(r)]
    lines = [f"{len(notes)} requests. By their meaning, {len(missed) + len(extra)} would have had more features to choose from.",
             "", f"No function was called, and there could have been one ({len(missed)}):"]
    lines += [f"  {r['said']}\n      would add: {', '.join(added(r))}" for r in missed]
    lines += ["", f"A function was called, with more to choose from it could have been another ({len(extra)}):"]
    lines += [f"  {r['said']}\n      called: {r['called']}, would add: {', '.join(added(r))}" for r in extra]
    return "\n".join(lines)


if __name__ == "__main__":
    from home import default_home
    from paths import PROGRAM

    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else default_home(PROGRAM)
    print(report(JsonStore(folder / "choices.json", kind=list).load()))
