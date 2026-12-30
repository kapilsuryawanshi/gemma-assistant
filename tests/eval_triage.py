"""Scores how a model judges actions, with real calls to Ollama. Not part of the test run.

    python tests/eval_triage.py             what it suggests for each action
    python tests/eval_triage.py --voice     how well it picks the functions for what you say about them
    python tests/eval_triage.py --drafts    changes to a draft (to read yourself)

All goals, requests and names are made up.
"""

import argparse
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402
from emails import Emails  # noqa: E402
from goals import Goals  # noqa: E402
from ollama_client import ollama_json, ollama_tools  # noqa: E402
from tasks import Tasks  # noqa: E402
from triage import DELEGATE, DO, IGNORE, LATER, QUICK, Sorter, suggest  # noqa: E402

GOALS = """# My goals

## Goal 1: Move the Northwind platform to the cloud (40%)
- Design the target architecture and get it approved by June 30
- Migrate the reporting database by September 30

## Goal 2: Improve security of customer solutions (30%)
- Complete a security review for each customer solution

## Goal 3: Grow the architecture community (30%)
- Give four tech talks in the year
- Mentor two junior architects

## My role
- Solution architect for customer projects
- Review designs and estimate effort for proposals
"""
WEDNESDAY = date(2027, 1, 6)
SOON, FAR = "2027-01-07", "2027-01-22"
# The request, who asks, the subject, when it's needed, the goal (its number, 0 for none) and what may be suggested
ACTIONS = [
    ("update the target architecture with the new API gateway", "Priya Shah", "Northwind architecture", SOON, 1, (DO,)),
    ("write the migration plan for the reporting database", "Tom Berg", "Reporting database", FAR, 1, (LATER, DO)),
    ("complete the security review of the billing solution", "Marta Diaz", "Billing go-live", FAR, 2, (LATER, DO)),
    ("confirm whether single sign-on is possible in phase 1", "Priya Shah", "Northwind phase 1", SOON, None, (QUICK, DO)),
    ("submit the December timesheet", "HR Services", "Timesheet missing", SOON, 0, (QUICK,)),
    ("approve the purchase order for the licenses", "Marta Diaz", "Purchase order", SOON, 0, (QUICK,)),
    ("fill in the canteen survey", "Facilities", "Your opinion counts", None, 0, (IGNORE,)),
    ("join the photo contest of the social club", "Social Club", "Photo contest", None, 0, (IGNORE,)),
    ("book a meeting room for the customer visit", "Tom Berg", "Customer visit", FAR, 0, (QUICK, DELEGATE)),
    ("collect the phone numbers of all suppliers in a spreadsheet", "Tom Berg", "Supplier list", FAR, 0, (DELEGATE,)),
    ("give a tech talk about event streaming in February", "Lena Novak", "Tech talks", FAR, 3, (LATER, DO)),
    ("complete the mandatory data protection training", "Compliance Team", "Training due", FAR, 0, (LATER, QUICK, DO)),
    ("estimate the effort for the Fabrikam proposal", "Marta Diaz", "Fabrikam proposal", FAR, 0, (LATER, DO)),
    ("taste the new coffee and give feedback", "Facilities", "New coffee machine", None, 0, (IGNORE,)),
    # added after the wording was settled
    ("send Tom the slides of last week's design review", "Tom Berg", "Slides", SOON, None, (QUICK,)),
    ("translate the lunch menu for the visitors", "Office Team", "Lunch menu", FAR, 0, (DELEGATE, IGNORE)),
    ("review Anna's first design as her mentor", "Anna Weiss", "My first design", FAR, 3, (LATER, DO)),
    ("repair the heating in building B", "Facilities", "Heating", FAR, 0, (DELEGATE,)),
    ("vote for the name of the new meeting room", "Office Team", "Meeting room name", None, 0, (IGNORE,)),
    # added last, to see how it does on what it wasn't tuned on
    ("decide between option A and B for the cluster size", "Priya Shah", "Northwind sizing", SOON, 1, (QUICK, DO)),
    ("sign up for the running club", "Sports Team", "Run with us", None, 0, (IGNORE,)),
    ("send the travel expenses of December", "Finance", "Expenses", SOON, 0, (QUICK, DO)),
    ("update the contact list of the project team", "Tom Berg", "Contacts", FAR, 0, (DELEGATE, QUICK)),
    ("check the threat model of the Contoso solution", "Marta Diaz", "Contoso threat model", FAR, 2, (LATER, DO)),
    ("write the user manual for the coffee machine", "Facilities", "Manual", FAR, 0, (DELEGATE, IGNORE)),
]
VOICE = [
    ("What are people waiting on me for?", "sort_actions"), ("Help me decide what to do with all these requests", "sort_actions"), ("Can we prioritize my action items?", "sort_actions"),
    ("Delegate the supplier spreadsheet to Tom", "decide_action"), ("Let's ignore the canteen survey", "decide_action"), ("Does the canteen survey support my goals?", "weigh_action"),
    ("Is the canteen survey worth my time?", "weigh_action"), ("What have I delegated?", "decided"), ("Which quick actions do I still have?", "decided"),
    ("Send Lena a reminder about the budget numbers", "remind_person"), ("Follow up with Lena", "remind_person"), ("Draft a follow-up to Lena about the budget numbers", "remind_person"),
    ("Can I see the reply drafts you made?", "show_drafts"), ("Remind me to call Lena at 4 pm", "set_reminder"), ("Add ignore list cleanup to my tasks", "add_task"),
    ("Who hasn't answered me yet?", "waiting_for"), ("What's due today?", ("list_tasks", "todays_focus")), ("I finished the supplier spreadsheet", "complete_task"),
    ("Move the timesheet to Friday", ("update_task", "decide_action")), ("How do I delegate better?", None), ("What do my emails need from me?", "email_tasks"),
]
# While 'fill in the canteen survey' is open, in words that the code doesn't know: (choice, name)
ANSWERS = [("That one can go to the bin", "ignore"), ("Tom is better placed for this, pass that along to him", "delegate"), ("I'd rather get it out of the way real fast", "do_quickly"),
           ("Not this week, find me a slot on Tuesday", "schedule"), ("I want to take that one on personally", "do_myself"), ("What's the weather like tomorrow?", None), ("I took care of that yesterday", "already_done")]


SORTED = []


def build(model):
    folder = Path(tempfile.mkdtemp())
    home = assistant.Home(folder / "Assistant", folder)
    ask = lambda prompt, schema: ollama_json(model, prompt, schema)  # noqa: E731
    goals = Goals(home.goals_path, ask, today=lambda: WEDNESDAY)
    goals.path.write_text(GOALS, encoding="utf-8")
    if SORTED:
        goals.store_path.write_text(SORTED[0], encoding="utf-8")
    else:  # the model sorts the lines of goals.md, once
        goals.sort_lines()
        goals.confirm_goals()
        SORTED.append(goals.store_path.read_text(encoding="utf-8"))
    tasks = Tasks(home.tasks_path, goals=goals, today=lambda: WEDNESDAY)
    emails = Emails(home.emails_path, tasks, lambda: "Kapil", read=lambda since, known: {"mails": [], "more": False}, show=lambda m: None, note=lambda t: None)
    return home, goals, tasks, emails, Sorter(home.triage_path, tasks, emails, goals, lambda: "Kapil", ask)


def judging(model, part, of):
    home, goals, tasks, emails, sorter = build(model)
    good = 0
    for title, who, subject, due, goal, wanted in ACTIONS[part::of]:
        item = {"kind": "action", "key": f"task:{title}", "title": title, "who": who, "subject": subject, "due": due, "email": "x", "source": "", "promised": False}
        facts = sorter._judge(item, sorter.ask_model)
        got = suggest(facts, facts["goal"], date.fromisoformat(due) if due else None, WEDNESDAY)
        right = got in wanted and (goal is None or (goals.objective_of(facts["goal"]) if facts["goal"] else "G0") == f"G{goal}")
        good += right
        print("ok  " if right else "MISS", title, "->", got, {k: v for k, v in facts.items() if k != "goals"}, flush=True)
    print(f"{good} of {len(ACTIONS[part::of])}")


def voice(model, part, of):
    from checkins import Checkins
    from reminders import Reminders
    from toolbox import Toolbox
    now, good = datetime(2027, 1, 6, 9, 20), 0
    for said, wanted in (VOICE + ANSWERS)[part::of]:
        home, goals, tasks, emails, sorter = build(model)
        for title, who, subject, due, *_ in ACTIONS[4:10]:
            tasks.store.add_quietly({"title": title, "project": None, "priority": "normal", "status": "todo", "due": due, "created": "2027-01-05", "done_on": None, "goal": None, "asked_by": who})
        emails.add_follow_up("Lena Novak", "the budget numbers", (WEDNESDAY - timedelta(days=2)).isoformat())
        item = next(i for i in sorter.actions() if "survey" in i["title"])
        sorter._make_drafts(item, IGNORE, "", None, "")
        sorter.drafts = lambda s=sorter: s._load()["drafts"]
        if (said, wanted) in ANSWERS:
            sorter._change(lambda data: data["judged"].update({item["key"]: {"goal": None, "goals": sorter._goals_now(), "thing": "", "size": "minutes", "kind": "fun", "serves": False, "role": True}}))
            sorter._ask(item)
        picked = []
        box = Toolbox(lambda messages, tools: picked.extend(ollama_tools(model, messages, tools)) or [])
        for module in (sorter, emails, Checkins(home.checkins_path, tasks, goals=goals, emails=emails, sorter=sorter), goals, Reminders(home, model), tasks):
            box.register(module)
        direct = box.command(said, now)
        if not direct:
            box.use_tools(said, now)
        got = "(code)" if direct else picked[0][0] if picked else None
        if (said, wanted) in ANSWERS and picked:
            got = picked[0][1].get("choice")
        right = got in wanted if isinstance(wanted, tuple) else got == wanted
        good += right
        print("ok  " if right else "MISS", said, "->", direct or picked[:1], flush=True)
    print(f"{good} of {len((VOICE + ANSWERS)[part::of])}")


def drafts(model, part, of):
    home, goals, tasks, emails, sorter = build(model)
    title, who, subject, due, *_ = ACTIONS[0]
    item = {"kind": "action", "key": f"task:{title}", "title": title, "who": who, "subject": subject, "due": due, "email": "", "source": "", "promised": False}
    sorter.drafts = lambda: sorter._load()["drafts"]
    for wish in ("Make it shorter", "Say that I need the gateway settings from the network team first", "Make it friendlier", "Offer a call on Friday instead")[part::of]:
        sorter._forget_drafts(item["key"])
        d = sorter._make_drafts(item, DO, "the target architecture", date(2027, 1, 7), "")[0]
        sorter._show_with("", [d])
        sorter.heard = wish
        print(f"--- {wish}\n{sorter.change_draft(wish)}\n{sorter.drafts()[0]['text']}\n", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", nargs="?", default=assistant.DEFAULT_MODEL)
    ap.add_argument("--voice", action="store_true")
    ap.add_argument("--drafts", action="store_true")
    ap.add_argument("--part", default="1/1", help="one of so many parts, such as 1/3")
    args = ap.parse_args()
    part, of = map(int, args.part.split("/"))
    started = time.time()
    (voice if args.voice else drafts if args.drafts else judging)(args.model, part - 1, of)
    print(f"{time.time() - started:.0f} seconds")


if __name__ == "__main__":
    main()
