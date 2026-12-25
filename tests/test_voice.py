"""Stopping the voice from another thread: muting mid-sentence used to hang and crash the assistant,
because two threads closed the same sound stream (see streams.py)."""

import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

import audio


class FakeOut:
    """A sound stream that plays in real time (sped up) and notes who touches it."""
    log = []
    fail = 0

    def __init__(self, **_options):
        if FakeOut.fail:
            FakeOut.fail -= 1
            raise RuntimeError("no device")

    def __getattr__(self, name):
        def touch(*args):
            FakeOut.log.append((name, threading.current_thread(), args))
            if name == "write":
                time.sleep(0.005)
        return touch


@pytest.fixture
def speaker(monkeypatch):
    FakeOut.log, FakeOut.fail = [], 0
    # no play() or stop() in here: they aren't safe with more than one thread
    monkeypatch.setattr(audio, "sd", SimpleNamespace(OutputStream=FakeOut))
    voice = SimpleNamespace(config=SimpleNamespace(sample_rate=1000), synthesize=lambda _s: [
        SimpleNamespace(audio_int16_array=np.zeros(1000, np.int16))])
    monkeypatch.setattr(audio, "PiperVoice", SimpleNamespace(load=lambda *_a, **_k: voice))
    s = audio.Speaker("voice.onnx")
    s.heard = []
    s.on_speech = lambda words, _seconds: s.heard.append(words)
    return s


def names():
    return [name for name, *_ in FakeOut.log]


def started(speaker, count=1):
    end = time.time() + 3
    while names().count("write") < count and time.time() < end:
        time.sleep(0.001)


def test_only_the_playing_thread_touches_the_sound_stream(speaker):
    speaker.say("One. Two.")
    started(speaker)
    speaker.interrupt()
    speaker.wait()
    assert threading.current_thread() not in {who for _, who, _ in FakeOut.log}
    assert names()[-2:] == ["abort", "close"] and names().count("close") == 1
    assert names().count("write") < 20 and speaker.heard == ["One."]


def test_a_sentence_plays_to_its_end(speaker):
    speaker.say("One.")
    speaker.wait()
    assert sum(len(args[0]) for name, _, args in FakeOut.log if name == "write") == 1000
    assert names()[-2:] == ["stop", "close"]


def test_speaking_again_at_once_does_not_revive_the_old_sentence(speaker):
    speaker.say("Old. Older.")
    started(speaker)
    speaker.interrupt()
    speaker.reset()
    speaker.say("New.")
    speaker.wait()
    assert speaker.heard == ["Old.", "New."] and names().count("abort") == 1


def test_a_missing_sound_device_does_not_silence_it_for_good(speaker, capsys):
    FakeOut.fail = 1
    speaker.say("One. Two.")
    speaker.wait()
    assert names().count("close") == 1 and "no device" in capsys.readouterr().out
