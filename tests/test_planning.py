"""Plans for goals and the weekly review: the dates, the conversation, and that nothing is saved without a yes."""

import json
from datetime import date, datetime, timedelta

import pytest

import goals
import tasks
from checkins import Checkins
from evidence import Evidence
from planning import Planner, hours_a_week, schedule, workdays
from reviews import Reviews
from toolbox import Toolbox

TODAY = date(2026, 12, 25)  # a Friday
FORM = """Period: January 2027 to June 2027
1. [G1] Delivery excellence (60%)
   a. [G1.1] Finish the migration by March 31, 2027
   b. [G1.2] Hold design reviews
2. [G2] Learning (40%)
"""
STEPS = {"G1.1": [{"step": "Write the cutover plan", "hours": 6}, {"step": "Run the rehearsal", "hours": 10}],
         "G1.2": [{"step": "Agree a review checklist", "hours": 4}]}


@pytest.fixture
def say(tmp_path):
    """Says something. say.calls is what the model would call, say.plan the steps it proposes."""
    def model(prompt, schema):
        if "goal" in schema["properties"]:
            return {"goal": "none"}
        if "Someone pasted" in prompt:
            return {}  # the goals have their IDs already
        say.prompt = prompt
        return say.plan

    def today():
        return say.today

    def say(text, *calls):
        say.calls = list(calls)
        return box.command(text) or box.use_tools(text)

    say.today, say.plan = TODAY, STEPS
    g = goals.Goals(tmp_path / "goals.md", model, today=today)
    g.path.write_text(FORM, encoding="utf-8")
    g.sort_lines()
    g.confirm_goals()
    t = tasks.Tasks(tmp_path / "tasks.json", goals=g, today=today)
    e = Evidence(tmp_path / "evidence.json", g, t, today=today)
    p = Planner(tmp_path / "plans.json", g, t, e, model, today=today)
    r = Reviews(tmp_path / "reviews.json", g, t, e, p, today=today)
    c = Checkins(tmp_path / "checkins.json", t, goals=g, evidence=e, reviews=r)
    box = Toolbox(lambda messages, schemas: say.calls)
    for module in (p, c, r, e, g, t):
        box.register(module)

    say.g, say.t, say.e, say.p, say.r, say.c = g, t, e, p, r, c
    return say


def plan(say, *answers):
    said = say("Let's plan goal 1", ("plan_goal", {"goal": "G1"}))
    for answer in answers:
        said = say(answer)
    return said


def add(say, title, due=None, goal=None, **more):
    items = say.t.store.load()
    items.append({"title": title, "due": due and due.isoformat(), "goal": goal, **more})
    say.t.store.save(items, "adding")


def dues(say):
    return {t["title"]: t["due"] for t in say.t.store.load()}


# ================================================================ time

@pytest.mark.parametrize("said, hours", [
    ("three hours a week", 3), ("about 2.5 hours per week", 2.5), ("half an hour a day", 2.5), ("an hour a day", 5),
    ("two to four hours weekly", 3), ("two and a half hours a week", 2.5), ("two hours and a half a week", 2.5),
    ("30 minutes every day", 2.5), ("ten hours a month", 10 / 4.3), ("four hours", None), ("next week", None),
    ("500 hours a week", None)])
def test_hours_a_week(said, hours):
    assert hours_a_week(said) == (pytest.approx(hours) if hours else None)


@pytest.mark.parametrize("said, hours", [("three", 3), ("maybe 4", 4), ("four hours", 4), ("I don't know", None), ("a lot", None)])
def test_hours_as_an_answer(said, hours):
    assert hours_a_week(said, alone=True) == hours


@pytest.mark.parametrize("start", range(7))
def test_workdays(start):
    first = TODAY + timedelta(days=start)
    for n in range(20):
        end = first + timedelta(days=n)
        assert workdays(first, end) == sum((first + timedelta(days=i)).weekday() < 5 for i in range(1, n + 1))


def test_a_plan_is_spread_over_the_time_and_keeps_some_to_spare():
    deadline = TODAY + timedelta(weeks=20)
    days, pace, fits, _ = schedule([(10, deadline)] * 4, 5, TODAY)
    assert fits and days == sorted(days) and all(d.weekday() < 5 for d in days)
    assert timedelta(weeks=2) < deadline - days[-1] < timedelta(weeks=4) and pace < 3


def test_the_step_with_the_earlier_deadline_comes_first():
    days, _, fits, _ = schedule([(4, TODAY + timedelta(weeks=20)), (4, TODAY + timedelta(weeks=2))], 4, TODAY)
    assert fits and days[1] < days[0] and days[1] <= TODAY + timedelta(weeks=2)


def test_too_much_work_doesnt_fit():
    days, _, fits, needs = schedule([(40, TODAY + timedelta(weeks=4))], 5, TODAY)
    assert not fits and needs == pytest.approx(10) and days[0] > TODAY + timedelta(weeks=7)


# ================================================================ the conversation

def test_from_a_goal_to_tasks_with_dates(say):
    assert plan(say).endswith("How many hours a week can you give it?")
    assert "anything done already" in say("three hours a week")
    said = say("no")
    assert "3 steps, about 20 hours" in said and said.endswith("Shall I add them to your tasks?")
    assert say.t.store.load() == []
    assert say("Yes, please").startswith("Great, I added 3 steps to your tasks. The first one is write the cutover plan")
    items = {t["title"]: t for t in say.t.store.load()}
    assert [(t["goal"], t["hours"]) for t in items.values()] == [("G1.1", 6), ("G1.1", 10), ("G1.2", 4)]
    assert TODAY.isoformat() < items["run the rehearsal"]["due"] <= "2027-03-31"
    assert "0 of 3 planned steps done" in say.g.progress("G1")
    assert "write the cutover plan" in say.p.outline_path.read_text(encoding="utf-8")


def test_undo_takes_the_whole_plan_out(say):
    plan(say, "three", "no", "yes")
    assert say("undo that") == "Okay, I took back the plan for G1, Delivery excellence."
    assert say.t.store.load() == []


def test_hours_said_at_the_start_arent_asked_again(say):
    assert "anything done already" in say("Plan goal 1, I have 2 hours a week", ("plan_goal", {"goal": "G1"}))


def test_a_date_said_at_the_start_counts(say):
    assert "due Friday, April 30" in say("Plan goal 1, it has to be done by April", ("plan_goal", {"goal": "G1"}))


def test_what_was_said_and_done_reaches_the_model(say):
    say.e._add(what="signed the contract", goals=["G1"])
    plan(say, "three", "We need a rollback plan too")
    assert "We need a rollback plan too" in say.prompt and "signed the contract" in say.prompt


def test_a_plan_that_doesnt_fit_says_so_and_can_be_changed(say):
    say.plan = {"G1.1": [{"step": "Migrate everything", "hours": 40}], "G1.2": []}
    said = plan(say, "one hour a week", "no")
    assert "isn't realistic" in said and "It would take 3 hours a week" in said and "save it as it is" in said
    assert "isn't realistic" not in say("Make it four hours a week")
    assert say.t.store.load() == []


def test_a_later_date_makes_it_fit(say):
    say.plan = {"G1.1": [], "G1.2": [{"step": "Review everything", "hours": 40}]}
    assert "isn't realistic" in plan(say, "one hour a week", "no")
    assert "isn't realistic" not in say("move it to December 2027")
    say("yes")
    assert "2027-06-30" < dues(say)["review everything"] <= "2027-12-31"


def test_a_goal_without_a_date_asks_for_one(say):
    for g in say.g._load()["goals"]:
        g["due"] = None
    assert plan(say).startswith("By when should G1, Delivery excellence be done?")
    assert "How many hours" in say("End of March")
    assert say.p.draft["dues"] == {"G1": "2027-03-31"}


def test_an_overdue_item_gets_a_new_date(say):
    say.today = date(2027, 4, 5)
    assert "was due" in say("Plan goal 1.1", ("plan_goal", {}))
    assert "due Monday, May 31" in say("end of May")


def test_a_goal_without_items_gets_milestones_from_the_model(say):
    say.plan = {"milestones": [{"name": "Exam", "steps": [{"step": "Book the exam", "hours": 1}, {"step": "Book the exam.", "hours": 1}]}]}
    say("Plan goal 2", ("plan_goal", {}))
    say("two")
    assert "1 step, about 1 hour. Exam, 1 step" in say("just plan it")


@pytest.mark.parametrize("answer", ["What's the weather like?", "Remind me to call Priya at five"])
def test_another_subject_isnt_taken_as_an_answer(say, answer):
    plan(say, "three")
    say(answer)
    assert say.p.draft["wishes"] is None


def test_a_plan_for_something_else_is_just_talk(say):
    assert say("What's the plan for dinner?", ("plan_goal", {"goal": "dinner"})) is None
    assert say("I want to plan a goal", ("plan_goal", {})).startswith("Which goal shall we plan?")
    assert say("the second one").startswith("Let's plan G2")


def test_no_saves_nothing(say):
    plan(say, "three", "no", "no")
    assert say.t.store.load() == [] and "leave out" in say("no")
    assert say("never mind") == "Okay, I left the plan as it was." and say.p.draft is None


def test_a_yes_to_something_else_saves_nothing(say):
    plan(say, "three", "no")
    topic = say.c.pick(datetime(2026, 12, 25, 9, 0))
    say.c.raised(topic, topic.text)
    say("yes")
    assert say.t.store.load() == []
    assert say("save the plan").startswith("Great")


def test_what_was_asked_aloud_isnt_answered_by_typing(say):
    plan(say, "three", "no")
    say.p.typed = True
    assert say.p.command("yes") is None and say.t.store.load() == []


def test_steps_can_be_changed_before_saving(say):
    plan(say, "three", "no")
    assert "without run the rehearsal" in say("Leave out the rehearsal", ("remove_step", {"step": "run the rehearsal (10 hours)"}))
    assert "2 hours" in say("The checklist takes only two hours", ("estimate_step", {"step": "review checklist"}))
    assert "with train the team" in say("Also add train the team", ("add_step", {"step": "train the team"}))
    say("yes")
    assert {t["title"]: t["hours"] for t in say.t.store.load()} == {
        "write the cutover plan": 6, "agree a review checklist": 2, "train the team": 4}


def test_the_model_cant_make_up_hours(say):
    plan(say, "three", "no")
    say("The rehearsal is hard", ("estimate_step", {"step": "run the rehearsal"}))
    assert [s["hours"] for s in say.p.draft["new"]] == [6, 10, 4]


def test_an_unclear_step_changes_nothing(say):
    plan(say, "three", "no")
    assert "not sure which step" in say("Leave out the party", ("remove_step", {"step": "party"}))
    assert len(say.p.draft["new"]) == 3


def test_planning_again_keeps_the_open_steps(say):
    plan(say, "three", "no", "yes")
    say.plan = {"G1.1": [{"step": "run the rehearsal", "hours": 9}, {"step": "Train operations", "hours": 3}], "G1.2": []}
    assert "3 open steps" in plan(say, "three")
    say("Operations needs training")
    say("yes")
    assert sorted(dues(say)) == ["agree a review checklist", "run the rehearsal", "train operations", "write the cutover plan"]


def test_a_broken_model_answer_saves_nothing(say):
    say.plan = None
    assert "couldn't make a plan" in plan(say, "three", "no")
    say.plan = STEPS
    assert "3 steps" in say("just plan it")


def test_an_unreadable_file_is_kept(say):
    say.p.path.write_text("{oops", encoding="utf-8")
    assert say.p.plans() == {} and list(say.p.path.parent.glob("plans.unreadable-*"))


# ================================================================ what slipped, and the weekly review

def test_a_plan_that_slipped_gets_new_dates_after_a_yes(say):
    plan(say, "three", "no", "yes")
    before, say.today = dues(say), date(2027, 1, 29)
    said = say("How was my week?", ("weekly_review", {}))
    assert "In the plan for G1, Delivery excellence, write the cutover plan" in said and said.endswith("Shall I set them?")
    assert dues(say) == before
    assert say("Yes").startswith("Great, the steps have new dates.")
    assert min(dues(say).values()) > "2027-01-29" and max(dues(say).values()) <= "2027-06-30"
    assert not say.p.slipped()


def test_no_leaves_the_dates(say):
    plan(say, "three", "no", "yes")
    before, say.today = dues(say), date(2027, 1, 29)
    say("weekly review", ("weekly_review", {}))
    assert say("no") == "Okay, the dates stay as they are." and dues(say) == before


def test_a_late_plan_that_no_longer_fits_says_so(say):
    plan(say, "one hour a week", "no", "yes")
    say.today = date(2027, 3, 26)
    assert "isn't realistic" in say("weekly review", ("weekly_review", {}))


def test_a_question_about_a_plan_doesnt_start_a_new_one(say):
    plan(say, "three", "no", "yes")
    assert "0 of 3 planned steps done" in say("What are the milestones for goal 1?", ("plan_goal", {"goal": "G1"}))


def test_replan_on_request(say):
    plan(say, "three", "no", "yes")
    assert "Here's a plan for G1" in say("Reschedule my plan, I only have 2 hours a week", ("replan", {}))
    assert say.p.draft["weekly"] == 2
    assert say("Give my plan new dates, please").endswith("Shall I set these dates?")


def test_the_review_counts_what_was_done_once(say):
    add(say, "review the network design", goal="G1.2")
    say("I finished the network design review", ("complete_task", {"task": "review the network design"}))
    say.e._add(what="passed the exam", goals=["G2"], date="2026-12-10")
    said = say.r.weekly_review()
    assert "You moved 1 goal forward this week: for G1, Delivery excellence, review the network design." in said
    assert said.endswith("G1, Delivery excellence has no plan yet. Shall we make one?")
    assert "How many hours a week" in say("yes")


def test_the_review_names_the_goal_that_has_nothing(say):
    say.e._add(what="passed the exam", goals=["G2"])
    assert "G1, Delivery excellence, which counts for 60 percent, has no evidence yet." in say.r.weekly_review()


@pytest.mark.parametrize("when, due", [("2026-12-25 14:59", False), ("2026-12-25 15:00", True), ("2026-12-26 15:00", False),
                                       ("2026-12-28 09:00", True), ("2026-12-28 12:00", False), ("2026-12-29 09:00", False)])
def test_when_the_review_is_offered(say, when, due):
    assert say.r.due(datetime.fromisoformat(when)) == due


def test_the_review_comes_once(say):
    say.r.weekly_review()
    assert not say.r.due(datetime(2026, 12, 25, 16, 0)) and not say.r.due(datetime(2026, 12, 28, 9, 0))
    assert say.r.due(datetime(2027, 1, 1, 16, 0))


def test_the_check_in_starts_the_review_and_yes_answers_it(say):
    now = datetime(2026, 12, 25, 15, 30)
    say.c._change(lambda data: data.update(briefed="2026-12-25"))
    topic = say.c.pick(now)
    assert topic.kind == "review" and topic.text.startswith("It's time for a look at your week.")
    say.c.raised(topic, topic.text, now)
    assert "How many hours a week" in say("yes")
    assert say.c.pick(now).kind != "review"


# ================================================================ the morning

def test_the_morning_names_three_tasks_that_matter(say):
    add(say, "learn", TODAY, "G2")
    add(say, "deliver", TODAY, "G1")
    add(say, "prepare", TODAY + timedelta(days=4), "G1.2")
    add(say, "later", TODAY + timedelta(days=5), "G1")
    add(say, "paint the shed", TODAY + timedelta(days=2))
    text = say.c.pick(datetime(2026, 12, 25, 9, 0)).text
    assert text.index("deliver,") < text.index("learn,") < text.index("prepare, for G1.2, Hold design reviews, due")
    assert "later" not in text and "shed" not in text and text.endswith("What will you start with?")


def test_plans_json_is_readable(say):
    plan(say, "three", "no", "yes")
    data = json.loads(say.p.path.read_text(encoding="utf-8"))
    assert data["G1"]["weekly"] == 3 and data["G1"]["dues"] == {}
