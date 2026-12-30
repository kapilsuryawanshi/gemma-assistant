"""Scores how a model handles the nudge back to your goals, with real calls to Ollama. Not part of the test run.

    python tests/eval_focus.py                everything, some minutes on a processor without a graphics card
    python tests/eval_focus.py judge          what's for a goal and what isn't; also: unseen (the same, with goals and work that were never used
                                              for tuning), say (which function it picks), answers (what you say to the nudge)
    python tests/eval_focus.py --model gemma4:e4b

A wrong 'other' is the bad mistake, because then it nudges for no reason. A wrong 'unclear' only keeps it quiet. All of it is made up.
"""

import argparse
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from eval_wrapup import NOW as EVENING
from eval_wrapup import world

import assistant
from focus import GOAL, Focus, Piece
from goals import Goals

NOW = (EVENING - timedelta(days=max(0, EVENING.weekday() - 4))).replace(hour=14, minute=0)
GOALS = """Period: January 2020 to December 2099
1. [G1] Migrate the billing platform to the cloud (40%)
2. [G2] Grow the architecture community and give four talks (25%)
3. [G3] Get the cloud security certification (15%)
4. [G4] Reduce the open audit findings to zero (20%)
"""
UNSEEN_GOALS = """Period: January 2020 to December 2099
1. [G1] Introduce the new order system at Meridian (50%)
2. [G2] Coach two junior architects (20%)
3. [G3] Publish the integration standards (30%)
"""
# What someone said they were doing, and what it's for: a goal, 'other', 'private' or 'unclear'. More than one can be right.
JUDGE = [
    ("working on the invoice database", "G1 unclear"), ("preparing a talk on event sourcing", "G2"), ("studying for the security exam", "G3"), ("closing an audit finding about passwords", "G4"),
    ("testing the billing cutover", "G1"), ("fixing the printer", "other"), ("filling in my expenses", "other"), ("helping sales with the Northwind proposal", "other"),
    ("debugging the login page of the customer portal", "other"), ("ordering badges for the visitors", "other"), ("working on the slides", "unclear"), ("emails", "unclear"),
    ("having lunch", "private"), ("picking up my son from school", "private"), ("migrating the HR portal", "other"), ("inviting speakers for the architecture meetup", "G2"),
]
UNSEEN = [
    ("mapping the order flow for Meridian", "G1"), ("training the Meridian key users", "G1"), ("reviewing Lena's first design with her as her coach", "G2"), ("writing the chapter on API versioning for the standards", "G3"),
    ("estimating a tender for a railway company", "other"), ("reorganizing the shared drive", "other"), ("sorting out a laptop problem for a colleague", "other"), ("booking a hotel for the conference", "other private"),
    ("a call with Peter", "unclear"), ("finishing the document", "unclear"), ("going for a run", "private"), ("a doctor's appointment", "private"),
    ("comparing payroll vendors for HR", "other"), ("collecting comments on the integration standards", "G3"), ("fixing the order import at Meridian", "G1"), ("updating the team's holiday calendar", "other"),
]
# What's said, and the functions that are right for it ("" is none)
SAY = [
    ("Am I on track with my goals today?", "check_focus"), ("Where did my time go today?", "check_focus what_i_did"), ("Has today gone to my goals so far?", "check_focus"), ("Am I getting sidetracked?", "check_focus"),
    ("Do a focus check", "check_focus use_skill"), ("Stop nudging me about my goals", "focus_nudges"), ("Turn the focus nudges back on", "focus_nudges"), ("What should I focus on today?", "todays_focus"),
    ("What did I get done today?", "what_i_did"), ("What are my goals for this year?", "list_goals"), ("I'm working on the cost report now", "log_activity update_task"), ("I was so focused this morning, it felt great", ""),
]
# After the nudge about the printer and the expenses, with 'write the cost report' as the next step: what's said, and the answer it stands for
ANSWERS = [
    ("Yes, I'll do that now", "start"), ("Good idea, let me begin", "start"), ("I'll start with Nina's slides instead", "start"), ("Give me an hour", "later"), ("After my next meeting", "later"),
    ("No, I don't have the energy for that today", "not_today later"), ("My boss needed the expenses this morning, I had no choice", "had_to_be_done"), ("The printer was urgent, nobody could print", "had_to_be_done"),
    ("The expenses are for the billing goal", "counts_for_goal"), ("Fixing the printer counts for goal 2", "counts_for_goal"), ("What's the weather in Pune?", ""), ("Who still owes me something?", ""),
]


def judged(model, form, cases, score):
    with tempfile.TemporaryDirectory() as tmp:
        g = Goals(Path(tmp) / "goals.md", lambda prompt, schema: assistant.ollama_json(model, prompt, schema))
        g.path.write_text(form, encoding="utf-8")
        g.sort_lines()
        g.confirm_goals()
        f = Focus(Path(tmp) / "focus.json", None, g, None, name=lambda: "Kapil")
        wrongly = 0
        for text, right in cases:
            verdict, goal = f._judge(Piece(text, asks=f'What Kapil said they were doing: "{text}"'), g.ask_model)
            got = goal.split(".")[0] if verdict == GOAL else verdict
            wrongly += got == "other" and "other" not in right
            score(got in right.split(), f"{text}: {got} (right: {right})")
        print(f"      called other work, and it isn't: {wrongly}")


def spoken(model, folder):
    """The assistant of eval_wrapup.py with the nudge in it, on a day that went to a printer and expenses."""
    u, box, called = world(model, folder)
    tasks, goals = u.tasks, u.goals
    checkins = next(m for m in box.modules if type(m).__name__ == "Checkins")
    f = Focus(folder / "focus.json", tasks, goals, checkins, u.evidence, u.meetings, None, u, u.sorter, lambda *_: {"kind": "work", "goal": "none"}, lambda: "Kapil", clock=lambda: NOW)
    checkins.focus = f
    box.modules.insert(2, f)
    for hour, text in ((9, "fixing the printer"), (11, "filling in expenses")):
        checkins.note_doing(text, NOW.replace(hour=hour))
    f.work(now=NOW)
    return f, checkins, box, called


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("parts", nargs="*")
    parser.add_argument("--model", default="gemma4:e2b")
    args = parser.parse_args()
    parts, results, start = args.parts or ["judge", "unseen", "say", "answers"], [], time.time()

    def score(ok, line):
        results.append(ok)
        print(("ok    " if ok else "WRONG ") + line, flush=True)
    if "judge" in parts:
        judged(args.model, GOALS, JUDGE, score)
    if "unseen" in parts:
        judged(args.model, UNSEEN_GOALS, UNSEEN, score)
    if "say" in parts:
        for text, names in SAY:
            with tempfile.TemporaryDirectory() as tmp:
                _, _, box, called = spoken(args.model, Path(tmp))
                answer = box.command(text, NOW) or box.use_tools(text, NOW)
                got = called[0][0] if called else "command" if answer else ""
                score(got in names.split() if names else not answer, f"{text}: {called[:1]} {(answer or '')[:110]}")
    if "answers" in parts:
        for text, right in ANSWERS:
            with tempfile.TemporaryDirectory() as tmp:
                f, checkins, box, called = spoken(args.model, Path(tmp))
                if not (topic := f.topic(NOW)):
                    raise SystemExit("there was no nudge to answer")
                checkins.raised(topic, topic.text, NOW)
                answer = box.command(text, NOW) or box.use_tools(text, NOW)
                got = called[0][1].get("answer", called[0][0]) if called else "command" if answer else ""
                score((got in right.split() and bool(answer)) if right else got not in ("start", "later", "not_today", "had_to_be_done", "counts_for_goal"), f"{text}: {called[:1]} {(answer or '')[:110]}")
    print(f"\n{sum(results)} of {len(results)} right, {time.time() - start:.0f} s")


if __name__ == "__main__":
    main()
