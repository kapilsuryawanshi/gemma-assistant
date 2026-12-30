"""Scores how a model handles the end of the workday, with real calls to Ollama. Not part of the test run.

    python tests/eval_wrapup.py               everything, about 3 minutes on a processor without a graphics card
    python tests/eval_wrapup.py say           which function it picks; also: change (the top three after you say something)
    python tests/eval_wrapup.py --model gemma4:e4b

The tasks and the people are made up.
"""

import argparse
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
from checkins import Checkins  # noqa: E402
from debrief import Debriefs  # noqa: E402
from emails import Emails  # noqa: E402
from evidence import Evidence  # noqa: E402
from goals import Goals  # noqa: E402
from meetings import Meetings, make_event  # noqa: E402
from planning import Planner  # noqa: E402
from reviews import Reviews  # noqa: E402
from tasks import Tasks  # noqa: E402
from toolbox import Toolbox  # noqa: E402
from triage import Sorter  # noqa: E402
from wrapup import WrapUp  # noqa: E402

NOW = datetime.now().replace(hour=16, minute=45)
TODAY = NOW.date()
GOALS = "Period: January 2020 to December 2099\n1. [G1] Migrate the billing platform (60%)\n2. [G2] Grow the architecture community (40%)\n"
REPORT, ROOM, LOGIN, SLIDES, VENDOR = "write the cost report", "book the training room", "fix the login page", "review Nina's slides", "call the vendor"

# What's said, and the functions that are right for it ("" is none)
SAY = [
    ("Let's wrap up my day", "wrap_up_day"), ("I'm done for today", "wrap_up_day"), ("Let's call it a day", "wrap_up_day"), ("Give me my end of day summary", "wrap_up_day"),
    ("How was my day?", "wrap_up_day"), ("I'm finishing work for today, anything I should know?", "wrap_up_day"), ("Close out the day with me please", "wrap_up_day"),
    ("Can you do the daily wrap-up now?", "wrap_up_day"), ("Time to wrap this day up", "wrap_up_day"),
    ("What are my top three for tomorrow?", "show_top_three wrap_up_day"), ("What should I do first tomorrow?", "show_top_three"), ("What are my priorities for tomorrow?", "show_top_three"),
    ("Put the vendor call at the top of my list for tomorrow, first thing", "set_top_three"), ("I want the slides in my top three", "set_top_three"),
    ("Stop doing the daily wrap-up by yourself", "daily_wrap_up"), ("Please start the end of day wrap-up again", "daily_wrap_up"),
    ("What did I get done today?", "what_i_did"), ("What's due tomorrow?", "list_tasks"), ("Let's do my weekly review", "weekly_review"), ("I finished the login page", "complete_task"),
    ("What meetings do I have tomorrow?", "show_meetings command"), ("Add order new badges to my tasks", "add_task"), ("Who am I waiting for?", "waiting_for"),
    ("How do I end a workday well?", ""), ("The workshop took the whole day today", ""),
]
# After 'Do you agree?' about REPORT, ROOM and LOGIN: what's said, and the three after it (None: nothing is kept)
CHANGE = [
    ("Yes, that's fine", [REPORT, ROOM, LOGIN]), ("Sounds good to me", [REPORT, ROOM, LOGIN]), ("Put the login page first", [LOGIN, REPORT, ROOM]),
    ("The training room can wait, take the slides instead", [REPORT, SLIDES, LOGIN]), ("Swap the first two", [ROOM, REPORT, LOGIN]), ("Leave out the second one", [REPORT, LOGIN]),
    ("I'd rather start with the vendor", [VENDOR, REPORT, ROOM]), ("No, first the slides, then the vendor, then the cost report", [SLIDES, VENDOR, REPORT]),
    ("Just the cost report tomorrow, nothing else", [REPORT]), ("First I have to send Omar the contract", ["send the contract to Omar", REPORT, ROOM]),
    ("Drop the login page", [REPORT, ROOM]), ("Looks right", [REPORT, ROOM, LOGIN]), ("Fine by me, let's do that", [REPORT, ROOM, LOGIN]), ("Move the slides up to number one and forget the room", [SLIDES, REPORT, LOGIN]), ("No, I don't like that order", None), ("Replace the last one with calling the vendor", [REPORT, ROOM, VENDOR]), ("The login page is more urgent than the report", [LOGIN, REPORT, ROOM]),
    ("I already finished the login page", None), ("What's the capital of Peru?", None), ("Who still owes me something?", None),
]


def world(model, folder):
    ask = lambda prompt, schema: assistant.ollama_json(model, prompt, schema)  # noqa: E731
    g = Goals(folder / "goals.md", ask)
    g.path.write_text(GOALS, encoding="utf-8")
    g.sort_lines()
    g.confirm_goals()
    t = Tasks(folder / "tasks.json", goals=g)
    for title, due in ((REPORT, TODAY), (ROOM, TODAY), (LOGIN, TODAY), (SLIDES, date(2099, 1, 1)), (VENDOR, date(2099, 1, 1))):
        t.store.save(t.store.load() + [{"title": title, "due": due.isoformat(), "goal": "G1" if title == REPORT else None}], "adding")
    e = Evidence(folder / "evidence.json", g, t)
    p = Planner(folder / "plans.json", g, t, e, ask)
    r = Reviews(folder / "reviews.json", g, t, e, p)
    m = Emails(folder / "emails.json", t, reads=False)
    m.add_follow_up("Priya", "the test results")
    s = Sorter(folder / "triage.json", t, m, g)
    d = Debriefs(folder / "debriefs.json", t, m, ask_model=ask)
    cal = Meetings(read=lambda *_: {"events": [], "gone": [], "calendars": []})
    cal.known = (datetime.now(), TODAY, date(2099, 1, 1), [make_event({"title": "Sync", "start": f"{TODAY}T09:00", "end": f"{TODAY}T10:00", "place": "", "all_day": False,
                                                                      "busy": 2, "meeting": 1, "answer": 3, "calendar": ""})])
    c = Checkins(folder / "checkins.json", t, goals=g, evidence=e, reviews=r, meetings=cal, emails=m, sorter=s)
    u = c.wrapup = WrapUp(folder / "wrapup.json", t, g, e, r, cal, m, s, d, doing=c.doing_on)
    called = []

    def tools(messages, schemas):
        calls = assistant.ollama_tools(model, messages, schemas)
        called.extend(calls[:1])
        return calls
    box = Toolbox(tools)
    for module in (d, u, p, s, m, c, r, e, g, t, cal):
        box.register(module)
    return u, box, called


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("parts", nargs="*")
    parser.add_argument("--model", default="gemma4:e2b")
    args = parser.parse_args()
    results, start = [], time.time()

    def score(ok, line):
        results.append(ok)
        print(("ok    " if ok else "WRONG ") + line, flush=True)
    if not args.parts or "say" in args.parts:
        for text, names in SAY:
            with tempfile.TemporaryDirectory() as tmp:
                _, box, called = world(args.model, Path(tmp))
                answer = box.command(text, NOW) or box.use_tools(text, NOW)
                got = called[0][0] if called else "command" if answer else ""
                score(got in names.split() if names else not answer, f"{text}: {called[:1]} {(answer or '')[:90]}")
    if not args.parts or "change" in args.parts:
        for text, top in CHANGE:
            with tempfile.TemporaryDirectory() as tmp:
                u, box, called = world(args.model, Path(tmp))
                u.wrap_up(NOW)
                answer = box.command(text, NOW) or box.use_tools(text, NOW)
                kept = u._load()["top"]
                score([t.lower() for t in kept] == [t.lower() for t in top or []], f"{text}: {kept}, {called[:1]} {(answer or '')[:90]}")
    print(f"\n{sum(results)} of {len(results)} right, {time.time() - start:.0f} s")


if __name__ == "__main__":
    main()
