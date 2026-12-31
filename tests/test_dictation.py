"""Dictating into another app: the key, what may be pasted, and where it goes. The Windows part is in test_pasting.py."""

import queue
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

import assistant
import audio
import dictation
import pasting
from dictation import Dictation, TextCleaner, faithful, parts
from fakes import FakeTalks
from longspeech import LongSpeech
from skillbook import BOOK

SECOND = np.zeros((assistant.MIC_RATE, 1), dtype=np.int16)
HEARD = "Um, let's meet on Tuesday, no, Wednesday at three thirty."


def wait_for(check):
    end = time.time() + 3
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


# ================================================================ the text

@pytest.mark.parametrize("heard, clean", [
    (HEARD, "Let's meet on Wednesday at 3:30."),
    ("The budget is twenty five thousand dollars.", "The budget is $25,000."),
    ("We picked Mongo DB for the api gate way.", "We picked MongoDB for the API gateway."),
    ("What is the capital of Australia?", "What is the capital of Australia?"),
])
def test_corrections_are_fine(heard, clean):
    assert faithful(heard, clean)


@pytest.mark.parametrize("heard, clean", [
    ("What is the capital of Australia?", "The capital city of Australia is called Canberra, which lies between Sydney and Melbourne."),
    ("Write a short poem about the cloud.", "Soft servers hum beneath a silver sky, while data drifts like feathers passing by."),
    ("Can you check when the audit is?", "Can you check when the audit is? It is on March 14."),
    ("I looked at the plan and I think that we need two more weeks because the vendor is late and Tom is ill.", "Two weeks more."),
    ("Something was said here.", ""),
])
def test_an_answer_or_a_summary_is_not_what_you_said(heard, clean):
    assert not faithful(heard, clean)


@pytest.fixture
def model(monkeypatch):
    m = SimpleNamespace(asked=[], says=lambda messages: "")

    def chat(_model, messages, **_):
        m.asked.append(messages)
        return m.says(messages)
    monkeypatch.setattr(dictation, "ollama_chat", chat)
    monkeypatch.setattr(dictation, "read_ahead", lambda *_: True)
    return m


def test_the_model_cleans_it_up(model):
    model.says = lambda _: '"Let\'s meet on **Wednesday** at 3:30."'
    assert TextCleaner(lambda: "m").clean(HEARD) == "Let's meet on Wednesday at 3:30."
    assert HEARD in model.asked[0][1]["content"]


def test_you_get_what_was_heard_when_the_model_fails_or_answers(model):
    notes = []
    cleaner = TextCleaner(lambda: "m", notes.append)

    def fails(_):
        raise RuntimeError("no Ollama")
    model.says = fails
    assert cleaner.clean(HEARD) == HEARD
    model.says = lambda _: "Sure! I have scheduled your appointment and invited everybody in your department to join."
    assert cleaner.clean(HEARD) == HEARD
    assert len(notes) == 2 and not any("Wednesday" in n for n in notes)


def test_a_few_words_do_not_wait_for_the_model(model):
    assert TextCleaner(lambda: "m").clean("Sounds good. ") == "Sounds good." and not model.asked


def test_a_long_text_goes_in_parts_and_nothing_is_lost(model):
    text = " ".join(f"This is sentence number {i} of a long story." for i in range(100))
    assert " ".join(parts(text)) == text and all(len(p) <= dictation.PART for p in parts(text))
    model.says = lambda messages: messages[1]["content"].split("<dictated>\n")[1].split("\n</dictated>")[0]
    assert TextCleaner(lambda: "m").clean(text).replace("\n\n", " ") == text and len(model.asked) == len(parts(text)) > 1


def test_what_you_want_different_goes_along(model, tmp_path, monkeypatch):
    monkeypatch.setattr(BOOK, "yours", tmp_path)
    BOOK.save_wishes("dictation", ["Use British spelling."])
    model.says = lambda _: HEARD
    TextCleaner(lambda: "m").clean(HEARD)
    assert "Use British spelling." in model.asked[0][0]["content"] and "{" not in model.asked[0][0]["content"]


# ================================================================ the key

class Key:
    """As pynput has them: one object for each."""
    ctrl_l, ctrl_r, alt_gr, f = (SimpleNamespace(name=n) for n in ("ctrl_l", "ctrl_r", "alt_gr", "f"))
    alt_r = alt_gr


@pytest.fixture
def app(monkeypatch, model):
    monkeypatch.setattr(assistant, "LIVE_WORDS_EVERY", 0.01)
    for module in (assistant, audio, dictation):
        monkeypatch.setattr(module, "beep", lambda *_: None)
    monkeypatch.setattr(dictation, "missed_tone", lambda: None)
    monkeypatch.setattr(audio, "keyboard", SimpleNamespace(Key=Key, Listener=MagicMock()))
    monkeypatch.setattr(audio, "open_stream", lambda *_, **__: SimpleNamespace())
    monkeypatch.setattr(audio, "close_stream", lambda *_, **__: None)
    a = object.__new__(assistant.Assistant)
    a.pasted, a.shown, a.front, a.states = [], [], 7, []
    monkeypatch.setattr(pasting, "front", lambda: a.front)
    monkeypatch.setattr(pasting, "no_menu", lambda: a.pasted.append("no menu"))
    monkeypatch.setattr(pasting, "paste", lambda text, window: a.pasted.append((text, window)) or a.front == window)
    a.running, a.bubble_on, a.screen_on, a.hearing, a.wake, a.read_due = True, False, False, None, None, False
    a.args, a.name = SimpleNamespace(model="m", stt="whisper"), "Jarvis"
    face = SimpleNamespace(pill=lambda *said: a.shown.append(said), bar_open=threading.Event(), bubble_open=threading.Event(), bar_ready=threading.Event())
    a.presence = SimpleNamespace(face=face, set=lambda state, *_: a.states.append(state), note=lambda *_: None, react=lambda *_: None, refresh_menu=lambda: None)
    a.convo, a.speaker = FakeTalks(), SimpleNamespace(interrupt=lambda: None, reset=lambda: None)
    a.stt_lock, a.jobs, a.last_activity = threading.Lock(), queue.Queue(), 0
    a.talking, a.abort_followup, a.bg_cancel, a.busy, a.wake_listening = (threading.Event() for _ in range(5))
    a.transcribe = LongSpeech(lambda _audio, _model: HEARD)
    model.says = lambda _: "Let's meet on Wednesday at 3:30."
    a.dictation = Dictation(a)
    yield a
    a.running = False


def hold(app, then=lambda: None):
    key = app.dictation.key
    key._on_press(Key.ctrl_l)      # AltGr
    key._on_press(Key.alt_gr)
    assert wait_for(app.talking.is_set)
    key.frames.append(SECOND)
    key._on_press(Key.ctrl_l)      # it repeats while it's held
    key._on_press(SimpleNamespace(vk=audio.NOT_A_KEY))
    then()
    key._on_release(Key.alt_gr)


def test_hold_talk_let_go_and_it_is_pasted(app):
    def while_held():
        assert app._in_use() and app._into_app()
        assert wait_for(lambda: ("words", HEARD) in app.shown)
    hold(app, while_held)
    assert wait_for(lambda: len(app.pasted) == 2 and not app.dictation.busy)
    assert app.pasted == ["no menu", ("Let's meet on Wednesday at 3:30. ", 7)]
    assert wait_for(lambda: app.shown[-1] == ("", ""))
    assert app.shown[0] == ("listening", "") and ("writing", "") in app.shown
    assert app.jobs.empty() and not app.talking.is_set() and app.hearing is None   # the assistant doesn't answer it
    assert wait_for(lambda: app.states[-1] == "idle") and app.read_due


def test_the_assistant_is_busy_until_it_is_pasted(app, model):
    go_on = threading.Event()
    model.says = lambda _: go_on.wait(3) and HEARD
    hold(app)
    assert wait_for(lambda: model.asked) and app._in_use() and not app.talking.is_set()
    go_on.set()
    assert wait_for(lambda: not app._in_use())


def test_when_you_went_to_another_window_you_are_told_where_it_is(app, monkeypatch):
    monkeypatch.setattr(pasting, "paste", lambda *_: False)
    hold(app)
    assert wait_for(lambda: app.shown[-1][0] == "told") and "Ctrl+V" in app.shown[-1][1]


def test_a_shortcut_with_the_key_is_not_a_dictation(app):
    hold(app, lambda: app.dictation.key._on_press(Key.f))
    assert wait_for(lambda: not app.talking.is_set())
    time.sleep(0.05)
    assert app.pasted == ["no menu"] and app.shown[-1] == ("", "") and not app.dictation.busy


def test_a_tap_does_nothing(app):
    app.dictation.key._on_press(Key.alt_gr)
    app.dictation.key._on_release(Key.alt_gr)
    time.sleep(audio.MIN_HOLD + 0.1)
    assert not app.pasted and not app.shown and not app.talking.is_set()


def test_turned_off_the_microphone_stays_closed(app, monkeypatch):
    opened = []
    monkeypatch.setattr(audio, "open_stream", lambda *_, **__: opened.append(1))
    app.dictation.on = False
    app.dictation.key._on_press(Key.alt_gr)
    app.dictation.key._on_release(Key.alt_gr)
    time.sleep(0.05)
    assert not opened


def test_without_words_nothing_is_pasted(app):
    app.transcribe = LongSpeech(lambda *_: " . ")
    hold(app)
    assert wait_for(lambda: app.shown[-1][0] == "told") and app.pasted == ["no menu"]


def test_a_problem_does_not_stop_the_next_one(app, monkeypatch):
    def broken(*_):
        raise OSError("another app keeps the clipboard to itself")
    good = pasting.paste
    monkeypatch.setattr(pasting, "paste", broken)
    hold(app)
    assert wait_for(lambda: app.shown[-1][0] == "told") and app.dictation.last
    monkeypatch.setattr(pasting, "paste", good)
    hold(app)
    assert wait_for(lambda: app.pasted and app.pasted[-1] == ("Let's meet on Wednesday at 3:30. ", 7))


def test_right_ctrl_still_belongs_to_the_assistant(app):
    app.talking.set()
    app.hearing = []
    assert not app._into_app() and not app.dictation.busy


def test_only_a_free_key_can_be_picked(monkeypatch):
    monkeypatch.setattr(assistant, "keyboard", SimpleNamespace(Key=Key))
    assert assistant.dictate_key("<alt_r>") == "alt_r" and assistant.dictate_key("none") == "none"
    for wrong in ("ctrl_r", "nonsense"):
        with pytest.raises(assistant.argparse.ArgumentTypeError):
            assistant.dictate_key(wrong)
