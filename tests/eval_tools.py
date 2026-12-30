"""Scores how well a model picks functions, with real calls to Ollama. Not part of the test run.

    python tests/eval_tools.py                              the default model
    python tests/eval_tools.py gemma4:e2b functiongemma     compare models
    python tests/eval_tools.py gemma4:e2b+think             let the model think first

It uses a made-up list of reminders in a temporary folder, never your own.
"""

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

NOW = datetime(2026, 12, 23, 12, 0)  # a Wednesday
LIST = [("2026-12-23 13:00", "stretch"), ("2026-12-23 15:00", "call the vendor"),
        ("2026-12-24 10:00", "eat fruits"), ("2026-12-25 09:00", "take the car to the garage")]
SET, MOVE, CANCEL, READ, NONE = "set_reminder", "change_reminder", "cancel_reminder", "list_reminders", None

# what's said, the function, and the reminder's number or what a new one is about, and its (new) time
CASES = [
    ("Can you modify the eat fruits related reminder to today at 10 p.m.?", MOVE, 3, "2026-12-23 22:00"),
    ("Eating fruits, let's do that at 10 tonight instead", MOVE, 3, "2026-12-23 22:00"),
    ("I'd rather call the vendor at 4:30 pm", MOVE, 2, "2026-12-23 16:30"),
    ("The vendor call got pushed to tomorrow at 11 am, fix my reminder", MOVE, 2, "2026-12-24 11:00"),
    ("My garage reminder should be at 8 am, not 9", MOVE, 4, "2026-12-25 08:00"),
    ("Make the stretching one at 2 pm", MOVE, 1, "2026-12-23 14:00"),
    ("The reminder about fruits needs to be at noon tomorrow", MOVE, 3, "2026-12-24 12:00"),
    ("I don't need the fruit reminder any more", CANCEL, 3, None),
    ("I already called the vendor, you can drop that reminder", CANCEL, 2, None),
    ("The car is fixed, so no need to remind me about the garage", CANCEL, 4, None),
    ("Get rid of the thing about stretching", CANCEL, 1, None),
    ("That fruit reminder, take it off the list", CANCEL, 3, None),
    ("Give me a nudge at 6 pm to water the plants", SET, "water", "2026-12-23 18:00"),
    ("Don't let me forget to pay the rent tomorrow at 9 am", SET, "rent", "2026-12-24 09:00"),
    ("I need a reminder for the dentist at 5 pm today", SET, "dentist", "2026-12-23 17:00"),
    ("Wake me in 2 hours", SET, "", "2026-12-23 14:00"),
    ("Tell me which reminders are coming up", READ, None, None),
    ("Did I set a reminder for the vendor?", (READ, NONE), None, None),
    ("How do I turn off reminders in Outlook?", NONE, None, None),
    ("Which fruits are good for the skin?", NONE, None, None),
    ("How much does a car service usually cost?", NONE, None, None),
    ("What should I say to the vendor about the late delivery?", NONE, None, None),
    ("Reminders really help me stay on top of things", NONE, None, None),
    # added after the wording of the tools was settled, so nothing was tuned to these
    ("I'll do the fruits in an hour from now", (MOVE, SET), 3, "2026-12-23 13:00"),
    ("Can we have the vendor call reminder half an hour later, at 3:30 pm?", MOVE, 2, "2026-12-23 15:30"),
    ("Sorry, I meant 6 pm for the stretching reminder", MOVE, 1, "2026-12-23 18:00"),
    ("Garage is closed Friday, remind me on Saturday at 9 am instead", MOVE, 4, "2026-12-26 09:00"),
    ("Scrap the vendor thing", CANCEL, 2, None),
    ("The fruits reminder isn't needed, kindly remove", CANCEL, 3, None),
    ("I've done my stretching already, so no reminder please", CANCEL, 1, None),
    ("Ping me at 7:30 pm about the electricity bill", SET, "electricity", "2026-12-23 19:30"),
    ("Put a reminder for my mother's medicine tomorrow at 8 am", SET, "medicine", "2026-12-24 08:00"),
    ("Is there any reminder left for today?", READ, None, None),
    ("The vendor was really rude to me yesterday", NONE, None, None),
    ("Do you think stretching helps with back pain?", NONE, None, None),
]


def run(model, think):
    good, times = 0, []
    print(f"\n=== {model}{' (thinking)' if think else ''}")
    for said, tool, which, when in CASES:
        with tempfile.TemporaryDirectory() as folder:
            home = MagicMock(reminders_path=Path(folder) / "reminders.json")
            r = assistant.Reminders(home, model)
            for t, what in LIST:
                r.add(datetime.strptime(t, "%Y-%m-%d %H:%M"), what)
            called = []

            def call(messages, schemas):
                called.extend(assistant.ollama_tools(model, messages, schemas, think))
                return called

            box = assistant.Toolbox(call)
            box.register(r)
            started = time.time()
            try:
                answer = box.use_tools(said, NOW)
                if answer and answer.startswith(("Do you want me to change", "You already have")):
                    answer += " / yes: " + (box.command("yes", NOW) or "")
            except Exception as e:
                answer = f"ERROR {e}"
            times.append(time.time() - started)
            name, args = called[0] if called else (None, {})
            ok = not str(answer).startswith("ERROR") and name in (tool if isinstance(tool, tuple) else (tool,))
            if ok and isinstance(which, int) and name != SET:
                ok = str(args.get("number")) == str(which)
            if ok and when:
                about = LIST[which - 1][1] if isinstance(which, int) else which
                ok = any(x["when"] == when and about in x["what"].lower() for x in r.pending())
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {times[-1]:5.1f}s  {said}\n             {called or 'no function'}"
                  f"{'' if ok else f'  -> {answer}'}")
    print(f"{model}{' (thinking)' if think else ''}: {good} of {len(CASES)} right, "
          f"median {sorted(times)[len(times) // 2]:.1f}s")


if __name__ == "__main__":
    for arg in sys.argv[1:] or ["gemma4:e2b"]:
        run(arg.removesuffix("+think"), arg.endswith("+think"))
