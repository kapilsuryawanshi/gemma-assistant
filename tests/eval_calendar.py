"""Scores how well a model picks the calendar functions, with real calls to Ollama. Not part of the test run.

    python tests/eval_calendar.py                 the default model
    python tests/eval_calendar.py gemma4:e2b --part 1/3     one of three parts, to run them side by side

Check-ins, reminders, tasks and routines are registered too, as in the assistant, so mixing them up counts as a miss.
The calendar and the lists are made up; Outlook isn't needed.
"""

import argparse
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402
from test_meetings import FakeOutlook  # noqa: E402

NOW = datetime(2027, 1, 6, 9, 20)  # a Wednesday
SHOW, NEXT, FREE, CHANGE, USE, BRIEF = ("show_meetings", "next_meeting", "find_free_time", "change_calendar", "use_calendar", "meeting_briefings")

# What's said, the function (or functions) that fit, and what the answer has to contain
CASES = [
    ("What have I got going on tomorrow?", SHOW, "Workshop"),
    ("How does my day look?", (SHOW, "todays_focus"), "Budget sync"),
    ("Do I have any meetings on Monday?", SHOW, "Northwind"),
    ("When is the Northwind design review?", SHOW, "10 to 11 AM"),
    ("What time does the workshop start tomorrow?", SHOW, "9 AM"),
    ("Where is my budget sync?", SHOW, "Room 4"),
    ("What meetings are left this week?", SHOW, "Workshop"),
    ("Which meeting comes up next?", NEXT, "Northwind"),
    ("How long until my next call?", NEXT, "40 minutes"),
    ("Am I free at 3 this afternoon?", FREE, "Yes"),
    ("Am I busy tomorrow at 10?", FREE, "No"),
    ("When do I have time for focused work tomorrow?", FREE, "1 to 5 PM"),
    ("Is there a free hour today?", FREE, "11 AM"),
    ("Find me two hours to work on my goals this week", FREE, "11 AM"),
    ("Book a meeting with Sam tomorrow at 2", CHANGE, None),
    ("Move the budget sync to 4 pm", CHANGE, None),
    ("Cancel my workshop tomorrow", CHANGE, None),
    ("Accept the invitation for the budget sync", CHANGE, None),
    ("Can you also look at my personal calendar?", USE, "Personal"),
    ("What other calendars can you see?", USE, "Projects"),
    ("Stop briefing me before meetings", BRIEF, "no more"),
    ("Remind me to prepare for the budget sync at 1 pm", "set_reminder", None),
    ("Add schedule a meeting with Priya to my tasks", "add_task", None),
    ("Move the bank task to Friday", "update_task", None),
    ("Put set up a meeting with Priya on my to-do list", "add_task", None),
    ("What's due today?", ("list_tasks", "todays_focus"), None),
    ("Mark call the bank as done", "complete_task", None),
    ("Every weekday at 8 tell me which meetings I have", "create_routine", None),
    ("I had a good meeting with Sam today", None, None),
    ("How do I politely decline a meeting?", None, None),
    ("I've been busy all day", (None, "log_activity"), None),
    # added after the wording of the functions was settled, so nothing was tuned to these
    ("So what's the plan for tomorrow morning?", (SHOW, "todays_focus"), "Workshop"),
    ("Anything I should attend this afternoon?", SHOW, "Budget sync"),
    ("Do I have anything on Friday?", (SHOW, FREE), "OOO"),
    ("Which days am I free next week?", FREE, "Tuesday"),
    ("Can I squeeze in a one hour call with Priya today?", FREE, "11 AM"),
    ("I need to know when I'm seeing the Northwind people again", SHOW, "Monday"),
    ("Have I got time for lunch tomorrow between 12 and 2?", FREE, "1 to 2 PM"),
    ("Reschedule my budget sync for tomorrow please", CHANGE, None),
    ("How do I turn off reminders in Outlook?", None, None),
    ("I spent the whole day in meetings", (None, "log_activity"), None),
    ("Each evening at 8, ask me what I got done today and what's planned for tomorrow", "create_routine", None),
    ("What do you do for me on a schedule?", "list_routines", None),
    ("What makes a good agenda for a design review?", None, None),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", nargs="?", default=assistant.DEFAULT_MODEL)
    ap.add_argument("--part", default="1/1")
    ap.add_argument("--only", default="", help="only what has this text in it; | between several")
    args = ap.parse_args()
    part, parts = map(int, args.part.split("/"))
    right, cases, started = 0, [c for c in CASES if any(o in c[0] for o in args.only.split("|"))][part - 1::parts], time.time()
    for text, wanted, contains in cases:
        with tempfile.TemporaryDirectory() as folder:
            called, folder = [], Path(folder)

            def call(messages, tools):
                called[:] = assistant.ollama_tools(args.model, messages, tools)[:1]
                return called
            box = assistant.Toolbox(call)
            tasks = assistant.Tasks(folder / "tasks.json", today=NOW.date)
            tasks.add_task("call the bank", due="today")
            tasks.add_task("send Northwind the network diagram", due="Friday")
            tasks.waiting = tasks.latest = None
            reminders = assistant.Reminders(MagicMock(reminders_path=folder / "reminders.json"), args.model)
            meetings = assistant.Meetings(read=FakeOutlook(), note=lambda text: None)
            meetings.context("", NOW)
            meetings._events(NOW.date(), NOW.date())  # as if it had read it by itself
            for module in (assistant.Checkins(folder / "checkins.json", tasks, reminders, meetings=meetings), reminders, tasks, meetings,
                           assistant.Routines(folder / "routines.json", calendar=True)):
                box.register(module)
            # the check-ins look at the clock themselves, so only the name of the function counts there
            answer = box.command(text, NOW)
            name = "(no model)" if answer else None
            if not answer:
                answer = box.use_tools(text, now=NOW)
                name = called[0][0] if called and answer else None
                if called and not answer:
                    print(f"       ({called[0]} did nothing)")
        fits = name == "(no model)" or name in (wanted if isinstance(wanted, tuple) else (wanted,))
        good = fits and (not contains or name == "todays_focus" or contains.lower() in (answer or "").lower())
        right += good
        print(f"{'ok  ' if good else 'MISS'} {text}\n       {name} {called[0][1] if called else ''}: {answer}", flush=True)
    print(f"{args.model}: {right} of {len(cases)}, {(time.time() - started) / len(cases):.1f} s each")


if __name__ == "__main__":
    main()
