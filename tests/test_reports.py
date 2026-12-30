"""Report drafts: which hours go where, what's an estimate, how a format is read and filled, and what you correct."""

import re
import types
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock

import pytest

import assistant
import goals
import outlook
import reports
import tasks
from debrief import Debriefs
from emails import Emails
from evidence import Evidence
from meetings import AWAY, TENTATIVE, Meetings
from reminders import Reminders
from reports import Reports, Section, apply_changes, days_meant, hours_in, layout_in, part_from, pieces, read_format, settings_said, span_text, usual_days
from toolbox import Toolbox
from workfacts import NOT_WORK, Projects, WorkFacts, spread

TODAY = date(2027, 1, 15)  # a Friday
MON, TUE, WED, THU, FRI = (TODAY - timedelta(days=n) for n in (4, 3, 2, 1, 0))
SAT = TODAY + timedelta(days=1)
FORM = "Period: January 2027 to December 2027\n1. [G1] Delivery (60%)\n2. [G2] Learning (40%)\n"


class Document:
    """As finished.Work gives them."""

    def __init__(self, title, folder, *days):
        self.title, self.folder, self.days, self.path = title, folder, list(days), f"/work/{folder}/{title}.docx"


@pytest.fixture
def w(tmp_path):
    """w(text, call) says something; the model then calls that. w.answers: what it returns for each question about a format."""
    def w(text, *calls):
        w.calls = list(calls)
        return box.command(text, datetime(2027, 1, 15, 14)) or box.use_tools(text, datetime(2027, 1, 15, 14))

    def model(messages, schemas):
        w.offered = {s["function"]["name"] for s in schemas}
        return w.calls

    def ask(prompt, schema):
        w.asked.append(prompt)
        field = schema["required"][0]
        if field not in w.answers:
            raise RuntimeError("the model isn't there")
        return {field: w.answers[field]} if not isinstance(w.answers[field], dict) else w.answers[field]

    def copy(text):
        w.copied = text
        return True

    def read(first, last, also, names):
        if w.closed:
            raise outlook.OutlookError("closed", "Outlook isn't open.")
        return {"events": [e for e in w.events if e["start"][:10] <= last.isoformat() and e["end"][:10] >= first.isoformat()], "gone": [], "calendars": []}

    w.answers, w.asked, w.events, w.documents, w.closed, w.copied, w.offered, w.doing = {}, [], [], [], False, "", set(), {}
    g = goals.Goals(tmp_path / "goals.md", lambda *_: {}, today=lambda: TODAY)
    g.path.write_text(FORM, encoding="utf-8")
    g.sort_lines()
    g.confirm_goals()
    w.t = tasks.Tasks(tmp_path / "tasks.json", goals=g, today=lambda: TODAY)
    w.e = Evidence(tmp_path / "evidence.json", g, w.t, today=lambda: TODAY)
    w.m = Emails(tmp_path / "emails.json", w.t, reads=False)
    w.d = Debriefs(tmp_path / "debriefs.json", w.t, w.m)
    files = MagicMock(works=lambda first, last: [d for d in w.documents if any(first <= x <= last for x in d.days)])
    w.p = Projects(tmp_path / "reports" / "projects.md")
    w.f = WorkFacts(w.p, w.t, w.e, g, Meetings(read=read), w.d, files, w.m, doing=lambda day: w.doing.get(day, []), today=lambda: TODAY)
    w.r = Reports(tmp_path / "reports", tmp_path / "reports.json", w.f, ask, copy=copy, note=lambda text: None, today=lambda: TODAY)
    w.r._save(introduced=["timesheet", "status report"])
    box = Toolbox(model)
    box.register(w.r)
    box.register(w.t)
    w.box = box
    return w


def meeting(w, title, day, start, end, **more):
    w.events.append({"title": title, "start": f"{day}T{start}:00", "end": f"{day}T{end}:00", "place": "", "all_day": False, "busy": 2, "meeting": 1, "answer": 3, "calendar": "", **more})


def task(w, title, **more):
    w.t.store.save(w.t.store.load() + [{"title": title, **more}], "adding")


def done(w, title, day, **more):
    task(w, title, status="done", done_on=day.isoformat(), **more)


def wants(w, *changes):
    """The changes that the model reads in what you say about a format: ('remove', 'Next', '')"""
    w.answers["changes"] = [dict(zip(("do", "name", "value"), c)) for c in changes]


def timesheet(w, text="Draft my timesheet for this week"):
    return w(text, ("draft_report", {"report": "timesheet"}))


def status(w, text="Draft my status report for this week"):
    return w(text, ("draft_report", {"report": "status report"}))


def hours(w):
    """{(weekday, project): (hours, how many are estimated)} of the draft"""
    return {(f"{r.day:%a}", r.project): (r.hours, r.guessed) for r in w.r.draft.rows}


def file_of(w):
    return w.r.draft.path.read_text(encoding="utf-8")


def part(w, heading):
    return file_of(w).split(f"## {heading}\n")[1].split("\n## ")[0].split("\n---")[0].strip()


# ================================================================ hours

def test_what_is_left_after_the_meetings_is_an_estimate(w):
    meeting(w, "Northwind weekly", MON, "09:00", "10:00")
    done(w, "write the cutover plan", MON, project="Northwind")
    done(w, "review the contract", MON, project="Contoso")
    said = timesheet(w)
    assert hours(w) == {("Mon", "Northwind"): (4.5, 3.5), ("Mon", "Contoso"): (3.5, 3.5)}
    assert "8 hours, 7 of them estimated" in said
    assert "| Mon, Jan 11 | Northwind |  | ~4.5 | Northwind weekly; Write the cutover plan |" in file_of(w)
    assert "Hours with a ~ are estimates" in file_of(w)


def test_hours_of_meetings_alone_are_no_estimate(w):
    meeting(w, "Workshop", MON, "08:00", "17:00")
    w.p.set("Northwind", words=["workshop"])
    timesheet(w)
    assert hours(w) == {("Mon", "Northwind"): (9, 0)} and "~" not in part(w, "Hours")


def test_a_day_of_which_nothing_is_known_isnt_filled_up(w):
    meeting(w, "Northwind weekly", MON, "09:00", "10:00")
    w.p.set("Northwind")
    said = timesheet(w)
    assert hours(w) == {("Mon", "Northwind"): (1, 0)}
    assert "39 working hours have nothing noted: 7 on Monday, 8 on Tuesday and 8 on Wednesday, and 2 more days." in said


def test_the_estimates_fill_exactly_the_working_day():
    for n in range(1, 8):
        rows, unknown = spread(MON, [("A", "sync", 1.25)], [(f"P{i}", f"t{i}") for i in range(n)], [], 8.0, 0.25)
        assert abs(sum(r.hours for r in rows) - 8) <= 0.25 and unknown == 0


def test_two_meetings_at_the_same_time_count_once(w):
    meeting(w, "Northwind weekly", MON, "09:00", "10:00")
    meeting(w, "Contoso call", MON, "09:30", "10:30")
    w.p.set("Northwind")
    w.p.set("Contoso")
    timesheet(w)
    assert hours(w) == {("Mon", "Northwind"): (1, 0), ("Mon", "Contoso"): (0.5, 0)}


def test_what_isnt_yours_to_count_is_left_out(w):
    meeting(w, "Dentist", TUE, "09:00", "11:00", meeting=0)
    meeting(w, "Maybe", TUE, "13:00", "14:00", busy=TENTATIVE)
    meeting(w, "Not answered", TUE, "14:00", "15:00", answer=5)
    meeting(w, "Someone else's", TUE, "15:00", "16:00", calendar="Team")
    meeting(w, "Choir", TUE, "19:00", "21:00", meeting=0)
    done(w, "review the contract", TUE, project="Contoso")
    said = timesheet(w)
    assert hours(w) == {("Tue", "Contoso"): (6, 6)} and "Your own blocks in the calendar aren't counted: 2 hours." in said
    assert "Dentist" not in file_of(w) and "Dentist" not in said


def test_a_block_of_your_own_for_a_project_counts(w):
    meeting(w, "Northwind design", TUE, "09:00", "11:00", meeting=0)
    w.p.set("Northwind")
    timesheet(w)
    assert hours(w) == {("Tue", "Northwind"): (2, 0)}


def test_a_day_off_and_a_weekend_have_no_expected_hours(w):
    meeting(w, "Holiday", MON, "00:00", "23:59", all_day=True, busy=AWAY, meeting=0)
    done(w, "read the papers", TODAY - timedelta(days=6), project="Contoso")  # last Saturday
    timesheet(w)
    assert "Monday" not in str(w.r._checks(w.r.draft))
    said = timesheet(w, "Draft my timesheet for last week")
    assert hours(w) == {} and "You worked on something on Saturday, but I counted no hours for it." in said


def test_without_a_calendar_it_says_so(w):
    w.closed = True
    assert "The meetings are missing. Outlook isn't open, so" in timesheet(w)
    w.f.meetings = None
    assert "It has no meetings, because I can't read your calendar." in timesheet(w)


def test_documents_count_for_the_project_of_their_folder(w):
    w.documents = [Document("Cutover plan", "Northwind/2027", MON, TUE), Document("Notes", "", TUE)]
    timesheet(w)
    assert hours(w) == {("Mon", "Northwind"): (8, 8), ("Tue", "Northwind"): (4, 4), ("Tue", None): (4, 4)}


# ================================================================ what you say about hours and projects

def test_hours_that_you_tell_win(w):
    meeting(w, "Northwind weekly", MON, "09:00", "10:00")
    done(w, "write the cutover plan", MON, project="Northwind")
    done(w, "review the contract", MON, project="Contoso")
    timesheet(w)
    said = w("Monday was six hours for Northwind", ("note_hours", {"hours": 6, "project": "Northwind", "day": "Monday"}))
    assert said.startswith("Noted: 6 hours for Northwind on Monday, January 11. The timesheet is updated, also on the clipboard. It's 8 hours now.")
    assert hours(w) == {("Mon", "Northwind"): (6, 0), ("Mon", "Contoso"): (2, 2)} and "| 6 |" in file_of(w)
    assert w("undo that").startswith("Okay, I took back the 6 hours for Northwind.") and hours(w)[("Mon", "Northwind")] == (4.5, 3.5)


def test_hours_without_a_draft_are_kept_for_the_next_one(w):
    task(w, "x", project="Northwind")
    assert w("I spent 90 minutes on Northwind yesterday", ("note_hours", {"hours": 90, "project": "Northwind"})) == "Noted: 1.5 hours for Northwind on Thursday, January 14."
    timesheet(w)
    assert hours(w) == {("Thu", "Northwind"): (1.5, 0)}


def test_a_number_that_wasnt_said_isnt_noted(w):
    task(w, "x", project="Northwind")
    assert w("Log my time for the Northwind project code", ("note_hours", {"hours": 4, "project": "Northwind"})) == "How many hours were that?"
    assert w("I worked 30 hours on Northwind today", ("note_hours", {"hours": 30, "project": "Northwind"})).startswith("A day has 24 hours")
    assert not w.r._load()["told"]


def test_hours_without_a_project_ask_for_it(w):
    task(w, "x", project="Northwind")
    assert w("I spent two hours on mentoring today", ("note_hours", {"hours": 2, "what": "mentoring"})).endswith("for mentoring on Friday, January 15. Which project is that for?")
    assert "Mentoring belongs to Northwind" in w("Northwind")
    assert w.r._load()["told"][0]["project"] == "Northwind"


def test_it_asks_for_a_project_and_remembers_the_answer(w):
    meeting(w, "Vendor call", MON, "09:00", "10:00")
    task(w, "x", project="Northwind")
    assert timesheet(w).endswith("1 entry has no project. 39 working hours have nothing noted: 7 on Monday, 8 on Tuesday and 8 on Wednesday, and 2 more days. Which project is Vendor call for?")
    said = w("It's for Northwind")
    assert said.startswith("Noted: Vendor call belongs to Northwind.") and hours(w) == {("Mon", "Northwind"): (1, 0)}
    assert "- Northwind: Vendor call" in w.p.path.read_text(encoding="utf-8")
    assert "Which project" not in timesheet(w)


def test_another_entry_than_the_one_it_asked_about(w):
    meeting(w, "Vendor call", MON, "09:00", "11:00")
    meeting(w, "Architecture board", TUE, "09:00", "10:00")
    task(w, "x", project="Northwind")
    assert timesheet(w).endswith("Which project is Vendor call for?")
    assert "Architecture board belongs to Internal" in w("The architecture board belongs to Internal", ("set_project", {"project": "Internal"}))
    assert hours(w) == {("Mon", None): (2, 0), ("Tue", "Internal"): (1, 0)}
    assert "Which meeting, task or document do you mean?" in w("The steering committee is for Northwind", ("set_project", {"project": "Northwind"}))


def test_not_work(w):
    meeting(w, "Birthday lunch", MON, "12:00", "13:00")
    timesheet(w)
    assert "Birthday lunch is left out of reports" in w("That's not work")
    assert hours(w) == {} and "Birthday" not in file_of(w)


def test_leaving_the_project_open(w):
    meeting(w, "Vendor call", MON, "09:00", "10:00")
    timesheet(w)
    assert w("skip that") == "Okay, I left it without a project."


def test_codes(w):
    task(w, "x", project="Northwind")
    meeting(w, "Northwind weekly", MON, "09:00", "10:00")
    assert "I don't know the code of Northwind." in timesheet(w)
    w("The code for Northwind is NW-4711", ("set_project", {"project": "Northwind", "code": "NW-4711"}))
    assert "| Mon, Jan 11 | Northwind | NW-4711 | 1 | Northwind weekly |" in file_of(w)
    assert w("Set the project code of Northwind", ("set_project", {"project": "Northwind", "code": "999"})) == "What's the code of Northwind?"
    assert w.p.code("Northwind") == "NW-4711"


def test_the_project_file_is_yours_to_edit(w):
    w.p.path.parent.mkdir(exist_ok=True)
    w.p.path.write_text("My own line\n- Northwind (NW-1): billing, vendor call\n* Contoso\n- Not work: lunch\n", encoding="utf-8")
    assert [(p["name"], p["code"], p["words"]) for p in w.p.all()] == [("Northwind", "NW-1", ["billing", "vendor call"]), ("Contoso", "", []), (NOT_WORK, "", ["lunch"])]
    w.p.set("contoso", words=["Vendor call"])
    assert w.p.path.read_text(encoding="utf-8") == "My own line\n- Northwind (NW-1): billing\n- Contoso: Vendor call\n- Not work: lunch\n"


# ================================================================ the status report

def test_a_status_report(w):
    done(w, "write the cutover plan", MON, project="Northwind")
    done(w, "old work", MON - timedelta(days=9))
    w.documents = [Document("Runbook", "Northwind", TUE)]
    task(w, "test the rollback", status="in_progress", due=(TODAY + timedelta(days=5)).isoformat())
    task(w, "get access", status="blocked")
    task(w, "send the estimate", due=WED.isoformat())
    w.m.add_follow_up("Priya", "the test results", due=(TODAY + timedelta(days=3)).isoformat())
    w.d._change(lambda data: data["debriefs"].append({"id": "d1", "at": f"{THU} 15:40", "title": "Design review", "start": f"{THU} 14:00", "decisions": ["use events"], "done": ["the design was approved"]}))
    w.answers["text"] = "I finished the cutover plan. The estimate is late."
    said = status(w)
    assert said == "Your status report for this week is drafted. It's on the clipboard and in the folder reports."
    assert part(w, "Summary") == w.answers["text"]
    assert part(w, "Done") == "**Northwind**\n\n- Write the cutover plan\n\n**Other**\n\n- The design was approved"
    assert part(w, "Worked on") == "**Northwind**\n\n- Runbook\n\n**Other**\n\n- Test the rollback"
    assert part(w, "Decisions") == "- Use events (Design review)"
    assert part(w, "Risks and delays") == "- Get access (stuck)\n- Send the estimate (was due January 13)\n- Priya: The test results (expected January 18)"
    assert part(w, "Next") == "- Test the rollback (due January 20)"
    assert "old work" not in file_of(w).lower() and w.r.shown(said).startswith("**Status report, January 11 to 17, 2027**")


def test_a_summary_with_something_made_up_is_left_to_you(w):
    done(w, "write the cutover plan", MON)
    for text in ("I finished the cutover plan 40 percent faster.", "I finished the cutover plan with Fabrikam."):
        w.answers["text"] = text
        assert "Summary is for you to write." in status(w)
        assert part(w, "Summary") == "(for you to write)"


def test_an_empty_week(w):
    status(w)
    assert part(w, "Done") == part(w, "Summary") == "Nothing noted."


def test_only_one_project(w):
    done(w, "write the cutover plan", MON, project="Northwind")
    done(w, "review the contract", MON, project="Contoso")
    assert "Your status report for Contoso for this week" in status(w, "Draft a status report about Contoso for this week")
    assert part(w, "Done") == "**Contoso**\n\n- Review the contract"


def test_finished_things_are_named_once(w):
    done(w, "write the cutover plan", MON, goal="G1")
    w.e._add(what="write the cutover plan", goals=["G1"], date=MON.isoformat())
    w.doing[MON] = ["write the cutover plan"]
    status(w)
    assert file_of(w).lower().count("- write the cutover plan") == 1


# ================================================================ formats

def test_reading_a_format():
    f = read_format("# My sheet\nName: Alex\nHours a day: 7,5\nRound to: half an hour\nCovers: a month\n<!-- a note -->\n## One:\nwhat I did\n\n| A | B |\n|---|---|\n| x | y |\n### Two\nmore")
    assert (f.title, f.lead, f.expected, f.step, f.covers) == ("My sheet", ["Name: Alex"], 7.5, 0.5, "month")
    assert [(s.heading, s.text, s.columns) for s in f.sections] == [("One", "what I did", ["A", "B"]), ("Two", "more", [])]
    assert read_format("").sections == [] and read_format("| Day | Hours |").sections[0].columns == ["Day", "Hours"]


def test_one_column_for_each_weekday(w):
    meeting(w, "Northwind weekly", MON, "09:00", "10:00")
    meeting(w, "Northwind demo", WED, "09:00", "11:00")
    w.p.set("Northwind", "4711")
    w.r._create()
    w.r._file("timesheet").write_text("# Hours\n| Project code | Mon | Tue | Wed | Thursday | Fr | Hours |\n", encoding="utf-8")
    timesheet(w)
    assert "| 4711 | 1 |  | 2 |  |  | 3 |" in file_of(w) and w.asked == []


def test_a_new_heading_is_read_once_by_the_model(w):
    task(w, "get access", status="blocked")
    w.r._create()
    w.r._file("status report").write_text("# Report\n## Blockers\n## Budget\nHow much is spent\n", encoding="utf-8")
    w.answers["line"] = {"line": "Waiting for access", "kind": "blocked"}
    status(w)
    assert part(w, "Blockers") == "- Get access (stuck)" and len(w.asked) == 2
    status(w)
    assert len(w.asked) == 2


def test_what_a_part_asks_for():
    def part(heading, text, *kinds):
        return part_from(kinds, Section(heading, text))
    assert pieces(Section("Issues", "What's late, and what I'm waiting for")) == ["What's late", "what I'm waiting for"]
    assert pieces(Section("Research and development")) == ["Research and development"]
    assert part("Highlights", "The three most important results per customer", "done") == {"how": "list", "kinds": ["done"], "by_project": True, "most": 3}
    assert part("Management summary", "In two sentences", "done")["how"] == "summary" and "late" in part("Management summary", "", "done")["kinds"]
    assert part("Mood", "", "something_else") == {"how": "user_writes", "kinds": [], "by_project": False, "most": 0}


def test_without_the_model_a_new_heading_is_yours_and_asked_again(w):
    w.r._create()
    w.r._file("status report").write_text("# Report\n## Blockers\n", encoding="utf-8")
    assert "Blockers is for you to write." in status(w)
    status(w)
    assert len(w.asked) == 2


def test_a_table_of_facts(w):
    w.m.add_follow_up("Priya", "the test results", due=(TODAY + timedelta(days=3)).isoformat())
    w.r._create()
    w.r._file("status report").write_text("# Report\n## Open points\n| Owner | Item | Due |\n", encoding="utf-8")
    w.answers["line"] = {"line": "The results from Priya", "kind": "owed"}
    status(w)
    assert "| Priya | The test results | Jan 18 |" in file_of(w)


def test_changing_a_format_needs_a_yes(w):
    wants(w, ("only_parts", "", "Done | Decisions"))
    said = w("Leave everything but done and decisions out of my status report format", ("change_report_format", {"report": "status report"}))
    assert said.startswith("The status report would then have: Done; Decisions.") and "No longer in it: Summary, Worked on, Risks and delays and Next." in said
    assert len(read_format(w.r.text_of("status report")).sections) == 6
    assert w("yes") == "Okay, I'll use that from now on. Say, draft my status report, to see it."
    assert [s.heading for s in read_format(w.r.text_of("status report")).sections] == ["Done", "Decisions"]
    assert "I took back the change to the status report" in w("undo that") and len(read_format(w.r.text_of("status report")).sections) == 6


def test_only_the_settings_you_talk_about_change(w):
    wants(w, ("only_columns", "", "Day | Hours"))
    said = w("Only the columns day and hours in my timesheet", ("change_report_format", {"report": "timesheet"}))
    assert read_format(w.r.open["text"]).settings == {"covers": "a week", "round to": "a quarter of an hour", "hours a day": "8"} and "Round" not in said
    said = w("Round to half hours in my timesheet", ("change_report_format", {"report": "timesheet"}))
    assert read_format(w.r.open["text"]).step == 0.5 and "Round to: half an hour." in said


def test_a_no_leaves_the_format(w):
    wants(w, ("only_parts", "", "Done"))
    w("Only done in my status report format", ("change_report_format", {"report": "status report"}))
    assert w("no") == "Okay, the format stays as it was." and w("yes") is None


@pytest.mark.parametrize("change, after", [
    (("rename", "2. Done", "Achievements"), "Summary Achievements Next"), (("remove", "summary", ""), "Done Next"), (("move", "Next", "start"), "Next Summary Done"), (("add_part", "Training", "after Summary"), "Summary Training Done Next"), (("swap", "Summary", "Next"), "Next Done Summary"), (("move", "Summary", "before Next"), "Done Summary Next"),
    (("only_parts", "", "Highlights | Next"), "Highlights Next"), (("remove", "Budget", ""), "Summary Done Next"), (("none", "", ""), "Summary Done Next"), (("add_part", "Done", "end"), "Summary Done Next"), (("move", "Next", "after Budget"), "Summary Done Next")])
def test_changes_to_the_parts(change, after):
    form = read_format("## Summary\n## Done\nWhat I finished\n## Next\n")
    parts = apply_changes(form, [dict(zip(("do", "name", "value"), change))])
    assert " ".join(s.heading for s in parts) == after
    assert [s.heading for s in form.sections] == ["Summary", "Done", "Next"]


def test_a_part_with_another_heading_still_means_the_same():
    [part] = apply_changes(read_format("## Done\n"), [{"do": "rename", "name": "Done", "value": "Victories"}])
    assert (part.heading, part.text) == ("Victories", "Done")


@pytest.mark.parametrize("text, parts", [
    ("Use this layout: Date | Task | Hours", [("", ["Date", "Task", "Hours"])]), ("Use this for my timesheet\nDate\tTask\tHours\n1/4\tx\t2", [("", ["Date", "Task", "Hours"])]),
    ("My report has to look like this:\n# Report\n## Good\n## Bad\nwhat is late", [("Good", []), ("Bad", [])]), ("Leave out the risks: they don't want them", []), ("Put done first", [])])
def test_a_layout_is_read_without_the_model(text, parts):
    assert [(s.heading, s.columns) for s in layout_in(text)] == parts


@pytest.mark.parametrize("text, settings", [
    ("Round to half hours", {"round to": "half an hour"}), ("Use quarter-hour steps", {"round to": "a quarter of an hour"}), ("I work seven and a half hours a day", {"hours a day": "7.5"}),
    ("Make it monthly", {"covers": "a month"}), ("Put the columns day and hours first", {}), ("Leave out next week", {}), ("Add a column for each day of the week", {})])
def test_settings_in_your_words(text, settings):
    assert settings_said(text) == settings


def test_a_new_kind_of_report(w):
    wants(w, ("only_parts", "", "Delivered"))
    assert "The customer update would then have: Delivered." in w("Make a new report format, a monthly customer update with what was delivered", ("change_report_format", {"report": "Customer update"}))
    w("yes")
    assert w.r.names() == ["timesheet", "status report", "customer update"]
    assert w("Draft the customer update", ("draft_report", {"report": "customer update"})).startswith("Your customer update for December 1 to December 31 is drafted")


def test_a_change_that_isnt_clear_changes_nothing(w):
    wants(w, ("only_parts", "", " "))
    assert "I don't see what has to change" in w("Change my status report format", ("change_report_format", {"report": "status report"}))


@pytest.mark.parametrize("text, layout", [
    ("Use this layout for my timesheet:\nDate | Task | Hours", True), ("My status report has to look like this", True), ("Write a report about the format war", False),
    ("Summarize this status report", False), ("Fix the layout of my status report", False), ("Is this a good format for a report?", False), ("What's the weather like?", False)])
def test_a_layout_that_is_pasted(w, text, layout):
    assert w.r.gives_layout(text) == layout


# ================================================================ files and the clipboard

def test_a_draft_that_you_changed_is_kept(w):
    timesheet(w)
    w.r.draft.path.write_text("mine", encoding="utf-8")
    timesheet(w)
    timesheet(w)
    kept = [p for p in w.r.draft.path.parent.iterdir() if p != w.r.draft.path]
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == "mine"


def test_the_clipboard_gets_cells_for_a_table_and_text_otherwise(w):
    meeting(w, "=cmd|'/c calc'!A1", MON, "09:00", "10:00")
    timesheet(w)
    assert w.copied.splitlines()[0] == "Day\tProject\tCode\tHours\tWhat I did"
    assert w.copied.splitlines()[1].split("\t")[4].startswith("'=cmd") and "Per project" not in w.copied
    done(w, "write the cutover plan", MON, project="Northwind")
    status(w)
    assert "#" not in w.copied and "**" not in w.copied and "- Write the cutover plan" in w.copied


def test_a_damaged_file_is_kept(w):
    w.r.path.write_text("{oops", encoding="utf-8")
    assert w.r._load()["told"] == [] and list(w.r.path.parent.glob("reports.unreadable-*.json"))


def test_the_first_draft_asks_for_your_layout(w):
    w.r._save(introduced=[])
    assert "This is a standard layout: paste yours, and I'll use that." in timesheet(w) and "standard layout" not in timesheet(w)


def test_days_to_come(w):
    assert w("Draft my timesheet for next week", ("draft_report", {"report": "timesheet"})) == "Those days are still to come, so there's nothing to report yet."


# ================================================================ words

@pytest.mark.parametrize("text, amounts", [
    ("two and a half hours", [2.5]), ("90 minutes", [1.5]), ("an hour and a half", [1.5]), ("half an hour", [0.5]), ("half a day", [4]), ("the whole day", [8]), ("3.5 hours", [3.5]), ("2,5 hours", [2.5]),
    ("1 hour and 15 minutes", [1.25]), ("two hours on A and three hours on B", [2, 3]), ("Tuesday", []), ("one and a half hours", [1.5])])
def test_hours_in_words(text, amounts):
    assert hours_in(text) == amounts


@pytest.mark.parametrize("text, days", [
    ("this week", (MON, MON + timedelta(days=6))), ("last week", (MON - timedelta(days=7), MON - timedelta(days=1))), ("for December", (date(2026, 12, 1), date(2026, 12, 31))),
    ("last month", (date(2026, 12, 1), date(2026, 12, 31))), ("the week of January 6", (date(2027, 1, 4), date(2027, 1, 10))), ("from January 4 to January 8", (date(2027, 1, 4), date(2027, 1, 8))),
    ("yesterday", (THU, THU)), ("the week before last", (MON - timedelta(days=14), MON - timedelta(days=8))), ("my timesheet", None)])
def test_which_days(text, days):
    assert days_meant(text, TODAY) == days


def test_the_usual_days():
    assert usual_days("week", FRI) == usual_days("week", THU) == (MON, MON + timedelta(days=6))
    assert usual_days("week", WED) == (MON - timedelta(days=7), MON - timedelta(days=1))
    assert usual_days("month", TODAY) == (date(2026, 12, 1), date(2026, 12, 31)) and usual_days("month", date(2027, 1, 28))[0] == date(2027, 1, 1)
    assert span_text(date(2026, 12, 28), date(2027, 1, 3)) == "December 28, 2026 to January 3, 2027"


@pytest.mark.parametrize("text, about", [
    ("Do my timesheet", True), ("I spent two hours on Northwind", True), ("Remind me in two hours to call", False), ("How many hours are in a week?", False), ("Make it three hours a week", False),
    ("Block two hours for the design", False), ("The project code for Northwind is 4711", True), ("What's the weather?", False), ("Tuesday was wrong", False)])
def test_what_it_is_about(w, text, about):
    assert w.r.about(text) == about


def test_every_part_of_the_standard_formats_is_known():
    for text in reports.STANDARD.values():
        for s in read_format(text).sections:
            assert s.columns or s.key in reports.UNDERSTOOD


def test_no_format_of_a_date_that_windows_lacks():
    for name in ("reports.py", "workfacts.py"):
        assert not re.search(r"%-[a-zA-Z]", (assistant.PROGRAM / "src" / name).read_text(encoding="utf-8"))


# ================================================================ in the assistant

@pytest.fixture
def bar(w, home, monkeypatch):
    """The quick bar with reports: bar(text) gives [what it shows]."""
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.args, a.presence = home, "Jarvis", types.SimpleNamespace(model="m", ask_tokens=9999), MagicMock()
    a.toolbox, a.reports, a.tasks = w.box, w.r, w.t
    a.reminders = Reminders(home, "m")
    a.offered, a.checkins, a.keep_quiet, a.memory = None, None, False, MagicMock()
    a._forget_answer, a._memory_command = lambda text: None, lambda text, sure=True: None
    shown = []
    a._fixed_in_bar = lambda text, answer: shown.append((answer, a._email_links(answer)))

    def ask(text, *calls, **more):
        shown.clear()
        w.calls = list(calls)
        return shown if a._command_in_bar({"instruction": text, **more}) else []
    return ask


def test_the_draft_is_under_the_answer_in_the_quick_bar(w, bar):
    meeting(w, "Vendor call", MON, "09:00", "10:00")
    [(answer, under)] = bar("Draft my timesheet for this week", ("draft_report", {"report": "timesheet"}))
    assert answer.startswith("Your timesheet for this week is drafted: 1 hour.")
    assert "Vendor call" in under and under.startswith("**Timesheet, January 11 to 17, 2027**") and "```" in under and "```" not in answer


def test_a_long_or_attached_layout_reaches_the_format(w, bar):
    call = ("change_report_format", {"report": "timesheet"})
    layout = "Date | Task | Hours\n" + "2027-01-04 | an example of a line | 2\n" * 12
    for text, more in (("Use this layout for my timesheet:\n" + layout, {}), ("Use this format for my timesheet", {"context": layout})):
        w.r.drop_question()
        assert "a table with Date, Task and Hours" in bar(text, call, **more)[0][0] and not w.asked
    assert bar("Summarize this", call, context=layout) == []


def test_the_days_of_the_week_come_with_the_project():
    [part] = apply_changes(read_format("| Day | Customer | Hours |"), [{"do": "only_columns", "name": "", "value": "Mon | Tue | Wed"}])
    assert part.columns == ["Customer", "Mon", "Tue", "Wed"]


def test_a_renamed_part_isnt_called_gone(w):
    wants(w, ("rename", "Done", "Achievements"), ("remove", "Next", ""))
    said = w("Call done achievements in my status report and drop next", ("change_report_format", {"report": "status report"}))
    assert "No longer in it: Next." in said


@pytest.mark.parametrize("value, columns", [("start", ["Remarks", "Day", "Hours"]), ("end", ["Day", "Hours", "Remarks"]), ("after day", ["Day", "Remarks", "Hours"]), ("", ["Day", "Hours", "Remarks"])])
def test_one_more_column(value, columns):
    form = reports.read_format("# T\n\n| Day | Hours |\n")
    assert reports.apply_changes(form, [{"do": "add_column", "name": "Remarks", "value": value}])[0].columns == columns


def test_a_column_less():
    form = reports.read_format("# T\n\n| Day | Hours |\n")
    assert apply_changes(form, [{"do": "remove", "name": "day", "value": ""}])[0].columns == ["Hours"]
    assert apply_changes(form, [{"do": "remove", "name": "Code", "value": ""}])[0].columns == ["Day", "Hours"]


@pytest.mark.parametrize("do, name, value, wrong", [("add_column", "Hours", "end", "already"), ("add_column", "Remarks", "end", ""), ("add_part", "Learned", "end", "didn't say"), ("remove", "Whatever", "", "no Whatever"),
    ("move", "Day", "after Cost", "no Cost"), ("move", "Day", "after Time", ""), ("only_parts", "", "Remarks | Issues", "didn't say Issues"), ("only_columns", "", "Mon | Tue", "")])
def test_changes_that_cant_be_right(do, name, value, wrong):
    form = reports.read_format("# T\n\n## Hours\n\n| Day | Hours | Time |\n")
    said = reports.wrong_with(form, [{"do": do, "name": name, "value": value}], "Add a remarks column at the end")
    assert wrong in said and bool(wrong) == bool(said)


def test_a_name_that_is_a_heading_and_a_column():
    form = reports.read_format("## Hours\n\n| Day | Code | Hours |\n\n## Next\n")
    assert apply_changes(form, [{"do": "move", "name": "Hours", "value": "before Code"}])[0].columns == ["Day", "Hours", "Code"]
    assert [s.heading for s in apply_changes(form, [{"do": "move", "name": "Hours", "value": "after Next"}])] == ["Next", "Hours"]


def test_a_wrong_change_is_asked_for_again(w):
    asked = []
    form = [{"do": "add_column", "name": "Hours", "value": "end"}], [{"do": "add_column", "name": "Remarks", "value": "end"}]
    w.r.ask_model = lambda prompt, schema: asked.append(prompt) or {"changes": form[len(asked) - 1]}
    w.r.heard = "Add a remarks column at the end of my timesheet"
    assert "Remarks" in w.r.change_report_format("timesheet") and len(asked) == 2 and "already" in asked[1]
