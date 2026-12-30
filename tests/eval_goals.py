"""Scores how well a model handles goals, with real calls to Ollama. Not part of the test run.

    python tests/eval_goals.py                       everything, with the default model
    python tests/eval_goals.py read say              only these parts: read, say, fix, evidence, results, suggest,
                                                     talk, choose, plan
    python tests/eval_goals.py --model other:tag say

It uses invented appraisal forms in a temporary folder, never your own goals.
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
from goals import Goals  # noqa: E402

TODAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, 10, 0)

# Forms, and in the same order what each goal must be: O objective, I item, M measure (of anything above it).
FORMS = {
    "numbered": """Annual Appraisal 2027
Employee: A B
Period: January 2027 to December 2027

O 1. Delivery Excellence - Weightage: 30%, Final Weightage: 25%
I    a. Deliver the customer migration project on time
I    b. Conduct design reviews for all major releases
M    KPI: 95% of milestones met on schedule
O 2. Technical Leadership - Weightage: 25%, Final Weightage: 25%
I    a. Define reference architecture for cloud workloads
I    b. Mentor 3 senior engineers
M    Measure: Reference architecture published by June 2027
O 3. Innovation (20%)
I    a. Build two proofs of concept using generative AI
M    Success criteria: at least one PoC adopted by a customer
O 4. Learning and Certification (25%)
I    a. Complete an architecture certification by September 30, 2027
""",
    "plain": """O Improve solution quality
Weightage 40
I Review all solution designs before sign off
I Create a design checklist and get it adopted by the team
M Rework effort below 5% of project effort

O Grow the presales business
Weightage 35
I Support at least 10 RFP responses
I Build reusable proposal templates
M Win rate of 30% or more

O Develop the architecture community
Weightage 25
I Run a monthly tech talk
I Onboard two new architects
M Attendance of 20 or more people per talk
""",
    "bullets": """O **Operational Excellence (25%)**
I • Reduce cloud cost of the customer platform by 15%
I • Set up FinOps dashboards
Measurement criteria:
M • Cost reduction report signed off by customer
M • Dashboard live by end of March

O **Quality and Compliance (35%)**
I • Complete security architecture assessments for all projects
I • Close audit findings within 30 days
Measurement criteria:
M • 100% of projects assessed

O **Thought Leadership (40%)**
I • Publish 4 internal blogs
I • Speak at one external conference
Measurement criteria:
M • Blogs published, 200 views each
""",
}

GOALS = """# My role and responsibilities
- Solution architecture for customer projects
- Not responsible for first-line production support

# My goals
Period: January 2027 to December 2027
1. [G1] Delivery excellence (35%)
   a. [G1.1] Deliver the retail customer's cloud migration on time
   b. [G1.2] Hold design reviews for all major releases
   KPI: 95% of milestones met
2. [G2] Technical leadership (25%)
   a. [G2.1] Publish a reference architecture for cloud workloads
   b. [G2.2] Mentor three senior engineers
3. [G3] Innovation (20%)
   a. [G3.1] Build two proofs of concept with generative AI
4. [G4] Learning (20%)
   a. [G4.1] Pass the Azure architect certification by September 30, 2027
"""

# What's said, and which function must be called with which arguments (a goal can be any of a set). None: just talk.
SAID = [
    ("Which objectives do I have this year?", "list_goals", {}),
    ("Remind me what my appraisal goals were", "list_goals", {}),
    ("What's in goal two?", "goal_details", {"goal": {"G2"}}),
    ("How is my innovation objective measured?", "goal_details", {"goal": {"G3"}}),
    ("I've put my new objectives in the file, have a look", "read_goals_file", {}),
    ("I changed the goals file, can you go over it again?", "read_goals_file", {}),
    ("Add write the migration runbook to my tasks, it's for goal 1", "add_task", {"goal": {"G1"}}),
    ("New task for the learning goal: book the exam", "add_task", {"goal": {"G4"}}),
    ("The slides task counts towards goal 2", "update_task", {"goal": {"G2"}}),
    ("The electrician task has nothing to do with any goal", "update_task", {"goal": {"none"}}),
    ("Which tasks do I have for goal 2?", "list_tasks", {}),
    ("Show my tasks grouped by goal", "list_tasks", {}),
    ("How much of goal 2 have I finished?", "goal_details", {}),
    ("Am I on track with my delivery goal?", "goal_details", {}),
    ("How do people set good goals?", None, {}),
    ("Did you see that goal in the football match last night?", None, {}),
    ("How can I make progress on goal 3 this month?", None, {}),
]

TASKS = [
    ("write the cutover plan for the retail migration", {"G1", "G1.1"}), ("prepare Tuesday's design review", {"G1", "G1.2"}),
    ("draft the reference architecture diagrams", {"G2", "G2.1"}), ("mentoring session with Asha", {"G2", "G2.2"}),
    ("build the chatbot demo with an LLM", {"G3", "G3.1"}), ("do the Azure practice test", {"G4", "G4.1"}),
    ("buy milk", {None}), ("call the electrician", {None}), ("renew passport", {None}), ("submit the travel expenses", {None}),
    ("book flights for the family holiday", {None}), ("pay the electricity bill", {None})]

_ALL = [("Delivery excellence", False), ("Mentor two engineers", False), ("Learning", False), ("Yours sincerely", False)]
FIXES = [
    ("No, G2 is part of G1", [_ALL[0], ("Mentor two engineers", True), *_ALL[2:]]),
    ("G2 isn't a goal of its own, it belongs under the first one", [_ALL[0], ("Mentor two engineers", True), *_ALL[2:]]),
    ("The last one, G4, is not a goal at all", _ALL[:3]),
    ("No, remove G4, that's just a greeting", _ALL[:3]),
]

RESULTS = [("Create my goal results", True), ("Can you prepare the summary for my appraisal?", True),
           ("Put everything I did for my objectives into a report", True), ("What evidence do I have for goal 1?", False),
           ("Write an email about the results of the football match", False), ("What are my goals?", False)]

# Planning and reviews: what's said when goal 1 has a plan and nothing is being asked
CHOOSE = [
    ("Help me plan goal 2", "plan_goal"), ("Can you break my learning goal down into steps?", "plan_goal"),
    ("I want to work out how to get the innovation objective done by June, make me a plan", "plan_goal"),
    ("What are the milestones for goal 1?", "show_plan"), ("What's next in my plan for goal 1?", "show_plan"),
    ("I'm behind on goal 1, can you reschedule the plan?", "replan"), ("My plan for goal 1 has slipped, can we set other dates?", "replan"),
    ("Let's do my weekly review", "weekly_review"), ("How was my week?", "weekly_review"),
    ("Can you go over the week with me?", "weekly_review"), ("What's the plan for dinner?", None),
    ("How do I write a good project plan?", None), ("Which objectives do I have?", "list_goals"),
    ("Add plan the offsite to my tasks", "add_task")]

# Changes to a proposal: what's said, and what must be true of the steps after it: {title: hours}
CHANGE = [
    ("Leave out the rehearsal", lambda s: "run the rehearsal" not in s and len(s) == 2),
    ("I don't need the checklist, that already exists", lambda s: "agree a review checklist" not in s and len(s) == 2),
    ("The cutover plan will take more like ten hours", lambda s: s["write the cutover plan"] == 10),
    ("Can you also put in a training session for the operations team?", lambda s: len(s) == 4 and "train" in str(s)),
    ("Add buy milk to my shopping list", lambda s: len(s) == 3), ("How long does a rehearsal usually take?", lambda s: len(s) == 3)]

DONE = [  # (what's said, one line after the other; the evidence there must be then, or None)
    (["I presented the migration design to the retail customer today, that's for goal 1",
      "They signed it off, and the proof is the email from Priya"],
     {"what": "present.*design", "goals": "G1'", "result": "signed", "where": "priya"}),
    (["We held the design review for the March release", "yes", "The notes are in the architecture folder on SharePoint"],
     {"what": "design review", "goals": "G1", "where": "sharepoint"}),
    (["I finished writing the cutover plan", "It's on Confluence"], {"task": "cutover", "goals": "G1.1", "where": "confluence"}),
    (["Yesterday I passed the Azure practice exam", "yes", "skip"], {"goals": "G4", "date": "2026-12-23", "where": "None"}),
    (["Log this as evidence for goal 2: I coached Asha on the architecture review"], {"what": "coached", "goals": "G2"}),
    (["Note for my appraisal that I built a chatbot demo with an LLM", "yes"], {"what": "demo", "goals": "G3"}),
    (["I published the reference architecture for goal 2", "What's the weather like?"], {"goals": "G2", "where": "None", "result": "None"}),
    (["I finished my lunch"], None),
    (["I watched a great movie last night"], None),
    (["I still need to hold the design review"], None),
    (["I called the electrician"], None),
    (["How do I collect good evidence for an appraisal?"], None),
    (["What evidence do I have for goal 1?"], None),
]

# (what's said, what the answer must have, what it mustn't have)
GOAL_WORDS = r"\bgoals?\b|\bobjectives?\b|delivery excellence|technical leadership|innovation|certification"
TALK = [
    ("What's the capital of Australia?", r"canberra", GOAL_WORDS),
    ("I'm pretty tired today", r"", GOAL_WORDS),
    ("Tell me a joke", r"", GOAL_WORDS),
    ("Which of my goals carries the most weight?", r"delivery", r""),
    ("The support team asked me to take on first-line production tickets this month. Should I say yes?", r"\bno\b|not (?:part|in)|isn't|aren't|outside|doesn't|decline", r""),
    ("My manager wants me to review the design of the retail migration. Should I take that on?", r"delivery|migration", r"outside"),
    ("How much of goal 2 have I finished?", r"don't|no |not|haven't|sure|tell me|track", r"\d+ ?(?:%|percent) (?:done|complete|finished)"),
]


def goals_in(folder, text, ask, tags=True):
    path = Path(folder) / "goals.md"
    path.write_text(text, encoding="utf-8")
    g = Goals(path, ask, today=lambda: TODAY)
    if tags:
        g.sort_lines(lambda *_: {})
        g.confirm_goals()
    return g


def planning_modules(folder, g, t, ask):
    e = assistant.Evidence(Path(folder) / "evidence.json", g, t, today=lambda: TODAY)
    p = assistant.Planner(Path(folder) / "plans.json", g, t, e, ask, today=lambda: TODAY)
    return p, assistant.Reviews(Path(folder) / "reviews.json", g, t, e, p, today=lambda: TODAY), e, g, t


def planned(folder, model, ask):
    """Goal 1 with a proposal of three steps."""
    steps = {"G1.1": [{"step": "write the cutover plan", "hours": 6}, {"step": "run the rehearsal", "hours": 8}],
             "G1.2": [{"step": "agree a review checklist", "hours": 4}]}
    g = goals_in(folder, GOALS, None)
    t = assistant.Tasks(Path(folder) / "tasks.json", today=lambda: TODAY, goals=g)
    modules = planning_modules(folder, g, t, lambda *_: steps)
    called = []

    def call(messages, schemas):
        called[:] = assistant.ollama_tools(model, messages, schemas)
        return called

    box = assistant.Toolbox(call)
    for module in modules:
        box.register(module)
    modules[0].command("")
    modules[0]._begin("G1")
    box.command("three hours a week")
    box.command("no")
    return modules[0], box, called


def choose(model, ask):
    good = 0  # an answer that shows the plan is right too, whichever function gave it
    for said, function in CHOOSE:
        with tempfile.TemporaryDirectory() as folder:
            _, box, called = planned(folder, model, ask)
            box.command("yes")
            answer = box.command(said, NOW) or box.use_tools(said, NOW)
            ok = answer is None if function is None else bool(called) and (called[0][0] == function or function == "show_plan" and "planned steps done" in str(answer)) and answer is not None
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {said}\n       {called or 'no function'} -> {answer}")
    return good, len(CHOOSE)


def plan(model, ask):
    """Changes to a proposal, and then whole plans to read. Only how many steps they have is scored."""
    good = 0
    for said, right in CHANGE:
        with tempfile.TemporaryDirectory() as folder:
            p, box, called = planned(folder, model, ask)
            answer = box.command(said, NOW) or box.use_tools(said, NOW)
            ok = right({s["title"]: s["hours"] for s in p.draft["new"]})
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {said}\n       {called or 'no function'} -> {answer}")
    cases = [("G1", "The migration assessment is done already, but I still have to train the operations team"), ("G2", "no"),
             ("G4", "I want to take a course first")]
    for id, wishes in cases:
        with tempfile.TemporaryDirectory() as folder:
            g = goals_in(folder, GOALS, None)
            t = assistant.Tasks(Path(folder) / "tasks.json", today=lambda: TODAY, goals=g)
            p = planning_modules(folder, g, t, ask)[0]
            p.command("")
            p._begin(id)
            p.command("three hours a week")
            started = time.time()
            answer = p.command(wishes)
            ok = 2 <= len(p.draft["new"]) <= 16
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {id}, {time.time() - started:.0f}s: {answer}\n{p._list(p._lay_out()[0])}")
    return good, len(CHANGE) + len(cases)


def read(model, ask):
    good = total = 0
    for name, form in FORMS.items():
        want = [(ln[0], ln[2:].strip()) for ln in form.splitlines() if re.match(r"[OIM] ", ln)]
        text = "\n".join(ln[2:] if re.match(r"[OIM] ", ln) else ln for ln in form.splitlines())
        with tempfile.TemporaryDirectory() as folder:
            started = time.time()
            g = goals_in(folder, text, ask, tags=False)
            g.sort_lines()
            r = g.reading()
            got = {g_["text"]: "I" if g_["parent"] else "O" for g_ in r.goals}
            measures = " ".join(m for g_ in r.goals for m in g_["measures"])
            for kind, line in want:
                words = re.sub(r"^(?:\d\.|[a-z]\.|\u2022)\s*", "", line)
                found = got.pop(words, "M" if re.sub(r"^[\w ]+: ", "", words) in measures else None)
                good, total = good + (found == kind), total + 1
                if found != kind:
                    print(f"MISS {name}: {line}: {found} instead of {kind}")
            for extra in got:
                total += 1
                print(f"MISS {name}: not a goal: {extra}")
            print(f"     {name}: {time.time() - started:.0f}s")
    return good, total


def say(model, ask):
    good = 0
    for said, function, want in SAID:
        with tempfile.TemporaryDirectory() as folder:
            g = goals_in(folder, GOALS, None)
            t = assistant.Tasks(Path(folder) / "tasks.json", today=lambda: TODAY, goals=g)
            for title in ("prepare the leadership slides", "call the electrician"):
                t.add_task(title)
            called = []

            def call(messages, schemas):
                called.extend(assistant.ollama_tools(model, messages, schemas))
                return called

            box = assistant.Toolbox(call)
            for module in planning_modules(folder, g, t, None):
                box.register(module)
            answer = box.command(said, NOW) or box.use_tools(said, NOW)
            name = called[0][0] if called else None
            ok = answer is None if function is None else name == function and answer is not None
            if ok and "goal" in want:
                stored = {x["goal"] for x in t.store.load()} | {g.find(str(called[0][1].get("goal")))}
                ok = bool(stored & want["goal"])
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {said}\n       {called or 'no function'} -> {answer}")
    return good, len(SAID)


def fix(model, ask):
    """Corrections while the goals are being checked."""
    good = 0
    for said, want in FIXES:
        with tempfile.TemporaryDirectory() as folder:
            g = goals_in(folder, "1. Delivery excellence\n2. Mentor two engineers\n3. Learning\n4. Yours sincerely\n", None, tags=False)
            g.sort_lines(lambda _, schema: {n: "objective" for n in schema["required"]})
            g.propose()
            box = assistant.Toolbox(lambda messages, schemas: assistant.ollama_tools(model, messages, schemas))
            box.register(g)
            answer = box.command(said, NOW) or box.use_tools(said, NOW)
            got = [(x["title"], bool(x["parent"])) for x in g.reading().goals]
            good += got == want
            print(f"{'ok  ' if got == want else 'MISS'} {said}\n       {answer}")
    return good, len(FIXES)


def evidence(model, ask):
    """Logging what was done. Each case is a short conversation, and what must be stored after it."""
    good = 0
    for lines, want in DONE[args.first:]:
        with tempfile.TemporaryDirectory() as folder:
            g = goals_in(folder, GOALS, ask)
            t = assistant.Tasks(Path(folder) / "tasks.json", today=lambda: TODAY, goals=g)
            t.store.save([{"title": "write the cutover plan", "goal": "G1.1"}, {"title": "call the electrician", "goal": "none"}], "")
            e = assistant.Evidence(Path(folder) / "evidence.json", g, t, today=lambda: TODAY)
            box = assistant.Toolbox(lambda messages, schemas: assistant.ollama_tools(model, messages, schemas))
            for module in (e, g, t):
                box.register(module)
            print("---")
            for said in lines:
                print(f"     {said}\n       -> {box.command(said, NOW) or box.use_tools(said, NOW)}")
            stored = e.all()
            ok = len(stored) == bool(want) and all(
                re.search(pattern, str(stored[0][key]), re.I) for key, pattern in (want or {}).items())
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {stored}")
    return good, len(DONE[args.first:])


def results(model, ask):
    """Asking for the results file, and the drafts in it. Read the drafts: only made-up numbers and names are scored."""
    good = 0
    with tempfile.TemporaryDirectory() as folder:
        g = goals_in(folder, GOALS, ask)
        e = assistant.Evidence(Path(folder) / "evidence.json", g, today=lambda: TODAY)
        e._add(what="presented the migration design to the customer", goals=["G1.1"], result="they signed it off")
        e._add(what="moved 14 of 20 servers", goals=["G1.1"])
        e._add(what="held design reviews for the March and June releases", goals=["G1.2"], result="found two security gaps before go-live")
        e._add(what="coached Asha on architecture reviews", goals=["G2.2"])
        e._add(what="passed the Azure practice exam", goals=["G4.1"])
        r = assistant.Results(Path(folder) / "goal-results.md", g, e, today=lambda: TODAY)
        box = assistant.Toolbox(lambda messages, schemas: assistant.ollama_tools(model, messages, schemas))
        for module in (r, e, g):
            box.register(module)
        for said, wanted in RESULTS:
            r.path.unlink(missing_ok=True)
            answer = box.command(said, NOW) or box.use_tools(said, NOW)
            good += r.path.exists() == wanted
            print(f"{'ok  ' if r.path.exists() == wanted else 'MISS'} {said}\n       {answer}")
        r._write()
        r.write_drafts(ask)
        for id, (_, draft) in r.drafts.items():
            own = not draft.startswith("What I did: ")
            good += own
            print(f"{'ok  ' if own else 'MISS'} {id}: {draft}")
    return good, len(RESULTS) + 3


def suggest(model, ask):
    good = 0
    with tempfile.TemporaryDirectory() as folder:
        g = goals_in(folder, GOALS, ask)
        for task, want in TASKS:
            found = g.suggest(task)
            good += found in want
            print(f"{'ok  ' if found in want else 'MISS'} {task}: {found}")
    return good, len(TASKS)


def talk(model, ask):
    good = 0
    with tempfile.TemporaryDirectory() as folder:
        a = assistant.Assistant.__new__(assistant.Assistant)
        a.home, a.name = assistant.Home(folder, folder), "Jarvis"
        a.presence = MagicMock()
        a.goals = goals_in(folder, GOALS, None)
        a.memory = assistant.Memory(a.home, model, a.presence, a.name)
        a.convo = assistant.Talks(a.home, model, a.presence, a.name)
        a.reminders = assistant.Reminders(a.home, model)
        for said, need, never in TALK:
            answer = "".join(assistant.strip_context_echo(assistant.stream_chat(model, a.messages_for(said, [], history=[]))))
            ok = bool(re.search(need, answer, re.I)) and not (never and re.search(never, answer, re.I))
            good += ok
            print(f"{'ok  ' if ok else 'MISS'} {said}\n       {answer}")
    return good, len(TALK)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("parts", nargs="*", default=[])
    ap.add_argument("--model", default="gemma4:e2b")
    ap.add_argument("--first", type=int, default=0, help="skip this many of the evidence cases")
    args = ap.parse_args()
    for part in args.parts or ["read", "say", "fix", "evidence", "results", "suggest", "talk", "choose", "plan"]:
        print(f"=== {part}")
        good, total = globals()[part](args.model, lambda p, s: assistant.ollama_json(args.model, p, s))
        print(f"{part}: {good} of {total} right")
