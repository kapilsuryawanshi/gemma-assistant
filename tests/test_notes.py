"""What's kept with a memory note: its kind, its status and the conversation that it's from (memory.py)."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import background
import memory
from memory import Details, Memory, details, fact_text, for_prompt, is_done, split_fact, stamped


@pytest.fixture
def m(home):
    out = Memory(home, "m", MagicMock(), "Jarvis")
    out.lines = lambda topic="travel.md": home.topic_facts(topic)
    return out


def fact(text, kind="fact", topic="travel", replaces="", core=False):
    return {"fact": text, "kind": kind, "topic": topic, "core": core, "replaces": replaces}


@pytest.mark.parametrize("line, wanted", [
    ("[2026-12-23 01:02] Has a sister.", Details()),
    ("[2026-12-23] Has a sister.", Details()),
    ("Has a sister | from Pune.", Details()),
    ("[2026-12-23 01:02 | preference] Likes tea.", Details("preference")),
    ("[2026-12-23 01:02 | plan, open | from Trip to Lisbon] Flies on May 4.", Details("plan", "open", "Trip to Lisbon")),
    ("[2026-12-23 01:02|from Trip|Done, plan] Flies on May 4.", Details("plan", "done", "Trip")),
    ("[2026-12-23 | something else] Flies on May 4.", Details()),
])
def test_a_note_reads_back(line, wanted):
    assert details(line) == wanted
    when, text = split_fact(line)
    assert "[" not in text and (not when or details(stamped(text, when, wanted)) == wanted and fact_text(stamped(text, when, wanted)) == text)


def test_a_name_cannot_break_the_note():
    line = stamped("Flies on May 4.", "2026-12-23 01:02", Details("plan", "open", "A [draft] | from me" + "x" * 99))
    assert fact_text(line) == "Flies on May 4." and details(line).kind == "plan" and len(details(line).source) <= memory.LONGEST_SOURCE


def test_the_model_sees_what_is_over_and_where_it_is_from():
    assert for_prompt("[2026-12-23 01:02] Has a sister.") == "(noted 2026-12-23) Has a sister."
    assert for_prompt("[2026-12-23 01:02 | preference] Likes tea.") == "(noted 2026-12-23) Likes tea."
    assert for_prompt("[2026-12-23 01:02 | plan, done | from Trip] Flies.") == "(noted 2026-12-23 in \u201cTrip\u201d, plan, done) Flies."


def test_a_plan_is_open_until_it_is_done(m):
    m.save([fact("Flies to Lisbon on May 4.", "plan")], source="Trip to Lisbon")
    assert details(m.lines()[0]) == Details("plan", "open", "Trip to Lisbon")
    m.save([fact("Cancelled the flight to Lisbon.", "done", replaces="Flies to Lisbon on May 4.")])
    assert [fact_text(x) for x in m.lines()] == ["Cancelled the flight to Lisbon."] and is_done(m.lines()[0]) and details(m.lines()[0]).kind == "plan"


def test_a_promise_that_was_kept_stays_a_promise(m):
    m.save([fact("Promised Ravi the slides.", "promise")])
    m.save([fact("Sent Ravi the slides.", "done", replaces="Promised Ravi the slides.")])
    assert details(m.lines()[0]) == Details("promise", "done")


def test_what_is_over_closes_the_plan_that_it_is_about_also_under_another_topic(m):
    m.save([fact("Has a trip to Lisbon in May.", "plan"), fact("Promised Ravi the slides.", "promise", "work"), fact("Promised Ravi a lunch.", "promise", "work")])
    m.save([fact("The Lisbon trip was cancelled.", "done", "family"), fact("Slides were sent to Ravi.", "done", "work")])
    assert m.lines() == [] and [fact_text(x) for x in m.lines("work.md")] == ["Promised Ravi a lunch.", "Slides were sent to Ravi."]
    assert details(m.lines("work.md")[1]) == Details("promise", "done") and is_done(m.lines("family.md")[0])


def test_when_it_is_not_clear_which_plan_is_over_they_all_stay(m):
    m.save([fact("Promised Ravi the slides.", "promise"), fact("Promised Ravi a lunch.", "promise")])
    m.save([fact("Is done with Ravi.", "done"), fact("Finished the garden.", "done")])
    assert len(m.lines()) == 4


@pytest.mark.parametrize("plan, over", [("Is going to Lisbon in May.", "Cancelled the dentist in May."), ("Meets Ravi on Monday at 3.", "Finished the report for Monday at 3."),
                                        ("Promised Ravi the slides.", "Finished the call with Ravi."), ("Will help Sam's sister move.", "Sam's sister finished her course.")])
def test_another_plan_with_the_same_day_or_person_is_not_closed(m, monkeypatch, plan, over):
    monkeypatch.setattr(m.home, "user_name", lambda: "Sam")
    m.save([fact(plan, "plan")])
    m.save([fact(over, "done")])
    assert [fact_text(x) for x in m.lines()] == [plan, over]


def test_what_you_say_twice_is_confirmed_and_keeps_where_it_came_from(m):
    for source in ("Tea", "Lunch"):
        m.save([fact("Likes green tea.", "preference")], source=source)
    assert [details(x) for x in m.lines()] == [Details("preference", "confirmed", "Tea")]
    m.save([fact("Flies to Lisbon on May 4.", "plan")] * 2)
    assert details(m.lines()[1]).status == "open"


@pytest.mark.parametrize("kind", ["", "hobby", None])
def test_a_kind_that_is_not_known_is_left_out(m, kind):
    m.save([fact("Has a boat.", kind)])
    assert details(m.lines()[0]) == Details()


def test_the_learner_sees_which_plans_are_open(m):
    m.save([fact("Flies to Lisbon on May 4.", "plan"), fact("Likes tea.", "preference")])
    assert "(travel, plan open, " in m._known_block() and "preference" not in m._known_block()


def test_the_weekly_tidy_keeps_it(m, monkeypatch):
    m.home.write_topic("travel.md", ["[2026-12-01 10:00 | plan, open | from Trip] Flies on May 4.", "[2026-12-02 10:00 | plan, done | from Trip] The flight on May 4 was cancelled.", "Likes trains."])
    m.home.write_index([], {"travel.md": "Trips."})
    monkeypatch.setattr(memory, "ollama_json", lambda *_: {"description": "Trips.", "notes": [{"text": "The flight on May 4 was cancelled.", "from": [1, 2]}, {"text": "Likes trains.", "from": [3]}]})
    assert m.tidy("travel.md")
    assert sorted(m.lines()) == ["Likes trains.", "[2026-12-02 10:00 | plan, done | from Trip] The flight on May 4 was cancelled."]


def test_forgetting_takes_the_name_of_the_conversation_too(m):
    m.save([fact("Likes trains.", "preference")], source="Trip to Lisbon")
    m.save([fact("Is Sam.", core=True)], source="Trip to Lisbon")
    m.save([fact("Has a boat.")], source="Boats")
    m.forget_source(lambda text: "Lisbon" in text)
    assert [details(x) for x in m.lines()] == [Details("preference"), Details(source="Boats")] and details(m.home.read_index()[0][-1]) == Details()


def test_only_a_conversation_with_a_name_is_named():
    talk = lambda id, title="", kind="", page="": SimpleNamespace(id=id, title=title, kind=kind, doc=SimpleNamespace(title=page))  # noqa: E731
    app = MagicMock()
    app.convo.all = [talk(1, page="Trip"), talk(2, title="Mine", page="Trip"), talk(3), talk(4, kind="quick", page="Quick")]
    worker = background.Background(app)
    assert [worker.conversation({n}) for n in (1, 2, 3, 4)] == ["Trip", "Mine", "", ""] and worker.conversation({1, 2}) == ""
