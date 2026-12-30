"""The wake word is off until it's ticked in the tray menu, and the choice is remembered."""

import queue
import threading
from types import SimpleNamespace

import pytest

import assistant
import wakeword


@pytest.fixture
def app(monkeypatch):
    a = object.__new__(assistant.Assistant)
    a.saved, a.notes, a.wake, a.wake_on = {}, [], None, False
    a.args = SimpleNamespace(wake="hey_jarvis", wake_threshold=0.5, mic=None, wake_debug=False)
    a.presence = SimpleNamespace(note=a.notes.append, refresh_menu=lambda: None)
    a.home = SimpleNamespace(load_settings=lambda: dict(a.saved), change_settings=lambda **values: a.saved.update(values))
    monkeypatch.setattr(assistant, "beep", lambda *_: None)
    monkeypatch.setattr(assistant, "WakeWord", lambda *_, enabled, **__: SimpleNamespace(
        enabled=enabled, phrase="Hey Jarvis", model_path="hey_jarvis.onnx"))
    return a


def test_it_starts_off_and_says_how_to_turn_it_on(app):
    app._start_wake_word()
    assert not app.wake.enabled and "tray menu" in app.notes[-1]


def test_the_tray_choice_is_remembered(app):
    app._start_wake_word()
    app.toggle_wake()
    assert app.wake.enabled and app.saved == {"wake_word": True}
    app.toggle_wake()
    assert not app.wake.enabled and app.saved == {"wake_word": False}


@pytest.mark.parametrize("saved, debug, on", [({}, False, False), ({"wake_word": True}, False, True), ({}, True, True)])
def test_what_is_on_when_it_starts(monkeypatch, tmp_path, saved, debug, on):
    class Stop(Exception):
        pass

    def stop(*_):
        raise Stop
    home = SimpleNamespace(load_settings=lambda: saved, user_name=lambda: "Kapil")
    monkeypatch.setattr(assistant, "Home", lambda *_: home)
    monkeypatch.setattr(assistant.Assistant, "_resolve_name", lambda *_: "Jarvis")
    monkeypatch.setattr(assistant, "starting_model", stop)  # the settings have been read by then
    a = object.__new__(assistant.Assistant)
    with pytest.raises(Stop):
        a.__init__(SimpleNamespace(home=str(tmp_path), name=None, screen=False, wake_debug=debug, model="m"))
    assert a.wake_on is on and a.hands_free is False


@pytest.mark.parametrize("enabled", [False, True])
def test_the_mic_opens_only_when_it_is_on(monkeypatch, enabled):
    opened, tried = [], threading.Event()
    app = SimpleNamespace(running=True, busy=threading.Event(), talking=threading.Event(), jobs=queue.Queue(),
                          presence=SimpleNamespace(note=lambda *_: None))

    def open_stream(*_, **__):
        opened.append(1)
        tried.set()
        raise OSError("no mic here")
    monkeypatch.setattr(wakeword, "open_stream", open_stream)
    w = object.__new__(wakeword.WakeWord)
    w.app, w.enabled, w.mic, w.debug = app, enabled, None, False
    thread = threading.Thread(target=w._loop)
    thread.start()
    tried.wait(3 if enabled else 0.3)
    app.running = False
    thread.join(3)
    assert bool(opened) is enabled
