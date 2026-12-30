"""Scores what a model makes of meetings that are told afterwards, with real calls to Ollama. Not part of the test run.

    python tests/eval_debrief.py                 the default model
    python tests/eval_debrief.py gemma4:e2b --part 1/3     one of three parts, to run them side by side

The meetings and the people are made up.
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

NOW = datetime(2027, 1, 6, 11, 5)  # a Wednesday
MEETING = {"title": "Northwind design review", "start": "2027-01-06 10:00"}

# What's told, what has to be in it, and how many items there may be. An item: (kind, word in it, who, due)
TOLD = [
    ("It went well I think. We decided to go with Postgres instead of Mongo, mainly because of the reporting. I need to update the design document by Friday "
     "and send it to Maria. Priya will send us the load test results on Monday, and Tom is checking with the vendor whether the license covers the test "
     "environment. Oh, and the customer approved the integration design.",
     [("decision", "postgres", "", None), ("mine", "document", "", "2027-01-08"), ("theirs", "load test", "Priya", "2027-01-11"), ("theirs", "license", "Tom", None),
      ("done", "integration", "", None)], (5, 6)),
    ("Okay so, um, we talked about the budget for next year. Nothing is final yet, but Sam thinks we have to cut the training part. I promised to give Sam the "
     "numbers for the cloud costs by tomorrow. Sam will come back to me with the new template next week.",
     [("mine", "cloud", "", "2027-01-07"), ("theirs", "template", "Sam", "2027-01-11")], (2, 2)),
    ("So the workshop was quite long. We agreed that the first release only covers the web app, the mobile app moves to the second release. We also agreed to "
     "meet every Tuesday. Alex has to write the user stories, Nina prepares the test plan by January 20, and I'll draw the architecture diagram.",
     [("decision", "web app", "", None), ("decision", "tuesday", "", None), ("theirs", "stories", "Alex", None), ("theirs", "test plan", "Nina", "2027-01-20"),
      ("mine", "diagram", "", None)], (5, 6)),
    ("Nothing special, just the usual status round. Everybody is on track.", [], (0, 0)),
    ("The vendor will send a new quote by the end of the week. Until then we don't sign anything. We need to tell the purchasing team about it.",
     [("theirs", "quote", "vendor", "2027-01-08"), ("decision", "sign", "", None), ("mine", "purchasing", "", None)], (3, 3)),
    ("I have to call the vendor and book a room for the training. Nothing else.", [("mine", "vendor", "", None), ("mine", "room", "", None)], (2, 2)),
    ("we decided to postpone the go live to february fifteenth lisa informs the customer and i update the project plan and then there was a long discussion about "
     "the monitoring but no result there", [("decision", "february", "", None), ("theirs", "customer", "Lisa", None), ("mine", "plan", "", None)], (3, 3)),
    ("It was with Omar and Beth. Omar wants the cost estimate from me by Thursday. Beth owes me the list of interfaces, she said tomorrow. The architecture was accepted "
     "by the board, so that's done.",
     [("mine", "estimate", "", "2027-01-07"), ("theirs", "interfaces", "Beth", "2027-01-07"), ("done", "architecture", "", None)], (3, 3)),
    ("Good discussion. The team likes the new dashboard. Somebody has to clean up the old reports, we didn't say who.", [("mine", "reports", "", None)], (1, 2)),
    ("We won't use the external agency, we do the migration ourselves. Ravi leads it. I review his migration plan next week, and he sends it to me on Friday.",
     [("decision", "agency", "", None), ("mine", "plan", "", "2027-01-11"), ("theirs", "plan", "Ravi", "2027-01-08")], (3, 5)),
]
LONG = " ".join(t for t, _, _ in (TOLD[0], TOLD[2], TOLD[4], TOLD[7]))
TOLD.append((LONG, [i for n in (0, 2, 4, 7) for i in TOLD[n][1]], (13, 18)))

# After the first one of these was told: what's said next, what has to be in it then, and what may not be
FIRST = TOLD[2][0]
SORTED = {"items": [
    {"number": 2, "kind": "decision", "who": "we", "what": "the first release only covers the web app", "result": "", "due": ""},
    {"number": 3, "kind": "decision", "who": "we", "what": "meet every Tuesday", "result": "", "due": ""},
    {"number": 4, "kind": "to_do", "who": "Alex", "what": "write the user stories", "result": "the user stories", "due": ""},
    {"number": 5, "kind": "to_do", "who": "Nina", "what": "prepare the test plan", "result": "the test plan", "due": "by January 20"},
    {"number": 6, "kind": "to_do", "who": "Kapil", "what": "draw the architecture diagram", "result": "", "due": ""}]}
CORRECTED = [
    ("No, Nina writes the user stories and not Alex", [("theirs", "stories", "Nina", None)], [("theirs", "stories", "Alex")]),
    ("Actually I'm preparing the test plan myself", [("mine", "test plan", "", "2027-01-20")], [("theirs", "test plan", "Nina")]),
    ("And I also have to book a room for next Tuesday", [("mine", "room", "", "2027-01-12"), ("mine", "diagram", "", None)], []),
    ("The diagram is due on Friday", None, None),  # doesn't begin like a correction: not one
    ("No, the test plan is due on January 25", [("theirs", "test plan", "Nina", "2027-01-25")], []),
    ("Oh and we decided to use the new template", [("decision", "template", "", None)], []),
    ("No, Omar prepares the test plan", [("theirs", "test plan", "Omar", "2027-01-20")], [("theirs", "test plan", "Nina")]),
    ("Alex draws the diagram, not me", [("theirs", "diagram", "Alex", None)], [("mine", "diagram", "")]),
    ("That's wrong, we meet every Wednesday", [("decision", "wednesday", "", None)], [("decision", "tuesday", "")]),
]

# In conversation: what's said and the function that fits
PICKS = [
    ("I just had a meeting with the vendor and we agreed that they deliver in March", "note_meeting"), ("Let me tell you what came out of the budget meeting", "note_meeting"),
    ("In the design review we decided to use Postgres and Tom has to check the license", "note_meeting"), ("What did we decide in the design review?", "meeting_outcomes"),
    ("What came out of my meeting on Monday?", "meeting_outcomes"), ("What was the decision about the database?", "meeting_outcomes"), ("What did we agree with the vendor?", "meeting_outcomes"),
    ("Stop asking me after meetings", "ask_after_meetings"), ("Ask me after each meeting again what came out of it", "ask_after_meetings"),
    ("Which meetings are still to come this week?", "show_meetings"), ("Who am I waiting for?", "waiting_for"), ("Add prepare the vendor meeting to my tasks", "add_task"),
    ("Remind me after the meeting at 3 to call Tom", "set_reminder"), ("How do I run a good meeting?", None), ("I had a long meeting today", None),
]


def has(items, want):
    kind, word, who, due = (*want, None)[:4]
    return any(i["kind"] == kind and all(w in f"{i['what']} {i.get('result', '')}".lower() for w in word.split()) and who.lower() in (i.get("who") or "").lower()
               and (not due or i.get("due") == due) for i in items)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", nargs="?", default=assistant.DEFAULT_MODEL)
    ap.add_argument("--part", default="1/1")
    ap.add_argument("--only", default="told,corrected,picks")
    ap.add_argument("--find", default="", help="only the cases with these words")
    args = ap.parse_args()
    n, of = map(int, args.part.split("/"))
    right = total = 0

    def score(label, ok, shown, started):
        nonlocal right, total
        right, total = right + bool(ok), total + 1
        print(f"{'ok  ' if ok else 'MISS'} {time.time() - started:5.1f}s  {label[:90]}\n" + "".join(f"            {s}\n" for s in shown), end="", flush=True)

    def new():
        from debrief import Debriefs
        from emails import Emails
        from meetings import Meetings
        from tasks import Tasks
        from test_meetings import FakeOutlook
        folder = Path(tempfile.mkdtemp())
        tasks = Tasks(folder / "tasks.json")
        emails = Emails(folder / "emails.json", tasks, lambda: "Kapil", settings={"on": False})
        meetings = Meetings(read=FakeOutlook(), note=lambda t: None)
        return Debriefs(folder / "debriefs.json", tasks, emails, lambda: "Kapil", lambda p, s: assistant.ollama_json(args.model, p, s), note=print), tasks, emails, meetings

    def show(d):
        return [f"{i['kind']:8} {i.get('who') or '':8} {i['what']} | {i.get('result', '')} | {i.get('due') or ''}" for i in (d.open or {}).get("items", [])]

    cases = [("told", c) for c in TOLD] + [("corrected", c) for c in CORRECTED] + [("picks", c) for c in PICKS]
    for i, (sort, case) in enumerate(cases):
        if i % of != n - 1 or sort not in args.only or args.find.lower() not in str(case).lower():
            continue
        d, tasks, emails, meetings = new()
        started = time.time()
        if sort == "told":
            told, wants, (least, most) = case
            d.question(MEETING)
            answer = d.command(told, NOW)
            items = (d.open or {}).get("items", [])
            missed = [w for w in wants if not has(items, w)]
            score(told, not missed and least <= len(items) <= most, show(d) + [f"MISSED {w}" for w in missed] + [f"-> {answer}"], started)
        elif sort == "corrected":
            says, wants, nots = case
            d.question(MEETING)
            real, d.ask_model = d.ask_model, lambda p, s: SORTED  # as the model sorts it, to save the time
            d.command(FIRST, NOW)
            d.ask_model = real
            started = time.time()
            answer = d.command(says, NOW)
            items = (d.open or {}).get("items", [])
            ok = answer is None if wants is None else all(has(items, w) for w in wants) and not any(has(items, w) for w in nots) and len(items) >= 5
            score(says, ok, show(d) + [f"-> {answer}"], started)
        else:
            text, want = case
            from toolbox import Toolbox
            from reminders import Reminders
            calls = []
            box = Toolbox(lambda messages, tools: calls.extend(assistant.ollama_tools(args.model, messages, tools)) or [])
            for module in (d, emails, Reminders(assistant.Home(Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())), args.model), tasks, meetings):
                box.register(module)
            if not box.command(text, NOW):
                box.use_tools(text, NOW)
            got = calls[0][0] if calls else None
            score(text, got == want, [] if got == want else [f"{got}, not {want}"], started)
    print(f"{right} of {total}")


if __name__ == "__main__":
    main()
