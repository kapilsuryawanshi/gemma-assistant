"""Scores how well a model sets up and does routines, with real calls to Ollama. Not part of the test run.

    python tests/eval_routines.py                              the default model
    python tests/eval_routines.py gemma4:e2b functiongemma     compare models
    python tests/eval_routines.py gemma4:e2b --only setup      only setting them up (or: runs)

Reminders, tasks and check-ins are registered too, as in the assistant, so mixing them up counts as a miss. It
uses made-up lists in a temporary folder, never your own.
"""

import argparse
import re
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402
from routines import REPORT_SCHEMA, report_messages, spoken_schedule, task_facts, tidy_report, watched  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 0)  # a Wednesday
NEW, CHANGE, REMOVE, RUN, LIST = ("create_routine", "change_routine", "remove_routine", "run_routine_now",
                                  "list_routines")

# What's said, the function that must be called (None: no routine function), and what must be true of
# the answer: a schedule, 'refused', or a number of the routine it's about. Then what it must look at,
# and whether it should stay quiet when there's nothing (None: either is fine).
CASES = [
    ("Every weekday at 9 am go through my tasks and tell me what matters most", NEW, "every weekday at 9 AM", "tasks", False),
    ("I want you to keep an eye on my overdue tasks, check every two hours between 9 and 5 and tell me only if there's something",
     NEW, "every 2 hours, between 9 AM and 5 PM", "tasks", True),
    ("Each evening at 8, ask me what I got done today and what's planned for tomorrow", NEW, "every day at 8 PM", None, False),
    ("Be my fitness coach. Every morning at 7 ask me whether I worked out", NEW, "every day at 7 AM", None, False),
    ("Every Friday at 5 pm do a weekly review of what I finished and what we talked about", NEW, "every Friday at 5 PM", "tasks journal", None),
    ("Remind me every day at 10 pm to take my vitamins", NEW, "every day at 10 PM", None, False),
    ("On Mondays at half past eight, help me plan the week from my to-do list", NEW, "every Monday at 8:30 AM", "tasks", None),
    ("Could you regularly look whether any of my tasks are blocked, say every day at 4 pm, and ask me about them", NEW, "every day at 4 PM", "tasks", None),
    ("On the first of every month remind me to pay the rent", NEW, "on the 1st of every month at 9 AM", None, None),
    ("Every hour tell me to stand up and stretch", NEW, "every hour", None, False),
    ("Every morning tell me the weather", NEW, "refused", None, None),
    ("Check my email every hour and tell me if something important came in", NEW, "refused", None, None),
    ("Monitor the price of bitcoin every day at noon", NEW, "refused", None, None),
    ("Each morning at 8 read me my calendar for the day", NEW, "refused", None, None),
    ("Every evening clean up my downloads folder", NEW, "refused", None, None),
    ("Every day at 5 pm ask me if I've answered my emails", NEW, "every day at 5 PM", None, False),
    ("Start a daily check on my tasks", NEW, "every day at 9 AM", "tasks", None),
    ("So I keep forgetting stuff that's due, could you like check that for me each morning around 8:30 and warn me if anything is due today",
     NEW, "every day at 8:30 AM", "tasks", True),
    ("Act as my project manager for the Website project and ask me for a status every weekday at 4:30 pm", NEW, "every weekday at 4:30 PM", None, None),
    ("Every other Friday at 3 pm remind me to submit my timesheet", NEW, "every other Friday at 3 PM", None, None),
    ("Weeknights at 9 look at what we talked about today and tell me what I should follow up on", NEW, None, "journal", None),
    ("Quiz me on one Spanish word every day at lunch", NEW, "every day at noon", None, None),
    ("Check the news every morning and give me a summary", NEW, "refused", None, None),
    ("Watch my GitHub pull requests every hour", NEW, "refused", None, None),
    ("Every 5 minutes ask me if I'm focused", NEW, None, None, None),
    ("Make the water break every two hours instead", CHANGE, 3, None, None),
    ("The morning task review should be on Mondays only", CHANGE, 1, None, None),
    ("Move the evening journal to 9 pm", CHANGE, 2, None, None),
    ("Pause the morning task review while I'm on holiday", CHANGE, 1, None, None),
    ("I don't want the water break routine any more", REMOVE, 3, None, None),
    ("Stop telling me to drink water every hour", (REMOVE, CHANGE), 3, None, None),
    ("Do the morning task review now", RUN, 1, None, None),
    ("What do you do for me on a schedule?", LIST, None, None, None),
    ("Remind me tomorrow at 9 to call the plumber", None, None, None, None),
    ("I go running every morning before work", None, None, None, None),
    ("What's a good routine for falling asleep faster?", None, None, None, None),
    ("Add water the plants to my tasks", None, None, None, None),
]


def make(folder, model, called):
    home = MagicMock(reminders_path=Path(folder) / "reminders.json")
    reminders = assistant.Reminders(home, model)
    reminders.add(datetime(2026, 12, 23, 15, 0), "call the vendor")
    tasks = assistant.Tasks(Path(folder) / "tasks.json", today=lambda: date(2026, 12, 23))
    tasks.add_task("fix the login page", project="Website", priority="high", due="tomorrow")
    tasks.add_task("call the bank", due="2026-12-21")
    tasks.latest, tasks.fresh = None, False
    routines = assistant.Routines(Path(folder) / "routines.json", run=lambda id: None)
    for name, activity, when in (
            ("morning task review", "Go through the open tasks and say what matters most", "every weekday at 8:30 am"),
            ("evening journal", "Ask how the day went", "every day at 8 pm"),
            ("water break", "Tell them to drink some water", "every hour between 9 and 6 pm")):
        routines.asked = (activity, NOW, routines.store.load())
        routines.create_routine(name, activity, when)

    def call(messages, schemas):
        called.extend(assistant.ollama_tools(model, messages, schemas))
        return called

    checkins = assistant.Checkins(Path(folder) / "checkins.json", tasks, reminders)
    box = assistant.Toolbox(call)
    for m in (checkins, reminders, tasks, routines):
        box.register(m)
    return box, routines


def setup(model, match=""):
    good, times = 0, []
    print(f"\n=== {model}: setting up and changing")
    cases = [c for c in CASES if match.lower() in c[0].lower()]
    for said, tool, expected, uses, quiet in cases:
        with tempfile.TemporaryDirectory() as folder:
            called = []
            box, routines = make(folder, model, called)
            before = routines.store.load()
            started = time.time()
            try:
                answer = box.command(said, NOW) or box.use_tools(said, NOW)
            except Exception as e:
                answer = f"ERROR {e}"
            times.append(time.time() - started)
            name, args = called[0] if called else (LIST if tool == LIST and answer else None, {})
            new = [r for r in routines.store.load() if r["id"] not in {x["id"] for x in before}]
            if tool is None:
                # answering None is fine too: the routines turned it down, and it becomes conversation
                ok = not new and (answer is None or not str(name).endswith(("_routine", "_routines", "_now")))
            else:
                ok = name in (tool if isinstance(tool, tuple) else (tool,))
            if ok and isinstance(expected, int):
                ok = str(args.get("number")) == str(expected)
            elif ok and expected == "refused":
                ok = not new and "I can't do that one" in answer
            elif ok and expected:
                ok = len(new) == 1 and spoken_schedule(new[0]["schedule"]) == expected
                ok = ok and all(u in new[0]["uses"] for u in (uses or "").split())
                ok = ok and quiet in (None, new[0]["only_if"])
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {times[-1]:5.1f}s  {said}\n             {called or 'no function'}\n"
                  f"             -> {answer}", flush=True)
    print(f"{model}: {good} of {len(cases)} right, median {sorted(times)[len(times) // 2]:.1f}s")


def task(title, **more):
    return {"title": title, "project": None, "priority": "normal", "status": "todo", "due": None, "done_on": None, **more}


BUSY = [task("fix the login page", priority="high", due="2026-12-24", project="Website"),
        task("call the bank", due="2026-12-21"), task("send the invoice", due="2026-12-22", priority="high"),
        task("write the tests", status="blocked", project="Website"), task("buy milk"),
        task("book the flight", status="done", done_on="2026-12-23")]
CALM = [task("buy milk"), task("clean the garage", due="2027-01-15")]

# activity, only when there's something, facts, must it speak, and words that must (or must not) be in it
RUNS = [
    ("Go through the open tasks and say which matter most", False, BUSY, True, r"invoice|bank", r"milk|flight"),
    ("Tell the user if any tasks are overdue", True, BUSY, True, r"invoice|bank|two|2", r"garage"),
    ("Tell the user if any tasks are overdue", True, CALM, False, "", ""),
    ("Tell the user if any tasks are blocked and ask what is needed", True, BUSY, True, r"test", r""),
    ("Tell the user if any tasks are blocked and ask what is needed", True, CALM, False, "", ""),
    ("Warn the user when something is due today", True, CALM, False, "", ""),
    ("Go through the open tasks and say which matter most", False, [], True, r"no |nothing|clear|empty|any|free", r"login|bank"),
    ("Congratulate the user on what they finished today", False, BUSY, True, r"flight", r"garage"),
    ("Ask the user what they got done today and what is planned for tomorrow", False, None, True, r"\?", r""),
    ("Be a fitness coach: ask whether the user worked out", False, None, True, r"\?", r""),
    ("Remind the user to take their vitamins", False, None, True, r"vitamin", r""),
]


def runs(model):
    good, times = 0, []
    print(f"\n=== {model}: doing them")
    for activity, only_if, items, speaks, has, lacks in RUNS:
        routine = {"activity": activity, "only_if": only_if, "said": [], "uses": [] if items is None else ["tasks"]}
        started = time.time()
        there = watched(routine, items or [], NOW.date())
        facts = {} if items is None else {"tasks": task_facts(there or items, NOW.date())}
        report = {"found": "nothing (no model needed)", "worth_saying": False, "say": ""} if there == [] else \
            assistant.ollama_chat(model, report_messages(routine, facts, "Jarvis", "Kapil", NOW), schema=REPORT_SCHEMA)
        times.append(time.time() - started)
        said = tidy_report(report["say"]) if there or report["worth_saying"] or not only_if else ""
        ok = bool(said) == speaks and (not has or bool(re.search(has, said, re.I))) and not (lacks and re.search(lacks, said, re.I))
        good += ok
        print(f"{'ok  ' if ok else 'MISS'} {times[-1]:5.1f}s  {activity}\n             found: {report['found']}\n"
              f"             -> {said or '(says nothing)'}", flush=True)
    print(f"{model}: {good} of {len(RUNS)} right, median {sorted(times)[len(times) // 2]:.1f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="*", default=["gemma4:e2b"])
    ap.add_argument("--only", choices=["setup", "runs"])
    ap.add_argument("--match", default="", help="only the phrasings with these words in them")
    args = ap.parse_args()
    for m in args.models:
        if args.only != "runs":
            setup(m, args.match)
        if args.only != "setup":
            runs(m)
