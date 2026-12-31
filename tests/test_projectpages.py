"""The page for each project (projectpages.py). All projects and people are made up."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import projectpages
from knowledge import Found, Piece
from ollama_client import Interrupted
from projectpages import Page, ProjectPages, made_up
from tasks import Tasks
from workfacts import Projects


def ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


def meeting(text, days=10, title="Northwind steering"):
    return Piece("meeting", title, text, ago(days), group=f"meeting {title} {days}")


FOUR = [meeting("Decided: go live on Monday May 4", 24), meeting("Decided: keep the old system for two weeks", 24),
        Piece("conversation", "Northwind data", "Findings: 14,000 records have no country code", ago(12), group="talk a"), meeting("Decided: postpone the go-live by six weeks", 10)]


@pytest.fixture
def w(tmp_path):
    """w.pages, w.pieces to change what was collected, w.says for what the model answers, and w.asked for what it got."""
    w = SimpleNamespace(pieces=list(FOUR), says=[], asked=[], owed=[], now="")
    tasks = Tasks(tmp_path / "tasks.json")
    w.tasks = lambda *some: tasks.store.save([{"title": t, "project": p, "priority": "normal", "status": s, "due": None, "created": ago(5), "done_on": None, "goal": None} for t, p, s in some], "a test")
    w.tasks(("Tell the branch offices", "Northwind", "todo"))
    w.pages = ProjectPages(tmp_path, lambda: w.pieces, tasks, lambda: w.owed, Projects(tmp_path / "reports" / "projects.md"), lambda: "Sam", lambda *_: None, lambda: w.now)

    def ask(prompt, schema):
        w.asked.append(prompt)
        return w.says.pop(0) if w.says else {"new": [], "replaced": [], "stands": ""}
    w.work = lambda: w.pages.work(ask)
    w.text = lambda name="Northwind": w.pages._path(name).read_text(encoding="utf-8")
    return w


def new(text, *from_, section="decision"):
    return {"section": section, "text": text, "from": list(from_)}


def test_a_page_says_what_the_model_made_of_it_and_where_it_is_from(w):
    w.says = [{"new": [new("The go-live moved by six weeks, because 14,000 records have no country code.", 3, 4)], "stands": "The go-live is postponed by six weeks."}]
    assert w.pages.due()
    w.work()
    text = w.text()
    assert text.startswith("# Northwind\n") and "\nThe go-live is postponed by six weeks.\n" in text
    line = next(ln for ln in text.splitlines() if "because 14,000" in ln)
    assert "conversation \u201cNorthwind data\u201d" in line and "meeting \u201cNorthwind steering\u201d" in line and str(date.today().year)[:2] in line
    assert "## Open\n\n- Tell the branch offices" in text
    assert not w.pages.due()


def test_a_decision_that_the_model_left_out_is_on_the_page_anyway(w):
    w.work()
    assert all(x in w.text() for x in ("Go live on Monday May 4", "Keep the old system for two weeks", "Postpone the go-live by six weeks"))


@pytest.mark.parametrize("text", ["The go-live moved by 9 weeks.", "The go-live moved by six weeks, because Fabrikam was late."])
def test_what_no_piece_says_is_not_taken(w, text):
    w.says = [{"new": [new(text, 4)], "stands": text}]
    w.work()
    assert text not in w.text()


def test_a_plan_that_was_replaced_keeps_its_words_and_says_since_when(w):
    w.says = [{"new": [], "stands": "", "replaced": [{"old": 1, "by": 4}, {"old": 2, "by": 4}, {"old": 4, "by": 1}]}]
    w.work()
    go, keep, later = [t for t, _ in w.pages.page("Northwind").lines["decision"]]
    when = meeting("", 10).when(date.min)
    assert go == f"Go live on Monday May 4 (replaced {when})" and str(date.fromisoformat(ago(10)).year) in when
    assert keep == "Keep the old system for two weeks" and later == "Postpone the go-live by six weeks"   # it's about something else, and it's newer
    w.pieces.append(meeting("Decided: postpone the go-live by eight weeks", 1))
    w.pages._change("Northwind", at=0)
    w.says = [{"new": [], "stands": "", "replaced": [{"old": 3, "by": 4}, {"old": 1, "by": 4}]}]
    w.work()
    lines = [t for t, _ in w.pages.page("Northwind").lines["decision"]]
    assert lines[0] == go and lines[1] == keep and lines[2].startswith("Postpone the go-live by six weeks (replaced ") and lines[3] == "Postpone the go-live by eight weeks"


def test_it_only_gets_what_is_new_and_waits_an_hour(w):
    w.work()
    w.pieces.append(meeting("Hanna promised a test plan", 1))
    assert not w.pages.due()
    w.pages._change("Northwind", at=0)
    w.work()
    assert "[4] (meeting" in w.asked[1] and "Hanna promised" in w.asked[1] and "[5] (" not in w.asked[1]


def test_a_long_backlog_goes_in_parts_without_waiting(w):
    w.pieces += [meeting(f"Decided: use layout {i} for screen {i}", 5) for i in range(12)]
    w.work()
    assert w.pages.due()
    w.work()
    assert not w.pages.due() and len(w.asked) == 2


def test_what_a_conversation_said_about_a_decision_is_not_lost_either(w):
    w.pieces += [Piece("conversation", "Northwind tools", x, ago(11), group="talk b") for x in ("The go-live needs a tool that is free", "Lunch was late")]
    w.work()
    lines = [t for t, _ in w.pages.page("Northwind").lines["reason"]]
    assert "The go-live needs a tool that is free" in lines and "Lunch was late" not in lines


def test_an_option_is_no_decision(w):
    w.says = [{"new": [new("The 14,000 records can get a country code.", 3)], "stands": ""}]
    w.work()
    page = w.pages.page("Northwind")
    assert len(page.lines["decision"]) == 3 and len(page.lines["reason"]) == 1


def test_what_you_wrote_on_the_page_stays(w):
    w.work()
    path = w.pages._path("Northwind")
    path.write_text(w.text().replace("## Decisions\n\n", "## Decisions\n\n- Ravi signs the contract\n") + "\n## My own\n\n- Budget is tight\n", encoding="utf-8")
    w.pieces.append(meeting("Decided: hire a tester", 1))
    w.pages._change("Northwind", at=0)
    w.work()
    assert all(x in w.text() for x in ("- Ravi signs the contract\n", "- Budget is tight\n", "Hire a tester"))


def test_a_change_of_yours_meanwhile_is_not_overwritten(w):
    w.work()
    w.pieces.append(meeting("Decided: hire a tester", 1))
    w.pages._change("Northwind", at=0)
    path = w.pages._path("Northwind")

    def ask(prompt, schema):
        path.write_text(w.text().replace("## Decisions\n\n", "## Decisions\n\n- Mine\n"), encoding="utf-8")
        return {"new": [], "replaced": [], "stands": ""}
    with pytest.raises(Interrupted):
        w.pages.work(ask)
    assert "- Mine" in w.text() and w.pages.due()


def test_a_page_that_you_delete_is_not_made_again(w):
    w.work()
    w.pages._path("Northwind").unlink()
    w.pieces.append(meeting("Decided: hire a tester", 1))
    w.pages._change("Northwind", at=0)
    assert not w.pages.due() and not w.pages.all()


def test_too_little_or_too_old_gets_no_page(w):
    w.pieces = FOUR[:3]
    assert not w.pages.due()
    w.pieces = [meeting(f"Decided: thing {i}", 200 + i) for i in range(9)]
    assert not w.pages.due()


def test_the_conversation_that_is_going_on_waits(w):
    w.now = "a"
    assert not w.pages.due()  # only three pieces without it


def test_a_name_that_keeps_coming_up_is_judged_once(w):
    w.tasks()
    w.pieces = [meeting(f"Decided: move part {i} of the Fabrikam data", 3 + i, title=f"weekly {i}") for i in range(7)]
    w.says = [{"kind": "project"}]
    w.work()
    assert "'Fabrikam'" in w.asked[0]
    w.work()
    assert w.pages.all()[0][0] == "Fabrikam"


def test_a_person_gets_no_page(w):
    w.tasks()
    w.pieces = [meeting(f"I asked Hanna about part {i}", 3 + i, title=f"weekly {i}") for i in range(7)]
    w.says = [{"kind": "person"}]
    w.work()
    assert not w.pages.due() and not w.pages.all()


def test_the_page_goes_along_with_a_question_about_it(w):
    w.says = [{"new": [], "stands": "The go-live is postponed by six weeks."}]
    w.work()
    w.owed = [{"who": "Ravi", "what": "the licence count", "by": ago(-3), "source": "Northwind steering"}]
    got = w.pages.about("Where does Northwind stand?", [])
    assert got[0].text.startswith("Where Northwind stands:") and got[1].source().startswith("meeting \u201cNorthwind steering\u201d")
    assert [p.text for p in got if p.text.startswith("Open")] == ["Open: Tell the branch offices", f"Open: Ravi still owes you the licence count (due {ago(-3)})"]
    assert w.pages.about("Why did we postpone it?", FOUR[2:]) and not w.pages.about("How do volcanoes work?", [])
    assert not w.pages.about("Who tests it?", [meeting("Decided: x", title="Portal")] * 3)


def test_a_source_is_named_once(w):
    today = date(2026, 12, 30)
    piece = Piece("meeting", "Weekly", "Decided: buy red paint", "2026-12-20")
    page = Piece("page", piece.source(date.min), "Buy green varnish", group="House")
    assert Found("What now?", [piece], 1, today, [page]).sources("Buy red paint and green varnish") == "Sources:\n- Meeting \u201cWeekly\u201d, December 20"


def test_forgetting_takes_lines_out_and_undoing_brings_them_back(w):
    w.work()
    all_, gone = w.pieces, FOUR[1]
    w.pieces = [p for p in FOUR if p is not gone]
    w.pages.forget(lambda text: "old system" in text.lower(), "the old system")
    assert "old system" not in w.text() and "Go live on Monday" in w.text()
    w.pieces = all_
    w.pages.unforget("the old system")
    w.work()
    assert "old system" in w.text()


def test_forgetting_the_project_takes_its_page_away(w):
    w.work()
    w.pages.forget(lambda text: "northwind" in text.lower(), "Northwind")
    assert not w.pages._path("Northwind").exists() and not w.pages.due()
    w.pages.unforget("Northwind")
    assert w.pages.due()


def test_the_conversation_that_led_to_a_decision_belongs_to_it(w):
    w.pieces += [Piece("conversation", "Data tools", "Tool A reads the old files", ago(11), group="talk b"), Piece("conversation", "Data tools", "Tool B is cheaper", ago(11), group="talk b"),
                 Piece("conversation", "Trip", "Take the tram", ago(11), group="talk c"), Piece("conversation", "Later", "Tool A again", ago(2), group="talk d")]
    w.pages.near = lambda pieces, others, least: [p for p in others if "Tool A" in p.text]
    w.work()
    assert "Tool B is cheaper" in w.asked[0] and "tram" not in w.asked[0] and "Tool A again" not in w.asked[0]


def test_where_a_line_is_from_is_not_said_twice():
    assert projectpages._plain("Hanna tests it (meeting \u201cSteering\u201d, May 4)") == "Hanna tests it"
    assert projectpages._plain("**Where it stands:** Go live in June (planned for April)") == "Go live in June (planned for April)"


def test_made_up():
    known = "Ravi counts 14,000 records on May 4"
    assert not made_up("On May 4, Ravi counted 14,000 records", known)
    assert made_up("About 1,400 records", known) and made_up("Because Hanna said so", known)


def test_a_page_reads_back_as_it_was_written():
    page = Page("X", "It stands.", {"decision": [("Use A", "meeting \u201cB\u201d, May 4, 2026")], "person": [("Ravi counts", "")]})
    back = Page.parse("X", page.markdown(["Do C"]))
    assert (back.stands, back.lines) == (page.stands, page.lines)


def test_a_file_name_can_hold_any_project(w):
    assert w.pages._path('A/B: "C"?').name == "A B   C.md"


def test_the_prompts_are_there():
    assert "{pieces}" not in projectpages.BOOK.fill("project-page", "update.md", name="X", user="Sam", page="p", pieces="q")
