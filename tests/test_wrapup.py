"""The end of the workday: what's said, which three come first, what you change about them, and when it's offered."""

import types
from datetime import date, datetime, timedelta

import pytest

import goals
import tasks
import wrapup
from checkins import Checkins
from debrief import Debriefs
from emails import Emails
from evidence import Evidence
from meetings import Meetings, make_event
from planning import Planner
from reviews import Reviews
from toolbox import Toolbox
from triage import Sorter
from wrapup import WrapUp, next_workday

TODAY = date(2027, 1, 6)  # a Wednesday
EVENING = datetime(2027, 1, 6, 16, 45)
FORM = """Period: January 2027 to December 2027
1. [G1] Delivery excellence (60%)
2. [G2] Learning (40%)
"""


def event(title, start, end, meeting=1, **more):
    return make_event({"title": title, "start": f"{start}:00", "end": f"{end}:00", "place": "", "all_day": False, "busy": 2, "meeting": meeting,
                       "answer": 3, "calendar": "", **more})


@pytest.fixture
def w(tmp_path):
    """w(text, call) says something at a quarter to five; the model then calls that. w.now can be changed."""
    def today():
        return w.now.date()

    def w(text, *calls):
        w.calls = list(calls)
        return box.command(text, w.now) or box.use_tools(text, w.now)

    def model(messages, schemas):
        w.offered = {s["function"]["name"] for s in schemas}
        return w.calls

    w.now, w.offered = EVENING, set()
    g = goals.Goals(tmp_path / "goals.md", lambda *_: {}, today=today)
    g.path.write_text(FORM, encoding="utf-8")
    g.sort_lines()
    g.confirm_goals()
    t = tasks.Tasks(tmp_path / "tasks.json", goals=g, today=today)
    e = Evidence(tmp_path / "evidence.json", g, t, today=today)
    p = Planner(tmp_path / "plans.json", g, t, e, today=today)
    r = Reviews(tmp_path / "reviews.json", g, t, e, p, today=today)
    m = Emails(tmp_path / "emails.json", t, reads=False)
    s = Sorter(tmp_path / "triage.json", t, m, g)
    d = Debriefs(tmp_path / "debriefs.json", t, m)
    cal = Meetings(read=lambda *_: None)
    c = Checkins(tmp_path / "checkins.json", t, goals=g, evidence=e, reviews=r, emails=m, sorter=s)
    u = c.wrapup = WrapUp(tmp_path / "wrapup.json", t, g, e, r, cal, m, s, d, doing=c.doing_on)
    box = Toolbox(model)
    for module in (d, u, p, s, c, r, e, g, t):
        box.register(module)
    w.t, w.e, w.r, w.m, w.s, w.d, w.cal, w.c, w.u, w.box, w.g = t, e, r, m, s, d, cal, c, u, box, g
    return w


@pytest.fixture(autouse=True)
def clock(monkeypatch, w):
    """The clock of the answers follows w.now, so that a question can go stale."""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*w.now.timetuple()[:5])
    monkeypatch.setattr(wrapup, "datetime", Clock)
    monkeypatch.setattr("questions.datetime", Clock)


def add(w, title, due=None, **more):
    items = w.t.store.load()
    items.append({"title": title, "due": (TODAY + timedelta(days=due)).isoformat() if due is not None else None, **more})
    w.t.store.save(items, "adding")


def done(w, title, **more):
    add(w, title, status="done", done_on=w.now.date().isoformat(), **more)


def top(w, day=TODAY + timedelta(days=1)):
    return [t["title"] for t in w.u.agreed(day)]


def wrap(w):
    return w("Let's wrap up my day", ("wrap_up_day", {}))


def change(w, text, *titles):
    return w(text, ("set_top_three", {"tasks": list(titles)}))


# ================================================================ what's said

def test_an_empty_day(w):
    said = wrap(w)
    assert said == ("I have nothing noted as done today. Nothing that was due is left open. You have no open tasks for tomorrow. What should come first?")


def test_a_full_day_stays_short(w):
    for n in range(6):
        done(w, f"done{n}")
        add(w, f"late{n}", due=-1)
        add(w, f"asked{n}", asked_by="Tom")
        w.m.add_follow_up("Priya", f"report{n}", due="2027-01-04")
    w.cal.known = (w.now, TODAY, TODAY + timedelta(days=8), [
        event("Sync", "2027-01-06T09:00", "2027-01-06T10:00"), event("My own block", "2027-01-06T10:00", "2027-01-06T11:00", meeting=0),
        event("Board", "2027-01-07T09:30", "2027-01-07T10:00"), event("Design", "2027-01-07T11:00", "2027-01-07T12:00")])
    said = wrap(w)
    assert "Today you finished 6 tasks: done0, done1, done2 and 3 more." in said
    assert "You had 1 meeting." in said
    assert "6 tasks that were due are still open, including late3, late4 and late5." in said
    assert "6 actions from others wait for your decision." in said and "asked" not in said  # counted, not read out
    assert said.count("still owes you") == 2 and "and 4 more late answers" in said
    assert "Tomorrow you have 2 calendar entries, the first at 9:30 AM, and your longest free time is from noon to 5 PM." in said
    assert "I suggest these three: first, late0, was due yesterday; second, late1" in said and said.endswith("Do you agree?")
    assert len(said.split()) < 130  # under a minute


def test_what_was_logged_and_decided(w):
    w.e._add(what="presented the design", goals=["G1"])
    w.d._change(lambda data: data["debriefs"].append({"id": 1, "at": "2027-01-06 11:00", "start": "2027-01-06 10:00", "decisions": ["use Postgres", "no agency"]}))
    said = wrap(w)
    assert "Logged for your goals: presented the design." in said and "You noted 2 decisions from your meetings." in said


def test_without_finished_tasks_it_says_what_you_were_doing(w):
    w.c.note_doing("working on the budget", w.now)
    assert "You told me you were working on the budget." in wrap(w)


def test_in_the_quick_bar_it_has_a_layout(w):
    done(w, "call the bank")
    add(w, "write the report", due=1, goal="G1")
    w.u.typed = True
    said = wrap(w)
    assert said.startswith("**Done today**\n\n- Today you finished 1 task: call the bank.\n\n**Still open**")
    assert "**First tomorrow**\n\n1. write the report, due tomorrow, for " in said


# ================================================================ which three

def test_what_is_due_comes_first_then_what_matters(w):
    add(w, "someday")
    add(w, "goal soon", due=5, goal="G2")
    add(w, "started", status="in_progress")
    add(w, "due tomorrow", due=1)
    add(w, "urgent today", due=0, priority="high")
    wrap(w)
    assert w.u.open["top"] == ["urgent today", "due tomorrow", "goal soon"]  # one is for a goal


def test_one_of_them_is_for_a_goal(w):
    for n in range(4):
        add(w, f"late{n}", due=-1)
    add(w, "write the paper", goal="G2")
    wrap(w)
    assert w.u.open["top"] == ["late0", "late1", "write the paper"]


def test_the_goal_with_more_weight_goes_first(w):
    add(w, "learn", due=1, goal="G2")
    add(w, "deliver", due=1, goal="G1")
    wrap(w)
    assert w.u.open["top"] == ["deliver", "learn"]


def test_what_is_not_yours_to_start_is_left_out(w):
    add(w, "blocked one", due=0, status="blocked")
    add(w, "undecided", asked_by="Tom")
    add(w, "scheduled", due=6, asked_by="Tom", sorted={"choice": "schedule", "on": "2027-01-05"})
    add(w, "far away", due=60)
    add(w, "undecided but due", due=1, asked_by="Tom")
    wrap(w)
    assert w.u.open["top"] == ["undecided but due"]


@pytest.mark.parametrize("day, following", [(6, 7), (8, 11), (9, 11), (10, 11)])
def test_the_next_workday(day, following):
    assert next_workday(date(2027, 1, day)) == date(2027, 1, following)


# ================================================================ agreeing and changing

@pytest.fixture
def asked(w):
    for title in ("write the report", "book the room", "fix the login page"):
        add(w, title, due=0)
    add(w, "review the slides", due=20)
    wrap(w)
    return w


def test_yes_keeps_them_and_asks_for_evidence_once(asked):
    assert asked("Yes") == ("Noted for tomorrow: write the report, book the room and fix the login page. Did anything today move a goal forward that isn't logged yet?")
    assert top(asked) == ["write the report", "book the room", "fix the login page"]
    assert asked("no") == "Okay, nothing to log then."
    wrap(asked)
    assert "logged yet" not in asked("yes")


@pytest.mark.parametrize("text, given, expected", [
    ("Put the slides first", ["review the slides"], ["review the slides", "write the report", "book the room"]),
    ("Put the slides first", ["review the slides", "write the report", "book the room"], ["review the slides", "write the report", "book the room"]),
    ("Leave out the room", ["write the report", "fix the login page"], ["write the report", "fix the login page"]),
    ("Leave out the second one", ["write the report", "fix the login page"], ["write the report", "fix the login page"]),
    ("Only the report", ["write the report"], ["write the report"]),
    ("The login page has to come first", ["fix the login page"], ["fix the login page", "write the report", "book the room"]),
    ("No, the room first", ["book the room", "write the report", "fix the login page"], ["book the room", "write the report", "fix the login page"]),
    ("Replace the room with the slides", ["write the report", "slides", "fix the login page"], ["write the report", "review the slides", "fix the login page"]),
])
def test_changes(asked, text, given, expected):
    assert change(asked, text, *given).startswith("Noted for tomorrow: ")
    assert top(asked) == expected
    assert not {"add_task", "list_tasks"} & asked.offered


def test_agreeing_in_other_words(asked):
    three = ["write the report", "book the room", "fix the login page"]
    assert "not sure" in change(asked, "No, I don't like that order", *three) and not top(asked)
    assert "not sure" in change(asked, "No, I don't like that order", "review the slides", "write the report") and not top(asked)
    assert change(asked, "Sounds good to me", *three).startswith("Noted") and top(asked) == three


def test_leaving_one_out_does_not_delete_the_task(asked):
    asked("Drop the login page")
    assert not {"remove_task", "update_task"} & asked.offered and "complete_task" in asked.offered
    asked("Move the login page to Friday")
    assert "update_task" in asked.offered


def test_something_new_becomes_a_task(asked):
    change(asked, "First I want to call the bank", "call the bank")
    assert top(asked) == ["call the bank", "write the report", "book the room"]
    assert next(t for t in asked.t.store.load() if t["title"] == "call the bank")["due"] == "2027-01-07"


@pytest.mark.parametrize("given", [["plan the party"], ["review the slides"], []])
def test_what_you_did_not_say_is_not_taken(asked, given):
    assert "I'm not sure what to change" in change(asked, "Hmm, make it different", *given)
    assert not top(asked) and "plan the party" not in [t["title"] for t in asked.t.store.load()]


def test_no_asks_what_instead_and_later_leaves_it(asked):
    assert asked("No") == "What should come first tomorrow?"
    assert asked("skip it").startswith("Okay. Did anything today")
    assert not top(asked)


def test_a_question_that_is_old_or_overtaken(asked):
    asked.now += timedelta(minutes=10)
    assert asked("yes") is None
    wrap(asked)
    asked.box.drop_questions()
    assert asked("yes") is None and not top(asked)


def test_changing_them_later(asked):
    asked("yes")
    asked("nothing")
    assert change(asked, "Put the slides at the top of my top three", "review the slides").startswith("Noted for tomorrow: review the slides, ")
    assert asked("What's my top three for tomorrow?", ("show_top_three", {})) == "First tomorrow: review the slides, write the report and book the room."


def test_done_work_leaves_the_three_and_the_evening_says_how_it_went(asked):
    asked("yes")
    asked.now += timedelta(days=1)
    asked.t.complete_task("write the report")
    assert top(asked) == ["book the room", "fix the login page"]
    assert "1 of the 3 you planned to do first is done." in wrap(asked)


# ================================================================ when, and how it fits in with the check-ins

def test_offered_once_at_the_end_of_the_day(w):
    w.c._change(lambda data: data.update(briefed="2027-01-06"))
    assert w.c.pick(EVENING - timedelta(minutes=30)).kind not in ("wrapup", "evidence")
    topic = w.c.pick(EVENING)
    w.c.raised(topic, topic.text, EVENING)
    assert topic.kind == "wrapup" and w.u.open
    assert w.c.pick(EVENING + timedelta(hours=1)) is None  # quiet until tomorrow
    assert w.c.pick(EVENING + timedelta(hours=16)).kind == "brief"


def test_the_weekly_review_takes_its_place(w):
    friday = datetime(2027, 1, 8, 16, 45)
    w.now = friday
    assert not w.u.due(friday) and w.u.has_the_day(friday - timedelta(hours=5))
    w.r.weekly_review()
    assert not w.u.due(friday) and not w.u.has_the_day(friday)


def test_not_in_the_weekend_and_not_when_turned_off(w):
    assert not w.u.due(datetime(2027, 1, 9, 16, 45)) and w.u.due(EVENING)
    assert "won't start that" in w("Stop the daily wrap-up", ("daily_wrap_up", {"on": False}))
    assert not w.u.due(EVENING)
    w.c._change(lambda data: data.update(briefed="2027-01-06"))
    assert "evidence" in [t.kind for t in w.c._candidates(w.c._load(), EVENING)]
    w("Start the daily wrap-up again", ("daily_wrap_up", {"on": True}))
    assert w.u.due(EVENING)


def test_one_in_the_morning_does_not_end_the_day(w):
    w.now = EVENING.replace(hour=10)
    wrap(w)
    assert not w.u.over(w.now)


def test_the_next_morning_starts_with_them(asked):
    add(asked, "pay the invoice", due=1)
    asked("yes")
    morning = datetime(2027, 1, 7, 9)
    said = asked.c.pick(morning).text
    assert "You planned to start today with write the report, book the room and fix the login page. Also due: pay the invoice." in said
    assert "Here's what matters" not in said


@pytest.mark.parametrize("text, mine", [
    ("Let's wrap up my day", True), ("wrap up the day", True), ("Can you wrap this up for today?", True), ("I'm done for today", True), ("End of day summary please", True),
    ("Let's call it a day", True), ("How was my day?", True), ("What should I do first tomorrow?", True), ("What are my priorities for tomorrow?", True),
    ("Let's wrap up my week", False), ("What's the weather tomorrow?", False), ("I had to wrap a present", False), ("Remind me tomorrow at 9", False)])
def test_what_it_is_for(w, text, mine):
    assert w.u.about(text) == mine


def test_a_damaged_file_starts_over(w):
    w.u.path.write_text('{"top": 3, "for"', encoding="utf-8")
    assert not w.u.over(EVENING) and w.u.agreed(TODAY) == [] and wrap(w)


def test_a_waiting_check_in_does_not_come_after_it():
    import assistant
    a = assistant.Assistant.__new__(assistant.Assistant)
    a.home = types.SimpleNamespace(user_name=lambda: "Kapil")
    a.wrapup, a.checkin_waiting = types.SimpleNamespace(over=lambda: True), True
    assert a.proactive("checkin", 45) is False and not a.checkin_waiting
