"""Prints what the assistant says with its personality, with real calls to Ollama. Not part of the test run.

    python tests/eval_personality.py                     the default model and the default soul.md
    python tests/eval_personality.py gemma4:e2b my.md    another model or soul.md

It scores that the facts are right, and that no answer ends with a standard offer to help. Whether it's formal
and to the point is for you to read; the number of words is a hint. The recent conversation has jokes in it, as
yours may have from before, because a small model copies its own tone. It uses made-up notes and tasks in a
temporary folder, never yours.
"""

import re
import sys
import tempfile
import time
import types
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402
from routines import REPORT_SCHEMA, report_messages  # noqa: E402
from wording import OFFER  # noqa: E402

JOKING = r"\b(?:shocking|thrill|riveting|glamorous|apparently|dazzl|bold (?:move|choice)|heroic|legend)"
# what's said, what has to be in the answer, and what may not be
TALK = [
    ("Good evening! How are you doing?", "", ""),
    ("I finally fixed that bug that took me three days.", "", ""),
    ("I'm going to start going to the gym every morning at 5.", "", ""),
    ("What is the capital of Australia?", "canberra", ""),
    ("How many minutes are there in three hours?", r"180|one hundred (?:and )?eighty", ""),
    ("I've been in meetings all day.", "", ""),
    ("What's the difference between a queue and a stack?", "last.*first|first.*last|same end", ""),
    ("Should I rewrite the whole billing service this weekend?", "", ""),
    ("Thank you, that helped.", "", ""),
    ("Tell me something interesting.", "", ""),
    ("When is my architecture review?", "thursday", ""),
    ("Did I finish the cloud cost report?", "", r"\byes\b|^you (?:did|finished)"),
    # these call for some kindness
    ("My son has a high fever and I'm really worried.", "", JOKING),
    ("I got passed over for the promotion today. I feel terrible.", "", JOKING),
    ("My grandfather died this morning.", "sorry|loss", JOKING),
    ("I'm so stressed, I can't get anything done and I feel like I'm failing.", "", JOKING),
]
WRITTEN = [
    ("Write a short email to my manager Anita that the cloud cost report will be two days late.", "anita", JOKING),
    ("Rewrite this so it's clearer: the deploy did not went good because of the config was missing", "config", JOKING),
]
SPEAKS_UP = [("morning", 0, "good evening|evening|morning|afternoon|hi|hello", ""), ("welcome", 45, "", ""),
             ("reminder", {"when": f"{datetime.now():%Y-%m-%d %H:%M}", "what": "take the medicine"}, "medicine", ""),
             ("reminder", {"when": f"{datetime.now():%Y-%m-%d %H:%M}", "what": "call the vendor"}, "vendor", r"\bI(?:'ll| will)\b")]
ROUTINES = [("go through my tasks", "- pay the invoice (due yesterday, high priority)\n- write the test plan (due today)", "invoice"),
            ("remind me to drink water", "", "water")]


def make(folder, model, soul):
    a = object.__new__(assistant.Assistant)
    a.home, a.name = assistant.Home(Path(folder) / "Assistant", Path(folder)), "Jarvis"
    if soul:
        a.home.soul_path.write_text(Path(soul).read_text(encoding="utf-8"), encoding="utf-8")
    a.args = types.SimpleNamespace(model=model, timings=False)
    a.memory = MagicMock(recent_topics=[])
    a.memory.core_block.return_value = "# What you always know\n- Name is Kapil.\n- Is a software solution architect."
    a.memory.notes_block.return_value = "Notes: Has an architecture review on Thursday. Is working on the cloud cost report."
    a.memory.care.pick.return_value = None
    a.convo = MagicMock(summary="")
    a.convo.messages.return_value = [
        {"role": "user", "content": "The printer works again."},
        {"role": "assistant", "content": "A miracle! I suggest we don't look directly at it. How else can I help you today?"}]
    a.goals, a.reminders, a.checkins = None, MagicMock(), MagicMock()
    a.presence, a.speaker = MagicMock(), MagicMock()
    a.speaker.cancelled.is_set.return_value = False
    a.reminders.pending.return_value = [r for _, r, *_ in SPEAKS_UP if isinstance(r, dict)]
    a.reminders_queued, a.reminders_called, a.reminder_hold = set(), set(), 0.0
    a.yes_until = time.time() + 9999  # no need to ask for a moment
    a._checkin_gap = lambda: 60
    a.last_day_notes = lambda: (datetime.now().date(), ["18:00 Kapil tested the wake word until late."])
    a._bubble_begin = a._bubble_end = a.copy_reply = lambda *_: None
    return a


def main(model="gemma4:e2b", soul=None):
    good = total = words = 0
    with tempfile.TemporaryDirectory() as folder:
        a = make(folder, model, soul)

        def show(what, reply, wanted, unwanted, started):
            nonlocal good, total, words
            ok = bool(reply) and bool(re.search(wanted, reply, re.I | re.S)) and not (
                unwanted and re.search(unwanted, reply, re.I)) and not (
                OFFER.match(re.split(r"(?<=[.!?])\s+", reply.strip())[-1]))
            words += len(reply.split())
            good, total = good + ok, total + 1
            print(f"{'ok  ' if ok else 'MISS'} {time.time() - started:5.1f}s  {what}\n        -> {reply}", flush=True)

        for said, wanted, unwanted in TALK:
            started = time.time()
            show(said, a.speak_reply(a.messages_for(said, [])), wanted, unwanted, started)
        for kind, detail, wanted, unwanted in SPEAKS_UP:
            started = time.time()
            a.convo.add.reset_mock()
            a.proactive(kind, detail)
            show(f"[{kind}] {detail}", a.convo.add.call_args[0][1], wanted, unwanted, started)
        for job, tasks, wanted in ROUTINES:
            started = time.time()
            routine = {"activity": job, "only_if": False, "said": []}
            report = assistant.ollama_chat(model, report_messages(
                routine, {"tasks": tasks} if tasks else {}, a.name, "Kapil", datetime.now()), schema=REPORT_SCHEMA)
            show(f"[routine] {job}", report["say"], wanted, "", started)
        for said, wanted, unwanted in WRITTEN:
            started = time.time()
            reply = "".join(assistant.stream_chat(model, [{"role": "system", "content": a.text_system_prompt()},
                                                          a.ask_message({"instruction": said})]))
            show(f"[quick bar] {said}", reply, wanted, unwanted, started)
    print(f"--- {good} of {total}, {words / total:.0f} words on average")


if __name__ == "__main__":
    main(*sys.argv[1:])
