"""Hands-free mode: the mic opens by itself after the assistant speaks, only when it's turned on."""

import queue
import threading
from types import SimpleNamespace

import pytest

import assistant


@pytest.fixture
def app(monkeypatch):
    a = object.__new__(assistant.Assistant)
    a.running, a.hands_free, a.hearing = True, False, None
    a.jobs, a.talking, a.abort_followup, a.bg_cancel = queue.Queue(), *(threading.Event() for _ in range(3))
    a.args = SimpleNamespace(mic=None, no_ready_beep=True)
    a.states, a.saved, a.handled, a.replies, a.listened = [], {}, [], [], []
    a.presence = SimpleNamespace(set=lambda state, *_: a.states.append(state), note=lambda *_: None,
                                 refresh_menu=lambda: None, mic_level=None)
    a.home = SimpleNamespace(load_settings=lambda: dict(a.saved), change_settings=lambda **values: a.saved.update(values))
    a.show_words = lambda *_, **__: None
    a.handle_speech = lambda audio: a.handled.append(audio) or True

    def listen(*_, **__):
        a.listened.append(1)
        return a.replies.pop(0) if a.replies else None
    monkeypatch.setattr(assistant, "listen_for_followup", listen)
    return a


def test_off_the_mic_stays_closed_after_it_speaks(app):
    app.replies = ["a reply"]
    app._hands_free_replies(True)
    assert not app.listened and not app.handled and app.states == ["idle"]


def test_on_it_listens_after_each_answer_until_you_say_nothing(app):
    app.toggle_hands_free()
    app.replies = ["one", "two"]
    app._hands_free_replies(True)
    assert app.handled == ["one", "two"] and len(app.listened) == 3 and app.states[-1] == "idle"


def test_on_it_does_not_listen_when_nothing_was_said(app):
    app.toggle_hands_free()
    app._hands_free_replies(False)
    assert not app.listened


def test_the_choice_is_remembered_and_turning_it_off_closes_the_mic(app):
    app.toggle_hands_free()
    assert app.saved == {"hands_free": True} and not app.abort_followup.is_set()
    app.toggle_hands_free()
    assert app.saved == {"hands_free": False} and app.abort_followup.is_set()
