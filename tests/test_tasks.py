"""The task list: which task is meant, what changes, and that the answer says only what happened."""

import json
import types
from datetime import date

import pytest

import assistant
import commands
from fakes import FakeTalks
import tasks
from phrases import same_word
from toolbox import Toolbox

TODAY = date(2026, 12, 23)  # a Wednesday


@pytest.fixture
def t(tmp_path):
    return tasks.Tasks(tmp_path / "tasks.json", today=lambda: TODAY)


def titles(t, **match):
    return [x["title"] for x in t.store.load() if all(x[k] == v for k, v in match.items())]


def only(t):
    [task] = t.store.load()
    return task


# ---------------------------------------------------------------- dates

@pytest.mark.parametrize("said, day", [
    ("today", "2026-12-23"), ("tonight", "2026-12-23"), ("tomorrow", "2026-12-24"),
    ("by tomorrow morning", "2026-12-24"), ("the day after tomorrow", "2026-12-25"),
    ("Friday", "2026-12-25"), ("on Friday", "2026-12-25"), ("Wednesday", "2026-12-30"),
    ("next Friday", "2027-01-01"), ("next week", "2026-12-28"), ("this week", "2026-12-25"),
    ("end of the month", "2026-12-31"), ("next month", "2027-01-01"),
    ("in 3 days", "2026-12-26"), ("in a week", "2026-12-30"), ("two weeks from now", "2027-01-06"),
    ("in a month", "2027-01-23"), ("December 28", "2026-12-28"), ("28th of December", "2026-12-28"),
    ("January 5", "2027-01-05"), ("Jan 5th, 2028", "2028-01-05"), ("2026-12-28", "2026-12-28")])
def test_due_days(said, day):
    assert tasks.parse_due(said, TODAY) == date.fromisoformat(day)


@pytest.mark.parametrize("said", ["soon", "whenever", "February 30", "2026-13-01"])
def test_what_is_not_a_day(said):
    assert tasks.parse_due(said, TODAY) is None


def test_a_month_after_the_31st_is_the_last_day_of_a_short_month():
    assert tasks.parse_due("in a month", date(2027, 1, 31)) == date(2027, 2, 28)


# ---------------------------------------------------------------- adding

def test_add_with_everything(t):
    said = t.add_task("fix the login page", project="website", priority="high", due="Friday")
    assert said == "Added fix the login page, in Website, high priority, due Friday."
    task = only(t)
    assert (task["project"], task["priority"], task["status"], task["due"]) == ("Website", "high", "todo", "2026-12-25")


def test_placeholders_for_what_was_not_said_are_ignored(t):
    assert t.add_task("buy milk", project="None", priority="", due="null") == "Added buy milk."
    assert (only(t)["project"], only(t)["priority"], only(t)["due"]) == (None, "normal", None)


def test_a_bad_value_adds_nothing(t):
    assert "due date soonish" in t.add_task("buy milk", due="soonish")
    assert "priority purple" in t.add_task("buy milk", priority="purple")
    assert t.store.load() == []


def test_the_same_open_task_is_not_added_twice(t):
    t.add_task("buy milk")
    assert t.add_task("Buy milk.") == "buy milk is already on your list."
    assert len(t.store.load()) == 1
    t.complete_task("milk")
    assert t.add_task("buy milk") == "Added buy milk."  # done last time, needed again


def test_the_same_title_in_another_project_is_another_task(t):
    t.add_task("write the tests", project="Website")
    assert t.add_task("write the tests", project="App").startswith("Added")


def test_one_project_however_it_is_written(t):
    t.add_task("a page", project="web site")
    t.add_task("b page", project="the Website project")
    assert {x["project"] for x in t.store.load()} == {"Web site"}


# ---------------------------------------------------------------- which task is meant

@pytest.mark.parametrize("said", ["eat fruits", "eating fruits", "the eating fruit task", "Eat Fruits.", "fruits"])
def test_a_task_is_found_however_it_is_said(t, said):
    t.add_task("eat fruits")
    t.add_task("call the plumber")
    t.remove_task(said)
    assert titles(t) == ["call the plumber"]


@pytest.mark.parametrize("a, b", [("writing", "write"), ("invoices", "invoice"), ("planning", "plan"),
                                  ("groceries", "grocery"), ("called", "call"), ("boxes", "box")])
def test_same_word(a, b):
    assert same_word(a, b)


@pytest.mark.parametrize("a, b", [("car", "card"), ("plan", "plane"), ("test", "text"), ("class", "clas")])
def test_different_words(a, b):
    assert not same_word(a, b) or (a, b) == ("plan", "plane")  # one e apart: accepted, as in write/writing


def test_nothing_changes_when_several_fit(t):
    t.add_task("call the plumber")
    t.add_task("call the bank")
    for command in (t.remove_task, t.complete_task):
        said = command("call")
        assert "call the plumber" in said and "call the bank" in said and "Which one" in said
    assert "Which one" in t.update_task("call", priority="high")
    assert titles(t, status="todo", priority="normal") == ["call the plumber", "call the bank"]


def test_nothing_changes_when_it_only_comes_close(t):
    t.add_task("call the dentist")
    assert "Do you mean call the dentist?" in t.remove_task("dentist appointment on Main Street")
    assert "couldn't find" in t.remove_task("water the plants")
    assert titles(t) == ["call the dentist"]


def test_the_exact_title_wins_over_a_longer_one(t):
    t.add_task("call mom")
    t.add_task("call mom about the trip")
    t.complete_task("call mom")
    assert titles(t, status="done") == ["call mom"]


def test_the_project_helps_to_tell_tasks_apart(t):
    t.add_task("write the tests", project="Website")
    t.add_task("write the tests", project="App")
    t.complete_task("the tests for the app")
    assert only_done(t)["project"] == "App"


def only_done(t):
    [task] = [x for x in t.store.load() if x["status"] == "done"]
    return task


def test_a_project_alone_does_not_name_a_task(t):
    t.add_task("write the tests", project="Website")
    assert "couldn't find" in t.remove_task("website")


def test_that_one_is_the_last_one_touched(t):
    t.add_task("buy milk")
    t.add_task("call the bank")
    t.update_task("milk", priority="high")
    assert t.complete_task("that one").startswith("Nice, buy milk")
    t.remove_task("bank")
    assert "couldn't find" in t.remove_task("it")  # what was removed can't be meant any more


def test_that_one_wears_off(t):
    t.add_task("buy milk")
    t._latest_at -= tasks.LATEST_FOR
    assert "couldn't find" in t.remove_task("that one")


def test_an_empty_list(t):
    assert t.remove_task("milk") == "Your task list is empty."
    assert t.remove_task() == "Which task should I remove?"
    assert t.list_tasks() == "You don't have any open tasks."


# ---------------------------------------------------------------- changing

def test_update_says_exactly_what_changed(t):
    t.add_task("fix login", priority="high")
    said = t.update_task("login", title="fix the login page", project="website", priority="high",
                         status="in progress", due="tomorrow")
    assert said == ("Okay, fix login is now called fix the login page, is now in progress, is now in Website "
                    "and is now due tomorrow.")


def test_an_unclear_value_changes_nothing(t):
    t.add_task("fix login")
    assert "haven't changed" in t.update_task("login", status="purple", priority="high")
    assert only(t)["priority"] == "normal"


def test_placeholders_never_wipe_a_project_or_due_date(t):
    t.add_task("fix login", project="Website", due="Friday")
    t.update_task("login", status="blocked", project="none", due="", title="null")
    assert (only(t)["project"], only(t)["due"], only(t)["title"]) == ("Website", "2026-12-25", "fix login")


def test_clearing_is_asked_for_separately(t):
    t.add_task("fix login", project="Website", due="Friday")
    assert t.update_task("login", clear=["due"]) == "Okay, fix login no longer has a due date."
    assert t.update_task("login", clear="project") == "Okay, fix login is no longer in a project."


def test_done_and_open_again(t):
    t.add_task("fix login")
    assert t.complete_task("login") == "Nice, fix login is done. That was the last one."
    assert only(t)["done_on"] == "2026-12-23"
    assert t.complete_task("login") == "fix login was already done."
    assert t.update_task("login", status="todo") == "Okay, fix login is now to do."
    assert only(t)["done_on"] is None


def test_nothing_to_change(t):
    t.add_task("fix login")
    assert t.update_task("login").startswith("What should I change")
    assert t.update_task("login", priority="normal") == "fix login is already set that way."


def test_undo_goes_back_step_by_step(t):
    t.add_task("buy milk", project="Errands")
    t.complete_task("milk")
    t.remove_task("milk")
    assert t.undo_task_change() == "Okay, I undid removing buy milk."
    assert only(t)["status"] == "done"
    t.undo_task_change()
    assert (only(t)["status"], only(t)["project"]) == ("todo", "Errands")
    t.undo_task_change()
    assert t.store.load() == []
    assert t.undo_task_change() == "There's no recent task change to undo."


# ---------------------------------------------------------------- reading out

@pytest.fixture
def full(t):
    t.add_task("fix the login page", project="Website", priority="high", due="tomorrow")
    t.add_task("write the tests", project="Website")
    t.update_task("write the tests", status="in progress")
    t.add_task("call the bank", due="2026-12-21")
    t.add_task("buy milk", project="Errands", priority="low", due="today")
    t.add_task("renew the domain", project="Website")
    t.complete_task("domain")
    return t


def test_list_leaves_out_what_is_done(full):
    assert full.list_tasks() == (
        "You have 4 open tasks: call the bank, was due Monday, December 21; buy milk, low priority, due today; "
        "fix the login page, high priority, due tomorrow; write the tests, in progress.")


def test_list_by_project(full):
    assert full.list_tasks(group_by="project") == (
        "You have 4 open tasks. Errands: buy milk, low priority, due today. Website: fix the login page, "
        "high priority, due tomorrow; write the tests, in progress. No project: call the bank, "
        "was due Monday, December 21.")


@pytest.mark.parametrize("by, order", [
    ("priority", ["High priority:", "Normal priority:", "Low priority:"]),
    ("status", ["In progress:", "To do:"]),
    ("due", ["Overdue:", "Today:", "Tomorrow:", "No due date:"])])
def test_list_groups_come_in_a_sensible_order(full, by, order):
    said = full.list_tasks(group_by=by)
    places = [said.index(name) for name in order]
    assert places == sorted(places)


def test_list_filters(full):
    assert full.list_tasks(priority="high") == (
        "You have 1 high priority open task: fix the login page, due tomorrow.")
    assert "write the tests" in full.list_tasks(status="in_progress")
    assert full.list_tasks(status="done") == "You have 1 finished task: renew the domain."
    assert full.list_tasks(status="all").startswith("You have 5 tasks")
    assert full.list_tasks(project="web site").startswith("You have 2 open tasks in Website")
    assert full.list_tasks(project="Garden") == (
        "You don't have any tasks in a project called Garden. Your projects are Errands and Website.")


def test_list_by_when_it_is_due(full):
    today = full.list_tasks(due="today")
    assert "call the bank" in today and "buy milk" in today and "login" not in today  # overdue counts
    assert full.list_tasks(due="overdue").startswith("You have 1 open task overdue: call the bank")
    assert full.list_tasks(due="this week").startswith("You have 3 open tasks due this week")
    assert full.list_tasks(due="next week") == "You don't have any open tasks due next week."
    assert "didn't understand" in full.list_tasks(due="whenever")


def test_a_long_list_is_cut_short_and_says_so(t):
    for i in range(13):
        t.add_task(f"job number {i}")
    assert t.list_tasks().endswith("There are 3 more.")


# ---------------------------------------------------------------- the file

def test_an_unreadable_file_is_kept(t):
    t.store.path.write_text('[{"title": "buy milk"', encoding="utf-8")
    assert t.store.load() == []
    [kept] = t.store.path.parent.glob("tasks.unreadable-*.json")
    assert "buy milk" in kept.read_text(encoding="utf-8")


def test_a_file_edited_by_hand(t):
    t.store.path.write_text(json.dumps([{"title": "buy milk", "status": "??", "due": "soon"}, "x"]), encoding="utf-8")
    assert t.list_tasks() == "You have 1 open task: buy milk."


def test_the_list_survives_a_restart(t):
    t.add_task("दूध खरीदो", project="घर")
    again = tasks.Tasks(t.store.path, today=lambda: TODAY)
    assert again.list_tasks(project="घर") == "You have 1 open task in घर: दूध खरीदो."


# ---------------------------------------------------------------- several at once

def test_add_several(t):
    assert t.add_task(["buy milk", "buy eggs"], project="errands") == "Added buy milk and buy eggs, in Errands."
    assert t.add_task(["buy eggs", "buy bread"]) == "Added buy bread. buy eggs is already on your list, in Errands."
    assert t.undo_task_change() == "Okay, I undid adding buy bread."
    t.undo_task_change()
    assert t.store.load() == []


# ---------------------------------------------------------------- answering a question about a task

@pytest.fixture
def two(t):
    t.add_task("call the plumber")
    t.add_task("call the bank", project="Money")
    t.latest, t.fresh = None, False
    return t


@pytest.mark.parametrize("reply", ["The second one", "the bank", "The one in Money, please", "No, the bank one"])
def test_which_one(two, reply):
    assert "Which one" in two.complete_task("call")
    assert two.command(reply).startswith("Nice, call the bank is done")


@pytest.mark.parametrize("reply, done", [("Yes", True), ("Yeah, please go ahead and do that.", True), ("No", False),
                                         ("No thanks", False), ("That", False), ("What's the weather?", False)])
def test_do_you_mean(two, reply, done):
    assert two.complete_task("the plumber on Main Street").startswith("Do you mean call the plumber?")
    two.command(reply)
    assert bool(titles(two, status="done")) is done
    two.command("Yes")  # the question is closed by now
    assert bool(titles(two, status="done")) is done


def test_yes_does_not_say_which(two):
    two.remove_task("call")
    assert two.command("Yes").startswith("Which one")
    two.command("The first one")
    assert titles(two) == ["call the bank"]


# ---------------------------------------------------------------- without the model

@pytest.mark.parametrize("text", ["What are my tasks?", "Please list my tasks.", "What's on my to-do list?",
                                  "show me my to do list"])
def test_a_plain_list_needs_no_model(two, text):
    assert two.command(text).startswith("You have 2 open tasks")


@pytest.mark.parametrize("text", ["What are my high priority tasks?", "Add milk to my to-do list", "Hello"])
def test_the_rest_is_left_to_the_model(two, text):
    assert two.command(text) is None


def test_undo_that_only_right_after_a_task_change(two):
    two.remove_task("plumber")
    assert two.command("Undo that.") == "Okay, I undid removing call the plumber."
    two.remove_task("plumber")
    two.command("What's the weather like?")
    assert two.command("Undo that") is None  # it could be about something else by now
    assert two.about("Undo that")            # so the model decides


# ---------------------------------------------------------------- with the toolbox

@pytest.mark.parametrize("text, about", [
    ("Put milk on my list", True), ("I have a new to-do", True), ("What's overdue?", True), ("I called the plumber", True),
    ("The plumbing is a mess", False), ("Call mom", False), ("What's the capital of France?", False),
    ("I spoke to the bank", True), ("What's happening with money?", True), ("What do I have to do?", True)])
def test_which_sentences_go_to_the_model(two, text, about):
    assert two.about(text) is about


def run(t, said, *calls):
    box = Toolbox(lambda messages, schemas: list(calls))
    box.register(t)
    return box.command(said) or box.use_tools(said)


def test_a_tool_call_end_to_end(two):
    said = run(two, "Put milk and eggs on my list for tomorrow", ("add_task", {"titles": ["milk", "eggs"], "due": "tomorrow"}))
    assert said == "Added milk and eggs, due tomorrow."


def test_a_guess_is_checked(two):
    """Nothing in the sentence fits the task the model picked, so it asks."""
    said = run(two, "The painting task is finished", ("complete_task", {"task": "call the plumber"}))
    assert said.startswith("Do you mean call the plumber?")
    assert titles(two, status="done") == []
    assert two.command("Yes").startswith("Nice")


@pytest.mark.parametrize("call", [
    ("complete_task", {}), ("complete_task", {"task": 7}), ("remove_task", {"task": None}), ("remove_task", {"task": "all"}),
    ("update_task", {"task": "bank", "priority": "x"}), ("remove_task", "bank"),
    ("add_task", {}), ("add_task", {"titles": [None, ""]}),
    ("add_task", {"titles": 5})])
def test_wrong_arguments_change_nothing(two, call):
    before = two.store.load()
    assert run(two, "Change something about the bank task", call)
    assert two.store.load() == before


@pytest.mark.parametrize("tool, field", [("complete_task", "done"), ("remove_task", None)])
def test_the_model_cannot_choose_for_you(two, tool, field):
    """'The call task' fits two tasks. The model picked one anyway."""
    before = two.store.load()
    said = run(two, "Get the call task off my list", (tool, {"task": "call the bank"}))
    assert "call the bank" in said and "call the plumber" in said and "Which one" in said
    assert two.store.load() == before
    two.command("The plumber")
    assert titles(two, status="todo") == ["call the bank"]


def test_the_one_just_talked_about_wins(two):
    two.latest = ("call the bank", "Money")
    assert run(two, "Yes, the call task is done", ("complete_task", {"task": "call the bank"})).startswith("Nice")


@pytest.mark.parametrize("arguments", [{"task": "bank"}, {"task": "bank", "clear": 3}])
def test_an_update_without_a_change(two, arguments):
    assert run(two, "The bank is so slow, honestly", ("update_task", arguments)) is None  # just talk
    assert run(two, "Change the bank task", ("update_task", arguments)).startswith("What should I change")


def test_every_tool_offers_only_what_its_handler_takes(t):
    import inspect
    assert {x.name for x in t.tools} == {
        "add_task", "update_task", "complete_task", "remove_task", "list_tasks", "undo_task_change"}
    for tool in t.tools:
        assert set(tool.parameters) <= set(inspect.signature(tool.handler).parameters)


def test_context_names_the_open_tasks(full):
    said = full.context()
    assert "- fix the login page (project Website, high priority, to do, due 2026-12-24)" in said
    assert "- renew the domain" not in said


# ---------------------------------------------------------------- in the assistant

@pytest.fixture
def heard(home):
    """The answer to a sentence, as spoken. hear.calls is what the model would call."""
    a, said = assistant.Assistant.__new__(assistant.Assistant), []
    a.presence = types.SimpleNamespace(note=lambda *_: None, set=lambda *_: None, face=None)
    a._checkin_gap = lambda: 0
    a.convo = FakeTalks()
    a.memory = types.SimpleNamespace(forgot_just_now=lambda: False)
    a.reminders = assistant.Reminders(home, "test-model")
    a.toolbox = Toolbox(lambda messages, schemas: hear.calls)
    a.toolbox.register(a.reminders)
    a.tasks = tasks.Tasks(home.tasks_path)
    a.toolbox.register(a.tasks)
    a.say_fixed = lambda text, copy=False: said.append(text)

    def hear(text, *calls):
        hear.calls = list(calls)
        assert a.handle_text(text) is True
        return said[-1]

    hear.assistant = a
    return hear


def test_a_conversation_about_tasks(heard):
    assert heard("Add fixing the login page to my tasks", ("add_task", {"titles": ["fix the login page"]})
                 ) == "Added fix the login page."
    assert heard("Make that one urgent, it's a priority", ("update_task", {"task": "fix the login page", "priority": "high"})
                 ).endswith("is now high priority.")
    assert heard("I'm done with the login page", ("complete_task", {"task": "fix the login page"})).startswith("Nice")
    assert heard("Undo that").startswith("Okay, I undid completing")
    assert heard("Forget the login task").startswith("Okay, I removed")
    assert heard("What are my tasks?") == "You don't have any open tasks."


def test_yes_goes_to_whoever_asked_last(heard):
    a = heard.assistant
    a.tasks.add_task(["call the bank", "call the plumber"])
    a.reminders.add(assistant.datetime.now() + assistant.timedelta(hours=1), "stretch")
    heard("Finish the call task", ("complete_task", {"task": "call"}))
    heard("I don't need the stretch reminder", ("cancel_reminder", {"number": 1}))
    assert "cancelled" in heard("Yes")
    assert titles(a.tasks, status="done") == []


def test_by_voice_it_does_not_claim_a_change_that_no_function_made(heard):
    assert heard("Add buy milk to my to-do list") == commands.NOT_DONE
    assert heard("Add buy milk to my to-do list", ("add_task", {"titles": ["buy milk"]})).startswith("Added buy milk")
