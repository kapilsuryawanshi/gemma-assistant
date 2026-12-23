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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 0)  # a Wednesday


def fill(t):
    t.add_task("fix the login page", project="Website", priority="high", due="tomorrow")
    t.add_task("write the tests", project="Website")
    t.add_task("call the bank", due="2026-12-21")
    t.add_task("buy milk", project="Errands")
    t.latest, t.fresh = None, False


# What's said, and what must be different afterwards: {title: {field: value}} for a task that's added
# or changed, {title: None} for one that's gone, {} for no change. A string is a function that must be
# called without changing anything, and None means that no task function may be called.
CASES = [
    ("Add renew the domain to my tasks", {"renew the domain": {}}),
    ("Put eggs and bread on my list", {"eggs": {}, "bread": {}}),
    ("I need to call the plumber by Friday, add it to my to-dos", {"plumber": {"due": "2026-12-25"}}),
    ("New task for the Website project, update the privacy page, high priority",
     {"privacy": {"project": "Website", "priority": "high"}}),
    ("Create a low priority task to clean the garage next week", {"garage": {"priority": "low", "due": "2026-12-28"}}),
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
]


def right(expected, called, before, after):
    if not isinstance(expected, dict):
        names = [n for n, _ in called[:1]]
        return before == after and (names == [expected] if expected else not names)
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
            ok = right(expected, called, before, {x["title"]: x for x in t.store.load()})
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {times[-1]:5.1f}s  {said}\n             {called or 'no function'}"
                  f"{'' if ok else f'  -> {answer}'}")
    print(f"{model}{' (thinking)' if think else ''}: {good} of {len(CASES)} right, "
          f"median {sorted(times)[len(times) // 2]:.1f}s")


if __name__ == "__main__":
    for arg in sys.argv[1:] or ["gemma4:e2b"]:
        run(arg.removesuffix("+think"), arg.endswith("+think"))
