"""Evidence for goals: what gets logged, for which goal, and that nothing made up gets in."""

import inspect
import json
from datetime import date, datetime, timedelta

import pytest

import goals
import tasks
from checkins import Checkins
from dates import past_day
from evidence import Evidence
from toolbox import Toolbox

FORM = "1. [G1] Delivery excellence (60%)\n   a. [G1.1] Finish the migration\n2. [G2] Learning (40%)\n"


@pytest.fixture
def say(tmp_path):
    """Says something. say.call is the function the model would call; say.goal is what it suggests."""
    g = goals.Goals(tmp_path / "goals.md", lambda *_: {"goal": say.goal})
    g.path.write_text(FORM, encoding="utf-8")
    g.confirm_goals()
    t = tasks.Tasks(tmp_path / "tasks.json", goals=g)
    e = Evidence(tmp_path / "evidence.json", g, t)
    c = Checkins(tmp_path / "checkins.json", t, goals=g, evidence=e)
    box = Toolbox(lambda messages, schemas: say.calls)
    for module in (c, e, g, t):
        box.register(module)

    def say(text, *calls):
        say.calls = list(calls)
        return box.command(text) or box.use_tools(text)

    say.goal, say.e, say.t, say.c, say.g = "none", e, t, c, g
    return say


def log(**arguments):
    return "log_evidence", arguments


def only(say):
    [entry] = say.e.all()
    return entry


def test_a_named_goal_is_logged_at_once_and_the_proof_is_asked(say):
    said = say("I presented the design to Contoso, log it for goal 1", log(what="presented the design to Contoso"))
    assert said == ("I've logged presented the design to Contoso as evidence for G1, Delivery excellence. "
                    "What came of it and where can I find the proof?")
    assert say("They approved it, it's in the mail from Priya", (
        "update_evidence", {"result": "They approved it", "where": "in the mail from Priya"})) == (
        "Okay, I've noted the result: They approved it and where the proof is: in the mail from Priya.")
    entry = only(say)
    assert (entry["goals"], entry["result"], entry["where"], entry["date"]) == (
        ["G1"], "They approved it", "in the mail from Priya", date.today().isoformat())


@pytest.mark.parametrize("answer, stored", [
    ("yes", ["G1.1"]), ("no, it's for goal 2", ["G2"]), ("goal 1 and goal 2", ["G1", "G2"]), ("no", None), ("what's the weather?", None)])
def test_a_suggested_goal_needs_a_yes(say, answer, stored):
    say.goal = "G1.1"
    assert say("I moved the last server", log(what="moved the last server")) == (
        "Shall I log moved the last server as evidence for G1.1, Finish the migration?")
    assert say.e.all() == []
    say(answer)
    assert [e["goals"] for e in say.e.all()] == ([stored] if stored else [])


def test_what_serves_no_goal_stays_a_conversation(say):
    assert say("I finished lunch", log(what="finished lunch")) is None and say.e.all() == []


def test_without_a_goal_an_explicit_request_is_still_kept(say):
    assert say("Log as evidence that I organised the party", log(what="organised the party")).endswith("Which one is it?")
    assert only(say)["goals"] == []
    say("goal 2")
    assert only(say)["goals"] == ["G2"]


def test_words_that_were_not_said_are_not_logged(say):
    assert say("I had a good day for goal 1", log(what="signed the big contract")) is None
    say("I ran a workshop for goal 1", log(what="ran a workshop", result="everyone loved it", where="SharePoint"))
    assert (only(say)["result"], only(say)["where"]) == (None, None)


@pytest.mark.parametrize("text", ["I haven't finished the review", "I need to get the design signed", "Have I finished the review?"])
def test_what_is_not_done_is_not_evidence(say, text):
    say.goal = "G1"
    assert say(text, log(what="finished the review" if "review" in text else "get the design signed")) is None
    assert say.e.all() == []


def test_a_task_on_the_list_is_finished_instead(say):
    say.t.add_task(["publish the runbook"])
    assert say("I published the runbook", log(what="published the runbook")).startswith("Nice, publish the runbook")


def test_a_finished_task_is_logged_for_its_goal_and_undo_takes_it_out(say):
    say.goal = "G1.1"
    say.t.add_task(["plan the cutover"])
    say("yes")
    said = say("the cutover plan is done", ("complete_task", {"task": "plan the cutover"}))
    assert "I've logged that as evidence for G1.1" in said and said.endswith("where can I find the proof?")
    assert only(say)["task"] == "plan the cutover"
    say.e.open = None
    assert say("undo that").startswith("Okay, I undid completing")
    assert say.e.all() == []


def test_the_question_after_a_finished_task_can_be_answered(say):
    say.t.add_task(["plan the cutover"])
    say.goal = "G1.1"
    assert say("the cutover plan is done", ("complete_task", {"task": "plan the cutover"})).endswith("G1.1, Finish the migration?")
    assert "I've logged that as evidence" in say("yes")
    assert say("no, that's all") == "Okay, it's logged as it is."
    assert only(say)["goals"] == ["G1.1"]


def test_a_task_that_serves_no_goal_is_not_logged(say):
    say.t.add_task(["buy milk"])
    items = say.t.store.load()
    items[0]["goal"] = "none"
    say.t.store.save(items, "test")
    say.goal = "G1"
    assert "evidence" not in say("I bought the milk task", ("complete_task", {"task": "buy milk"}))


def test_undo_and_ids_that_are_never_used_again(say):
    say("I ran a workshop for goal 1", log(what="ran a workshop"))
    assert say("undo that") == "Okay, I removed the evidence ran a workshop."
    say("I ran a workshop for goal 1", log(what="ran a workshop"))
    assert only(say)["id"] == "E2"


def test_reading_it_out_and_progress(say):
    assert say("What evidence do I have?", ("list_evidence", {})) == "I haven't logged any evidence for your goals yet."
    say("I ran a workshop for goal 1", log(what="ran a workshop"))
    assert say("What evidence do I have?", ("list_evidence", {})) == (
        "I have 1 piece of evidence: 1 for G1, Delivery excellence. There's nothing yet for G2, Learning.")
    assert say("What evidence is there for goal 1?", ("list_evidence", {"goal": "G1"})).endswith("evidence: ran a workshop, today.")
    assert "1 piece of evidence: ran a workshop" in say("How far am I with goal 1?", ("goal_details", {"goal": "G1"}))


def test_an_unclear_day_is_asked_only_when_it_serves_a_goal(say):
    assert say("I saw a movie ages ago", log(what="saw a movie", when="ages ago")) is None
    say("I ran a workshop ages ago for goal 1", log(what="ran a workshop for goal 1", when="ages ago"))
    assert say.e.all() == []


def test_an_older_day(say):
    say("Yesterday I ran a workshop for goal 1", log(what="ran a workshop", when="yesterday"))
    assert only(say)["date"] == (date.today() - timedelta(days=1)).isoformat()


@pytest.mark.parametrize("text, day", [
    ("yesterday", "2026-12-23"), ("last Friday", "2026-12-18"), ("on Thursday", "2026-12-17"), ("December 3", "2026-12-03"),
    ("December 28", "2025-12-28"), ("last week", "2026-12-18"), ("someday", None), ("last night", "2026-12-23"), ("2027-01-01", None)])
def test_past_days(text, day):
    found = past_day(text, date(2026, 12, 24))  # a Thursday
    assert (found and found.isoformat()) == day


def test_an_unreadable_file_is_kept(say):
    say.e.path.write_text("{oops", encoding="utf-8")
    assert say.e.all() == [] and [p.read_text(encoding="utf-8") for p in say.e.path.parent.glob("evidence.unreadable-*")] == ["{oops"]


def test_the_afternoon_check_in(say):
    morning, afternoon, saturday = datetime(2026, 12, 24, 11), datetime(2026, 12, 24, 16, 30), datetime(2026, 12, 26, 16, 30)
    say.c.raised(say.c.pick(morning), "", morning)
    kinds = lambda now: {t.kind for t in say.c._candidates(say.c._load(), now)}  # noqa: E731
    assert "evidence" not in kinds(morning) | kinds(saturday)
    topic = say.c.pick(afternoon)
    assert topic.kind == "evidence"
    say.c.raised(topic, topic.text, datetime.now())
    assert say("No, nothing") == "Okay, nothing to log then."
    say.e.expect()
    assert "can't tell for which goal" in say("I helped the new architect", log(what="helped the new architect"))


def test_every_tool_offers_only_what_its_handler_takes(say):
    for tool in say.e.tools:
        assert set(tool.parameters) <= set(inspect.signature(tool.handler).parameters)


def test_without_goals_nothing_changes(tmp_path):
    g = goals.Goals(tmp_path / "goals.md")
    t = tasks.Tasks(tmp_path / "tasks.json", goals=g)
    e = Evidence(tmp_path / "evidence.json", g, t)
    t.add_task(["buy milk"])
    assert t.complete_task("buy milk") == "Nice, buy milk is done. That was the last one."
    assert not e.about("I finished the review") and not e.path.exists()
    assert json.loads(t.store.path.read_text(encoding="utf-8"))
