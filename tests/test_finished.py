"""Finished documents as evidence, and the documents in the weekly review. All names are invented."""

import os
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

import goals
import tasks
from checkins import Checkins
from evidence import Evidence, spoken_place
from filing import Filing
from finished import Finished, title_of, workdays_after
from planning import Planner
from reviews import Reviews
from toolbox import Toolbox

TODAY = date(2026, 12, 18)  # a Friday
FORM = "1. [G1] Delivery excellence (60%)\n   a. [G1.1] Finish the migration\n2. [G2] Learning (40%)\n"


@dataclass(frozen=True)
class Change:
    """As filing.changes gives them."""
    root: str
    place: str
    name: str
    kind: str
    days: tuple
    last: datetime
    at_once: bool = False
    entry: object = None


class Folder:
    def __init__(self, root):
        self.root, self.files, self.texts = root, {}, {}

    def add(self, place, *ago, kind="modified", at_once=False, minute=0):
        """A file that changed this many days ago, the last number being the last time."""
        path = self.root / place
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        days = tuple(sorted(TODAY - timedelta(days=n) for n in ago))
        self.files[place] = Change(str(self.root), place, path.name, kind, days,
                                   datetime(days[-1].year, days[-1].month, days[-1].day, 15, minute, len(self.files)), at_once)

    def move(self, place, to):
        old = self.files.pop(place)
        (self.root / to).parent.mkdir(parents=True, exist_ok=True)
        (self.root / place).rename(self.root / to)
        self.files[to] = Change(old.root, to, to.rpartition("/")[2], old.kind, old.days, old.last)

    def changes(self, since, until=None):
        fits = [c for c in self.files.values() if any(since <= d <= (until or TODAY) for d in c.days)]
        return sorted(fits, key=lambda c: c.last, reverse=True)

    def text_of(self, change):
        return self.texts.get(change.place, "")


@pytest.fixture
def say(tmp_path):
    """Says something. say.calls is what the model would call, say.goals which goal it gives a document."""
    def model(prompt, schema):
        say.prompts.append(prompt)
        if "kind" in schema["properties"]:
            return {"kind": "private" if "lunch" in prompt else "professional"}
        return {"goal": next((g for words, g in say.goals.items() if words in prompt), "none")}

    def today():
        return say.today

    def say(text, *calls):
        say.calls = list(calls)
        return box.command(text) or box.use_tools(text)

    say.today, say.goals, say.prompts = TODAY, {"runbook": "G1.1", "exam notes": "G2"}, []
    g = goals.Goals(tmp_path / "goals.md", lambda *_: {"goal": "none"}, today=today)
    g.path.write_text(FORM, encoding="utf-8")
    g.confirm_goals()
    t = tasks.Tasks(tmp_path / "tasks.json", goals=g, today=today)
    e = Evidence(tmp_path / "evidence.json", g, t, today=today)
    p = Planner(tmp_path / "plans.json", g, t, e, lambda *_: {}, today=today)
    r = Reviews(tmp_path / "reviews.json", g, t, e, p, today=today)
    c = Checkins(tmp_path / "checkins.json", t, goals=g, evidence=e, reviews=r)
    d = Folder(tmp_path / "work")
    f = r.finished = c.finished = Finished(tmp_path / "finished.json", d, g, e, model, today=today)
    box = Toolbox(lambda messages, schemas: say.calls)
    for module in (p, c, r, f, e, g, t):
        box.register(module)
    say.d, say.f, say.e, say.r, say.c, say.p, say.t = d, f, e, r, c, p, t
    return say


def suggested(say):
    say.f.look()
    return [r["title"] for r in say.f.waiting()]


@pytest.mark.parametrize("name, title", [
    ("Northwind_runbook-v1.2 FINAL.docx", "Northwind runbook"), ("NorthwindRunbook.docx", "Northwind Runbook"),
    ("2026-12-14 Design review (2).pptx", "Design review"), ("Copy of cutover-plan.md", "cutover plan"),
    ("Budget 2027.xlsx", "Budget 2027"), ("20261214.docx", "20261214"), ("EBOM-to-MBOM.docx", "EBOM to MBOM")])
def test_titles(name, title):
    assert title_of(name) == title


def test_working_days():
    assert workdays_after(date(2026, 12, 11), date(2026, 12, 14)) == 1  # Friday to Monday
    assert workdays_after(TODAY, TODAY) == 0


# ================================================================ which documents

@pytest.mark.parametrize("place, ago, more, fits", [
    ("runbook.docx", (4, 2), {}, True),
    ("runbook.docx", (4, 1), {}, False),                           # changed yesterday: may still go on
    ("runbook final.docx", (4, 1), {}, True),
    ("runbook final.docx", (4, 0), {}, False),
    ("runbook draft.docx", (9, 6), {}, False),
    ("runbook.docx", (3,), {"kind": "created"}, False),            # maybe only received
    ("runbook.docx", (3,), {}, True),
    ("runbook.pdf", (3,), {}, False),
    ("runbook signed.pdf", (3,), {}, True),
    ("runbook.docx", (4, 3), {"at_once": True}, False),
    ("runbook.png", (4, 3), {}, False),
    ("runbook.docx", (45, 40), {}, False)])
def test_which_documents_count_as_finished(say, place, ago, more, fits):
    say.d.add(place, *ago, **more)
    assert bool(suggested(say)) == fits


def test_versions_and_the_pdf_are_one_document(say):
    say.d.add("NW/runbook v1.docx", 8, 7)
    say.d.add("NW/runbook v2.docx", 3, 1)
    say.d.add("NW/runbook v2.pdf", 1, kind="created")
    say.f.look()
    [r] = say.f.waiting()
    assert r["path"].endswith("runbook v2.docx") and len(say.prompts) == 2  # what kind, and which goal


def test_the_model_sees_a_document_once(say):
    say.d.add("lunch menu.docx", 4, 3)
    say.d.texts["lunch menu.docx"] = "Soup on Monday"
    assert say.f.look_due() and suggested(say) == [] and "Soup on Monday" in say.prompts[0]
    assert not say.f.look_due() and suggested(say) == [] and len(say.prompts) == 1


def test_new_goals_are_a_reason_to_look_again(say):
    say.d.add("lunch menu.docx", 4, 3)
    say.f.look()
    say.f.goals.path.write_text(FORM + "3. [G3] Better food (10%)\n", encoding="utf-8")
    say.f.goals.confirm_goals()
    assert say.f.look_due()


def test_an_invented_goal_isnt_used(say):
    say.goals = {"runbook": "G9"}
    say.d.add("runbook.docx", 4, 3)
    assert suggested(say) == []


# ================================================================ the question

def test_the_check_in_asks_and_yes_logs_it(say):
    say.d.add("NW/runbook.docx", 4, 3)
    say.f.look()
    now = datetime(2026, 12, 17, 14)
    say.c._change(lambda data: data.update(briefed="2026-12-17"))
    topic = say.c.pick(now)
    assert topic.kind == "document" and topic.text.startswith("The document runbook hasn't changed since ")
    assert topic.text.endswith("Is it finished, and shall I log it as evidence for G1.1, Finish the migration?")
    say.c.raised(topic, topic.text, now)
    assert say.e.all() == []
    assert say("yes") == "I've logged the document runbook as evidence for G1.1, Finish the migration. What came of it?"
    [e] = say.e.all()
    assert e["goals"] == ["G1.1"] and e["where"].endswith("runbook.docx") and e["date"] == "2026-12-15"
    assert say("skip") == "Okay, it's logged as it is."
    assert suggested(say) == [] and say.c.pick(now).kind != "document"


@pytest.mark.parametrize("answer, goal, result, state", [
    ("yes please", ["G1.1"], None, "logged"),
    ("yes, it's finished", ["G1.1"], None, "logged"),
    ("Yes, the customer approved it", ["G1.1"], "the customer approved it", "logged"),
    ("no, it's for goal 2", ["G2"], None, "logged"),
    ("no", None, None, "no"),
    ("no, I didn't write it", None, None, "no"),
    ("not yet", None, None, "later"),
    ("no, I'm still working on it", None, None, "later"),
    ("no, that's not for goal 1", None, None, "open"),
    ("yes, what's the weather?", None, None, "open"),
    ("what's the weather?", None, None, "open")])
def test_answers(say, answer, goal, result, state):
    say.d.add("runbook.docx", 4, 3)
    say.f.look()
    say.f.ask()
    say(answer)
    assert [(e["goals"], e["result"]) for e in say.e.all()] == ([(goal, result)] if goal else [])
    assert say.f._load()["files"][0]["state"] == state


@pytest.mark.parametrize("call, state", [("finished", "logged"), ("not_finished", "later"), ("do_not_log", "no")])
def test_the_model_reads_other_answers(say, call, state):
    say.d.add("runbook.docx", 4, 3)
    say.f.look()
    say.f.ask()
    say("I would say so", ("answer_about_document", {"answer": call}))
    assert say.f._load()["files"][0]["state"] == state


def test_not_finished_is_asked_again_after_more_work(say):
    say.d.add("runbook.docx", 4, 3)
    say.f.look()
    say.f.ask()
    say("not yet")
    assert suggested(say) == []
    say.d.add("runbook.docx", 4, 3, 2)
    assert suggested(say) == ["runbook"]


def test_one_question_a_day_and_two_without_an_answer(say):
    say.d.add("runbook.docx", 4, 3)
    say.d.add("exam notes.docx", 4, 3)
    say.f.look()
    assert "runbook" in say.f.ask() and say.f.ask() == ""  # the goal that weighs most comes first
    say.today += timedelta(days=3)
    assert "runbook" in say.f.ask()
    say.today += timedelta(days=1)
    assert "exam notes" in say.f.ask()


def test_undo(say):
    say.d.add("runbook.docx", 4, 3)
    say.f.look()
    say.f.ask()
    say("yes")
    assert say("undo that") == "Okay, I took that out of the evidence again." and say.e.all() == [] and suggested(say) == []


def test_a_document_is_the_proof_of_what_was_logged(say):
    say.e._add(what="write the migration runbook", goals=["G1.1"], date="2026-12-14")
    say.d.add("Migration runbook.docx", 4, 3)
    say.f.look()
    assert say.prompts == [] and "Is it the proof for this evidence: write the migration runbook?" in say.f.ask()
    assert say("yes") == "Okay, I've noted where the proof is."
    [e] = say.e.all()
    assert e["where"].endswith("Migration runbook.docx")
    say("undo that")
    assert say.e.all()[0]["where"] is None


def test_a_moved_document_isnt_new(say):
    say.d.add("runbook.docx", 4, 3)
    say.f.look()
    say.f.ask()
    say("yes")
    say.d.move("runbook.docx", "Done/Northwind manual.docx")
    assert not say.f.look_due()
    assert say.e.all()[0]["where"].endswith("Northwind manual.docx")


def test_stop_and_start(say):
    say.d.add("runbook.docx", 4, 3)
    say.f.look()
    assert "won't suggest" in say("Stop suggesting documents as evidence") and not say.f.due() and not say.f.look_due()
    assert "I'll suggest" in say("Please suggest documents as evidence again") and say.f.due()


# ================================================================ when you ask for them

@pytest.mark.parametrize("answer, logged", [
    ("yes", 2), ("all of them", 2), ("only the first", 1), ("just the runbook", 1), ("all except the exam notes", 1), ("no", 0)])
def test_several_at_once(say, answer, logged):
    say.d.add("runbook.docx", 4, 3)
    say.d.add("exam notes.docx", 4, 3)
    said = say("Which of my documents can be evidence?", ("find_evidence_in_files", {}))
    assert said == ("These look finished and fit your goals: runbook, for G1.1, Finish the migration; exam notes, for G2, Learning. "
                    "Shall I log all of them, or only some?")
    say(answer)
    assert len(say.e.all()) == logged and all("runbook" in e["what"] for e in say.e.all()[:1])


def test_nothing_found(say):
    assert "tray menu" in say("find evidence in my files", ("find_evidence_in_files", {}))
    say.d.add("lunch menu.docx", 4, 3)
    assert say("find evidence in my files", ("find_evidence_in_files", {})).startswith("I found no finished documents")


# ================================================================ the weekly review

def test_the_review_names_what_was_worked_on(say):
    say.d.add("Northwind/runbook.docx", 3, 2, 1)
    say.d.add("Northwind/plans/cutover plan v2.docx", 1)
    say.d.add("exam notes.md", 4, 3)
    say.d.add("old report.docx", 20)
    say.d.add("vendor brochure.pdf", 2, kind="created")
    say.d.add("unpacked.docx", 2, at_once=True)
    said = say.r.weekly_review()
    assert "In your files, you worked on 3 documents: in Northwind, runbook and cutover plan; exam notes." in said


def test_the_review_ends_with_one_question(say):
    say.d.add("runbook.docx", 4, 3)
    say.f.look()
    said = say.r.weekly_review()
    assert said.endswith("G1.1, Finish the migration?") and said.count("?") == 1 and not say.p.open
    say("yes")
    assert len(say.e.all()) == 1


def test_last_week_only(say):
    say.d.add("Northwind/runbook.docx", 9, 8)
    say.d.add("exam notes.docx", 2)
    say.e._add(what="held the review", goals=["G1"], date="2026-12-10")
    say.e._add(what="passed the exam", goals=["G2"], date="2026-12-16")
    assert say("What did I work on last week?", ("week_of_work", {})) == (
        "You moved 1 goal forward last week: for G1, Delivery excellence, held the review. "
        "In your files, you worked on 1 document: in Northwind, runbook.")
    assert "exam notes" in say("What have I been working on this week?", ("week_of_work", {}))


def test_typed_it_has_a_layout(say):
    say.d.add("Northwind/runbook.docx", 3, 2)
    say.r.typed = True
    assert "**Northwind**\n\n- runbook (2 days)" in say.r.weekly_review()


def test_where_the_proof_is_can_be_said_aloud():
    assert spoken_place(r"C:\Users\ab\Work\Northwind\runbook.docx") == "the file runbook.docx in Northwind"
    assert spoken_place("in the mail from Priya") == "in the mail from Priya"


# ================================================================ with the real index

def dated(say, place, made, changed):
    """A file made and last changed on these days before today, both at 3 pm or the given (day, minute)."""
    def at(ago, minute=0):
        return datetime(TODAY.year, TODAY.month, TODAY.day, 15) - timedelta(days=ago) + timedelta(minutes=minute)
    made, changed = at(*made), at(*changed)
    say.d.add(place, 0)
    say.d.files[place] = replace(say.d.files[place], kind="created", days=tuple(sorted({made.date(), changed.date()})), last=max(made, changed),
                                 entry=SimpleNamespace(made=made.timestamp(), changed=changed.timestamp()))


def test_a_file_that_was_copied_here_is_no_work(say):
    dated(say, "runbook.docx", made=(3,), changed=(200,))
    assert suggested(say) == [] and say.f.worked_on(TODAY - timedelta(days=6)) == ""


@pytest.mark.parametrize("minutes, fits", [(0, False), (90, True)])
def test_written_in_one_day(say, minutes, fits):
    dated(say, "runbook.docx", made=(3,), changed=(3, minutes))
    assert bool(suggested(say)) == fits


def test_with_the_real_files(say, tmp_path):
    work = tmp_path / "files"
    (work / "Northwind").mkdir(parents=True)
    path = work / "Northwind" / "cutover runbook.md"
    path.write_text("Steps for the weekend", encoding="utf-8")
    say.today = date.today()
    ago = time.time() - 6 * 86400
    os.utime(path, (ago, ago))
    say.f.filing = Filing([work])
    say.f.look(asked=True)
    assert any("Steps for the weekend" in p for p in say.prompts)
    [r] = say.f.waiting()
    assert r["path"] == str(path) and os.path.exists(r["path"])
    assert "cutover runbook" in say.f.worked_on(date.today() - timedelta(days=8))
    say.f.ask()
    say("yes")
    path.rename(work / "handover.md")
    say.f.filing = Filing([work])
    assert not say.f.look_due() and say.e.all()[0]["where"].endswith("handover.md")
