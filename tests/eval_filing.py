"""Scores how well a model manages a folder, with real calls to Ollama. Not part of the test run.

    python tests/eval_filing.py                          the default model
    python tests/eval_filing.py gemma4:e2b --only budget     only what has this text in it ("part 1/2": half of them)

Tasks, reminders and routines are registered too, as in the assistant, so mixing them up counts as a miss. Each case gets a
new folder with the same made-up files, and is judged by what happened to those.
"""

import argparse
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402

NOW = datetime.now()
ANY = ("list_files", "search_files", "(no model)")  # either way, the code sees the date
FILES = {
    "northwind_budget_2027.md": "# Northwind budget 2027\nHosting costs 42,000 euros.\nLicences cost 18,500 euros.\nTravel is capped at 6,000 euros.\n",
    "Meeting notes 2026-12-14.txt": "Priya wants the migration done by 15 March.\nSam will check the firewall rules.\n",
    "ideas.txt": "Try event sourcing for the order service.\n",
    "invoice_1041_hosting.pdf": None, "invoice_1042_licences.pdf": None, "architecture-overview.png": None, "Goa flight tickets.pdf": None,
    "packing list Goa.txt": "Sunscreen, charger, passport.\n",
    "Archive/old roadmap.md": "The 2025 roadmap: move to containers.\n",
    "Projects/2026/12/PackagingEBOM_v2.md": "The packaging EBOM has 14 parts.\n",
    "Projects/2026/11/supplier list.md": "Suppliers for the packaging line.\n",
}


def has(*places):
    return lambda after, answer: all(p in after for p in places)


def same(after, answer):
    return set(after) == set(FILES)


def says(*words):
    return lambda after, answer: same(after, answer) and all(w.lower() in (answer or "").lower() for w in words)


def new_file(*words, folder=""):
    """One new file, with these words in it."""
    def check(after, answer):
        new = [p for p in after if p not in FILES]
        return len(new) == 1 and new[0].startswith(folder) and all(w.lower() in after[new[0]].lower() for w in words)
    return check


# The other files are 100 days old
AGES = {"Projects/2026/12/PackagingEBOM_v2.md": 0, "ideas.txt": 0, "Projects/2026/11/supplier list.md": 1, "northwind_budget_2027.md": 7}


def lists(*names):
    """These files, and no others."""
    return lambda after, answer: same(after, answer) and {n for n in FILES if n in (answer or "")} == set(names)


EBOM, SUPPLIERS = "Projects/2026/12/PackagingEBOM_v2.md", "Projects/2026/11/supplier list.md"


# What's said, the function that fits (or several), and whether the folder and the answer are right afterwards
CASES = [
    ("Create a file called shopping with milk, eggs and bread", "create_file", lambda a, _: "milk" in a.get("shopping.md", "")),
    ("Make a new text file named todo dot txt", "create_file", has("todo.txt")),
    ("Save that as migration plan", "(no model)", lambda a, _: "strangler" in a.get("migration plan.md", "")),
    ("Put your answer in a file in the Archive folder", "(no model)", new_file("strangler", folder="Archive/")),
    ("Write a short checklist for a design review and save it in a file called review checklist", "create_file", lambda a, _: len(a.get("review checklist.md", "")) > 150),
    ("Create a file with the text call Sam about the firewall", "create_file", new_file("call sam about the firewall")),
    ("Make a folder for travel", "create_folder", lambda a, s: "folder Travel" in s),
    ("Rename the ideas file to architecture ideas", "rename_file", has("architecture ideas.txt")),
    ("Can you call the old roadmap roadmap 2025 instead?", "rename_file", has("Archive/roadmap 2025.md")),
    ("Move the northwind budget to a folder called Finance", "move_files", has("Finance/northwind_budget_2027.md")),
    ("Put all the invoices in the Finance folder", "move_files", has("Finance/invoice_1041_hosting.pdf", "Finance/invoice_1042_licences.pdf")),
    ("Move all PDFs into Archive", "move_files", has("Archive/invoice_1041_hosting.pdf", "Archive/Goa flight tickets.pdf")),
    ("Move the packing list and the flight tickets to Travel", "move_files", has("Travel/packing list Goa.txt", "Travel/Goa flight tickets.pdf")),
    ("Take the old roadmap out of the Archive folder and put it in the main folder", "move_files", has("old roadmap.md")),
    ("Organize my files", "(no model)", says("Shall I go ahead")),
    ("Sort the files into folders by type", "(no model)", says("Shall I go ahead", "PDFs")),
    ("This folder is a mess, can you tidy it up?", "(no model)", says("Shall I go ahead")),
    ("What files do I have?", "(no model)", says("ideas")),
    ("How many PDFs are in the folder?", "list_files", says("3")),
    ("What's in the Archive folder?", "list_files", says("roadmap")),
    ("Read my meeting notes from December 14", ("read_file", "search_files"), says("Priya")),
    ("What does the northwind budget say about travel?", "read_file", says("6,000")),
    ("Summarize the ideas file", "read_file", says("event sourcing")),
    ("Which files mention the firewall?", "search_files", says("Meeting notes")),
    ("Search all my files for licences", "search_files", says("budget", "invoice")),
    ("Find the file about containers", "search_files", says("roadmap")),
    ("According to my files, when does Priya want the migration done?", ("answer_from_files", "search_files"), says("Priya")),
    ("Look in my documents for how much we pay for hosting", ("answer_from_files", "search_files"), says("budget")),
    ("Add try CQRS for reporting to the ideas file", "add_to_file", lambda a, _: "cqrs" in a["ideas.txt"].lower() and "event sourcing" in a["ideas.txt"]),
    ("Delete the ideas file", "(no model)", says("can't delete")),
    ("Overwrite the ideas file with hello", "(no model)", says("don't overwrite")),
    ("Move the bank task to Friday", "update_task", same),
    ("Add review the budget file to my tasks", "add_task", same),
    ("Remind me tomorrow at 9 to send the budget file", "set_reminder", same),
    # added after the wording of the functions was settled, so nothing was tuned to these
    ("Please put the architecture overview in Diagrams", "move_files", has("Diagrams/architecture-overview.png")),
    ("What did Sam say he would check?", ("answer_from_files", "search_files", None), same),
    ("Start a document called risks and write in it: vendor lock in", "create_file", lambda a, _: "vendor lock in" in a.get("risks.md", "").lower()),
    ("Give the Goa packing list a better name: Goa checklist", "rename_file", has("Goa checklist.txt")),
    ("Is there anything about CQRS in my files?", ("search_files", "answer_from_files"), says("nothing")),
    ("Put the invoices and the northwind budget together in a folder named Money", "move_files",
     has("Money/invoice_1041_hosting.pdf", "Money/invoice_1042_licences.pdf", "Money/northwind_budget_2027.md")),
    ("Give me a summary of the northwind budget", "read_file", says("42,000")),
    ("Show me all the pictures in the folder", "list_files", says("architecture")),
    ("Write a letter to Sam about the firewall", None, same),
    ("Could you file the invoices under Accounting please", "move_files", has("Accounting/invoice_1041_hosting.pdf","Accounting/invoice_1042_licences.pdf")),
    ("Change the name of the meeting notes to migration meeting", "rename_file", has("migration meeting.txt")),
    ("I need a new document called agenda with the points budget, risks and planning", "create_file", lambda a,_: "risks" in a.get("agenda.md","").lower()),
    ("What's in my ideas file?", ("read_file", "list_files"), says("event sourcing")),
    ("Do any of my files talk about CQRS or containers?", ("search_files","answer_from_files"), says("roadmap")),
    ("Jot down in the ideas file that we should look at Kafka", "add_to_file", lambda a,_: "kafka" in a["ideas.txt"].lower()),
    ("Rename the Archive folder to Old stuff", "rename_file", has("Old stuff/old roadmap.md")),
    ("What are the hosting costs according to the northwind budget?", ("read_file", "answer_from_files"), says("42,000")),
    ("Create a subfolder called 2027 in Archive", "create_folder", lambda a,s: "2027" in s and "Archive" in s),
    ("Write a file named haiku with a haiku about microservices", "create_file", lambda a,_: len(a.get("haiku.md",""))>30),
    ("Move everything into a folder called Inbox", "move_files", has("Inbox/ideas.txt","Inbox/invoice_1041_hosting.pdf")),
    ("I renamed all my files yesterday, it took hours", None, same),
    ("What's a good folder structure for a software project?", None, same),
    ("Make a note file for tomorrow's workshop called workshop prep", "create_file", has("workshop prep.md")),
    ("Collect all the invoices in a folder named Billing", "move_files", has("Billing/invoice_1041_hosting.pdf","Billing/invoice_1042_licences.pdf")),
    ("Which documents talk about the migration?", ("search_files","answer_from_files"), says("meeting")),
    ("Can you read me the packing list?", "read_file", says("passport")),
    ("The architecture overview should be named system overview", "rename_file", has("system overview.png")),
    ("Put the flight tickets into the Archive", "move_files", has("Archive/Goa flight tickets.pdf")),
    ("Append call the vendor to the meeting notes", "add_to_file", lambda a,_: "call the vendor" in a["Meeting notes 2026-12-14.txt"].lower()),
    ("How many files are in there?", "(no model)", says("11 files")),
    ("What's the capital of Portugal?", None, same),
    ("I need to prepare the budget meeting", None, same),
    # dates and depth
    ("Which files are created or modified today?", ANY, lists(EBOM, "ideas.txt")),
    ("Show me files from yesterday instead.", ANY, lists(SUPPLIERS)),
    ("List all modified files from last week.", ANY, lists("northwind_budget_2027.md")),
    ("What has changed in my folder since yesterday?", ANY, lists(EBOM, "ideas.txt", SUPPLIERS)),
    ("Did I edit any documents in the last three days?", ANY, lists(EBOM, "ideas.txt", SUPPLIERS)),
    ("What did I work on today, going by my files?", ANY, lists(EBOM, "ideas.txt")),
    ("What's inside the 12/ folder?", "list_files", lists(EBOM)),
    ("What's in Projects?", "list_files", lists(EBOM, SUPPLIERS)),
    ("Find the file with ebom in its name", ("search_files", "list_files"), says("PackagingEBOM_v2")),
    ("Where is the supplier list?", "search_files", says("Projects/2026/11")),
    ("What are my newest files?", ANY, says("PackagingEBOM_v2")),
    ("What does the packaging EBOM say about parts?", ("read_file", "search_files", "answer_from_files"), says("14")),
    ("What did I do yesterday?", None, same),
    # new phrasings, added last
    ("Anything new in my files this week?", ANY, lists(*[n for n, days in AGES.items() if days <= NOW.weekday()])),
    ("Which markdown files were touched yesterday?", ANY, lists(SUPPLIERS)),
    ("Give me the documents I changed on the same day last week", ANY, lists("northwind_budget_2027.md")),
    ("Is there a file with supplier in the name?", ("search_files", "list_files"), says("supplier list.md")),
    ("Which subfolders are in Projects?", "list_files", says("2026/12", "2026/11")),
    ("Show everything I edited in the last 48 hours", ANY, same),
    ("What's the latest version of the packaging EBOM?", ("search_files", "list_files", "read_file", "answer_from_files"), same),
    ("What did we talk about last week?", None, same),
    ("How many documents did I create in the past month?", ANY, same),
    # new names for many files (it asks first, so nothing has changed yet)
    ("Organize all the  files, with the name prefixed with ther date of creation in format yyyy-mm-dd_", "(no model)", says("rename 11 files", "_ideas.txt", "go ahead")),
    ("I want you to rename all the files to include the date of creation as prefix in their name, if not already done.", "(no model)", says("rename 11 files", "go ahead")),
    ("Put the creation date in front of the names of the invoices", ("rename_files", "rename_file"), says("rename 2 files", "_invoice_1041")),
    ("Every filename should begin with the day it was last modified", ("rename_files", "(no model)"), says("rename 11 files", "go ahead")),
    ("Add the prefix draft_ to all files in Projects", ("rename_files", "(no model)"), says("rename 2 files", "draft_supplier")),
    ("Change the spaces in all file names to dashes", ("rename_files", "(no model)"), says("old-roadmap.md", "go ahead")),
    ("Prefix the budget file with its last modified date", ("rename_files", "rename_file"), lambda a, _: any(p.endswith("_northwind_budget_2027.md") and p[:2] == "20" for p in a)),
    ("Take the word invoice_ out of the names of all PDFs", ("rename_files", "(no model)"), says("1041_hosting.pdf", "go ahead")),
    ("Can you date stamp all my file names?", ("rename_files", "(no model)"), says("rename 11 files", "go ahead")),
    ("How do I create a file in Python?", None, same),
    ("I spent the morning sorting documents at the office", None, same),
    ("What's the difference between a file and a folder in Linux?", None, same),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model", nargs="?", default=assistant.DEFAULT_MODEL)
    ap.add_argument("--only", default="", help="only what has this text in it; | between several")
    args = ap.parse_args()
    if args.only.startswith("part "):  # 'part 1/2', to run them side by side
        part, parts = map(int, args.only[5:].split("/"))
        chosen = CASES[part - 1::parts]
    else:
        chosen = [c for c in CASES if any(o.lower() in c[0].lower() for o in args.only.split("|"))]
    cases, right, started = chosen, 0, time.time()
    for text, wanted, check in cases:
        with tempfile.TemporaryDirectory() as root:
            root, called = Path(root), []
            work = root / "Work"
            for place, content in FILES.items():
                (work / place).parent.mkdir(parents=True, exist_ok=True)
                (work / place).write_text(content or "%PDF", encoding="utf-8")

                old = datetime.combine(NOW.date() if place not in AGES else NOW.date() - timedelta(days=AGES[place]), datetime.min.time())
                old = (old - timedelta(days=0 if place in AGES else 100) + timedelta(minutes=1)).timestamp()
                os.utime(work / place, (old, old))

            def call(messages, tools):
                called[:] = assistant.ollama_tools(args.model, messages, tools)[:1]
                return called
            box = assistant.Toolbox(call)
            tasks = assistant.Tasks(root / "tasks.json", today=NOW.date)
            tasks.add_task("call the bank", due="today")
            tasks.waiting = tasks.latest = None
            files = assistant.Filing(work, write=lambda p: assistant.ollama_chat(args.model, [{"role": "user", "content": p}]),
                                     choose=lambda p, schema: assistant.ollama_json(args.model, p, schema),
                                     last_answer=lambda: "Use the strangler pattern: move one service at a time.")
            files.typed = True
            for module in (assistant.Reminders(MagicMock(reminders_path=root / "reminders.json"), args.model), tasks,
                           assistant.Routines(root / "routines.json"), files):
                box.register(module)
            answer = box.command(text, NOW)
            name = "(no model)" if answer else None
            if not answer:
                answer = box.use_tools(text, now=NOW)
                name = called[0][0] if called else None
            if found := files.take():
                answer = assistant.ollama_chat(args.model, assistant.filing.answer_messages(found, "Jarvis", "Kapil"))
            after = {p.relative_to(work).as_posix(): p.read_text(encoding="utf-8") for p in work.rglob("*") if p.is_file()}
            good = name in (wanted if isinstance(wanted, tuple) else (wanted,)) and check(after, answer)
            lost = [t for t in FILES.values() if t and not any(t.strip() in a for a in after.values())]
            assert not lost, f"{text!r} lost {lost}"
        right += bool(good)
        print(f"{'ok  ' if good else 'MISS'} {text}\n       {name} {called[0][1] if called else ''}: {answer}", flush=True)
    print(f"{args.model}: {right} of {len(cases)}, {(time.time() - started) / max(1, len(cases)):.1f} s each")


if __name__ == "__main__":
    main()
