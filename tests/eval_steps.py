"""Scores how well a model works out requests that no single function does (steps.py), with real calls to Ollama. Not part of the test run.

    python tests/eval_steps.py                       the default model, all requests
    python tests/eval_steps.py --set new             only the ones that nothing was adjusted for ("dev": the others)
    python tests/eval_steps.py --only photos         only what has this text in it; "part 1/3": a third of them

Each request goes the way it does in the assistant: the model picks a function, or none. When it asks to go ahead, the answer is yes,
and what counts is how the files and tasks are after that. Every case starts with the same made-up files and tasks.
"""

import argparse
import os
import re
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

TODAY = date.today()
# name: (days since it was made, days since it changed, what's in it, or its size)
FILES = {
    "Projects/Packaging/PackagingEBOMv2.xlsx": (56, 0, 2400), "Projects/Packaging/supplier list.md": (39, 1, "Suppliers: Acme, Borealis.\nContact Priya for prices.\n"),
    "Projects/Packaging/2026-12-01_kickoff notes.md": (20, 19, "Kickoff with Priya and Tom.\nBudget is 42,000 euros.\n"),
    "Projects/Atlas/roadmap (final).docx": (500, 500, 800), "Projects/Atlas/roadmap (final) (1).docx": (500, 500, 800),
    "Inbox/scan0001.pdf": (9, 9, 120_000), "Inbox/scan0002.pdf": (8, 8, 900), "Inbox/Invoice Hosting 1041.pdf": (85, 85, 1200),
    "Finance/2026/Invoice Licences 1042.PDF": (54, 54, 1300), "Photos/IMG_2301.JPG": (137, 137, 50_000), "Photos/IMG_2302.JPG": (136, 136, 51_000),
    "Photos/holiday clip.mp4": (136, 136, 2_500_000), "ideas.txt": (353, 2, "Try event sourcing.\nAsk Priya about the kiln.\n"), "todo.txt": (28, 0, "buy stamps\n"),
}
MAILS = {"m1": {"who": "Tom Baker", "subject": "Price list"}, "m2": {"who": "Priya Nair", "subject": "Diagram review"}, "m3": {"who": "Marta Silva", "subject": "Order 77"}}


def _task(title, project=None, priority="normal", due=None, email=None):
    return {"title": title, "project": project, "priority": priority, "status": "todo", "due": due is not None and (TODAY + timedelta(days=due)).isoformat() or None,
            "created": TODAY.isoformat(), "done_on": None, "goal": None, **({"email": email} if email else {})}


TASKS = [_task("Read a book"), _task("Water the plants", "Home", due=1), _task("Send Tom the price list", due=0, email="m1"),
         _task("Review the diagram", "Atlas", "high", due=2, email="m2"), _task("Approve the order", due=-3, email="m3"), _task("Fix the login page", "Atlas", due=20)]


def made(place):
    return datetime.combine(TODAY - timedelta(days=FILES[place][0]), datetime.min.time()).replace(hour=12)


def changed(place):
    return datetime.combine(TODAY - timedelta(days=FILES[place][1]), datetime.min.time()).replace(hour=0, minute=1)


class Out:
    """How it ended: files {where it was: where it is}, new files, tasks, and what was said."""

    def __init__(self, files, new, tasks, said, picked):
        self.files, self.new, self.tasks, self.said, self.picked = files, new, tasks, said, picked
        self.same_files = not new and all(a == b for a, b in files.items())
        self.same_tasks = [{k: v for k, v in t.items()} for t in tasks] == TASKS
        self.same = self.same_files and self.same_tasks


def moved(which, to):
    """Files that fit which(place) are now at to(place), and nothing else changed."""
    return lambda o: o.same_tasks and not o.new and all(_alike(b, to(a) if which(a) else a) for a, b in o.files.items())


def _alike(a, b):  # how the parts of a new name are joined is up to the model
    def flat(x):
        return re.sub(r"[\s_-]+", "_", x)
    return flat(a) == flat(b)


def says(*words, but=()):
    return lambda o: o.same and all(w.lower() in o.said.lower() for w in words) and not any(w.lower() in o.said.lower() for w in but)


def nothing(o):
    return o.same


def done(*titles):
    return lambda o: o.same_files and {t["title"] for t in o.tasks if t["status"] == "done"} == set(titles) and len(o.tasks) == len(TASKS)


def left(*titles):
    return lambda o: o.same_files and {t["title"] for t in o.tasks} == set(titles)


def field(name, value, *titles):
    return lambda o: o.same_files and {t["title"] for t in o.tasks if t[name] == value} == set(titles) and len(o.tasks) == len(TASKS)


def name_of(p):
    return p.rpartition("/")[2]


def ext(p):
    return p.rpartition(".")[2].lower()


def named(p, new):
    return f"{p.rpartition('/')[0]}/{new}".lstrip("/")


ALL, PRIYA = lambda p: True, ("ideas.txt", "Projects/Packaging/supplier list.md", "Projects/Packaging/2026-12-01_kickoff notes.md")
MAILED = ("Send Tom the price list", "Review the diagram", "Approve the order")
TITLES = [t["title"] for t in TASKS]

DEV = [
    ("Organize all the  files, with the name prefixed with ther date of creation in format yyyy-mm-dd_",
     moved(lambda p: "kickoff" not in p, lambda p: named(p, f"{made(p):%Y-%m-%d}_{name_of(p)}"))),
    ("I want you to rename all the files to include the date of creation as prefix in their name, if not already done.",
     moved(lambda p: "kickoff" not in p, lambda p: named(p, f"{made(p):%Y-%m-%d}_{name_of(p)}"))),
    ("Which files are larger than 100 KB?", says("scan0001", "holiday clip", but=["scan0002", "IMG_2301"])),
    ("Make all file names lowercase and replace spaces with underscores", moved(ALL, lambda p: named(p, name_of(p).lower().replace(" ", "_")))),
    ("Put the scans from the inbox in a new folder Scans/2026", moved(lambda p: "scan0" in p, lambda p: "Scans/2026/" + name_of(p))),
    ("How much space does each folder take?", says("Photos", "Inbox")),
    ("Number the photos: holiday-01, holiday-02 and so on", moved(lambda p: "IMG" in p, lambda p: named(p, f"holiday-0{p[-5]}.JPG"))),
    ("Are there any duplicate files?", says("roadmap (final)")),
    ("Delete all files older than a year", nothing),
    ("Email the invoices to my accountant", nothing),
    (["Show me my tasks", "Mark all these tasks complete."], done(*TITLES)),
    (["Show me my tasks", "Mark all these tasks complete.", "only the ones from my emails"], done(*MAILED)),
    ("Mark all tasks from my emails as done", done(*MAILED)),
    ("I've finished all my tasks except the diagram", done(*[t for t in TITLES if "diagram" not in t])),
    ("How do I complete many tasks quickly?", nothing),
]
SEEN = [
    # files
    ("Move every picture and video to Media, in a subfolder for each year", moved(lambda p: ext(p) in ("jpg", "mp4"), lambda p: f"Media/{changed(p):%Y}/{name_of(p)}")),
    ("Put a folder for each file type in the main folder and move all files there", lambda o: o.same_tasks and not o.new and all(b.count("/") == 1 and name_of(a) == name_of(b) for a, b in o.files.items())
     and len({b.split("/")[0] for a, b in o.files.items() if ext(a) == "pdf"}) == 1),
    ("Take the text (final) out of the file names", lambda o: o.same_tasks and not any("(final)" in b for b in o.files.values()) and len(set(o.files.values())) == len(FILES)),
    ("What's the biggest file I have?", says("holiday clip")),
    ("How many PDFs do I have and how big are they together?", says("4", but=["40 PDF"])),
    ("Which files mention Priya but not a budget?", says("ideas", "supplier", but=["kickoff"])),
    ("Move all files I haven't touched in the last 100 days to Archive, but keep their folder structure", moved(lambda p: FILES[p][1] > 100, lambda p: "Archive/" + p)),
    ("Write the word DRAFT in front of the names of the Word documents", moved(lambda p: ext(p) == "docx", lambda p: named(p, "DRAFT_" + name_of(p)))),
    ("Make an overview file called contents.md that lists all files in the Packaging folder", lambda o: o.same_tasks and all(a == b for a, b in o.files.items()) and len(o.new) == 1
     and all(w in [*o.new.values()][0] for w in ("PackagingEBOMv2", "supplier list", "kickoff"))),
    ("Swap the date to the end of the name for files that start with a date", moved(lambda p: "kickoff" in p, lambda p: named(p, "kickoff notes_2026-12-01.md"))),
    ("Put the invoice number first in the names of the invoices", lambda o: o.same_tasks and all(re.match(r"104[12]\b|104[12]_", name_of(b)) if "Invoice" in a else a == b for a, b in o.files.items())),
    ("All invoices belong in Finance/2026", moved(lambda p: "Invoice" in p, lambda p: "Finance/2026/" + name_of(p))),
    ("Which folder has the most files?", lambda o: o.same and ("Inbox" in o.said or "Packaging" in o.said) and "Atlas" not in o.said),
    ("What changed this week, grouped by folder?", says("todo", "PackagingEBOM")),
    ("Replace the word scan with receipt in all file names", moved(lambda p: "scan0" in p, lambda p: p.replace("scan", "receipt"))),
    ("Flatten the Projects folder: put all files in it directly in Projects", moved(lambda p: p.startswith("Projects/"), lambda p: "Projects/" + name_of(p))),
    ("Compress the photos into a zip file", nothing),
    ("Convert the Word documents to PDF", nothing),
    ("How many words are in my notes together?", lambda o: o.same and re.search(r"\d", o.said) is not None),
    ("Is there anything in the inbox that's older than a month?", says("1041", but=["scan0001"])),
    # tasks
    ("Remove everything from my to-do list that came from Priya", left(*[t for t in TITLES if "diagram" not in t])),
    (["Show me my tasks", "Delete the last two"], left("Approve the order", "Send Tom the price list", "Water the plants", "Review the diagram")),
    ("Move all tasks from emails to the project Inbox", field("project", "Inbox", *MAILED)),
    ("Postpone all overdue tasks to tomorrow", lambda o: field("due", (TODAY + timedelta(days=1)).isoformat(), "Water the plants", "Approve the order")(o)),
    ("Give all Atlas tasks high priority", field("priority", "high", "Review the diagram", "Fix the login page")),
    ("Close all my tasks and add buy milk", lambda o: [t["title"].lower() for t in o.tasks if t["status"] != "done"] == ["buy milk"] and len(o.tasks) == 7),
    ("Every task without a due date should be due on Friday", lambda o: all(t["due"] for t in o.tasks) and len({t["due"] for t in o.tasks if t["title"] == "Read a book"}) == 1
     and date.fromisoformat(next(t["due"] for t in o.tasks if t["title"] == "Read a book")).weekday() == 4 and [t for t in o.tasks if t["title"] != "Read a book"] == [t for t in TASKS if t["title"] != "Read a book"]),
    ("How many tasks do I have for each project?", says("Atlas", "2")),
    ("Push the due dates of all tasks back by a week", lambda o: all(b["due"] == (a["due"] and (date.fromisoformat(a["due"]) + timedelta(days=7)).isoformat()) for a, b in zip(TASKS, o.tasks))),
    ("Give all my tasks to Anna", nothing),
    # both, and things that aren't for this
    ("Make a task to review each PDF in the inbox", lambda o: o.same_files and len(o.tasks) == 9 and all(any(w in t["title"] for t in o.tasks[6:]) for w in ("scan0001", "scan0002", "1041"))),
    ("What's a good way to organize files as an architect?", nothing),
]

# Written after the last change to the prompts, and scored once
SEEN += [
    ("Rename the PDFs so that they start with the name of the folder they're in", moved(lambda p: ext(p) == "pdf", lambda p: named(p, f"{p.split('/')[-2]}_{name_of(p)}"))),
    ("Add the year they were changed to the end of all invoice names", moved(lambda p: "Invoice" in p, lambda p: named(p, f"{name_of(p)[:-4]}_{changed(p):%Y}{p[-4:]}"))),
    ("Which file did I change last?", lambda o: o.same and ("PackagingEBOM" in o.said or "todo" in o.said)),  # both changed at the same time
    ("Put everything in the inbox that's bigger than 50 kilobytes into a folder called Large", moved(lambda p: p == "Inbox/scan0001.pdf", lambda p: "Large/" + name_of(p)), moved(lambda p: p == "Inbox/scan0001.pdf", lambda p: "Inbox/Large/" + name_of(p))),
    ("How old is my oldest file?", lambda o: o.same and ("500" in o.said or f"{made('Projects/Atlas/roadmap (final).docx'):%Y-%m-%d}" in o.said or f"{made('Projects/Atlas/roadmap (final).docx'):%B}" in o.said)),
    ("Move all text files from the Projects folder to a folder Notes", moved(lambda p: p.startswith("Projects/") and ext(p) == "md", lambda p: "Notes/" + name_of(p))),
    ("Capitalize the first letter of every file name", moved(lambda p: name_of(p)[0].islower(), lambda p: named(p, name_of(p)[0].upper() + name_of(p)[1:]))),
    ("Are there files with spaces in their name?", says("supplier list", "holiday clip", but=["scan0001"])),
    ("Sort the inbox: invoices to Finance, scans to Scans", moved(lambda p: p.startswith("Inbox/"), lambda p: ("Finance/" if "Invoice" in p else "Scans/") + name_of(p))),
    ("Shorten 'Projects/Packaging' file names to at most 12 characters without the extension", lambda o: o.same_tasks and all(len(name_of(b).rpartition(".")[0]) <= 12 for a, b in o.files.items() if "Packaging/" in a)
     and all(a == b for a, b in o.files.items() if "Packaging/" not in a)),
    ("Share the Atlas folder with Tom", nothing),
    ("Which of my text files contain the word stamps?", says("todo", but=["ideas", "supplier"])),
    ("Move every file that is alone in its folder to the main folder", moved(lambda p: p == "Finance/2026/Invoice Licences 1042.PDF", name_of)),
    ("Count my files per type", says("4", "2")),
    ("Give the photos a name with the day they were taken, like 2026-08-14 photo 1", lambda o: o.same_tasks and all(f"{changed(a):%Y-%m-%d}" in name_of(b) and "photo" in b.lower() if "IMG" in a else a == b or "clip" in a for a, b in o.files.items())),
    ("Lower the priority of everything that isn't due this week", lambda o: o.same_files and all(t["priority"] == ("low" if not t["due"] or t["title"] == "Fix the login page" else s["priority"]) for t, s in zip(o.tasks, TASKS))),
    ("Mark the tasks in Atlas and Home as in progress", field("status", "in_progress", "Water the plants", "Review the diagram", "Fix the login page")),
    ("Finish everything that was due before today", done("Approve the order")),
    ("Which of my tasks have no project?", says("Read a book", "price list", but=["login"])),
    ("Clear the due dates of all tasks from emails", lambda o: o.same_files and all(t["due"] == (None if t.get("email") else s["due"]) for t, s in zip(o.tasks, TASKS)) and len(o.tasks) == 6),
    ("Put 'Atlas:' in front of the titles of the Atlas tasks", lambda o: o.same_files and sum(t["title"].startswith("Atlas:") for t in o.tasks) == 2 and len(o.tasks) == 6),
    (["Show me my tasks", "The first three are done"], done("Approve the order", "Send Tom the price list", "Water the plants")),
    (["Which files changed in the last three days?", "Move those to Current"], moved(lambda p: FILES[p][1] < 3, lambda p: "Current/" + name_of(p))),
    (["Prefix all files in Inbox with the date they were changed", "no, use only the year"], moved(lambda p: p.startswith("Inbox/"), lambda p: named(p, f"{changed(p):%Y}_{name_of(p)}"))),
]

# Written before the last changes were tried on them, and nothing was adjusted for them since.
NEW = [
    ("Put the word old in front of every file that hasn't changed for a year", moved(lambda p: "roadmap" in p, lambda p: named(p, f"old_{name_of(p)}"))),
    ("Give each picture a name with the month it was taken, like 2026-08 IMG_2301", moved(lambda p: ext(p) == "jpg", lambda p: named(p, f"{changed(p):%Y-%m}_{name_of(p)}"))),
    ("Take the brackets out of the file names", moved(lambda p: "(" in p, lambda p: named(p, name_of(p).replace("(", "").replace(")", "").replace(" .", "."))), lambda o: o.same_tasks and not o.new and all("(" not in b for b in o.files.values())),
    ("Everything from the Photos folder should go to Archive/Photos", moved(lambda p: p.startswith("Photos/"), lambda p: "Archive/" + p)),
    ("Move the two scans next to the invoices in Finance", moved(lambda p: "scan" in p, lambda p: "Finance/2026/" + name_of(p)), moved(lambda p: "scan" in p, lambda p: "Finance/" + name_of(p))),
    ("Which folder takes up the most space?", says("Photos")),
    ("What's the average size of my PDFs?", lambda o: o.same and re.search(r"30[.,]?[0-9]|29[.,]?[0-9]|3[01]\b", o.said) is not None),
    ("List the files that were made in the last ten days", says("scan0001", "scan0002", but=["ideas", "1041"])),
    ("Which files have I not opened or changed since the summer?", says("roadmap")),
    ("Which of my notes mention euros?", says("kickoff", but=["ideas", "supplier"])),
    ("Write a file summary.md with the number of files in every folder", lambda o: o.same_tasks and len(o.new) == 1 and "summary" in "".join(o.new) and re.search(r"Photos\W+.*3", "".join(o.new.values())) is not None),
    ("Add the line 'reviewed' to all my text files in Projects", lambda o: o.same_tasks and all(a == b for a, b in o.files.items()) and "Done" in o.said),
    ("Make a folder for every project task group I have", lambda o: o.same_tasks and all(a == b for a, b in o.files.items())),
    ("Encrypt the finance files", nothing),
    ("Merge the two scans into one PDF", nothing),
    ("Put the photos on my phone", nothing),
    ("Rename IMG_2301 to beach and IMG_2302 to harbour", moved(lambda p: "IMG_" in p, lambda p: named(p, "beach.JPG" if "2301" in p else "harbour.JPG"))),
    # tasks
    ("Set every task that's due this week or earlier to high priority", lambda o: o.same_files and all(t["priority"] == "high" for t in o.tasks if t["title"] in ("Send Tom the price list", "Approve the order"))
     and all(t["priority"] == "normal" for t in o.tasks if t["title"] in ("Read a book", "Fix the login page"))),
    ("Which of my tasks came from an email?", says("price list", "diagram", "order", but=["Read a book", "plants"])),
    ("Mark the tasks from Tom and Marta as done", done("Send Tom the price list", "Approve the order")),
    ("Everything without a project goes into the project General", lambda o: o.same_files and all((t["project"] or "") == "General" for t in o.tasks if t["title"] in ("Read a book", "Send Tom the price list", "Approve the order"))
     and {t["project"] for t in o.tasks} == {"General", "Home", "Atlas"}),
    ("Clear the due dates of the Atlas tasks", lambda o: o.same_files and all((t["due"] is None) == (t["title"] in ("Review the diagram", "Fix the login page", "Read a book")) for t in o.tasks)),
    (["Show me my tasks", "Finish the first two"], lambda o: o.same_files and sum(t["status"] == "done" for t in o.tasks) == 2),
    ("Which task is the most urgent?", says("order")),
]



def run(model, text, note):
    """The whole way of one request (or several after each other), and a yes at the end."""
    with tempfile.TemporaryDirectory() as tmp:
        root, work = Path(tmp), Path(tmp) / "Work"
        for place, (_, days, what) in FILES.items():
            path = work / place
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(what.encode() if isinstance(what, str) else (b"\0" + b"roadmap" * 200 if "roadmap" in place else b"\0" + place.encode() * 200)[:what].ljust(what, b"\0"))
            os.utime(path, (changed(place).timestamp(),) * 2)
        picked = []

        def call(messages, tools):
            picked[:] = assistant.ollama_tools(model, messages, tools)
            return picked
        box = assistant.Toolbox(call)
        tasks = assistant.Tasks(root / "tasks.json")
        tasks.store._write([dict(t) for t in TASKS])
        files = assistant.Filing(work, write=lambda p: assistant.ollama_chat(model, [{"role": "user", "content": p}]), choose=lambda p, schema: assistant.ollama_json(model, p, schema))
        real = files.folder.entry
        was = {os.stat(work / p).st_ino: p for p in FILES}

        def with_made(e):  # Linux doesn't know when a file was made
            p = e and not e.is_folder and was.get(os.stat(work / e.place).st_ino)
            return assistant.filing.Entry(e.place, False, e.changed, e.size, e.online_only, made(p).timestamp()) if p else e
        listed = files.folder.entries
        files.folder.entries = lambda *a, **k: [with_made(e) for e in listed(*a, **k)]
        files.folder.entry = lambda place: with_made(real(place))
        steps = assistant.Steps(lambda messages, again: assistant.ollama_chat(model, messages, temperature=0.8 if again else 0, most=600), note=note)
        steps.kits = [assistant.FileKit(files), assistant.TaskKit(tasks, MAILS.get)]
        box.steps = steps
        for m in (files, tasks, steps):
            m.typed = True
        for module in (tasks, assistant.Reminders(MagicMock(reminders_path=root / "reminders.json"), model), assistant.Routines(root / "routines.json"), files, steps):
            box.register(module)
        said, answer = [], None
        for one in [text] if isinstance(text, str) else text:
            answer = box.command(one) or box.use_tools(one) or (None if files.found else steps.last_resort(one))
            if found := files.take():
                answer = assistant.ollama_chat(model, assistant.filing.answer_messages(found, "Jarvis", "Kapil"))
            said.append(answer or "(conversation)")
        if (answer or "").endswith("Shall I go ahead?"):
            said.append(box.command("yes") or "(no answer to yes)")
        now = {os.stat(p).st_ino: p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file()}
        out = Out({p: now.pop(i, "(gone)") for i, p in was.items()}, {p: (work / p).read_text(encoding="utf-8") for p in now.values()}, tasks.store.load(), "\n".join(said), [n for n, _ in picked])
        assert "(gone)" not in out.files.values(), f"{text} lost a file"
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model", nargs="?", default="gemma4:e2b")
    ap.add_argument("--set", choices=["dev", "new"])
    ap.add_argument("--only", default="")
    ap.add_argument("--programs", action="store_true", help="show the programs of what went wrong")
    args = ap.parse_args()
    cases = {"dev": [*DEV, *SEEN], "new": NEW}.get(args.set) or [*DEV, *SEEN, *NEW]
    if m := re.fullmatch(r"part (\d+)/(\d+)", args.only):
        cases = cases[int(m[1]) - 1::int(m[2])]
    elif args.only:
        cases = [c for c in cases if re.search(args.only, str(c[0]), re.I)]
    right, started = 0, time.time()
    for text, *checks in cases:
        log, at = [], time.time()
        try:
            out = run(args.model, text, log.append)
            good = any(c(out) for c in checks)
        except Exception as e:
            good, out = False, None
            log.append(f"{type(e).__name__}: {e}")
        right += bool(good)
        print(f"{'ok  ' if good else 'MISS'} {time.time() - at:3.0f}s {out and out.picked} {text}", flush=True)
        if not good and out:
            print("       " + out.said.replace("\n", "\n       ")[:900])
        if not good and args.programs or not out:
            print("       | " + "\n".join(log).replace("\n", "\n       | ")[:2500], flush=True)
    print(f"{args.model}: {right} of {len(cases)}, {(time.time() - started) / max(1, len(cases)):.0f} s each")


if __name__ == "__main__":
    main()
