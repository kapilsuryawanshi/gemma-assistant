"""Scores how a model works with skills, with real calls to Ollama. Not part of the test run.

    python tests/eval_skills.py                       the first four parts below
    python tests/eval_skills.py pick                  is the right skill used for what you say, and none when none fits?
    python tests/eval_skills.py new                   the same with requests that weren't used to improve it
    python tests/eval_skills.py change                is what you want to be different understood?
    python tests/eval_skills.py schedule              does a scheduled job get the right skill?
    python tests/eval_skills.py plan                  the plan skill next to a direct answer, to read yourself (many minutes)
    python tests/eval_skills.py mine process-emails   the examples of one skill: first the built-in one, then with your changes
    python tests/eval_skills.py pick --model gemma4:e4b

The work, the emails and the people are made up. "mine" reads your own Assistant/skills folder, and nothing else of yours.
"""

import argparse
import runpy
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_reports import NOW, world  # noqa: E402  (this also makes stand-ins for the sound libraries)
import assistant  # noqa: E402
from home import Home, default_home  # noqa: E402
from routines import Routines, spoken_schedule  # noqa: E402
from skillbook import BOOK, BUILT_IN, Skillbook  # noqa: E402
from skills import Skills  # noqa: E402

# What's said, and the skill that has to do it. "" is none: a function of the assistant, or just an answer
PICK = [
    ("Process my emails", "process-emails"), ("Can you work through my inbox please?", "process-emails"), ("Go through the new emails and make tasks of what they ask", "process-emails"),
    ("Use the process emails skill", "process-emails"), ("Write a detailed proposal for a customer portal, and plan it first", "plan"),
    ("Make a plan for an analysis of our integration costs and then write it", "plan"), ("Use the plan skill to write a strategy for our API program", "plan"),
    ("Has Priya answered my email?", ""), ("Move all tasks from emails to the project Inbox", ""), ("Remind me tomorrow at 9 to answer the email from Tom", ""),
    ("How do I write a good project plan?", ""), ("I finished writing the cutover plan", ""), ("Write an email about the results of the football match", ""),
    ("Let's carry on with our holiday plans", ""), ("Add write the migration plan to my tasks", ""), ("What makes a good proposal?", ""), ("When is my next meeting?", ""),
]
# The same, but never used to improve anything
NEW = [
    ("Please handle all the new mail in my inbox", "process-emails"), ("Clear my inbox", "process-emails"), ("Could you process the emails from this morning and list the tasks?", "process-emails"),
    ("Plan and write an analysis of the risks of our cloud migration", "plan"), ("Put together a workshop on event design, start with a detailed plan", "plan"),
    ("Can you tell me if Marta sent an email?", ""), ("Move my planning session to a task for Friday", ""), ("The proposal was approved yesterday", ""), ("Remind Tom about the vendor quote", ""),
    ("Thanks, that plan sounds good", ""), ("Which reports did I draft?", ""), ("Reply to this email that Thursday works", ""),
]
# What's said: (the skill, words that have to be in what's kept)
CHANGE = [
    ("When you process my emails, never make a task of a survey", ("process-emails", "never survey")), ("The plan skill should always end with the costs", ("plan", "end costs")),
    ("In the reply drafts skill, keep the texts shorter from now on", ("reply-drafts", "shorter")), ("From now on the plan skill should write in simple English", ("plan", "simple english")),
    ("In the process emails skill, ignore everything from the canteen", ("process-emails", "canteen")),
]
# What's said: (the skill or "", the start of the schedule)
SCHEDULE = [
    ("Every weekday at 8 process my emails", ("process-emails", "every weekday at 8 AM")), ("Draft my status report every Friday at 3 pm", ("status-report", "every Friday at 3 PM")),
    ("Work through my inbox every morning at 7:30", ("process-emails", "every day at 7:30 AM")), ("Every Monday at 9 use the reply drafts skill for reminders to people who are late", ("reply-drafts", "every Monday at 9 AM")),
    ("Run the plan skill every Sunday at 6 pm to write a plan for my week", ("plan", "every Sunday at 6 PM")), ("Remind me every day at 10 pm to plan tomorrow", ("", "every day at 10 PM")),
    ("Every weekday at 9 go through my tasks and tell me what matters most", ("", "every weekday at 9 AM")), ("Every day at 5 pm ask me if I've answered my emails", ("", "every day at 5 PM")),
]
PLAN = [
    "Write a proposal to my manager to move our order interface from nightly file transfers to events. 40 stores, 3 teams, a budget of 60,000 euros, and it has to be live before the peak season in November.",
    "Analyse for our architecture board whether we should buy an API gateway or build on the open source one we already use for two products. We have 5 engineers who know it, 30 more APIs are coming this year, and auditors want central logging.",
    "Prepare a half-day workshop with a retail customer to agree on the scope of a returns portal: 8 people, half of them from the business, and they disagreed about refunds in the last meeting.",
]
# The examples of each skill, in the other files: scores, or drafts to read yourself
EXAMPLES = {"process-emails": ["eval_emails.py", "{model}"], "status-report": ["eval_reports.py", "show", "--model", "{model}"], "reply-drafts": ["eval_triage.py", "{model}", "--drafts"]}


def with_skills(model, folder):
    """Everything the assistant has, and skills that only note down that they're used."""
    _, box, called = world(model, folder)
    skills = Skills(Skillbook(BUILT_IN, folder / "skills"), box, lambda p, s: assistant.ollama_json(model, p, s), lambda p: "", lambda: "Kapil", note=lambda t: None)
    skills.used = []
    skills.use = lambda skill, *_, **__: skills.used.append(skill.name) or "Done."
    box.modules.insert(0, skills)
    routines = next(m for m in box.modules if isinstance(m, Routines))
    routines.skills = skills
    return box, skills, routines, called


def one(part, model, text, wanted):
    """(is it right?, what happened)"""
    with tempfile.TemporaryDirectory() as tmp:
        box, skills, routines, called = with_skills(model, Path(tmp))
        answer = box.command(text, NOW) or box.use_tools(text, NOW)
        if part in ("pick", "new"):
            return "".join(skills.used[:1]) == wanted, skills.used or called[:1] or answer
        if part == "change":
            name, words = wanted
            box.command("yes", NOW)
            kept = " ".join(skills.book.wishes(name)).lower()
            return bool(kept) and all(w in kept for w in words.split()), kept or answer
        got = [(r.get("skill") or "", spoken_schedule(r["schedule"])) for r in routines.store.load()]
        return len(got) == 1 and got[0][0] == wanted[0] and wanted[1] in got[0][1] + answer, answer


def compare_plans(model):
    for request in PLAN:
        times = []

        def write(prompt, most=800):  # with an event it's streamed, so that a slow computer doesn't run into the time limit
            return assistant.ollama_chat(model, [{"role": "user", "content": prompt}], cancel=threading.Event(), most=most)
        skills = Skills(BOOK, assistant.Toolbox(lambda *_: []), lambda p, s: assistant.ollama_json(model, p, s), write, lambda: "Kapil", on_status=lambda t: print("  ", t, flush=True))
        skills.typed = True
        for title, do in (("a direct answer", lambda: write(request, None)), ("the plan skill", lambda: skills.use(BOOK.get("plan"), request, datetime.now()))):
            start = time.time()
            text = do()
            times.append(time.time() - start)
            print(f"\n######## {title}: {times[-1]:.0f} seconds, {len(text.split())} words\n\n{text}\n", flush=True)
        print(f"The plan skill took {times[1] / times[0]:.1f} times as long.")


def examples(name, model):
    """Runs the examples of a skill twice, so that you can see whether your changes made it better."""
    script, (file, *arguments) = Path(assistant.__file__).resolve().parent, EXAMPLES[name]
    for title, yours in (("the built-in skill", None), ("with your changes", Home(default_home(script), script).skills_folder)):
        if yours and not (yours / name).is_dir():
            return print(f"You have no changes to {name}: there's no folder {yours / name}.")
        BOOK.yours = yours
        print(f"\n######## {name}: {title}\n", flush=True)
        sys.argv = [file, *(a.format(model=model) for a in arguments)]
        runpy.run_path(str(Path(__file__).with_name(file)), run_name="__main__")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("part", nargs="?", choices=["pick", "new", "change", "schedule", "plan", "mine"])
    parser.add_argument("skill", nargs="?", choices=list(EXAMPLES))
    parser.add_argument("--model", default=assistant.DEFAULT_MODEL)
    args = parser.parse_args()
    if args.part == "plan":
        return compare_plans(args.model)
    if args.part == "mine":
        return examples(args.skill or parser.error("which skill?"), args.model)
    for part, cases in (("pick", PICK), ("new", NEW), ("change", CHANGE), ("schedule", SCHEDULE)):
        if args.part in (None, part):
            start, good = time.time(), 0
            for text, wanted in cases:
                ok, got = one(part, args.model, text, wanted)
                good += ok
                print("ok   " if ok else "WRONG", text, "->", str(got)[:200], flush=True)
            print(f"{part}: {good} of {len(cases)}, {time.time() - start:.0f} seconds\n", flush=True)


if __name__ == "__main__":
    main()
