"""Scores what's learned from what you say, and which kind of note it makes of it, with real calls to Ollama. Not part of the
test run.

    python tests/eval_notes.py [gemma4:e4b]

All people and plans are made up, and it works in a temporary folder, never in your own.
"""

import re
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import home as home_module  # noqa: E402
from memory import Memory, details, fact_text  # noqa: E402

KNOWN = ["[2026-12-01 10:00 | plan, open] Is going to Lisbon in May.", "[2026-12-01 10:00 | promise, open] Promised Ravi the slides for the board.", "[2026-12-01 10:00] Has a sister named Mia."]
SAID = [  # what you say, a word that has to be in the note (None: nothing should be learned), and its kind and status
    ("I prefer short answers in the morning", "short", "preference", ""),
    ("We're moving to Leeds in the spring", "Leeds", "plan", "open"),
    ("I promised Hanna I'd review her test plan by Friday", "Hanna", "promise", "open"),
    ("My brother Tom works at a hospital", "Tom", "", ""),
    ("The Lisbon trip is off, we cancelled it", "Lisbon", "plan", "done"),
    ("I sent Ravi the slides this morning, so that's done", "Ravi", "promise", "done"),
    ("What's the capital of Peru?", None, "", ""),
    ("I'm allergic to peanuts", "peanut", "", ""),
    ("I can't stand meetings before nine", "nine|9", "preference", ""),
]


def main():
    model = sys.argv[1] if len(sys.argv) > 1 else "gemma4:e4b"
    learned = kinds = 0
    started = time.time()
    for said, word, kind, status in SAID:
        home = home_module.Home(Path(tempfile.mkdtemp()) / "home", Path(tempfile.mkdtemp()))
        home.write_topic("life.md", KNOWN)
        home.write_index(["Name is Sam."], {"life.md": "Trips, promises and family."})
        memory = Memory(home, model, MagicMock(note=print), "Jarvis")
        memory.learn_from([(said, "Noted.")], None, "A talk")
        core, topics = home.read_index()
        there = [n for n in [*core, *(f for t in topics for f in home.topic_facts(t))]]
        new = [n for n in there if n not in KNOWN and n != "Name is Sam."]
        mine = next((n for n in new if word and re.search(word, fact_text(n), re.I)), None)
        found = mine is not None if word else not new
        right = found and (not word or (details(mine).kind, details(mine).status) == (kind, status))
        old = [n for n in KNOWN if n in there and word and status == "done" and word in n]
        learned, kinds = learned + found, kinds + (right and not old)
        print(f"{'ok  ' if right and not old else 'KIND' if found else 'MISS'} {said}\n        {new}" + (f"  STILL THERE: {old}" if old else ""), flush=True)
    print(f"learned {learned} of {len(SAID)}, kind right {kinds} of {len(SAID)}, {(time.time() - started) / len(SAID):.0f}s each")


if __name__ == "__main__":
    main()
