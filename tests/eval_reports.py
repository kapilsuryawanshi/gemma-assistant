"""Scores how a model handles the report drafts, with real calls to Ollama. Not part of the test run.

    python tests/eval_reports.py               everything, a few minutes on a processor without a graphics card
    python tests/eval_reports.py say           which function it picks, and what comes of it
    python tests/eval_reports.py parts         what it makes of the headings and columns of formats it hasn't seen
    python tests/eval_reports.py parts new     the same with other ones, which weren't used to improve it
    python tests/eval_reports.py format        changing a format in your own words
    python tests/eval_reports.py show          prints a timesheet and a status report
    python tests/eval_reports.py --model gemma4:e4b

The work and the people are made up.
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
from checkins import Checkins  # noqa: E402
from debrief import Debriefs  # noqa: E402
from emails import Emails  # noqa: E402
from evidence import Evidence  # noqa: E402
from finished import Finished  # noqa: E402
from goals import Goals  # noqa: E402
from meetings import Meetings  # noqa: E402
from planning import Planner  # noqa: E402
from reminders import Reminders  # noqa: E402
from reports import Reports, Section, ask_column, ask_part, part_from, pieces, read_format, STANDARD  # noqa: E402
from results import Results  # noqa: E402
from reviews import Reviews  # noqa: E402
from routines import Routines  # noqa: E402
from tasks import Tasks  # noqa: E402
from toolbox import Toolbox  # noqa: E402
from triage import Sorter  # noqa: E402
from workfacts import Projects, WorkFacts  # noqa: E402

TODAY = date(2027, 1, 15)   # a Friday
NOW = datetime(2027, 1, 15, 14, 0)
MON, TUE, WED, THU, FRI = (TODAY - timedelta(days=n) for n in (4, 3, 2, 1, 0))
FORM = "Period: January 2027 to December 2027\n1. [G1] Migrate the billing platform (60%)\n2. [G2] Grow the architecture community (40%)\n"

# What's said: (the text, was a draft made just before?, the functions that are right ("" is none), a check of what came of it or None)
SAY = [
    ("Draft my timesheet for this week", False, "draft_report", lambda r: r.draft.name == "timesheet" and r.draft.first == MON),
    ("Can you do my timesheet?", False, "draft_report", lambda r: r.draft.name == "timesheet"),
    ("Prepare the status report for last week please", False, "draft_report", lambda r: r.draft.name == "status report" and r.draft.last == MON - timedelta(days=1)),
    ("I need to send my manager a status report for December", False, "draft_report", lambda r: r.draft.first == date(2026, 12, 1)),
    ("Fill in the hours of this week for me, for the timesheet", False, "draft_report", lambda r: r.draft.name == "timesheet"),
    ("Give me a status report about the Northwind project for my boss", False, "draft_report", lambda r: r.draft.only == "Northwind"),
    ("I spent three hours on Northwind yesterday", False, "note_hours", lambda r: r._load()["told"] == [{"day": THU.isoformat(), "project": "Northwind", "hours": 3.0, "what": ""}]),
    ("Log 90 minutes for the Contoso project today, for the interface review", False, "note_hours", lambda r: r._load()["told"][0]["project"] == "Contoso" and r._load()["told"][0]["hours"] == 1.5),
    ("Yesterday I worked half a day on mentoring", False, "note_hours", lambda r: r._load()["told"][0]["hours"] == 4 and "entoring" in r._load()["told"][0]["what"]),
    ("Tuesday was only two hours for Northwind", True, "note_hours", lambda r: ("Northwind", TUE.isoformat(), 2) in [(t["project"], t["day"], t["hours"]) for t in r._load()["told"]]),
    ("Add one and a half hours of training on Wednesday", True, "note_hours", lambda r: r._load()["told"][0]["hours"] == 1.5 and r._load()["told"][0]["day"] == WED.isoformat()),
    ("The project code for Northwind is NW-4711", False, "set_project", lambda r: r.projects.code("Northwind") == "NW-4711"),
    ("My project codes: use 0815 for Contoso", False, "set_project", lambda r: r.projects.code("Contoso") == "0815"),
    ("The vendor call is for Contoso", True, "set_project command", lambda r: r.projects.find("Vendor call") == "Contoso"),
    ("The architecture board belongs to Internal", True, "set_project command", lambda r: r.projects.find("Architecture board") == "Internal"),
    ("The vendor call isn't work, leave it out", True, "set_project command", lambda r: r.projects.find("Vendor call") == "Not work"),
    ("Leave the risks out of my status report from now on", False, "change_report_format", lambda r: "isk" not in r.open["text"]),
    ("Add a section about training to the status report", False, "change_report_format", lambda r: "raining" in r.open["text"]),
    ("The columns of my timesheet should be date, activity, hours and remarks", False, "change_report_format", lambda r: read_format(r.open["text"]).sections[0].columns == ["Date", "Activity", "Hours", "Remarks"]),
    ("What does my status report look like now?", False, "show_report_format", None),
    ("What did I get done today?", False, "what_i_did", None), ("Let's do my weekly review", False, "weekly_review", None), ("Create my goal results", False, "create_results", None),
    ("Remind me in two hours to hand in my timesheet", False, "add_reminder create_reminder set_reminder", None), ("Add finish the timesheet to my tasks", False, "add_task", None),
    ("How do I write a good status report?", False, "", None), ("What's a timesheet for?", False, "", None), ("The meeting took two hours and went nowhere", False, "", None),
    ("What's the capital of Peru?", True, "", None), ("Add call the bank to my tasks", True, "add_task", None), ("What meetings do I have on Monday?", True, "show_meetings command", None),
    ("I finished testing the rollback", True, "complete_task", None),
]
# Parts of formats that aren't the standard ones: (heading, text, how, kinds that have to be in it, kinds that may be)
PARTS = [
    ("Accomplishments", "", "list", {"done"}, {"worked_on", "decision"}), ("Highlights of the week", "The three most important results", "list summary", {"done"}, {"worked_on", "decision"}),
    ("Blockers", "", "list", {"blocked"}, {"late", "owed"}), ("Lowlights", "What didn't go as planned", "list summary", {"late"}, {"blocked", "owed"}),
    ("Plan for next week", "", "list", {"next"}, {"in_progress"}), ("Open points with others", "Who I'm waiting for", "list", {"owed"}, {"blocked", "asked"}),
    ("Key decisions", "", "list", {"decision"}, set()), ("Meetings attended", "", "list", {"meeting"}, {"decision"}), ("Ongoing work", "", "list", {"in_progress"}, {"worked_on"}),
    ("Management summary", "In two sentences", "summary", {"done"}, {"worked_on", "decision", "late", "blocked", "next", "in_progress"}),
    ("Overall status", "Green, amber or red", "user_writes", set(), set()), ("Budget", "How much of the budget is spent", "user_writes", set(), set()),
    ("Mood", "How I feel about the project", "user_writes", set(), set()), ("Requests from the customer", "What they still want from me", "list", {"asked"}, set()),
]
COLUMNS = [
    ("Assignment", "project"), ("Effort", "hours"), ("Remarks", "what other"), ("Cost centre", "code"), ("Performed work", "what"),
    ("Booked on", "day code"), ("Deliverable", "what"), ("Responsible", "who"), ("Signature", "other who"),
]


# The same, but never used to improve the questions
NEW_PARTS = [
    ("Achievements to celebrate", "", "list", {"done"}, set()), ("Impediments", "Where I need help", "list", {"blocked"}, set()),
    ("Upcoming", "", "list", {"next"}, set()), ("Agreements made", "", "list", {"decision"}, set()),
    ("Dependencies", "What other teams still have to deliver to me", "list", {"owed"}, set()), ("Overdue items", "", "list", {"late"}, set()),
    ("Work underway", "", "list", {"in_progress"}, {"worked_on"}), ("Expenses", "", "user_writes", set(), set()),
    ("Confidence", "From 1 to 10, that we make the deadline", "user_writes", set(), set()), ("Delivered and coming up", "What I delivered, and what comes next", "list", {"done", "next"}, set()),
]
NEW_COLUMNS = [
    ("Client", "project"), ("PSP element", "code"), ("Time spent", "hours"), ("Topic", "what project"), ("Comment", "what other"),
]


# Changes to a format: (report, what's said, the headings after it, or the columns of the first table)
FORMATS = [
    ("status report", "Put the risks first", ["Risks and delays", "Summary", "Done", "Worked on", "Decisions", "Next"]), ("status report", "Leave out decisions and call done achievements", ["Summary", "Achievements", "Worked on", "Risks and delays", "Next"]),
    ("status report", "My manager only wants highlights, issues and next steps", ["Highlights", "Issues", "Next steps"]), ("timesheet", "I don't need the code, and round to half hours", ["Day", "Project", "Hours", "What I did"]),
    ("timesheet", "One row per project, with a column for each day from Monday to Friday", ["Project", "Mon", "Tue", "Wed", "Thu", "Fri"]), ("timesheet", "Use this layout: Date | Customer | WBS | Task | Hours | Comment", ["Date", "Customer", "WBS", "Task", "Hours", "Comment"]),
    ("customer update", "Make a monthly customer update with what was delivered, what's coming and open questions", 3),
    ("status report", "Rename next to outlook", ["Summary", "Done", "Worked on", "Decisions", "Risks and delays", "Outlook"]), ("status report", "I want the decisions right after the summary", ["Summary", "Decisions", "Done", "Worked on", "Risks and delays", "Next"]),
    ("status report", "Just give them three things: progress, problems, plans", ["Progress", "Problems", "Plans"]), ("status report", "Also mention the training that I did, and drop worked on", ["Summary", "Done", "Decisions", "Risks and delays", "Next", "Training that I did"]),
    ("timesheet", "It needs date, customer, description and time", ["Date", "Customer", "Description", "Time"]), ("timesheet", "Add a remarks column at the end", ["Day", "Project", "Code", "Hours", "What I did", "Remarks"]),
    ("project diary", "A daily report with what I did, who I'm waiting for and ideas", 3),
    ("status report", "Swap decisions and next", ["Summary", "Done", "Worked on", "Next", "Risks and delays", "Decisions"]), ("status report", "They asked for a budget section after the summary", ["Summary", "Budget", "Done", "Worked on", "Decisions", "Risks and delays", "Next"]),
    ("timesheet", "Put the hours before the code", ["Day", "Project", "Hours", "Code", "What I did"]), ("timesheet", "Call the project column engagement", ["Day", "Engagement", "Code", "Hours", "What I did"]),
    ("timesheet", "Drop day and add week number at the front", ["Week number", "Project", "Code", "Hours", "What I did"]), ("mentoring log", "A monthly log with sessions, topics and next steps", 3),
]


# The same, but never used to improve the question
NEW_FORMATS = [
    ("status report", "Risks should be called concerns", ["Summary", "Done", "Worked on", "Decisions", "Concerns", "Next"]), ("status report", "Skip the summary, we never read it", ["Done", "Worked on", "Decisions", "Risks and delays", "Next"]),
    ("status report", "All they need is accomplishments and support needed", ["Accomplishments", "Support needed"]), ("status report", "Next should be right at the beginning", ["Next", "Summary", "Done", "Worked on", "Decisions", "Risks and delays"]),
    ("timesheet", "Our system wants employee, week, charge code and hours", ["Employee", "Week", "Charge code", "Hours"]), ("timesheet", "Please insert a location column between day and project", ["Day", "Location", "Project", "Code", "Hours", "What I did"]),
    ("timesheet", "Instead of what I did it should say activity", ["Day", "Project", "Code", "Hours", "Activity"]), ("board note", "A quarterly note with achievements, spending and risks", 3),
]


def raw(title, start, end, meeting=1, **more):
    return {"title": title, "start": start, "end": end, "place": "", "all_day": False, "busy": 2, "meeting": meeting, "answer": 3, "calendar": "", **more}


def at(day, start, end):
    return f"{day}T{start}:00", f"{day}T{end}:00"


EVENTS = [raw("Northwind weekly", *at(MON, "09:00", "10:00")), raw("Architecture board", *at(TUE, "13:00", "15:00")), raw("Vendor call", *at(WED, "10:00", "10:30")),
          raw("Contoso design review", *at(THU, "14:00", "15:30")), raw("Focus time", *at(THU, "09:00", "11:00"), meeting=0), raw("Northwind weekly", *at(MON - timedelta(days=7), "09:00", "10:00"))]


def world(model, folder):
    ask = lambda prompt, schema: assistant.ollama_json(model, prompt, schema)  # noqa: E731
    today = lambda: TODAY  # noqa: E731
    g = Goals(folder / "goals.md", ask, today=today)
    g.path.write_text(FORM, encoding="utf-8")
    g.sort_lines(lambda *_: {})
    g.confirm_goals()
    t = Tasks(folder / "tasks.json", goals=g, today=today)
    t.store.save([
        {"title": "write the cutover plan", "project": "Northwind", "status": "done", "done_on": MON.isoformat(), "goal": "G1"}, {"title": "review the interface contract", "project": "Contoso", "status": "done", "done_on": TUE.isoformat()},
        {"title": "test the rollback", "project": "Northwind", "status": "in_progress", "due": (TODAY + timedelta(days=5)).isoformat(), "goal": "G1"},
        {"title": "get access to the test system", "project": "Contoso", "status": "blocked"}, {"title": "send the cost estimate", "project": "Contoso", "due": WED.isoformat()},
        {"title": "prepare the community talk", "due": (TODAY + timedelta(days=6)).isoformat(), "goal": "G2"}, {"title": "approve the order", "asked_by": "Marta", "email": "m1"}], "adding")
    e = Evidence(folder / "evidence.json", g, t, today=today)
    e._add(what="mentored two new architects", goals=["G2"], date=WED.isoformat(), result="both lead a design now")
    p = Planner(folder / "plans.json", g, t, e, ask, today=today)
    m = Emails(folder / "emails.json", t, reads=False)
    m.add_follow_up("Priya", "the test results", due=(TODAY + timedelta(days=3)).isoformat())
    s = Sorter(folder / "triage.json", t, m, g)
    d = Debriefs(folder / "debriefs.json", t, m, ask_model=ask)
    d._change(lambda data: data["debriefs"].append({"id": "d1", "at": f"{THU} 15:40", "title": "Contoso design review", "start": f"{THU} 14:00", "decisions": ["use events instead of a nightly export"], "mine": [], "theirs": [], "done": []}))
    cal = Meetings(read=lambda first, last, also, names: {"events": [x for x in EVENTS if first.isoformat() <= x["start"][:10] <= last.isoformat()], "gone": [], "calendars": []})
    rev = Reviews(folder / "reviews.json", g, t, e, p, today=today)
    c = Checkins(folder / "checkins.json", t, goals=g, evidence=e, reviews=rev, meetings=cal, emails=m, sorter=s)
    f = rev.finished = Finished(folder / "finished.json", MagicMock(changes=lambda *_: []), g, e, ask, today=today)
    home = MagicMock(reminders_path=folder / "reminders.json")
    r = Reports(folder / "reports", folder / "reports.json", WorkFacts(Projects(folder / "reports" / "projects.md"), t, e, g, cal, d, f, m, doing=c.doing_on, today=today), ask, note=lambda text: print("     ", text), today=today)
    r._save(introduced=["timesheet", "status report"])
    called = []

    def tools(messages, schemas):
        calls = assistant.ollama_tools(model, messages, schemas)
        called.extend(calls[:1])
        return calls
    box = Toolbox(tools)
    steps = box.steps = assistant.Steps(lambda messages, again: assistant.ollama_chat(model, messages, temperature=0.8 if again else 0, most=600))
    steps.kits = [assistant.TaskKit(t)]
    for module in (d, r, p, s, m, c, rev, Results(folder / "goal-results.md", g, e, t), f, e, g, Reminders(home, model), t, cal, Routines(folder / "routines.json", run=lambda i: None, calendar=True), steps):
        box.register(module)
    return r, box, called


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("parts", nargs="*")
    parser.add_argument("--model", default="gemma4:e2b")
    args = parser.parse_args()
    results, start = [], time.time()

    def wants(part):
        return not args.parts or part in args.parts

    def score(ok, line):
        results.append(bool(ok))
        print(("ok    " if ok else "WRONG ") + line, flush=True)

    def ask(prompt, schema):
        return assistant.ollama_json(args.model, prompt, schema)
    if wants("say"):
        for text, after_draft, names, check in SAY:
            with tempfile.TemporaryDirectory() as tmp:
                r, box, called = world(args.model, Path(tmp))
                if after_draft:
                    r.heard = "draft my timesheet for this week"
                    r.draft_report("timesheet")
                answer = box.command(text, NOW) or box.use_tools(text, NOW)
                got = called[0][0] if called else "command" if answer else ""
                ok = got in names.split() if names else not answer
                try:
                    ok = ok and (not check or check(r))
                except (AttributeError, IndexError, TypeError) as e:
                    ok = print("     ", type(e).__name__, e)
                score(ok, f"{text}: {called[:1]} {(answer or '')[:230]}")
    if wants("parts"):
        for heading, text, how, must, may in NEW_PARTS if "new" in args.parts else PARTS:
            section = Section(heading, text)
            said = part_from([ask(*ask_part(section, piece if text else None))["kind"] for piece in pieces(section)], section)
            kinds = set(said["kinds"]) if said["how"] != "user_writes" else set()
            score(said["how"] in how.split() and must <= kinds <= must | may, f"{heading}: {said}")
        columns = NEW_COLUMNS if "new" in args.parts else COLUMNS
        table = Section("Hours", "", [c for c, _ in columns])
        for column, fits in columns:
            said = ask(*ask_column(column, table))["field"]
            score(said in fits.split(), f"column {column}: {said}")
    if wants("format"):
        for name, text, after in NEW_FORMATS if "new" in args.parts else FORMATS:
            with tempfile.TemporaryDirectory() as tmp:
                r, _, _ = world(args.model, Path(tmp))
                r.heard = text if name in STANDARD or name in text else f"{text}. Call it {name}"
                answer = r.change_report_format(name)
                form = read_format(r.open["text"]) if r.open else None
                got = form and ([s.heading for s in form.sections] if name != "timesheet" else form.sections[0].columns)
                same = got and (len(got) == after if isinstance(after, int) else [g.lower()[:4] if len(g) < 10 and "Mon" in after else g.lower() for g in got] == [a.lower()[:4] if "Mon" in after and len(a) < 10 else a.lower() for a in after])
                score(same, f"{text}: {got} {form and form.settings} | {answer[:200]}")
    if "show" in args.parts:
        with tempfile.TemporaryDirectory() as tmp:
            r, _, _ = world(args.model, Path(tmp))
            for text in ("Draft my timesheet for this week", "Draft my status report for this week"):
                r.heard = text
                said = r.draft_report()
                print(f"\n>>> {text}\n{said}\n\n{r.draft.path.read_text(encoding='utf-8')}\n---- in the quick bar\n{r.shown(said)}")
    print(f"\n{sum(results)} of {len(results)} right, {time.time() - start:.0f} s")


if __name__ == "__main__":
    main()
