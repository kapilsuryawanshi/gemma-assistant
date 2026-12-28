"""The context window: how much of the conversation goes along, answers that don't fit, and reading ahead."""
import json
import threading
import types

import pytest

import assistant
import ollama_client
from ollama_client import CutOff, stream_chat


def answers(monkeypatch, *chunks):
    """Ollama streams these."""
    class Response:
        status_code, text = 200, ""

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def iter_lines(self):
            return [json.dumps(c).encode() for c in chunks]
    monkeypatch.setattr(ollama_client.requests, "post", lambda *_, **__: Response())


def say(text):
    return {"message": {"content": text}}


@pytest.fixture(autouse=True)
def nothing_measured():
    ollama_client.chars_per_token.clear()
    ollama_client.last_answer.clear()


@pytest.fixture
def app(home):
    a = object.__new__(assistant.Assistant)
    a.hearing = None
    a.args = types.SimpleNamespace(model="m", stt="whisper", timings=False)
    a.home, a.name, a.wake, a.screen_on, a.told_room = home, "Jarvis", None, False, None
    a.notes, a.said, a.turns, a.answers = [], [], [], []
    a.presence = types.SimpleNamespace(face=None, note=lambda text, end="\n": a.notes.append(text), set=lambda *_: None,
                                       react=lambda *_: None)
    a.speaker = types.SimpleNamespace(cancelled=threading.Event(), reset=lambda: None, wait=lambda: None, say=a.said.append)
    a.convo = types.SimpleNamespace(messages=lambda: list(a.turns))
    a.models = types.SimpleNamespace(get=lambda _: None)
    a._bubble_begin = a._bubble_end = lambda: None
    a.busy, a.reading_ahead = threading.Event(), threading.Lock()
    a.system_prompt = lambda: "instructions"
    return a


def talk(n, length=380):
    """n messages of 100 tokens."""
    return [{"role": ("user", "assistant")[i % 2], "content": f"{i} ".ljust(length, "x")} for i in range(n)]


def test_a_reply_that_ran_out_of_room_raises(monkeypatch):
    answers(monkeypatch, say("Your sister"), {**say(""), "done": True, "done_reason": "length", "prompt_eval_count": 4090})
    got = []
    with pytest.raises(CutOff):
        for part in stream_chat("m", [{"role": "user", "content": "x"}]):
            got.append(part)
    assert "".join(got) == "Your sister"


def test_a_finished_reply_does_not(monkeypatch):
    answers(monkeypatch, say("Yes."), {**say(""), "done": True, "done_reason": "stop", "prompt_eval_count": 10})
    assert "".join(stream_chat("m", [{"role": "user", "content": "x" * 50}])) == "Yes."
    assert ollama_client.chars_per_token["m"] == 5


def test_half_a_sentence_is_not_said_and_you_are_told(app, monkeypatch):
    monkeypatch.setattr(assistant, "context_room", lambda _: 4096)

    def stream(*_, **__):
        yield "She lives in Pune. She works"
        raise CutOff("full")
    monkeypatch.setattr(assistant, "stream_chat", stream)
    assert app.speak_reply([]) == "She lives in Pune."  # what's remembered and copied
    assert app.said[0] == "She lives in Pune."
    assert "ran out of room" in app.said[1] and "pick 8k" in app.said[1]


def test_the_whole_conversation_goes_along_when_it_fits(app, monkeypatch):
    app.turns = talk(12)
    monkeypatch.setattr(assistant, "context_room", lambda _: 8192)
    assert app._history("x" * 3800) == app.turns
    monkeypatch.setattr(assistant, "context_room", lambda _: None)  # Ollama doesn't say
    assert app._history("x" * 38000) == app.turns


def test_the_oldest_messages_make_room_for_the_answer(app, monkeypatch):
    app.turns = talk(18)
    monkeypatch.setattr(assistant, "context_room", lambda _: 4096)
    kept = app._history("x" * 3800 * 2)  # 2,000 tokens
    assert kept == app.turns[12:] and kept[0]["role"] == "user"
    app._history("x" * 3800 * 2)
    assert len(app.notes) == 1  # said once


def test_the_last_exchange_always_stays(app, monkeypatch):
    app.turns = talk(12)
    monkeypatch.setattr(assistant, "context_room", lambda _: 2048)
    assert app._history("x" * 38000) == app.turns[-2:]


def read_ahead(app, monkeypatch, **how):
    read, done = [], threading.Event()
    monkeypatch.setattr(assistant, "read_ahead", lambda model, messages, _stop: (read.append(messages), done.set()))
    app._read_ahead(**how)
    done.wait(0.3 if app.busy.is_set() or app.args.stt == "ollama" else 3)
    return read


def test_what_is_read_ahead_is_what_the_answer_starts_with(app, monkeypatch):
    app.turns = talk(4)
    app.turn_message = lambda *_: {"role": "user", "content": "And now?"}
    read = read_ahead(app, monkeypatch)
    assert read[0][:-1] == app.messages_for("And now?", [])[:-1]


def test_nothing_is_read_ahead_when_the_model_is_needed_for_something_else(app, monkeypatch):
    app.busy.set()
    assert read_ahead(app, monkeypatch) == []
    app.busy.clear()
    app.args.stt = "ollama"
    assert read_ahead(app, monkeypatch) == []


@pytest.fixture
def bar_app(app, monkeypatch):
    """app with the quick bar open. app.room(**what the bar brings along) returns (left, room, tight)."""
    shown, there = [], threading.Event()
    app.presence.face = types.SimpleNamespace(bar_room=lambda *answer: (shown.append(answer), there.set()))
    app.text_system_prompt = lambda: "x" * 3800  # 1,000 tokens
    app.ask_history, app.room_asked = talk(4), 0
    monkeypatch.setattr(assistant, "context_room", lambda _: 8192)

    def room(**bar):
        there.clear()
        app.on_bar_room({"new": False, "spoken": [], "text": "", "pictures": 0, **bar})
        assert there.wait(3)
        return shown[-1]
    app.room = room
    return app


def test_the_bar_shows_what_the_next_request_leaves_free(bar_app):
    assert bar_app.room() == (8192 - 1400, 8192, False)
    assert bar_app.room(new=True)[0] == 8192 - 1000  # New: the conversation is gone
    assert bar_app.room(spoken=[("a" * 380, "b" * 380)])[0] == 8192 - 1600
    assert bar_app.room(text="t" * 3800)[0] == 8192 - 2400
    assert bar_app.room(pictures=1)[0] == 8192 - 1400 - assistant.PICTURE_ROOM


def test_the_bar_says_when_there_is_hardly_any_room(bar_app, monkeypatch):
    monkeypatch.setattr(assistant, "context_room", lambda _: 2048)
    left, room, tight = bar_app.room()
    assert tight and room == 2048 and left < 1400


def test_the_bar_shows_nothing_when_the_size_is_not_known(bar_app, monkeypatch):
    monkeypatch.setattr(assistant, "context_room", lambda _: None)
    assert bar_app.room() == (None, None, False)
