"""The nudge back to your goals: when it comes, when it stays away, and what your answer does."""

import re
import types
from datetime import date, datetime, timedelta

import pytest

import goals
import tasks
from checkins import Checkins
from evidence import Evidence
from focus import GOAL, NEEDED, OTHER, PRIVATE, UNCLEAR, Focus
from meetings import Meetings, make_event
from ollama_client import Interrupted
from planning import Planner
from reviews import Reviews
from skillbook import BOOK
from toolbox import Toolbox
from wrapup import WrapUp

TODAY = date(2027, 1, 6)  # a Wednesday
FORM = """Period: January 2027 to December 2027
1. [G1] Migrate the billing platform (60%)
2. [G2] Grow the architecture community (40%)
"""


@pytest.fixture
def w(tmp_path):
    """w(text, call) says something at 14:00; the model then calls that. w.verdicts: {a word: what the model answers about it}."""
    def w(text, *calls):
        w.calls = list(calls)
        return box.command(text, w.now) or box.use_tools(text, w.now)

    def model(messages, schemas):
        w.offered = {s["function"]["name"] for s in schemas}
        return w.calls

    def ask(prompt, schema):
        w.prompts.append(prompt)
        what = re.search(r'"(.*?)"', prompt.split("worked before")[0])[1].lower()
        verdict = next((v for word, v in w.verdicts.items() if word in what), "none")
        if "kind" in schema["properties"]:
            return {"kind": verdict if verdict in ("private", "unclear") else "work"}
        return {"about": "it", "goal": verdict}

    def today():
        return w.now.date()
    w.now, w.offered, w.prompts, w.verdicts = datetime(2027, 1, 6, 14, 0), set(), [], {}
    g = goals.Goals(tmp_path / "goals.md", lambda *_: {}, today=today)
    g.path.write_text(FORM, encoding="utf-8")
    g.sort_lines()
    g.confirm_goals()
    t = tasks.Tasks(tmp_path / "tasks.json", goals=g, today=today)
    e = Evidence(tmp_path / "evidence.json", g, t, today=today)
    p = Planner(tmp_path / "plans.json", g, t, e, today=today)
    r = Reviews(tmp_path / "reviews.json", g, t, e, p, today=today)
    cal = Meetings(read=lambda *_: None)
    c = Checkins(tmp_path / "checkins.json", t, goals=g, evidence=e, reviews=r)
    c.wrapup = WrapUp(tmp_path / "wrapup.json", t, g, e, r, cal, doing=c.doing_on)
    f = c.focus = Focus(tmp_path / "focus.json", t, g, c, e, cal, None, c.wrapup, None, ask, lambda: "Kapil", clock=lambda: w.now)
    c._change(lambda data: data.update(briefed="2027-01-06"))
    box = Toolbox(model)
    for module in (c.wrapup, f, p, c, r, e, g, t):
        box.register(module)
    w.g, w.t, w.e, w.cal, w.c, w.f, w.ask, w.box = g, t, e, cal, c, f, ask, box
    return w


def add(w, title, due=None, **more):
    w.t.store.save(w.t.store.load() + [{"title": title, "due": (TODAY + timedelta(days=due)).isoformat() if due is not None else None, **more}], "adding")


def doing(w, text, hour=9):
    w.c.note_doing(text, w.now.replace(hour=hour))


def drifting(w):
    """A day that went to a printer and to expenses, with a step for G1 on the list."""
    add(w, "write the cost report", due=2, goal="G1")
    doing(w, "fixing the printer")
    doing(w, "filling in expenses", 11)
    w.f.work(now=w.now)


def nudge(w):
    """The nudge is said aloud."""
    topic = w.f.topic(w.now)
    w.c.raised(topic, topic.text, w.now)
    return topic.text


def answer(w, text, **arguments):
    return w(text, ("answer_nudge", arguments))


# ================================================================ when it comes

def test_a_day_that_goes_to_other_things_gets_a_nudge_with_the_next_step(w):
    drifting(w)
    topic = w.c.pick(w.now)
    assert topic.kind == "focus"
    assert topic.text == ("Today so far: fixing the printer and filling in expenses. That doesn't count towards your goals. Next for G1, Migrate the billing "
                          "platform: write the cost report, due Friday. Will you start on it now?")


def test_it_waits_until_everything_is_judged(w):
    add(w, "write the cost report", due=2, goal="G1")
    doing(w, "fixing the printer")
    doing(w, "filling in expenses", 11)
    assert w.f.due(w.now) and w.f.topic(w.now) is None
    w.f.work(now=w.now)
    assert not w.f.due(w.now) and w.f.topic(w.now)


@pytest.mark.parametrize("change", [
    lambda w: (w.verdicts.update(cutover="G1"), doing(w, "testing the cutover", 12)),                       # one thing was for a goal
    lambda w: add(w, "invite the speakers", status="done", done_on=TODAY.isoformat(), goal="G2"),            # a finished task for a goal
    lambda w: w.e._add(what="gave a talk", goals=["G2"], date=TODAY.isoformat(), where=None, result=None),
    lambda w: (w.verdicts.update(slides="maybe", call="unclear", deck="unclear"), [doing(w, t, 12) for t in ("the slides", "a call", "a deck")]),  # too little is clear
    lambda w: [add(w, f"urgent{n}", priority="high", status="done", done_on=TODAY.isoformat()) for n in range(3)],  # most had to be done
    lambda w: setattr(w, "now", w.now.replace(hour=9, minute=30)),                                          # the day has just begun
    lambda w: setattr(w, "now", w.now.replace(hour=16, minute=30)),                                         # or is nearly over
    lambda w: w.f._change(lambda data: data.update(off=True)),
    lambda w: w.c._change(lambda data: data["quiet"].update({"task:write the cost report": "2027-01-06"})),  # you didn't want to hear about that task
    lambda w: w.t.store.save([], "nothing to suggest"),
    lambda w: setattr(w.cal, "known", (w.now, TODAY, TODAY, [make_event({
        "title": "Sync", "start": "2027-01-06T14:20:00", "end": "2027-01-06T15:00:00", "place": "", "all_day": False, "busy": 2, "meeting": 1, "answer": 3, "calendar": ""})])),
])
def test_when_it_stays_quiet(w, change):
    drifting(w)
    assert w.f.topic(w.now)
    change(w)
    w.f.work(now=w.now)
    assert w.f.topic(w.now) is None


def test_not_at_the_weekend(w):
    w.now += timedelta(days=3)
    drifting(w)
    assert w.f.topic(w.now) is None and not w.f.due(w.now)


def test_one_thing_only_counts_when_it_goes_on_for_long(w):
    add(w, "write the cost report", due=2, goal="G1")
    doing(w, "fixing the printer", 13)
    w.f.work(now=w.now)
    assert w.f.topic(w.now) is None
    w.now += timedelta(minutes=45)
    assert w.f.topic(w.now)


def test_a_break_is_never_held_against_you(w):
    add(w, "write the cost report", due=2, goal="G1")
    w.verdicts = {"lunch": "private", "dentist": "private"}
    doing(w, "having lunch", 12)
    doing(w, "at the dentist", 10)
    w.f.work(now=w.now)
    assert {p.verdict for p in w.f.pieces(w.now)} == {PRIVATE} and w.f.topic(w.now) is None


def test_a_meeting_only_counts_when_it_is_for_a_goal(w):
    drifting(w)
    w.cal.known = (w.now, TODAY, TODAY, [make_event({
        "title": title, "start": f"2027-01-06T{start}:00:00", "end": f"2027-01-06T{start + 1}:00:00", "place": "", "all_day": False, "busy": 2, "meeting": 1,
        "answer": 3, "calendar": ""}) for title, start in (("Office move", 10), ("Vendor", 15))])
    w.f.work(now=w.now)
    text = w.f.topic(w.now).text
    assert "Office move" not in text and "You are free until 3 PM." in text
    w.f._change(lambda data: data["judged"].clear())
    w.verdicts = {"office move": "G2"}
    w.f.work(now=w.now)
    assert w.f.topic(w.now) is None


def test_a_document_you_worked_on_counts_too(w):
    drifting(w)
    work = types.SimpleNamespace(called="document Cutover runbook", title="Cutover runbook", kind="document", folder="Billing", path="/x/runbook.docx")
    w.f.finished = types.SimpleNamespace(works=lambda *_: [work], records=lambda: [])
    w.verdicts = {"runbook": "G1"}
    w.f.work(now=w.now)
    assert w.f.pieces(w.now)[-1].goal == "G1" and w.f.topic(w.now) is None


def test_what_you_said_about_a_known_task_needs_no_model(w):
    add(w, "write the cost report", due=2, goal="G1")
    doing(w, "working on the cost report")
    assert [(p.verdict, p.goal) for p in w.f.pieces(w.now)] == [(GOAL, "G1")] and not w.f.due(w.now)


def test_the_next_step_is_what_you_agreed_on_then_what_is_due_then_the_weightage(w):
    for title, more in (("later", {"due": 60, "goal": "G1"}), ("small", {"goal": "G2"}), ("big", {"goal": "G1"}), ("soon", {"due": 3, "goal": "G2"}),
                        ("stuck", {"due": 1, "goal": "G1", "status": "blocked"}), ("errand", {"due": 1})):
        add(w, title, **more)
    order = []
    while task := w.f.next_step(w.now):
        order.append(task["title"])
        w.c._change(lambda data: data["quiet"].update({f"task:{task['title']}": "always"}))
    assert order == ["soon", "big", "small"]
    w.c._change(lambda data: data["quiet"].clear())
    w.c.wrapup._keep(**{"for": TODAY.isoformat(), "top": ["small"]})
    assert w.f.next_step(w.now)["title"] == "small"


def test_an_interruption_keeps_what_was_judged(w):
    doing(w, "fixing the printer")
    doing(w, "filling in expenses", 11)
    calls = []

    def ask(prompt, schema):
        calls.append(prompt)
        if len(calls) > 2:
            raise Interrupted
        return w.ask(prompt, schema)
    with pytest.raises(Interrupted):
        w.f.work(ask, w.now)
    assert [p.verdict for p in w.f.pieces(w.now)] == [OTHER, None]


def test_new_goals_mean_judging_again(w):
    drifting(w)
    w.g.path.write_text(FORM + "3. Office equipment that works\n", encoding="utf-8")
    assert w.f.due(w.now)


# ================================================================ your answer

def test_yes_starts_the_task_and_ends_it_for_today(w):
    drifting(w)
    nudge(w)
    assert w("Yes, please") == "Okay, write the cost report is in progress. I'll ask you later how it went."
    assert w.t.store.load()[0]["status"] == "in_progress" and w.c.doing_on(TODAY)[-1] == "working on the task write the cost report"
    w.now += timedelta(hours=1)
    assert w.f.topic(w.now) is None


def test_another_task_can_be_started(w):
    drifting(w)
    add(w, "invite the speakers", goal="G2")
    nudge(w)
    assert "invite the speakers is in progress" in answer(w, "I'd rather invite the speakers now", answer="start", task="invite the speakers")
    assert [t["status"] for t in w.t.store.load()] == ["todo", "in_progress"]


def test_a_task_that_you_name_is_started_also_when_the_model_says_later(w):
    drifting(w)
    add(w, "invite the speakers", goal="G2")
    nudge(w)
    assert "invite the speakers is in progress" in answer(w, "I'll invite the speakers instead", answer="later", task="invite the speakers")


def test_after_my_meeting_is_an_answer_and_no_question_about_the_calendar(w):
    w.box.register(w.cal)
    drifting(w)
    nudge(w)
    assert "once more" in answer(w, "After my next meeting", answer="later") and w.offered == {"answer_nudge"}


def test_no_leaves_it_for_today(w):
    drifting(w)
    nudge(w)
    assert w("No, thanks") == "Okay, I'll leave it for today."
    w.now += timedelta(minutes=90)
    assert w.f.topic(w.now) is None
    w.now = w.now.replace(day=7)
    doing(w, "fixing the printer")
    doing(w, "filling in expenses", 11)
    assert w.f.topic(w.now)  # another day


def test_later_brings_it_up_once_more(w):
    drifting(w)
    nudge(w)
    assert "once more in about an hour" in w("Not now")
    w.now += timedelta(minutes=50)
    assert w.f.topic(w.now) is None
    w.now += timedelta(minutes=15)
    nudge(w)
    assert w("Maybe later") == "Okay, I'll leave it for today."
    w.now += timedelta(minutes=50)
    assert w.f.topic(w.now) is None


def test_what_had_to_be_done_is_no_drift_that_day(w):
    drifting(w)
    nudge(w)
    assert "had to be done" in answer(w, "My manager needed those today", answer="had_to_be_done")
    assert [p.verdict for p in w.f.pieces(w.now)] == [NEEDED, NEEDED]
    w.now += timedelta(days=1)
    doing(w, "fixing the printer")
    assert w.f.due(w.now)


def test_only_the_thing_that_you_name_had_to_be_done(w):
    drifting(w)
    nudge(w)
    answer(w, "The printer was urgent", answer="had_to_be_done")
    assert [p.verdict for p in w.f.pieces(w.now)] == [NEEDED, OTHER]


def test_what_counts_for_a_goal_is_remembered_and_is_an_example(w):
    drifting(w)
    nudge(w)
    assert w("The printer is for goal two", ("answer_nudge", {"answer": "counts_for_goal", "goal": "G2"})) == (
        "Noted: fixing the printer counts for G2, Grow the architecture community. I'll remember that.")
    assert w.f.topic(w.now) is None
    w.now += timedelta(days=40)
    doing(w, "fixing the printer")
    assert w.f.pieces(w.now)[0].goal == "G2"
    doing(w, "fixing the scanner", 11)
    w.f.work(now=w.now)
    assert '- "fixing the printer" is for G2' in w.prompts[-1]


def test_it_asks_which_one_and_which_goal(w):
    drifting(w)
    nudge(w)
    assert answer(w, "But that's for a goal", answer="counts_for_goal", goal="G1") == "Which goal does it count for?"
    assert "Which one is for G2" in answer(w, "G2", answer="counts_for_goal")
    assert w("The expenses").startswith("Noted: filling in expenses counts for G2")


def test_an_old_question_and_other_talk_start_nothing(w):
    drifting(w)
    nudge(w)
    w("What's the capital of Peru?")
    w.now += timedelta(minutes=6)
    assert w("yes") is None and w.t.store.load()[0]["status"] == "todo"


# ================================================================ when you ask

def test_asking_says_what_was_for_a_goal_and_what_was_not(w):
    drifting(w)
    w.verdicts = {"cutover": "G1", "deck": "unclear"}
    doing(w, "testing the cutover", 12)
    doing(w, "working on a deck", 13)
    said = w("Am I on track with my goals today?", ("check_focus", {}))
    assert said == ("For your goals today: testing the cutover, for G1, Migrate the billing platform. Not for a goal: fixing the printer; filling in expenses. Not "
                    "clear to me: working on a deck. Next for G1, Migrate the billing platform: write the cost report, due Friday.")
    w.f.typed = True
    assert "**Not for a goal**\n\n- fixing the printer\n- filling in expenses" in w("Am I on track today?", ("check_focus", {}))


def test_asking_on_an_empty_day(w):
    said = w("Is today going to my goals?", ("check_focus", {}))
    assert said.startswith("I don't know yet what today went to.") and "Ask me to plan one of your goals." in said


def test_turning_it_off_and_on(w):
    drifting(w)
    assert "won't nudge you any more" in w("Stop nudging me", ("focus_nudges", {"on": False}))
    assert w.f.topic(w.now) is None and not w.f.due(w.now)
    assert "I'll tell you" in w("Turn the focus nudges on again", ("focus_nudges", {"on": True}))
    assert w.f.topic(w.now)


@pytest.mark.parametrize("text", ["Am I on track today?", "Where did my time go today?", "Is my day drifting?", "Was I focused this morning?", "Stop nudging me"])
def test_it_listens_for(w, text):
    assert w.f.about(text)


@pytest.mark.parametrize("text", ["What's due today?", "Nudge Priya about the report", "Add order badges to my tasks", "Tell me a story", "What are my goals?"])
def test_it_does_not_listen_for(w, text):
    assert not w.f.about(text)


def test_your_own_words_for_the_nudge(w, tmp_path, monkeypatch):
    monkeypatch.setattr(BOOK, "yours", tmp_path / "skills")
    (tmp_path / "skills" / "focus-check").mkdir(parents=True)
    (tmp_path / "skills" / "focus-check" / "nudge.md").write_text("## nudge\n{others}: enough. {task} ({goal}){due}{free}?\n\n## free\nFree until {time}.\n", encoding="utf-8")
    drifting(w)
    assert w.f.topic(w.now).text == "fixing the printer and filling in expenses: enough. write the cost report (G1, Migrate the billing platform), due Friday?"


def test_what_is_not_sure_is_not_called_other_work(w):
    w.verdicts = {"slides": "maybe"}
    doing(w, "the slides")
    assert [p.verdict for p in w.f.work(now=w.now)] == [UNCLEAR]
