"""Does "forget about ..." find the right note, in any words? Tried on the real embedding model.

    python tests/eval_forget.py

Not run by pytest, because it needs Ollama. It uses the made-up notes of eval_memory.py."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

from eval_memory import CORE, TOPICS  # (this also replaces the sound modules)

import home as home_module
from memory import Memory, fact_text

NAP = "Sam's uncle sleeps at 2 p.m. daily."
# (what's asked, a piece of the note that's meant or None)
ASKED = [
    ("sleeping time of my uncle", "sleeps at 2"), ("my uncle's sleep schedule", "sleeps at 2"),
    ("when my uncle naps", "sleeps at 2"), ("my uncle's nap", "sleeps at 2"),
    ("the wheel for my bike", "rear wheel"), ("my nut allergy", "peanuts"), ("my coffee preference", "dark roast"),
    ("the wedding of my cousin", "Mateo"), ("the insurance of the house", "insurance"), ("my back pain", "back pain"),
    ("my passport", "passport"), ("the football shoes for Leo", "football boots"), ("my holiday in Portugal", "Lisbon"),
    ("my trip to Japan", None), ("my gym membership", None), ("my car insurance", None),
    ("my uncle's exam", None), ("the last paragraph", None), ("my wife's birthday", None),
]


def main():
    right = asked = wrong = 0
    for phrase, meant in ASKED:
        with tempfile.TemporaryDirectory() as folder:
            home = home_module.Home(Path(folder) / "Assistant", Path(folder))
            for topic, (_, notes) in TOPICS.items():
                home.write_topic(topic, [f"[2026-12-01 10:00] {n}" for n in notes + ([NAP] if topic == "family.md" else [])])
            home.write_index([f"[2026-12-01 10:00] {c}" for c in CORE], {t: d for t, (d, _) in TOPICS.items()})
            memory = Memory(home, "gemma4:e2b", MagicMock(), "Jarvis")
            memory.search.ready = True
            gone = [fact_text(n) for n in memory.forget(phrase)]
            maybe = [fact_text(n) for n in memory.maybe]
        ok = bool(meant and gone and all(meant in n for n in gone)) or not meant and not gone
        right, asked = right + (ok and not maybe), asked + bool(maybe)
        wrong += not ok and not maybe
        print(f"{'ok   ' if ok and not maybe else 'asks ' if maybe else 'WRONG'} {phrase:32} {gone or maybe}")
    print(f"\n{right} right at once, {asked} asked about, {wrong} wrong, of {len(ASKED)}")


if __name__ == "__main__":
    sys.exit(main())
