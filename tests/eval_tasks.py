"""Scores how well a model handles requests about tasks, with real calls to Ollama. Not part of the test run.

    python tests/eval_tasks.py                              the default model
    python tests/eval_tasks.py gemma4:e2b functiongemma     compare models
    python tests/eval_tasks.py gemma4:e2b+think             let the model think first

Reminders are registered too, as in the assistant, so mixing the two up counts as a miss. It uses a
made-up list in a temporary folder, never your own.
"""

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

NOW = datetime(2026, 12, 23, 12, 0)  # a Wednesday


def fill(t):
    t.add_task("fix the login page", project="Website", priority="high", due="tomorrow")
    t.add_task("write the tests", project="Website")
    t.add_task("call the bank", due="2026-12-21")
    t.add_task("buy milk", project="Errands")
    t.add_task("email the invoice to Priya", project="Finance", due="Friday")
    t.add_task("book flights to Delhi", project="Travel")
    t.add_task("renew passport", project="Travel", priority="high")
    t.add_task("prepare the architecture review slides", project="Work", due="next week")
    t.add_task("review the pull request", project="Work")
    t.add_task("call the electrician")
    t.add_task("pay the electricity bill", due="today")
    t.add_task("clean the garage", priority="low")
    t.latest, t.fresh = None, False


# What's said, and what must be different afterwards: {title: {field: value}} for a task that's added
# or changed, {title: None} for one that's gone, {} for no change. A string is a function that must be
# called without changing anything, and None means that it stays a conversation.
CASES = [
    ("Add renew the domain to my tasks", {"renew the domain": {}}),
    ("Put eggs and bread on my list", {"eggs": {}, "bread": {}}),
    ("I need to call the plumber by Friday, add it to my to-dos", {"plumber": {"due": "2026-12-25"}}),
    ("New task for the Website project, update the privacy page, high priority",
     {"privacy": {"project": "Website", "priority": "high"}}),
    ("Create a low priority task to paint the fence next week", {"fence": {"priority": "low", "due": "2026-12-28"}}),
    ("I've started working on the login page", {"fix the login page": {"status": "in_progress"}}),
    ("The tests are blocked, I'm waiting for Priya", {"write the tests": {"status": "blocked"}}),
    ("Make the bank task urgent", {"call the bank": {"priority": "high"}}),
    ("The login page can wait, it's low priority now", {"fix the login page": {"priority": "low"}}),
    ("Push calling the bank to next Monday", {"call the bank": {"due": "2026-12-28"}}),
    ("Move the milk task to the Home project", {"buy milk": {"project": "Home"}}),
    ("Rename the tests task to write the unit tests", {"write the unit tests": {}, "write the tests": None}),
    ("The bank task doesn't need a due date any more", {"call the bank": {"due": None}}),
    ("I'm done with the login page", {"fix the login page": {"status": "done"}}),
    ("I already bought the milk", {"buy milk": {"status": "done"}}),
    ("Tick off the bank call", {"call the bank": {"status": "done"}}),
    ("Take milk off my list, I don't need it", {"buy milk": None}),
    ("Scrap the task about writing tests", {"write the tests": None}),
    ("What's still open in the Website project?", "list_tasks"),
    ("Show me my tasks grouped by priority", "list_tasks"),
    ("What's on my plate today, any tasks due?", "list_tasks"),
    ("Which of my tasks are overdue?", "list_tasks"),
    ("What should I work on next?", "list_tasks"),
    ("How do I open a bank account?", None),
    ("What makes a good login page?", None),
    ("Is milk good for you?", None),
    ("Multitasking is a hard task for most people", None),
    # rambling, indirect, or fitting two tasks (it must ask)
    ("So um, I was thinking, maybe you could put, uh, buying a birthday gift for my sister on the to-do list, she'd like that",
     {"gift": {}}),
    ("I paid the electricity bill this morning", {"pay the electricity bill": {"status": "done"}}),
    ("The passport thing is sorted, I got it renewed", {"renew passport": {"status": "done"}}),
    ("I sent the invoice to Priya", {"email the invoice to Priya": {"status": "done"}}),
    ("We're not going to Delhi anymore, so drop the flights task", {"book flights to Delhi": None}),
    ("Could you bump up the priority of the slides, they're important",
     {"prepare the architecture review slides": {"priority": "high"}}),
    ("I can't do the pull request review until the build is fixed, put it on hold",
     {"review the pull request": {"status": "blocked"}}),
    ("The garage can be done by the end of the month", {"clean the garage": {"due": "2026-12-31"}}),
    ("Put the electrician one under the Home project and make it high priority",
     {"call the electrician": {"project": "Home", "priority": "high"}}),
    ("Actually the invoice is due on Monday, not Friday", {"email the invoice to Priya": {"due": "2026-12-28"}}),
    ("I haven't really finished the login page, so set it back to in progress",
     {"fix the login page": {"status": "in_progress"}}),
    ("Finish the call task", "complete_task"),
    ("Delete the call one from my tasks", "remove_task"),
    ("What do I have to do for work?", "list_tasks"),
    ("List everything in travel please", "list_tasks"),
    ("Anything due this week on my to-do list?", "list_tasks"),
    ("Which tasks have I completed?", "list_tasks"),
    ("Group my tasks by project and tell me", "list_tasks"),
    ("Tell me about the best architecture review practices", None),
    ("How long does a passport renewal take?", None),
    ("My garage is such a mess, honestly", None),
    ("How do I fly to Delhi cheaply?", None),
]


def right(expected, called, answer, before, after):
    if expected is None:
        return before == after and answer is None
    if not isinstance(expected, dict):
        return before == after and [n for n, _ in called[:1]] == [expected]
    left = dict(after)
    for title, want in expected.items():
        found = [k for k in after if k == title] or [k for k in after if title in k.lower() and k not in before]
        if want is None:
            if found:
                return False
            before = {k: v for k, v in before.items() if k != title}
            continue
        if len(found) != 1 or found[0] not in left or any(after[found[0]][k] != v for k, v in want.items()):
            return False
        left.pop(found[0])
        before = {k: v for k, v in before.items() if k != found[0]}
    return left == before  # and nothing else changed


def run(model, think):
    good, times = 0, []
    print(f"\n=== {model}{' (thinking)' if think else ''}")
    for said, expected in CASES:
        with tempfile.TemporaryDirectory() as folder:
            home = MagicMock(reminders_path=Path(folder) / "reminders.json")
            t = assistant.Tasks(Path(folder) / "tasks.json", today=lambda: date(2026, 12, 23))
            fill(t)
            reminders = assistant.Reminders(home, model)
            reminders.add(datetime(2026, 12, 23, 15, 0), "stretch")
            called = []

            def call(messages, schemas):
                called.extend(assistant.ollama_tools(model, messages, schemas, think))
                return called

            box = assistant.Toolbox(call)
            box.register(reminders)
            box.register(t)
            before, answer = {x["title"]: x for x in t.store.load()}, None
            started = time.time()
            try:
                answer = box.command(said, NOW) or box.use_tools(said, NOW)
            except Exception as e:
                answer = f"ERROR {e}"
            times.append(time.time() - started)
            ok = right(expected, called, answer, before, {x["title"]: x for x in t.store.load()})
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {times[-1]:5.1f}s  {said}\n             {called or 'no function'}"
                  f"{'' if ok else f'  -> {answer}'}")
    print(f"{model}{' (thinking)' if think else ''}: {good} of {len(CASES)} right, "
          f"median {sorted(times)[len(times) // 2]:.1f}s")


if __name__ == "__main__":
    for arg in sys.argv[1:] or ["gemma4:e2b"]:
        run(arg.removesuffix("+think"), arg.endswith("+think"))
