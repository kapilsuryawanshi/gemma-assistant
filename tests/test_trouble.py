"""When Ollama or the microphone doesn't work, it says so."""
import queue
import threading
import types
from unittest.mock import MagicMock

import numpy as np
import pytest
import requests

import assistant
import audio
from ollama_client import what_went_wrong


@pytest.mark.parametrize("error, words", [
    (requests.ConnectionError("refused"), "can't reach Ollama"), (requests.ReadTimeout("slow"), "too long"),
    (requests.exceptions.ChunkedEncodingError("gone"), "lost the connection"),
    (RuntimeError("Ollama error 404: model 'm' not found"), "doesn't have the model m"), (ValueError("x"), "console window")])
def test_what_is_said(error, words):
    assert words in what_went_wrong(error, "m")


@pytest.fixture
def app(monkeypatch):
    a = object.__new__(assistant.Assistant)
    a.args, a.name, a.home = types.SimpleNamespace(model="m", timings=False, stt="whisper"), "Jarvis", MagicMock()
    a.home.user_name.return_value = "Kapil"
    a.said, a.jobs, a.talking, a.answers = [], queue.Queue(), threading.Event(), []
    a.presence = MagicMock(face=None)
    a.speaker = types.SimpleNamespace(cancelled=threading.Event(), reset=lambda: None, wait=lambda: None, say=a.said.append)
    a.bubble_on = False

    def down(*_a, **_k):
        raise requests.ConnectionError("refused")
        yield
    monkeypatch.setattr(assistant, "stream_chat", down)
    return a


def test_a_question_without_ollama(app):
    assert app.speak_reply([], copy=True) == ""
    assert app.said == ["I can't reach Ollama, so I can't answer. Please check that it's running."]


def test_its_own_check_ins_stay_silent(app):
    assert app.speak_reply([]) == "" and not app.said


def test_a_stopped_answer_has_nothing_to_report(app):
    app.speaker.cancelled.set()
    app.speak_reply([], copy=True)
    assert not app.said


def test_words_that_could_not_be_transcribed(app, monkeypatch):
    app.stt_lock = threading.Lock()
    app.transcribe = lambda *_: 1 / 0
    assert app.handle_speech(np.zeros(16000)) is False and "into text" in app.said[0]


def test_no_microphone_for_a_reply_is_said_once(app):
    app.on_followup_failed("x")
    app.on_followup_failed("x")
    assert app.jobs.get_nowait() == ("trouble", assistant.NO_MIC) and app.jobs.empty()


def test_a_reply_that_cannot_be_heard(monkeypatch):
    errors = []
    monkeypatch.setattr(audio, "open_stream", lambda *_a, **_k: 1 / 0)
    assert audio.listen_for_followup(1, threading.Event(), chime=False, on_error=errors.append) is None and errors


@pytest.mark.parametrize("held, told", [(1.0, True), (0.1, False)])
def test_holding_right_ctrl_without_a_microphone(monkeypatch, held, told):
    monkeypatch.setattr(audio, "open_stream", lambda *_a, **_k: 1 / 0)
    app, done = MagicMock(), threading.Event()
    app.on_mic_failed.side_effect = app.stop_speaking.side_effect = lambda *_: done.set()
    ptt = audio.PushToTalk(app)
    ptt.events.put("down")
    ptt.events.put(("up", held, False))
    assert done.wait(3) and app.on_mic_failed.called == told and not app.on_talk_end.called
