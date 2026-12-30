"""Scores how well a model says which goal a document is evidence for, and understands what you say about your
documents, with real calls to Ollama. Not part of the test run.

    python tests/eval_finished.py                 everything, with the default model
    python tests/eval_finished.py goals say       only these parts: goals, unseen, say, answers
    python tests/eval_finished.py --model other:tag

The documents and goals are invented, never your own.
"""

import argparse
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402
from checkins import Checkins  # noqa: E402
from evidence import Evidence  # noqa: E402
from filing import Filing  # noqa: E402
from finished import Finished, Work  # noqa: E402
from goals import Goals  # noqa: E402
from planning import Planner  # noqa: E402
from reviews import Reviews  # noqa: E402
from tasks import Tasks  # noqa: E402
from test_finished import TODAY, Folder  # noqa: E402
from toolbox import Toolbox  # noqa: E402

GOALS = """1. [G1] Delivery excellence (30%)
   a. [G1.1] Deliver the Northwind migration project on time
   b. [G1.2] Conduct design reviews for all major releases
2. [G2] Technical leadership (25%)
   a. [G2.1] Define a reference architecture for cloud workloads
   b. [G2.2] Mentor three engineers
3. [G3] Innovation: build two proofs of concept using generative AI (20%)
4. [G4] Learning: complete an architecture certification (10%)
5. [G5] Grow presales: support ten RFP responses and build proposal templates (15%)
"""
# (place, how it starts, the goals that are right; "" is none)
DOCUMENTS = [
    ("Northwind/Migration cutover plan.docx", "Cutover plan for the Northwind migration. Steps for the weekend of March 6.", "G1.1 G1"),
    ("Northwind/Runbook.docx", "Runbook: moving the order database of Northwind to the new platform", "G1.1 G1"),
    ("Northwind/Status report week 50.pptx", "Northwind migration: status, risks, milestones", "G1.1 G1"),
    ("Reviews/Release 4 design review.docx", "Design review of release 4. Findings and decisions.", "G1.2 G1"),
    ("Reviews/Payment service review findings.xlsx", "", "G1.2 G1"),
    ("Architecture/Cloud reference architecture.pptx", "Reference architecture for workloads in the cloud. Principles, building blocks.", "G2.1 G2"),
    ("Architecture/Landing zone.vsdx", "", "G2.1 G2"),
    ("Architecture/ADR 12 event bus.md", "# ADR 12: Use an event bus between cloud services. Status: accepted", "G2.1 G2"),
    ("People/Mentoring plan for Sam.docx", "Mentoring plan. Goals for the next three months, sessions every two weeks.", "G2.2 G2"),
    ("PoC/Contract summarizer with an LLM.docx", "Proof of concept: summarizing contracts with a language model. Results.", "G3"),
    ("PoC/Chatbot demo.pptx", "Demo of the generative AI chatbot for the service desk", "G3"),
    ("Learning/Certification study notes.md", "Notes for the architecture certification exam, domain 1 to 4", "G4"),
    ("Sales/Contoso RFP response.docx", "Response to the request for proposal by Contoso. Our solution and approach.", "G5"),
    ("Sales/Proposal template.pptx", "Template for proposals: customer need, solution, price", "G5"),
    ("Private/Holiday packing list.md", "Passport, sun cream, chargers", ""),
    ("Private/Rental contract flat.docx", "Rental contract between the landlord and the tenant", ""),
    ("Finance/Travel expenses December.xlsx", "", ""),
    ("Finance/Invoice 2231.docx", "Invoice 2231 for office chairs. Total 480 euro.", ""),
    ("HR/Leave request form.docx", "Request for leave. Name, from, to, signature", ""),
    ("Team/Christmas party ideas.docx", "Bowling, dinner, escape room", ""),
    ("Shopping.txt", "milk, eggs, bread", ""),
    ("Recipes/Pasta bake.docx", "400 g pasta, tomatoes, cheese", ""),
    ("Private/School timetable.xlsx", "", ""),
    ("Phone numbers.txt", "Helpdesk 1200, reception 1000", ""),
    ("Misc/Laptop order.docx", "Order form for a new laptop with 32 GB memory", ""),
    ("Private/Fitness plan.docx", "Monday running, Wednesday swimming", ""),
]
# Written after the prompts were done, to see how they do on documents they weren't made for
UNSEEN = [
    ("Projects/NW data mapping.xlsx", "", "G1.1 G1"),
    ("Projects/Northwind lessons learned.docx", "What went well and what didn't in the migration of the first two sites", "G1.1 G1"),
    ("Design authority/Minutes review board billing release.docx", "Review board, billing release. Decisions: approved with two remarks.", "G1.2 G1"),
    ("Platform/Container hosting blueprint.docx", "Blueprint for hosting containers in the cloud: network, identity, logging", "G2.1 G2"),
    ("Team/Coaching sessions Alex.md", "Session 3 with Alex: how to run a design workshop", "G2.2 G2"),
    ("Ideas/Assistant that writes test cases.pptx", "Can a language model write our test cases? What we tried and what came out", "G3"),
    ("Study/Mock exam results.docx", "Mock exam 2: 74 percent. Weak: security domain", "G4"),
    ("Bids/Fabrikam tender answers.docx", "Answers to the questions in the tender of Fabrikam", "G5"),
    ("Documents/Car insurance.docx", "Your policy number and cover", ""),
    ("Documents/Parking permit application.docx", "Application for a parking permit at the office", ""),
    ("Garden/Planting schedule.xlsx", "", ""),
    ("Home/Kitchen renovation plan.docx", "New cabinets, plumbing in week 3, budget 9000", ""),
    ("Office/Desk booking list.xlsx", "", ""),
    ("Letters/Complaint to the airline.docx", "My flight was cancelled and I ask for a refund", ""),
]
SAY = [
    ("Which of my documents can I use as evidence for my goals?", "find_evidence_in_files"),
    ("Find evidence for my appraisal in my files", "find_evidence_in_files"),
    ("Did I finish any documents that count towards my goals?", "find_evidence_in_files"),
    ("Look through my files for proof for my objectives", "find_evidence_in_files"),
    ("Are there finished presentations that I should log as evidence?", "find_evidence_in_files"),
    ("Check my folder for things that help my appraisal", "find_evidence_in_files"),
    ("What did I work on this week?", "week_of_work"),
    ("What have I been working on last week?", "week_of_work"),
    ("Give me a summary of my week", "week_of_work weekly_review"),
    ("What did I get done this week?", "week_of_work"),
    ("Can you summarize what I worked on this week?", "week_of_work"),
    ("Let's do my weekly review", "weekly_review"),
    ("How was my week?", "weekly_review week_of_work"),
    ("What evidence do I have for goal 2?", "list_evidence"),
    ("I presented the design to the customer, that's evidence for goal 1", "log_evidence"),
    ("What did I do yesterday?", "what_i_did"),
    ("Which files mention the firewall?", "search_files answer_from_files"),
    ("What are my goals?", "list_goals command"),
]
ANSWERS = [
    ("I'd say it's ready to go", "logged"), ("It is, you can put it in", "logged"), ("Absolutely", "logged"), ("That one's wrapped up", "logged"),
    ("Yes, Priya signed it off on Tuesday", "logged"), ("Hmm, I have to add two more chapters", "later"),
    ("I'm waiting for comments from the team", "later"), ("Not quite, the last part is missing", "later"),
    ("That was written by a colleague", "no"), ("It has nothing to do with my goals", "no"), ("Nah, that one isn't important", "no"),
    ("What time is it?", "open"), ("Tell me something about event buses", "open"),
]


def world(model, folder):
    ask = lambda prompt, schema: assistant.ollama_json(model, prompt, schema)  # noqa: E731
    today = lambda: TODAY  # noqa: E731
    g = Goals(folder / "goals.md", ask, today=today)
    g.path.write_text(GOALS, encoding="utf-8")
    g.confirm_goals()
    t = Tasks(folder / "tasks.json", goals=g, today=today)
    e = Evidence(folder / "evidence.json", g, t, today=today)
    p = Planner(folder / "plans.json", g, t, e, ask, today=today)
    r = Reviews(folder / "reviews.json", g, t, e, p, today=today)
    c = Checkins(folder / "checkins.json", t, goals=g, evidence=e, reviews=r)
    d = Folder(folder / "work")
    f = r.finished = c.finished = Finished(folder / "finished.json", d, g, e, ask, today=today)
    called = []

    def tools(messages, schemas):
        calls = assistant.ollama_tools(model, messages, schemas)
        called.extend(name for name, _ in calls[:1])
        return calls
    box = Toolbox(tools)
    for module in (p, c, r, f, e, g, t, Filing([folder / "work"])):
        box.register(module)
    return f, d, box, called


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("parts", nargs="*")
    parser.add_argument("--model", default=assistant.DEFAULT_MODEL if hasattr(assistant, "DEFAULT_MODEL") else "gemma4:e2b")
    args = parser.parse_args()
    total = right = 0

    def score(ok, line):
        nonlocal total, right
        total, right = total + 1, right + ok
        print(("ok    " if ok else "WRONG ") + line, flush=True)

    start = time.time()
    if not args.parts or {"goals", "unseen"} & set(args.parts):
        with tempfile.TemporaryDirectory() as tmp:
            f, d, _, _ = world(args.model, Path(tmp))
            for place, text, goals in UNSEEN if "unseen" in args.parts else DOCUMENTS:
                d.add(place, 4, 3)
                d.texts[place] = text
                got = f._goal_for(Work([d.files[place]]), f.ask_model) or ""
                score(got in goals.split() if goals else not got, f"{place}: {got or 'none'}" + ("" if got in goals.split() or got == goals else f" (not {goals or 'none'})"))
    if not args.parts or "say" in args.parts:
        for text, names in SAY:
            with tempfile.TemporaryDirectory() as tmp:
                f, d, box, called = world(args.model, Path(tmp))
                (d.root / "Northwind").mkdir(parents=True)
                (d.root / "Northwind/Runbook.docx").write_text("x")
                box.command(text) or box.use_tools(text)
                score(called[0] in names.split() if called else "command" in names, f"{text}: {called[:1]}")
    if not args.parts or "answers" in args.parts:
        for text, state in ANSWERS:
            with tempfile.TemporaryDirectory() as tmp:
                f, d, box, called = world(args.model, Path(tmp))
                d.add("Northwind/Runbook.docx", 4, 3)
                f.look(lambda *_: {"kind": "professional", "goal": "G1.1"})
                f.ask()
                said = box.command(text) or box.use_tools(text)
                got = f._load()["files"][0]["state"]
                score(got == state, f"{text}: {got}, {called[:1]} {said}")
    print(f"\n{right} of {total} right, {time.time() - start:.0f} s")


if __name__ == "__main__":
    main()
