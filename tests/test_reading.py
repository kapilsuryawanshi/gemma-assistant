"""The quick bar's answers are read aloud while they're being written."""

import queue
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import assistant
from toolbox import Toolbox
from wording import ReadAloud


def read(*fragments):
    r = ReadAloud()
    return [s for f in fragments for s in r.feed(f)] + r.finish()


def test_sentences_come_as_soon_as_they_are_complete():
    r = ReadAloud()
    assert r.feed("Hi Sam. Thurs") == ["Hi Sam."]
    assert r.feed("day works") == []
    assert r.finish() == ["Thursday works"]


def test_headings_and_lists_are_read_without_their_marks():
    assert read("## Plan\n\n1. Do **this**\n- Then that. Done", ".\n") == ["Plan", "Do this", "Then that.", "Done."]


def test_code_blocks_are_not_read():
    text = "Try this:\n```python\nx = 1. \nprint(x)\n```\nIt prints one."
    assert read(text) == read(*text) == ["Try this:", "It prints one."]


@pytest.fixture
def app(monkeypatch):
    a = object.__new__(assistant.Assistant)
    a.log = log = []
    cancelled = threading.Event()
    a.speaker = SimpleNamespace(cancelled=cancelled, say=lambda s: log.append(("say", s)), interrupt=cancelled.set,
                                reset=cancelled.clear, wait=lambda: log.append("waited"))
    face = SimpleNamespace(bar_stream=lambda f: log.append(("write", f)), bar_done=lambda stopped: log.append("written"),
                           bar_speaking=lambda on: log.append(("speaking", on)), bar_error=lambda _m: log.append("error"),
                           bar_check_room=lambda: a.room_checks.append("waited" in log),
                           bar_status=lambda s: a.statuses.append(s), bubble_thinking=lambda: a.statuses.append("bubble"))
    a.presence = SimpleNamespace(face=face, set=lambda *_: None, note=lambda *_: None, react=lambda *_: None)
    a.convo, a._show_talks = MagicMock(messages=lambda **_: [], handled=False), lambda **_: None
    a.args, a.name = SimpleNamespace(model="m", ask_tokens=9999, checkin=30), "Jarvis"
    a.memory = SimpleNamespace(select_topics=lambda *_: [])
    a.toolbox = Toolbox(lambda messages, tools: [])
    a.ask_message, a.text_system_prompt = lambda *_: {"role": "user", "content": "q"}, lambda: "s"
    a._checkin_gap, a._save_setting = lambda: 60, lambda *kv: log.append(kv)
    a.ask_cancel, a.abort_followup = threading.Event(), threading.Event()
    a.bar_reads, a.copy_on = True, True
    a.copied, a.statuses, a.room_checks = [], [], []
    a.copy_reply = a.copied.append
    a.stream = ["Hi Sam. ", "Thursday works."]
    monkeypatch.setattr(assistant, "stream_chat", lambda *_a, **_k: iter(a.stream))
    monkeypatch.setattr(assistant, "strip_context_echo", lambda parts: parts)
    return a


def test_an_answer_is_read_while_it_is_written(app):
    app.handle_ask({"instruction": "q"})
    assert app.log == [("write", "Hi Sam. "), ("speaking", True), ("say", "Hi Sam."), ("write", "Thursday works."),
                       "written", ("say", "Thursday works."), "waited", ("speaking", False)]


def test_what_is_left_of_the_context_window_is_updated_before_it_is_read_out(app):
    app.handle_ask({"instruction": "q"})
    assert app.room_checks == [False] and len(app.convo.add.mock_calls) == 1


def test_the_answer_is_copied_ready_to_paste(app):
    app.handle_ask({"instruction": "q"})
    assert app.copied == ["Hi Sam. Thursday works."]


def test_turned_off_it_is_only_written(app):
    app.on_bar_reads(False)
    app.handle_ask({"instruction": "q"})
    assert app.log == [("read_quick_bar", False), ("write", "Hi Sam. "), ("write", "Thursday works."), "written"]


def test_stopping_the_voice_leaves_the_writing(app):
    def parts():
        yield "One. "
        app.stop_speaking()
        yield "Two. "
    app.stream = parts()
    app.handle_ask({"instruction": "q"})
    assert ("say", "One.") in app.log and ("say", "Two.") not in app.log and ("write", "Two. ") in app.log


def test_an_error_ends_the_reading(app):
    def parts():
        yield "One. "
        raise RuntimeError("Ollama went away")
    app.stream = parts()
    app.handle_ask({"instruction": "q"})
    assert app.log[-3:] == ["error", "waited", ("speaking", False)]


def test_answers_about_goals_are_read_too(app):
    app.toolbox.modules = [SimpleNamespace(command=lambda *_: "**G1** Delivery. Due in March.")]
    app.handle_ask({"instruction": "show my goals"})
    assert [e for e in app.log if e[0] == "say"] == [("say", "G1 Delivery."), ("say", "Due in March.")]


def test_the_model_thinks_first_when_you_ask_for_it(app, monkeypatch):
    asked = []
    monkeypatch.setattr(assistant, "stream_chat", lambda *_a, think, **_k: asked.append(think) or iter(["Yes."]))
    app.thinking = assistant.Thinking(False, app.log.append, lambda: True)
    app.toolbox.register(app.thinking)
    for text in ("Is it worth it?", "Think carefully: is it worth it?", "Turn thinking on", "Is it worth it?"):
        app.handle_ask({"instruction": text})
    assert asked == [False, True, True] and app.thinking.on
    assert app.statuses == ["Working on it\u2026", "Thinking\u2026", "Thinking\u2026"]


@pytest.mark.parametrize("think, shown", [(False, []), (True, ["bubble"])])
def test_the_bubble_says_thinking_only_when_the_model_thinks(app, think, shown):
    app._bubble_begin = app._bubble_end = lambda: None
    app.home = SimpleNamespace(user_name=lambda: "Kapil")
    app.stream = iter(())
    app.speak_reply([], think=think)
    assert app.statuses == shown


@pytest.fixture
def asks(app, monkeypatch):
    """The quick bar sends requests, and they're handled one after another, as in the app."""
    app.jobs, app.bg_cancel, app._no_suggestions, app.stop_speaking = queue.Queue(), threading.Event(), lambda: None, lambda: None
    app.stopped, app.presence.face.bar_done = [], lambda stopped: app.stopped.append(stopped)

    def stream(_model, _messages, cancel, **_):
        app.during()
        return iter([] if cancel.is_set() else ["Yes."])
    monkeypatch.setattr(assistant, "stream_chat", stream)
    app.during = lambda: None
    app.work = lambda: app.handle_ask(app.jobs.get_nowait()[1])
    return app


def test_what_you_stopped_stays_stopped_when_you_ask_something_else(asks):
    def stop_and_ask():
        asks.during = lambda: None
        asks.on_bar_cancel()
        asks.on_ask({"instruction": "second"})
    asks.during = stop_and_ask
    asks.on_ask({"instruction": "first"})
    asks.work()
    asks.work()
    assert asks.stopped == [True, False]


def test_a_request_that_still_waits_can_be_stopped(asks):
    asks.on_ask({"instruction": "first"})
    asks.on_bar_cancel()
    asks.work()
    assert asks.stopped == [True]


def test_a_function_call_is_stopped_the_same_way(app):
    app.by_itself, app.talking = False, threading.Event()
    assert app._stops() is app.speaker.cancelled
    seen = []
    app._handle_ask = lambda req: seen.append(app._stops() is app.ask_cancel is req_stop)
    req_stop = threading.Event()
    app.handle_ask({"instruction": "q", "stop": req_stop})
    assert seen == [True] and app._stops() is app.speaker.cancelled
    app.by_itself = True
    assert app._stops() is app.talking
