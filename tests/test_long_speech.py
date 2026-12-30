"""Recordings longer than speech-to-text takes at once: how they're split and put together again."""

import threading
import time

import numpy as np
import pytest

import audio
from longspeech import LONGEST, RATE, LongSpeech, pieces
from test_live_words import app, wait_for  # noqa: F401  (app is a fixture)


def speech(seconds, pauses=(), seed=0):
    """Noise as loud as a voice, silent for 0.4 s at each of the pauses."""
    a = np.random.default_rng(seed).normal(0, 4000, int(seconds * RATE)).clip(-30000, 30000).astype(np.int16)
    for p in pauses:
        a[int(p * RATE):int((p + 0.4) * RATE)] = 0
    return a


class Engine:
    """Says how long each piece was, and keeps track of what it was given."""

    def __init__(self):
        self.full, self.quick = [], []

    def __call__(self, samples, _model=None):
        self.full.append(len(samples))
        return f" full{len(samples)} "

    def live(self, samples, _model=None):
        self.quick.append(len(samples))
        return f"quick{len(samples)}"


def test_a_short_recording_stays_whole():
    a, engine = speech(28), Engine()
    assert [len(p) for p in pieces(a)] == [len(a)]
    assert LongSpeech(engine)(a) == f"full{len(a)}"


@pytest.mark.parametrize("seconds", [28.1, 45, 200, 1200])
def test_nothing_is_lost_and_no_piece_is_too_long(seconds):
    a = speech(seconds)
    parts = pieces(a)
    assert np.array_equal(np.concatenate(parts), a)
    assert all(len(p) <= LONGEST for p in parts) and all(len(p) >= RATE * 2 for p in parts)


def test_it_splits_in_the_pauses():
    first, second, _ = pieces(speech(60, pauses=(5, 20, 41)))
    assert 20 < len(first) / RATE < 20.4 and 41 < (len(first) + len(second)) / RATE < 41.4


def test_the_split_stays_the_same_while_it_grows():
    a = speech(90, pauses=(17, 39, 62))
    done = [len(p) for p in pieces(a)[:-1]]
    for seconds in range(29, 90, 7):
        so_far = [len(p) for p in pieces(a[:seconds * RATE])[:-1]]
        assert so_far and so_far == done[:len(so_far)]


def test_finished_pieces_are_written_out_once():
    a, engine = speech(70, pauses=(20, 42)), Engine()
    stt = LongSpeech(engine)
    for seconds in range(5, 71, 5):
        stt.live(a[:seconds * RATE])
    assert len(engine.full) == 2 and max(engine.quick) <= LONGEST
    text = stt(a)
    assert len(engine.full) == 3  # only the last piece was left to do
    assert text == " ".join(f"full{len(p)}" for p in pieces(a))


def test_another_recording_or_model_starts_over():
    engine = Engine()
    stt = LongSpeech(engine)
    stt(speech(40), "a"), stt(speech(40, seed=1), "a"), stt(speech(40), "b")
    assert len(engine.full) == 6


def test_silent_pieces_are_left_out():
    a, engine = speech(100), Engine()
    a[30 * RATE:] = 5
    LongSpeech(engine)(a)
    assert sum(engine.full) < 60 * RATE


@pytest.mark.parametrize("shown", [True, False])
def test_long_speech_is_written_out_while_you_talk(app, shown):  # noqa: F811
    engine = Engine()
    app.transcribe = LongSpeech(engine)
    if not shown:
        app.presence.face.bar_open.clear()
    frames = [speech(40).reshape(-1, 1)]
    app.show_words(frames)
    assert wait_for(lambda: engine.full)
    assert wait_for(lambda: bool(engine.quick) == shown)
    app.hearing = None


def test_a_hands_free_reply_goes_on_past_30_seconds():
    loud, quiet = np.full((480, 1), 8000, dtype=np.int16), np.zeros((480, 1), dtype=np.int16)
    blocks = iter([quiet] * 10 + [loud] * 3000 + [quiet] * 100)  # 90 seconds of talking
    assert len(audio.capture_speech(lambda _n: (next(blocks), False), 5, threading.Event())) > 90 * RATE


def test_holding_the_key_records_past_30_seconds(monkeypatch):
    mics, said = [], []

    class App:
        presence = type("P", (), {"mic_level": staticmethod(lambda _l: None)})
        on_talk_end = staticmethod(said.append)
        on_talk_start = staticmethod(lambda: None)

    monkeypatch.setattr(audio, "open_stream", lambda *_a, callback, **_k: mics.append(callback))
    monkeypatch.setattr(audio, "beep", lambda *_: None)
    ptt = audio.PushToTalk(App())
    ptt.ui_start()
    assert wait_for(lambda: mics)
    for _ in range(90):
        mics[0](np.ones((RATE, 1), dtype=np.int16), RATE, None, None)
    ptt.t_down = time.time() - 90
    ptt.ui_stop()
    assert wait_for(lambda: said) and len(said[0]) == 90 * RATE


def test_a_dropped_recording_is_not_transcribed(monkeypatch):
    mics, said, dropped = [], [], []

    class App:
        presence = type("P", (), {"mic_level": staticmethod(lambda _l: None)})
        on_talk_end = staticmethod(said.append)
        on_talk_start = staticmethod(lambda: None)
        on_talk_cancel = staticmethod(lambda: dropped.append(1))

    monkeypatch.setattr(audio, "open_stream", lambda *_a, callback, **_k: mics.append(callback))
    monkeypatch.setattr(audio, "beep", lambda *_: None)
    ptt = audio.PushToTalk(App())
    ptt.ui_start()
    assert wait_for(lambda: mics)
    ptt.t_down = time.time() - 5
    ptt.ui_stop(drop=True)
    assert wait_for(lambda: dropped) and not said


def test_long_speech_makes_room_in_the_context_window(app, monkeypatch):  # noqa: F811
    asked = []
    app._that_fits = lambda messages, _system, room: asked.append(room)
    app.convo = type("C", (), {"messages": lambda _s: []})()
    app._history("s"), app._history("s", "What's due today?"), app._history("s", "word " * 3000)
    assert asked[0] == asked[1] and asked[2] > asked[0] + 3000
