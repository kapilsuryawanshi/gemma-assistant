"""The three things you could ask next, under an answer in the quick bar."""

import threading
import time
import types
from unittest.mock import MagicMock

import pytest

import assistant
import suggest as suggest_module
from ollama_client import Interrupted
from suggest import confirms, suggestions, tidy


def test_only_what_fits_and_is_yours_to_ask():
    assert tidy(["1. how much does it cost?", '"How much does it cost?"', "What is it?", "", "word " * 20,
                 "Would you like more details?", "Tell me more"], "what is it") == ["How much does it cost?", "Tell me more"]
    assert tidy(list("abcde")) == ["A", "B", "C"]
    assert tidy(None) == [] and tidy(["???"]) == []


@pytest.mark.parametrize("answer, done", [
    ("Okay, I'll remind you at 18:00 to call mum.", True), ("Nice, the slides are done.", True),
    ("Okay, which one do you mean?", False), ("Everest is 8,849 metres high.", False), ("Okay " + "so " * 40, False)])
def test_what_only_says_that_it_is_done(answer, done):
    assert confirms(answer) is done


def test_the_prompt_has_the_end_of_the_chat(monkeypatch):
    asked = []
    monkeypatch.setattr(suggest_module, "ollama_chat", lambda _m, messages, **_k: asked.append(messages) or {"messages": ["And now?"]})
    assert suggestions("m", "Why {that}?", "x" * 5000 + " the end", "Before") == ["And now?"]
    prompt = asked[0][0]["content"]
    assert "Why {that}?" in prompt and "Before" in prompt and "the end" in prompt and len(prompt) < 3500
    suggestions("m", "Write it", "Dear Tom", wrote=True)
    assert "change this text" in asked[1][0]["content"]


def test_it_is_not_asked_when_you_have_gone_on():
    with pytest.raises(Interrupted):  # (a call to Ollama would fail the test)
        suggestions("m", "q", "a", stop=lambda: True)


@pytest.fixture
def app(monkeypatch, suggest):
    monkeypatch.undo()  # (what conftest.py turned off)
    a = object.__new__(assistant.Assistant)
    a.args, a.running, a.jobs, a.presence = types.SimpleNamespace(model="m"), True, assistant.queue.Queue(), MagicMock()
    a.reading_ahead, a.suggest_lock, a.suggest_count, a.read_due = threading.Lock(), threading.Lock(), 0, False
    a.suggesting, a.talking, a.wake_listening = threading.Event(), threading.Event(), threading.Event()
    a.go, a.seen, a.suggest_on, a.saved = threading.Event(), [], True, {}
    a._save_setting = a.saved.__setitem__

    def model(_model, question, answer, earlier, stop, wrote):
        a.seen.append((question, earlier, wrote))
        while not a.go.is_set():
            if stop():
                raise Interrupted()
            time.sleep(0.005)
        return ["Next?"]
    monkeypatch.setattr(assistant, "suggestions", model)
    monkeypatch.setattr(assistant, "SUGGEST_AGAIN", 0.05)
    a.busy = threading.Event()
    yield a
    a.running = False


def wait(until):
    end = time.monotonic() + 3
    while not until() and time.monotonic() < end:
        time.sleep(0.005)
    return until()


def test_the_bar_gets_them_and_other_work_waits(app):
    app._suggest("Why?", "Because.", "What?")
    assert app.suggesting.is_set()  # at once, before the answer is marked as done
    app.go.set()
    assert wait(lambda: not app.suggesting.is_set())
    app.presence.face.bar_suggest.assert_called_once_with(["Next?"])
    assert app.seen == [("Why?", "What?", False)] and wait(lambda: app.read_due)


@pytest.mark.parametrize("what", ["talk", "send", "new"])
def test_going_on_stops_it(app, what):
    app._suggest("Why?", "Because.")
    assert wait(lambda: app.seen)
    if what == "talk":
        app.talking.set()
        time.sleep(0.05)
        app.busy.set()  # it's working on what you said
        app.talking.clear()
    elif what == "send":
        app.jobs.put(("ask", {}))
    else:
        app._no_suggestions()
    assert wait(lambda: app.read_due)
    assert not app.suggesting.is_set() and not app.presence.face.bar_suggest.called


def test_a_tap_to_stop_the_voice_does_not_cost_them(app):
    app._suggest("Why?", "Because.")
    assert wait(lambda: app.seen)
    app.talking.set()
    time.sleep(0.05)
    app.go.set()
    app.talking.clear()
    assert wait(lambda: app.presence.face.bar_suggest.called)


def test_a_newer_answer_takes_over(app):
    app._suggest("One?", "1.")
    assert wait(lambda: app.seen)
    app._suggest("Two?", "2.")
    assert wait(lambda: app.read_due) and app.suggesting.is_set()  # the first one's end doesn't clear it
    app.go.set()
    assert wait(lambda: not app.suggesting.is_set())
    app.presence.face.bar_suggest.assert_called_once()


@pytest.mark.parametrize("question, answer", [("Thanks!", "You're welcome."), ("Remind me at 6 to call", "Okay, I'll remind you at 18:00.")])
def test_nothing_to_go_on_with(app, question, answer):
    app._suggest(question, answer)
    assert not app.suggesting.is_set() and not app.seen


def test_an_error_is_only_noted(app, monkeypatch):
    monkeypatch.setattr(assistant, "suggestions", MagicMock(side_effect=RuntimeError("no model")))
    app._suggest("Why?", "Because.")
    assert wait(lambda: not app.suggesting.is_set())
    assert "no model" in app.presence.note.call_args[0][0] and not app.presence.face.bar_error.called


def test_the_question_of_the_ai_is_not_answered(monkeypatch):
    asked, long = [], "The slides are: " + "one title, " * 20 + "and that's it."
    monkeypatch.setattr(suggest_module, "ollama_chat", lambda _m, messages, **_k: asked.append(messages) or {"messages": ["Go on"]})
    assert suggestions("m", "Make slides", f"{long}\n\nWhich skill is it for? Is it for work?") == ["Go on"]
    assert "Which skill" not in asked[0][0]["content"] and "that's it." in asked[0][0]["content"]
    for waits in ("Shall I delete them?", "I found 2 notes. Shall I delete them?", "Please provide the details of the drive."):
        assert suggestions("m", "How long?", waits) == []
    assert len(asked) == 1


def test_the_tray_menu_turns_them_off_and_on(app):
    app._suggest("Why?", "Because.")
    assert wait(lambda: app.seen)
    app.toggle_suggestions()  # while they're being written
    assert wait(lambda: app.read_due) and not app.suggesting.is_set() and app.saved == {"suggest_prompts": False}
    app.presence.face.bar_suggest.assert_called_once_with([])  # the ones that were there go away
    app._suggest("Why?", "Because.")
    assert not app.suggesting.is_set() and len(app.seen) == 1
    app.toggle_suggestions()
    app.go.set()
    app._suggest("Why?", "Because.")
    assert app.saved == {"suggest_prompts": True} and wait(lambda: app.presence.face.bar_suggest.call_args[0] == (["Next?"],))
