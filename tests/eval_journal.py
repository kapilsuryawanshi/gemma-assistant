"""Prints the journal the assistant writes for a made-up day, with real calls to Ollama. Not part of the
test run.

    python tests/eval_journal.py                 the default model
    python tests/eval_journal.py gemma4:e2b      another one

The day has a lot of small talk, one topic that keeps coming back, and a running summary full of older
topics. A good journal has each thing that happened once, and nothing from the summary.
"""

import re
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

from conversation import Conversation  # noqa: E402
from home import Home  # noqa: E402

SUMMARY = ("Kapil is building a greenhouse monitor in Python and wants its alerts to sound natural. Jarvis manages "
           "his tasks and reminders, including a reminder to book his brother's flight. Kapil asked Jarvis to "
           "be more sarcastic. On Monday he wants to look at the humidity sensor.")
UNPROMPTED = "(Jarvis spoke up on its own: checkin)"
DAY = [
    ("09:05", "Good morning Jarvis.", "Good morning, Kapil. The greenhouse awaits its master."),
    ("09:06", "What time is it?", "It's 9:06."),
    ("09:20", "I'm going to work on the greenhouse monitor now.", "Splendid. The tomatoes are thrilled."),
    ("09:48", "Which command undoes my last git commit but keeps the changes?", "git reset --soft HEAD~1. Your changes stay staged."),
    ("09:49", "Great, thanks.", "Any time."),
    ("10:15", "Can you hear me?", "Loud and clear."),
    ("10:30", UNPROMPTED, "How is the greenhouse monitor coming along? And your brother's flight is still not booked."),
    ("10:31", "Still working on it.", "Take your time. The basil isn't going anywhere."),
    ("11:10", "I fixed the bug where the alerts were sent twice.", "One alert instead of two. The tomatoes can sleep again."),
    ("11:12", "Tell me a joke.", "I'd tell you one about UDP, but you might not get it."),
    ("11:40", "I've decided to store the readings in SQLite instead of CSV files.", "A sensible upgrade."),
    ("12:05", "Going for lunch.", "Enjoy it."),
    ("13:30", UNPROMPTED, "Welcome back. Your brother's flight still needs booking, by the way."),
    ("13:31", "Yeah, later.", "Later it is."),
    ("14:00", "How warm should a greenhouse be for tomatoes at night?", "Around 16 degrees Celsius. Below 10 they stop setting fruit."),
    ("14:10", "Testing, testing.", "Reading you."),
    ("15:00", "I'm working on the greenhouse monitor again.", "I had my suspicions."),
    ("15:45", "I moved the readings into SQLite, it's done and it works.", "Congratulations, no more CSV archaeology."),
    ("16:20", "I booked my brother's flight, he lands on January 9.", "Good. I'll stop mentioning it."),
    ("16:25", "What's the weather like on Mars?", "Cold, about minus 60 on average. Pack a coat."),
    ("17:00", "Can you be a bit funnier?", "I'll try. No promises, no refunds."),
    ("17:30", "The demo to Meera went badly, the humidity sensor stopped sending data.", "That's unlucky. Want to go through what happened?"),
    ("17:35", "Tomorrow I'll replace the sensor's cable first.", "Good plan. Cables are usually guilty."),
    ("18:00", "That's it for today, bye.", "Good night, Kapil."),
]
# what happened, and entries that would be wrong
HAPPENED = {"fixed the double alerts": r"alert|twice", "decided on SQLite": r"decided.*sqlite", "SQLite is done": r"(moved|finish|complet|migrat|done|works).*sqlite|sqlite.*(done|works|complet)",
            "flight booked": r"booked.*flight|flight.*(booked|january|9)", "the demo went badly": r"demo", "plan for tomorrow": r"cable",
            "git or tomatoes looked up": r"git|16"}
WRONG = r"conversation|discuss|talked|is working|sarcas|funnier|joke|mars|monday|testing|good morning|lunch|not booked"


def main():
    folder = Path(tempfile.mkdtemp())
    home = Home(folder / "Assistant", folder)
    home.user_name = lambda: "Kapil"
    convo = Conversation(home, sys.argv[1] if sys.argv[1:] else "gemma4:e2b", MagicMock(note=print), "Jarvis")
    convo.summary, day = SUMMARY, date(2026, 12, 21)
    turns = [{"role": role, "content": text, "time": f"Mon {at}", "date": day.isoformat()}
             for at, said, reply in DAY for role, text in (("user", said), ("assistant", reply))]
    started = time.time()
    for i in range(0, len(turns), 2):  # as it goes during the day: folded in as soon as there's enough
        convo.turns += turns[i:i + 2]
        while convo.needs_compaction():
            convo.compact()
    while convo.turns:  # and the rest, which would be folded in the next day
        convo.turns += [{"role": "user", "content": "", "time": "Tue 09:00", "date": "2026-12-22"}] * (13 - len(convo.turns)) \
            if len(convo.turns) < 13 else []
        if not any(t["content"] for t in convo.turns):
            break
        convo.compact()
    lines = home.read_journal(day)
    print(f"\n{len(lines)} entries in {time.time() - started:.0f}s")
    for ln in lines:
        print(("WRONG " if re.search(WRONG, ln, re.I) else "      ") + ln)
    for what, pattern in HAPPENED.items():
        hits = sum(bool(re.search(pattern, ln, re.I)) for ln in lines)
        print(f"{'ok' if hits else 'MISSED'}: {what} ({hits})")


if __name__ == "__main__":
    main()
