"""The goal results file: what's in it, that nothing is made up, and that your own changes are kept."""

from datetime import date

import pytest

import goals
import tasks
from evidence import Evidence
from results import Results

FORM = ("1. [G1] Delivery excellence (60%)\n   a. [G1.1] Finish the migration\n   b. [G1.2] Review designs\n"
        "2. [G2] Learning (40%)\n   a. [G2.1] Pass the exam\n")


@pytest.fixture
def r(tmp_path):
    g = goals.Goals(tmp_path / "goals.md")
    g.path.write_text(FORM, encoding="utf-8")
    g.confirm_goals()
    t = tasks.Tasks(tmp_path / "tasks.json", goals=g)
    e = Evidence(tmp_path / "evidence.json", g, t)
    made = Results(tmp_path / "goal-results.md", g, e, t, today=lambda: date(2026, 12, 24))
    made.asked = "create my goal results"
    return made


def fill(r):
    r.evidence._add(what="moved 14 servers", goals=["G1.1"], result="no downtime", where="Priya's email", date="2026-11-02")
    r.evidence._add(what="ran a workshop", goals=["G1"], date="2026-10-01")


def read(r):
    return r.path.read_text(encoding="utf-8")


def model(answer):
    return lambda prompt, schema: {"response": answer}


def test_the_file_has_the_evidence_and_the_gaps(r):
    fill(r)
    r.tasks.store.save([{"title": "plan the cutover", "goal": "G1.1"}, {"title": "buy milk"}], "")
    said = r.create_results()
    assert said.startswith("I've written goal results") and said.endswith("There's no evidence yet for G2, Learning.")
    text = read(r)
    assert "- 2026-11-02: Moved 14 servers. Result: no downtime. Proof: Priya's email (E1)" in text
    assert "- **G2 Learning**: no evidence yet" in text and "- G1.2 Review designs: nothing for this item yet" in text
    assert "- Where the proof is, for E2" in text and "- plan the cutover" in text and "milk" not in text
    assert "What I did: ran a workshop; moved 14 servers (result: no downtime)." in text


def test_without_any_evidence_it_says_so(r):
    assert r.create_results().endswith("no evidence for any of your goals yet.")
    assert read(r).count("Nothing logged yet.") == 2


def test_evidence_of_a_removed_goal_is_kept_apart(r):
    fill(r)
    r.evidence._add(what="sold a car", goals=["G9"])
    r.create_results()
    assert "sold a car" in read(r).lower().split("## not linked to a current goal")[1]


def test_a_draft_goes_into_the_file(r):
    fill(r)
    r.create_results()
    assert r.write_drafts(model("I moved fourteen servers and ran a workshop."))
    assert "I moved fourteen servers and ran a workshop." in read(r) and "What I did" not in read(r)
    r.evidence._add(what="closed the project", goals=["G1"])
    r.create_results()
    assert "closed the project" in read(r).split("### Evidence")[0]  # the old draft doesn't cover it


@pytest.mark.parametrize("draft", ["I moved 20 servers in the workshop.", "I moved twenty servers and ran a workshop.", "I moved servers for Contoso and ran a workshop.", "", "All went great."])
def test_a_draft_with_something_made_up_is_not_used(r, draft):
    fill(r)
    r.create_results()
    r.write_drafts(model(draft))
    assert "What I did: ran a workshop" in read(r)


def test_your_changes_are_kept(r, tmp_path):
    fill(r)
    r.create_results()
    r.path.write_text("mine", encoding="utf-8")
    assert not r.write_drafts(model("I moved 14 servers and ran a workshop.")) and read(r) == "mine"
    r.create_results()
    assert [p.read_text(encoding="utf-8") for p in tmp_path.glob("goal-results-until-*")] == ["mine"]


def test_an_interrupted_draft_goes_on_later(r):
    fill(r)
    r.evidence._add(what="passed the exam", goals=["G2.1"])
    r.create_results()
    asked = []

    def stops(prompt, schema):
        asked.append(prompt)
        if len(asked) == 2:
            raise KeyboardInterrupt
        return {"response": "I moved 14 servers and ran a workshop." if len(asked) == 1 else "I passed the exam this year."}

    with pytest.raises(KeyboardInterrupt):
        r.write_drafts(stops)
    assert r.write_drafts(stops) and len(asked) == 3
    assert "I passed the exam this year." in read(r)


@pytest.mark.parametrize("text, wanted", [
    ("Create my goal results", True), ("Write a summary for my appraisal", True), ("What are my goals?", False),
    ("Write an email about the results", False)])
def test_when_it_is_about_this(r, text, wanted):
    assert r.about(text) == wanted
