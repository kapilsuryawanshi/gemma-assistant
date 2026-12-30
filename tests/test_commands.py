"""What you ask for goes through the same steps by voice and in the quick bar (commands.py)."""

import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import assistant
import commands
import filing
import web
from commands import Done
from memory import Memory
from ollama_client import Interrupted
from reminders import Reminders
from tasks import Tasks
from toolbox import Toolbox


@pytest.fixture
def c(home):
    """Commands. c.calls is what the model calls, c.asked the messages it got."""
    a = object.__new__(assistant.Assistant)
    a.home, a.presence, a.background, a.convo, a.offered = home, MagicMock(), MagicMock(), MagicMock(), None
    a.memory, a.reminders, a.tasks = Memory(home, "m", a.presence, "Jarvis"), Reminders(home, "m"), Tasks(home.tasks_path)
    a.speaker, a.ask_cancel = SimpleNamespace(cancelled=threading.Event()), threading.Event()
    c = a.commands
    c.calls, c.asked = [], []

    def model(messages, tools):
        c.asked.append(messages)
        if isinstance(c.calls, Exception):
            raise c.calls
        return c.calls
    a.toolbox = Toolbox(model)
    a.toolbox.register(a.reminders)
    a.toolbox.register(a.tasks)
    return c


BOTH = pytest.mark.parametrize("typed", [False, True])


@BOTH
@pytest.mark.parametrize("text, said", [
    ("Remind me tomorrow at 9 to send the report", "Okay, I'll remind you"),
    ("What are my reminders?", "You don't have any reminders"), ("Remember that I like tea", "Got it, I'll remember that."),
    ("Forget about my trip to Japan", commands.NOT_FOUND), ("Remind me every day at 9 to stretch", commands.NO_ROUTINE),
    ("Mark the report as done", commands.NOT_DONE)])
def test_the_same_answer_by_voice_and_typed(c, typed, text, said):
    done = c.handle(text, typed)
    assert isinstance(done, Done) and done.said.startswith(said)


@BOTH
@pytest.mark.parametrize("text", ["I had a long day", "How do volcanoes work?"])
def test_conversation_is_left_to_the_model(c, typed, text):
    assert c.handle(text, typed) is None and not c.asked


@BOTH
def test_yes_to_an_offer_goes_to_the_model_with_the_offer(c, typed):
    c.app.offered = ("I need milk", "Shall I add it to your tasks?", commands.time.time())
    c.calls = [("add_task", {"titles": ["buy milk"]})]
    assert "buy milk" in c.handle("Yes, please", typed).said
    assert [m["content"] for m in c.asked[0][1:]] == ["I need milk", "Shall I add it to your tasks?", "Yes, please"]
    c.app.offered = ("I need tea", "Shall I add it to your tasks?", commands.time.time() - 600)
    assert c.handle("yes", typed) is None  # too late


def test_a_text_to_write_is_not_a_command_when_it_is_typed(c):
    text = "Write an email to Bob about the task list"
    assert c.handle(text, typed=True) is None and not c.asked
    c.handle(text)
    assert c.asked


@BOTH
def test_what_names_something_to_forget_is_private(c, typed):
    c.app.memory.remember("I like tea")
    c.app.choosing = MagicMock()
    done = c.handle("Forget about tea", typed)
    assert "forgotten" in done.said and done.private and not done.keep


@BOTH
def test_stop_is_passed_on_and_another_error_is_not(c, typed):
    c.calls = Interrupted()
    with pytest.raises(Interrupted):
        c.handle("Put tea on my task list", typed)
    c.calls = RuntimeError("no model")
    assert c.handle("Put tea on my task list", typed) == Done(commands.NOT_DONE, keep=False)


def test_what_comes_back_is_said_by_what_it_is():
    a = object.__new__(assistant.Assistant)
    a.said = []
    a.say_fixed, a._add = lambda text, copy: a.said.append(text), lambda *_, **__: a.said.append("kept")
    a._answer_from_files, a._answer_from_web = lambda found: a.said.append("file"), lambda text, found: a.said.append("web")
    for done in (Done("Okay."), Done("Sorry.", keep=False), filing.Found("q", "t", "a.txt"), web.Found("q", "t")):
        a._say_done("q", done)
    assert a.said == ["Okay.", "kept", "Sorry.", "file", "web"]


@BOTH
@pytest.mark.parametrize("text", ["Remind me what we decided on Monday", "Can you remind me who Tomas is?", "Remind me what I do every Monday"])
def test_remind_me_can_be_a_question(c, typed, text):
    c.calls = [("answer_now", {})]
    assert c.handle(text, typed) is None and c.asked and not c.app.reminders.pending()


@BOTH
def test_another_feature_can_answer_a_remind_me(c, typed):
    c.calls = [("list_tasks", {})]
    assert "tasks" in c.handle("Remind me what's on my task list", typed).said


@BOTH
def test_a_reminder_that_code_cannot_read_is_set_by_the_model(c, typed):
    c.calls = [("set_reminder", {"what": "call mum", "when": ""})]
    assert c.handle("Remind me to call mum", typed).said == "When should I remind you to call mum?"


@BOTH
def test_no_function_for_a_remind_me_is_not_taken_for_a_question(c, typed, monkeypatch):
    monkeypatch.setattr("reminders.ollama_json", lambda *_: {"when": "", "what": "x"})
    c.app.toolbox.called = "set_reminder"  # from the request before
    assert c.handle("Remind me about the parcel", typed) == Done(commands.NO_REMINDER, keep=False)
    assert c.handle("Remind me to call mum", typed).said == "When should I remind you to call mum?"
    assert c.handle("tomorrow at 9", typed).said.endswith("9:00 AM to call mum.")


@BOTH
def test_a_clear_reminder_needs_no_model(c, typed):
    c.handle("Remind me in 20 minutes to stretch", typed)
    assert not c.asked and c.app.reminders.pending()[0]["what"] == "stretch"


@BOTH
def test_the_question_goes_to_the_feature_that_knows(c, typed):
    c.app.toolbox.call_model = lambda messages, tools: [("answer_now" if messages[-1]["content"].startswith("Remind") else "list_tasks", {})]
    assert "tasks" in c.handle("Remind me what's on my task list", typed).said


@BOTH
def test_a_time_that_the_model_overlooked(c, typed, monkeypatch):
    later = commands.time.strftime("%Y", commands.time.localtime(commands.time.time() + 4e7)) + "-05-04 16:30"
    monkeypatch.setattr("reminders.ollama_json", lambda *_: {"when": later, "what": "the parcel"})
    assert "4:30 PM" in c.handle("Remind me about the parcel at half past 4", typed).said


@BOTH
def test_a_question_without_a_function_is_for_the_conversation(c, typed, monkeypatch):
    monkeypatch.setattr("reminders.ollama_json", lambda *_: {"when": "", "what": "x"})
    assert c.handle("Remind me again, what's the difference between REST and GraphQL?", typed) is None
