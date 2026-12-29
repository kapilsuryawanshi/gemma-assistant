"""Seeing your own words while you talk: which recording is shown, and where (bubble or quick bar)."""

import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

import assistant
from audio import capture_speech
from longspeech import LongSpeech

SECOND = np.zeros((assistant.MIC_RATE, 1), dtype=np.int16)


class FakeFace:
    def __init__(self):
        self.calls, self.capture_hidden, self.bar_open = [], False, threading.Event()

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, *a, *k.values()))

    def said(self, name):
        return [c[1:] for c in self.calls if c[0] == name]


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(assistant, "LIVE_WORDS_EVERY", 0.01)
    monkeypatch.setattr(assistant, "beep", lambda *_: None)
    monkeypatch.setattr(assistant, "missed_tone", lambda: None)
    a = object.__new__(assistant.Assistant)
    a.running, a.bubble_on, a.screen_on, a.hearing = True, True, False, None
    a.args, a.name, a.wake = SimpleNamespace(model="m", stt="ollama"), "Jarvis", None
    a.presence = SimpleNamespace(face=FakeFace(), set=lambda *_: None, note=lambda *_: None, react=lambda *_: None)
    a.speaker = SimpleNamespace(interrupt=lambda: None, reset=lambda: None)
    a.stt_lock, a.talking = threading.Lock(), threading.Event()
    a.abort_followup, a.bg_cancel = threading.Event(), threading.Event()
    a.jobs = assistant.queue.Queue()
    a.ptt = SimpleNamespace(frames=[])
    a.transcribe = LongSpeech(lambda audio, _model: f"{len(audio) // assistant.MIC_RATE} seconds")
    yield a
    a.running = False


def wait_for(check):
    end = time.time() + 3
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def test_right_ctrl_shows_your_words_in_the_bubble(app):
    face = app.presence.face
    app.on_talk_start()
    assert face.said("bubble_heard") == [("",)]  # "Listening..."
    app.ptt.frames.append(SECOND)
    assert wait_for(lambda: ("1 seconds",) in face.said("bubble_heard"))
    app.ptt.frames.append(SECOND)
    assert wait_for(lambda: ("2 seconds",) in face.said("bubble_heard"))
    app.on_talk_end(np.concatenate(app.ptt.frames).flatten())
    app.ptt.frames.append(SECOND)
    time.sleep(0.1)
    assert ("3 seconds",) not in face.said("bubble_heard")  # done talking: no more live words
    assert app.jobs.get_nowait()[0] == "speech"


def test_with_the_bar_open_they_show_there(app):
    face = app.presence.face
    face.bar_open.set()
    app.on_wake([SECOND])
    assert wait_for(lambda: ("1 seconds",) in face.said("bar_partial"))
    assert not face.said("bubble_heard")


def test_a_reply_being_read_is_only_replaced_by_words(app):
    frames = []
    app.show_words(frames, at_once=False)
    time.sleep(0.05)
    assert not app.presence.face.said("bubble_heard")
    frames.append(SECOND)
    assert wait_for(lambda: app.presence.face.said("bubble_heard") == [("1 seconds",)])


def test_nothing_said_takes_them_away(app):
    app.on_wake([])
    app.on_wake_end(None)
    assert app.hearing is None
    assert app.presence.face.said("bubble_unheard")


@pytest.mark.parametrize("bubble_on, screen_on, hidden, shown", [
    (True, False, False, True), (False, False, False, False),
    (True, True, False, False),   # they'd be in the screenshot that goes along
    (True, True, True, True)])
def test_when_the_bubble_may_show_them(app, bubble_on, screen_on, hidden, shown):
    app.bubble_on, app.screen_on, app.presence.face.capture_hidden = bubble_on, screen_on, hidden
    app.show_words([])
    assert bool(app.presence.face.said("bubble_heard")) == shown


def test_the_final_words_are_shown_before_the_answer(app):
    app.address_names = lambda: ["jarvis"]
    app.handle_text = lambda text, screen: app.presence.face.calls.append(("answer", text))
    app.transcribe = lambda *_: "Jarvis, what's due today?"
    app.handle_speech(SECOND.flatten())
    assert app.presence.face.calls == [
        ("bubble_heard", "what's due today?", True), ("answer", "what's due today?"), ("bubble_settled",)]


def test_a_recording_can_be_read_while_it_grows():
    loud = np.full((480, 1), 8000, dtype=np.int16)
    quiet = np.zeros((480, 1), dtype=np.int16)
    blocks = iter([quiet] * 10 + [loud] * 20 + [quiet] * 200)
    frames = []
    audio = capture_speech(lambda _n: (next(blocks), False), 5, threading.Event(), frames=frames)
    assert len(audio) == sum(len(f) for f in frames)


def answer(app, said, *replies):
    app.address_names = lambda: ["jarvis"]
    app.transcribe = lambda *_: said
    app.handle_text = lambda *_: app.answers.extend(replies)
    app.handle_speech(SECOND.flatten())


def test_the_quick_bar_gets_your_last_question_and_its_answer(app):
    answer(app, "What's due today?", "Two tasks.", "The slides are first.")
    answer(app, "Thanks, that's great.", "Any time.")
    answer(app, "Open the chat.")  # no answer of its own
    assert app.presence.face.said("bar_voice") == [("What's due today?", "Two tasks. The slides are first.")]


def test_the_model_is_given_the_spoken_exchange_shown_in_the_bar(app, monkeypatch):
    app.ask_history = [{"role": "user", "content": "old"}]
    app._end_ask_conversation = lambda: app.ask_history.clear()
    seen = []
    app._command_in_bar = lambda _req: seen.extend(app.ask_history) or True
    app.handle_ask({"new": True, "instruction": "shorter", "spoken": [("Why?", "Because.")]})
    assert [(m["role"], m["content"]) for m in seen] == [("user", "Why?"), ("assistant", "Because.")]


def test_live_words_use_the_quicker_transcription(app):
    class Whisper:
        def __call__(self, *_):
            return "full"

        def live(self, *_):
            return "quick"
    app.transcribe = LongSpeech(Whisper())
    app.on_wake([SECOND])
    assert wait_for(lambda: ("quick",) in app.presence.face.said("bubble_heard"))
    app.address_names, app.handle_text = lambda: ["jarvis"], lambda *_: None
    app.handle_speech(SECOND.flatten())
    assert app.presence.face.said("bubble_heard")[-1] == ("full", True)


# ---------------------------------------------------------------- reading ahead doesn't hold up your words
@pytest.fixture
def reader(app, monkeypatch):
    """The app with a read_ahead that goes on until it's stopped. app.stopped: how each one ended."""
    app.args.stt, app.busy, app.wake_listening = "whisper", threading.Event(), threading.Event()
    app.suggesting = threading.Event()
    app.reading_ahead, app.read_due, app.read_bar = threading.Lock(), True, False
    app.system_prompt, app._history = lambda: "s", lambda _s: []
    app.stopped, app.on_card = [], False
    app.started = threading.Event()
    monkeypatch.setattr(assistant, "all_on_graphics_card", lambda _m: app.on_card)

    def read(_model, _messages, stop):
        app.started.set()
        app.stopped.append(wait_for_stop(stop))
        return not app.stopped[-1]
    monkeypatch.setattr(assistant, "read_ahead", read)
    return app


def wait_for_stop(stop):
    end = time.time() + 0.5
    while time.time() < end:
        if stop():
            return True
        time.sleep(0.01)
    return False


def test_your_words_go_before_reading_ahead(reader):
    assert reader._read_ahead_due()
    reader._read_ahead()
    assert reader.started.wait(3) and not reader.read_due
    reader.on_talk_start()
    assert wait_for(lambda: reader.stopped == [True])
    assert wait_for(lambda: reader.read_due) and not reader._read_ahead_due()  # not while you talk
    reader.on_talk_cancel()
    assert reader._read_ahead_due()  # it goes on now


@pytest.mark.parametrize("on_card, bubble", [(True, True), (False, False)])
def test_reading_ahead_goes_on_when_it_holds_nothing_up(reader, on_card, bubble):
    reader.on_card, reader.bubble_on = on_card, bubble
    reader.on_talk_start()
    assert wait_for(lambda: reader.stopped == [False])


def test_it_reads_ahead_again_when_the_quick_bar_opens_or_closes(reader):
    reader.read_due = False
    assert not reader._read_ahead_due()
    reader.presence.face.bar_open.set()
    assert reader._read_ahead_due()
    reader.busy.set()
    assert not reader._read_ahead_due()
