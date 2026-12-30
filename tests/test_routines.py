"""Scheduled jobs ("routines"): reading schedules, the commands, and running them at the right moment."""

import json
import queue
import threading
import time
import types
from datetime import date, datetime, timedelta

import pytest

import assistant
from routines import (BadSchedule, Routines, next_run, parse_schedule, report_messages, spoken_schedule,
                      task_facts, tidy_report, watched)

NOW = datetime(2026, 12, 23, 12, 0)  # a Wednesday


# ---------------------------------------------------------------- schedules

@pytest.mark.parametrize("text, spoken, first", [
    ("every weekday at 9 am", "every weekday at 9 AM", "2026-12-24 09:00"),
    ("Monday to Friday at half past nine", "every weekday at 9:30 AM", "2026-12-24 09:30"),
    ("every evening at 8", "every day at 8 PM", "2026-12-23 20:00"),
    ("every night at eleven", "every day at 11 PM", "2026-12-23 23:00"),
    ("every day at 9 and 5 p.m.", "every day at 9 AM and 5 PM", "2026-12-23 17:00"),
    ("Fridays at 5", "every Friday at 5 PM", "2026-12-25 17:00"),
    ("every Monday, Wednesday and Friday at 8:30 am", "every Monday, Wednesday and Friday at 8:30 AM", "2026-12-25 08:30"),
    ("every day except Sunday at 9", "every day except Sunday at 9 AM", "2026-12-24 09:00"),
    ("every other Friday at 5 pm", "every other Friday at 5 PM", "2026-12-25 17:00"),
    ("weeknights at 9", "every weekday at 9 PM", "2026-12-23 21:00"),
    ("every day at lunchtime", "every day at noon", "2026-12-24 12:00"),
    ("every 3 days at 7 pm", "every 3 days at 7 PM", "2026-12-23 19:00"),
    ("on the first of every month", "on the 1st of every month at 9 AM", "2027-01-01 09:00"),
    ("first Monday of every month at 10", "on the first Monday of every month at 10 AM", "2027-01-04 10:00"),
    ("last day of every month at 5 pm", "on the last day of every month at 5 PM", "2026-12-31 17:00"),
    ("every two hours between 9 and 5", "every 2 hours, between 9 AM and 5 PM", "2026-12-23 13:00"),
    ("every half hour", "every 30 minutes", "2026-12-23 12:30"),
])
def test_schedules(text, spoken, first):
    schedule, _ = parse_schedule(text, NOW)
    assert spoken_schedule(schedule) == spoken
    assert next_run(schedule, NOW) == datetime.strptime(first, "%Y-%m-%d %H:%M")


@pytest.mark.parametrize("text", ["tomorrow at 9", "Friday at 5", "in 20 minutes", ""])
def test_not_a_schedule(text):
    assert parse_schedule(text, NOW) is None


@pytest.mark.parametrize("text", [
    "every 5 minutes", "twice a day", "every day at 25:00", "every day until Friday at 9", "every day for two weeks",
    "every 3 months", "every hour in the morning"])
def test_schedules_it_refuses_instead_of_guessing(text):
    with pytest.raises(BadSchedule):
        parse_schedule(text, NOW)


def test_the_next_ones():
    def times(text, n, after=NOW):
        schedule, found = parse_schedule(text, NOW)[0], []
        for _ in range(n):
            after = next_run(schedule, after)
            found.append(f"{after:%m-%d %H:%M}")
        return found
    assert times("every other Friday at 5 pm", 3) == ["12-25 17:00", "01-08 17:00", "01-22 17:00"]
    assert times("every 2 hours between 9 and 1 pm", 4, datetime(2026, 12, 23, 8)) == [
        "12-23 09:00", "12-23 11:00", "12-23 13:00", "12-24 09:00"]
    assert times("the 31st of every month at 9", 3) == ["12-31 09:00", "01-31 09:00", "02-28 09:00"]


# ---------------------------------------------------------------- the commands

@pytest.fixture
def routines(tmp_path):
    started = []
    r = Routines(tmp_path / "routines.json", run=started.append)
    r.started = started
    return r


def create(r, said, now=NOW, **args):
    """What happens when the model fills in these arguments for what was said."""
    assert r.command(said, now) is None
    r.context(said, now)
    return r.create_routine(**{"name": "task check", "activity": "Go through the open tasks", "when": "", **args})


def test_create_says_what_was_really_set_up(routines):
    said = create(routines, "Every weekday at 9 am go through my tasks", when="every weekday at 9 AM", looks_at=["tasks"])
    assert said == ("Okay, I set up task check, every weekday at 9 AM, starting tomorrow at 9 AM. I'll look at your tasks.")
    r, = routines.store.load()
    assert (r["next"], r["uses"], r["active"]) == ("2026-12-24 09:00", ["tasks"], True)


def test_a_schedule_the_model_made_up_is_not_used(routines):
    said = create(routines, "Every hour tell me to stretch", activity="Tell them to stretch", when="every hour between 9 AM and 6 PM")
    assert "every hour, starting" in said


def test_a_time_that_was_not_said_is_pointed_out(routines):
    assert "You didn't say a time" in create(routines, "Start a daily check on my tasks", when="every weekday at 9 AM")
    assert spoken_schedule(routines.store.load()[0]["schedule"]) == "every day at 9 AM"


def test_warn_me_if_means_only_then(routines):
    create(routines, "Each morning at 8, warn me if a task is due", when="each morning at 8", looks_at=["tasks"])
    assert routines.store.load()[0]["only_if"] is True


def test_telling_something_about_yourself_sets_up_nothing(routines):
    assert create(routines, "I go running every morning before work", when="every morning") is None
    assert routines.store.load() == []
    assert create(routines, "I want a daily check on my tasks", when="daily").startswith("Okay")


def test_starting_later(routines):
    create(routines, "From now on, every day at 9 am starting Monday, go through my tasks", when="every day at 9 am starting Monday")
    r, = routines.store.load()
    assert (spoken_schedule(r["schedule"]), r["next"]) == ("every day at 9 AM", "2026-12-28 09:00")


@pytest.mark.parametrize("said, activity", [
    ("Every morning tell me the weather", "Tell the weather"),
    ("Check my email every hour and remind me to answer", "Check the email and remind the user to answer"),
    ("Each day at 8 read me my calendar", "Read the calendar"),
    ("Every evening clean up my downloads folder", "Clean up the downloads folder")])
def test_it_says_so_when_it_cannot_do_a_job(routines, said, activity):
    assert create(routines, said, activity=activity, when="every day at 9").startswith("I can't do that one")
    assert routines.store.load() == []


def test_the_model_noticing_that_something_is_missing(routines):
    assert "control or read other devices" in create(routines, "Every night at 11 lock the front door",
                                                     activity="Lock the door", when="every night at 11", needs=["devices"])


def test_asking_about_something_it_cannot_see_is_fine(routines):
    said = create(routines, "Every day at 5 pm ask me if I've read my emails", activity="Ask if they read their emails",
                  when="every day at 5 pm", needs=["email_or_messages"])
    assert said.startswith("Okay")


def test_it_asks_when_the_schedule_is_missing(routines):
    assert create(routines, "I want you to regularly go through my tasks").startswith("How often")
    assert routines.store.load() == []
    assert "every weekday at 8 AM" in routines.command("every weekday at 8", NOW)
    assert len(routines.store.load()) == 1


def test_no_to_that_question_sets_up_nothing(routines):
    create(routines, "I want you to regularly go through my tasks")
    assert routines.command("never mind", NOW) == "Okay, I haven't set it up."
    assert routines.command("every day at 9", NOW) is None and routines.store.load() == []


@pytest.fixture
def two(routines):
    create(routines, "every weekday at 9 am go through my tasks", name="morning review", when="every weekday at 9 am",
           looks_at=["tasks"])
    create(routines, "every day at 8 pm ask how my day was", name="evening journal", activity="Ask how the day was",
           when="every day at 8 pm")
    return routines


def schedule(r, n):
    return spoken_schedule(r.store.load()[n]["schedule"])


def test_changing_only_the_time_keeps_the_days(two):
    two.command("Move the morning review to 8", NOW)
    assert "every weekday at 8 AM" in two.change_routine(number=1, new_when="every day at 8 AM")
    assert schedule(two, 0) == "every weekday at 8 AM"


def test_changing_only_the_days_keeps_the_time(two):
    two.command("Do the evening journal only on Fridays", NOW)
    two.change_routine(number=2, new_when="on Fridays")
    assert schedule(two, 1) == "every Friday at 8 PM"


def test_pause_and_resume(two):
    two.command("pause the evening journal", NOW)
    assert "paused" in two.change_routine(number="2", state="paused")
    assert two.due(datetime(2026, 12, 23, 20, 1)) is None
    two.command("resume it", datetime(2026, 12, 26, 12, 0))
    assert "is on again" in two.change_routine(number=2, state="active")
    assert two.store.load()[1]["next"] == "2026-12-26 20:00"


def test_remove_asks_first(two):
    two.command("I don't want the evening journal any more", NOW)
    assert two.remove_routine(number=2).startswith("Do you want me to remove evening journal")
    assert len(two.store.load()) == 2
    assert two.command("yes please", NOW) == "Okay, I removed evening journal."
    assert [r["name"] for r in two.store.load()] == ["morning review"]


def test_no_keeps_it(two):
    two.command("remove the evening journal", NOW)
    two.remove_routine(number=2)
    assert two.command("no", NOW) == "Okay, I left it as it is."
    assert two.command("yes", NOW) is None and len(two.store.load()) == 2


def test_it_asks_which_one(two):
    two.command("stop that routine", NOW)
    assert two.remove_routine(number=7) == "Which routine should I remove: morning review and evening journal?"
    assert two.command("the evening one", NOW).startswith("Do you want me to remove evening journal")


def test_list(two):
    assert two.command("What are my routines?", NOW) == (
        "You have 2 routines: evening journal, every day at 8 PM; morning review, every weekday at 9 AM. "
        "Next is evening journal, today at 8 PM.")


def test_run_now(two):
    two.command("do the morning review now", NOW)
    assert two.run_routine_now(number=1) == "Okay, doing morning review now."
    assert two.started == [1]


def test_a_broken_entry_does_not_stop_the_others(two):
    items = json.loads(two.store.path.read_text())
    items[0]["schedule"] = {"kind": "sometimes"}
    two.store.path.write_text(json.dumps(items))
    assert [r["name"] for r in two.store.load()] == ["evening journal"]


@pytest.mark.parametrize("text, yes", [
    ("Every Monday at 9, plan my week", True), ("keep an eye on my tasks", True), ("change the morning review", True),
    ("What's the capital of France?", False), ("Remind me tomorrow at 9 to call Bob", False)])
def test_about(two, text, yes):
    assert two.about(text) is yes


def test_a_repeating_reminder_is_never_set_for_once(home, routines):
    offered = []
    box = assistant.Toolbox(lambda messages, tools: offered.append([t["function"]["name"] for t in tools]) or [])
    box.register(assistant.Reminders(home, "test-model"))
    box.register(routines)
    box.use_tools("Remind me every day at 10 pm to take my vitamins", NOW)
    box.use_tools("Remind me tomorrow at 10 to call Bob", NOW)
    assert "set_reminder" not in offered[0] and "create_routine" in offered[0]
    assert "set_reminder" in offered[1]


# ---------------------------------------------------------------- when it runs

def test_due_and_the_next_time(two):
    at = datetime(2026, 12, 23, 20, 0)
    assert two.due(at - timedelta(minutes=1)) is None
    r = two.due(at)
    assert r["name"] == "evening journal"
    two.finished(r, "How was your day?", at)
    assert two.due(at) is None
    assert two.store.get(r["id"])["next"] == "2026-12-24 20:00"
    assert two.spoken_today(at) == [(at, "evening journal", "How was your day?")]
    assert two.spoken_today(at + timedelta(days=1)) == []


def test_due_soon(two):
    assert two.due_soon(datetime(2026, 12, 23, 19, 51)) and not two.due_soon(datetime(2026, 12, 23, 19, 45))


@pytest.mark.parametrize("when, now, runs", [
    ("every day at 9 am", datetime(2026, 12, 24, 15, 0), True),     # the computer was off this morning
    ("every day at 8 pm", datetime(2026, 12, 24, 9, 0), False),     # last night's is over
    ("every day at 11 pm", datetime(2026, 12, 24, 0, 30), True),    # just past midnight
    ("every Friday at 5 pm", datetime(2026, 12, 28, 9, 0), True),   # a weekly review can still be done on Monday
    ("every hour", datetime(2026, 12, 23, 15, 0), False)])          # 'stretch' from two hours ago can't
def test_missed(routines, when, now, runs):
    create(routines, when + " go through my tasks", when=when)
    assert bool(routines.due(now)) is runs
    if not runs:
        assert datetime.strptime(routines.store.load()[0]["next"], "%Y-%m-%d %H:%M") > now


def test_quiet_hours_hold_back_only_what_has_no_set_time(routines):
    create(routines, "every hour tell me to stretch", activity="Say stretch", when="every hour")
    assert routines.due(datetime(2026, 12, 23, 13, 0), quiet=True) is None
    create(routines, "every day at 1 pm go through my tasks", when="every day at 1 pm")
    assert routines.due(datetime(2026, 12, 23, 13, 0), quiet=True)["name"] == "task check 2"


def test_failures_are_retried_and_then_wait_for_the_next_time(two):
    at = datetime(2026, 12, 23, 20, 0)
    r = two.due(at)
    assert two.failed(r, at) is False and two.due(at) is None
    at += timedelta(minutes=5)
    assert two.failed(two.due(at), at) is False
    at += timedelta(minutes=5)
    assert two.failed(two.due(at), at) is True
    assert two.store.get(r["id"])["next"] == "2026-12-24 20:00"


# ---------------------------------------------------------------- what goes into a run

def task(title, **more):
    return {"title": title, "project": None, "priority": "normal", "status": "todo", "due": None, "done_on": None, **more}


TODAY = date(2026, 12, 23)
TASKS = [task("send the invoice", due="2026-12-22", priority="high"), task("write the tests", status="blocked"),
         task("buy milk"), task("book the flight", status="done", done_on="2026-12-23")]


def test_task_facts():
    assert task_facts(TASKS, TODAY).splitlines() == [
        "Open tasks: 3", "Overdue: 1 - send the invoice (was due yesterday, high priority)", "Due today: 0",
        "Blocked: 1 - write the tests", "Other open tasks: 1 - buy milk",
        "Finished since yesterday: 1 - book the flight"]


@pytest.mark.parametrize("activity, there", [
    ("Say if tasks are overdue", TASKS[:1]), ("Say if tasks are due today", []), ("Say if tasks are blocked", TASKS[1:2]),
    ("Say if something looks odd", None), ("Say what is overdue or due soon", None)])
def test_the_code_tells_whether_there_is_something(activity, there):
    routine = {"activity": activity, "only_if": True, "uses": ["tasks"]}
    assert watched(routine, TASKS, TODAY) == there
    assert watched({**routine, "only_if": False}, TASKS, TODAY) is None


def test_tidy_report():
    assert tidy_report("The invoice is late. Is there anything else I can help you with?") == "The invoice is late."
    assert tidy_report("The invoice is late. Shall I move it to Friday?") == "The invoice is late. Shall I move it to Friday?"


def test_the_prompt_has_the_job_the_facts_and_what_was_said_before():
    text = report_messages({"activity": "Check it", "only_if": True, "said": ["Hello"]}, {"tasks": "Overdue: 0"},
                           "Jarvis", "Kapil", NOW)[1]["content"]
    assert "Check it" in text and "Overdue: 0" in text and "- Hello" in text


# ---------------------------------------------------------------- in the assistant

@pytest.fixture
def app(home, monkeypatch):
    """An assistant without a voice or a model. app.report is what the model answers in a routine."""
    a = assistant.Assistant.__new__(assistant.Assistant)
    a.said, a.report, a.prompts, a.turns = [], {"found": "x", "worth_saying": True, "say": "Call the bank today."}, [], []
    a.home, a.name = home, "Jarvis"
    a.args = types.SimpleNamespace(checkin=60, model="test-model", quiet="", no_proactive=False, no_learn=True)
    a.presence = types.SimpleNamespace(note=lambda *_: None, set=lambda *_: None, face=None)
    a.convo = types.SimpleNamespace(add=lambda *turn: a.turns.append(turn))
    a.speaker = types.SimpleNamespace(cancelled=threading.Event())
    a.jobs, a.talking, a.dnd = queue.Queue(), threading.Event(), False
    a.last_activity, a.greeted_on = time.time() - 300, datetime.now().date()
    a.last_proactive = a.next_checkin = 0
    a.reminders = assistant.Reminders(home, "test-model")
    a.tasks = assistant.Tasks(home.tasks_path)
    a.routines = Routines(home.routines_path, run=lambda i: a.jobs.put(("proactive", "routine", (i, True))))
    a.say_fixed = lambda text, copy=False: a.said.append(text)

    def chat(model, messages, schema=None, cancel=None):
        a.prompts.append(messages[1]["content"])
        if isinstance(a.report, Exception):
            raise a.report
        return a.report
    monkeypatch.setattr(assistant, "ollama_chat", chat)
    a.due_now = (datetime.now() - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M")

    def routine(**more):
        a.routines.store.save([{"id": 1, "name": "task check", "activity": "Go through the tasks", "uses": ["tasks"],
                                "only_if": False, "schedule": {"kind": "days", "days": list(range(7)), "times": ["09:00"]},
                                "next": a.due_now, **more}])
    a.routine, a.calls = routine, []
    a.has_a_moment = lambda: a.calls.append(1) or a.yes
    a.yes = True
    routine()
    return a


def test_a_due_routine_is_queued_and_speaks(app):
    app.tasks.add_task("call the bank")
    assert app._queue_routine(returned=False) is True
    assert app.proactive(*app.jobs.get()[1:]) is True
    assert app.said == ["Call the bank today."] and "call the bank" in app.prompts[0]
    assert app.next_checkin > time.time() + 60 and app.last_proactive > 0  # a check-in waits its full gap
    assert app.routines.store.get(1)["next"] > app.due_now and app.offered[1] == "Call the bank today."


@pytest.mark.parametrize("change", [
    lambda a: setattr(a, "dnd", True), lambda a: setattr(a, "greeted_on", None),
    lambda a: setattr(a, "last_activity", time.time()), lambda a: a.routine(active=False)])
def test_moments_that_are_not_good(app, change, monkeypatch):
    monkeypatch.setattr(assistant, "datetime", type("D", (datetime,), {
        "now": classmethod(lambda c: datetime.combine(date.today(), datetime.min.time()) + timedelta(hours=12))}))
    change(app)
    assert app._queue_routine(returned=False) is False and app.jobs.empty()


def test_a_welcome_back_goes_first(app):
    assert app._queue_routine(returned=True) is False


def test_nothing_to_say(app):
    app.routine(only_if=True)
    app.report = {"found": "nothing", "worth_saying": False, "say": "All fine."}
    assert app._run_routine(1) is False
    assert app.said == [] and app.last_proactive == 0 and app.routines.store.get(1)["next"] > app.due_now


def test_no_model_call_when_the_code_can_tell(app):
    app.routine(only_if=True, activity="Say if tasks are overdue")
    assert app._run_routine(1) is False and app.prompts == [] and app.said == []


def test_started_by_hand_it_always_answers_and_keeps_its_schedule(app):
    app.routine(only_if=True, activity="Say if tasks are overdue")
    app._run_routine(1, by_hand=True)
    assert app.said == ["I did task check. There's nothing to report."]
    assert app.routines.store.get(1)["next"] == app.due_now


def test_what_you_say_goes_first(app):
    app.report = assistant.Interrupted()
    assert app._run_routine(1) is False
    app.report = {"say": "Hi.", "worth_saying": True}
    app.jobs.put(("speech", None))
    assert app._run_routine(1) is False
    assert app.said == [] and app.routines.store.get(1)["next"] == app.due_now  # still due


def test_it_says_so_when_it_keeps_failing(app):
    app.yes_until = time.time() + 60
    app.report = RuntimeError("no model")
    for _ in range(3):
        app._run_routine(1)
    assert app.said == ["I tried to do task check, but it didn't work. I'll try again next time."]


def test_all_sources_can_be_read(app):
    app.reminders.add(datetime.now() + timedelta(hours=1), "stretch")
    app.convo.day = lambda day: [{"name": "Garden", "from": "09:00", "to": "09:00", "lines": ["Sow the peas"]}]
    app.convo.not_logged = lambda day: []
    app.memory = types.SimpleNamespace(select_topics=lambda text: [], notes_block=lambda topics: "")
    app.routine(uses=["tasks", "reminders", "journal", "memory"])
    facts = app._routine_facts(app.routines.store.get(1), datetime.now())
    assert "stretch" in facts["reminders"] and "peas" in facts["journal"] and "Kapil" in facts["memory"]


def test_a_failed_repeating_reminder_is_not_set_for_once(app):
    app.offered = None
    app.toolbox = assistant.Toolbox(lambda messages, tools: [])
    app.toolbox.register(app.reminders)
    app.toolbox.register(app.routines)
    app.handle_text("Remind me every day at 10 pm to take my vitamins")
    assert app.said[-1].startswith("Sorry, I couldn't set that up") and app.reminders.pending() == []


# ---------------------------------------------------------------- asking first

def test_without_a_yes_it_stays_due_and_waits(app):
    app.yes = False
    assert app._run_routine(1) is False
    assert app.said == [] and app.turns == [] and app.routines.store.get(1)["next"] == app.due_now
    assert app.routines.spoken_today() == []
    assert app._queue_routine(returned=False) is False  # not again before the wait is over
    assert app.next_checkin >= app.hold_until > time.time() + 9.9 * 60
    app.hold_until, app.yes = 0, True
    assert app._queue_routine(returned=False) is True
    assert app.proactive(*app.jobs.get()[1:]) is True and app.said == ["Call the bank today."]


def test_nobody_is_called_when_there_is_nothing_to_say(app):
    app.routine(only_if=True)
    app.report = {"found": "nothing", "worth_saying": False, "say": ""}
    app._run_routine(1)
    assert app.calls == []


def test_one_started_by_hand_speaks_right_away(app):
    app.yes = False
    app._run_routine(1, by_hand=True)
    assert app.calls == [] and len(app.said) == 1


def test_a_repeating_reminder_asks_and_tries_again_in_two_minutes(app):
    app.yes = False
    app.routine(activity="Remind the user to take their vitamins")
    assert app._run_routine(1) is False and app.said == [] and len(app.calls) == 1
    assert 110 < app.reminder_hold - time.time() <= 120
    assert app._queue_routine(returned=False) is False
    app.reminder_hold = 0  # two minutes later, while the others still wait
    assert app.hold_until > time.time() and app._queue_routine(returned=False) is True


def test_a_repeating_reminder_is_never_skipped(app):
    yesterday = (datetime.now() - timedelta(days=1, hours=1)).strftime("%Y-%m-%d %H:%M")
    app.routine(next=yesterday)
    assert app.routines.due() is None
    app.routine(next=yesterday, reminder=True)
    assert app.routines.due()["next"] == yesterday


def test_a_repeating_reminder_does_not_wait_for_the_others(app):
    app.hold_until = time.time() + 600
    assert app._queue_routine(returned=False) is False
    app.routine(reminder=True, activity="Take the vitamins")
    assert app._queue_routine(returned=False) is True


def test_remind_me_makes_it_a_reminder(routines):
    create(routines, "remind me every day at 10 pm to take my vitamins", activity="Take vitamins", when="every day at 10 pm")
    create(routines, "every day at 8 pm ask how my day was", name="journal", activity="Ask how the day was", when="every day at 8 pm")
    assert [r["reminder"] for r in routines.store.load()] == [True, False]


def test_one_yes_is_enough_for_a_routine_and_a_check_in(app):
    app.yes = False
    assert app.may_start("checkin", 45) is False
    assert app.checkin_waiting
    app.hold_until, app.yes = 0, True
    assert app._run_routine(1) is True
    assert app.checkin_waiting and app.yes_until > time.time()  # the loop now lets the check-in follow
    assert app.may_start("checkin", 45) is True
    assert len(app.calls) == 2  # the one without an answer, and one for both


def test_a_late_yes_runs_the_routine(app):
    app.yes, app.last_interaction = False, 0
    app.wake = None
    app._run_routine(1)
    assert app.handle_text("Yes, go ahead") is True
    assert app.said == ["Call the bank today."] and len(app.calls) == 1


def test_it_does_not_announce_a_failure_unasked(app):
    app.report = RuntimeError("no model")
    for _ in range(3):
        app._run_routine(1)
    assert app.said == []


@pytest.mark.parametrize("waiting, yes, quiet_for, comes", [
    (True, 200, 40, True), (True, 200, 10, False), (True, -1, 40, False), (False, 200, 40, False)])
def test_a_waiting_check_in_follows_after_a_yes(app, monkeypatch, waiting, yes, quiet_for, comes):
    now = time.time()
    app.routines.store.save([])
    app.checkin_waiting, app.yes_until, app.last_activity = waiting, now + yes, now - quiet_for
    app.last_proactive = app.last_interaction = now - quiet_for  # the routine just spoke
    app.next_checkin, app.ask_history, app.away, app.greeted_on = now + 2000, [], False, date.today()
    app.busy, app.wake_listening, app.bar_is_open = threading.Event(), threading.Event(), lambda: False
    app.args.away, app.running = 10, True
    app.reminders_queued, app.reminders_called = set(), set()
    monkeypatch.setattr(assistant, "idle_seconds", lambda: 1)
    monkeypatch.setattr(assistant.time, "sleep", lambda _: setattr(app, "running", False))  # one round
    app._proactive_loop()
    assert [app.jobs.get()[1] for _ in range(app.jobs.qsize())] == (["checkin"] if comes else [])


# ---------------------------------------------------------------- with a skill (skills.py)

def test_a_skill_does_the_job_once_even_when_you_only_hear_it_later(app):
    done = []
    skill = types.SimpleNamespace(name="process-emails", spoken="process emails")
    app.skills = types.SimpleNamespace(book=types.SimpleNamespace(get=lambda name: skill if name == "process-emails" else None), state=lambda: ("a question", len(done)),
                                       use=lambda s, request, now, only_if: done.append((request, app.by_itself)) or "Two new tasks.", bring_back=lambda state: done.append(state), shown=lambda said: "")
    app.routine(skill="process-emails", activity="Process the emails", uses=[])
    app.yes = False
    assert app._run_routine(1) is False and app.said == [] and done == [("Process the emails", True)]
    app.hold_until, app.yes = 0, True
    assert app._run_routine(1) is True and app.said == ["Two new tasks."]
    assert done[1:] == [("a question", 1)] and app.not_heard == {} and app.by_itself is False and app.prompts == []
    assert app.routines.store.get(1)["next"] > app.due_now
    app.routine(skill="gone")
    assert app._run_routine(1) is False and len(done) == 2
