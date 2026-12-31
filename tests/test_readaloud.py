"""Reading selected text aloud: the key, what's said, and stopping. Copying the selection for real is in test_pasting.py (Windows)."""

import queue
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import assistant
import audio
import pasting
import readaloud
from readaloud import DoublePress, SelectionReader, sentences


# ================================================================ what's said

@pytest.mark.parametrize("text, said", [
    ("One here. Two here!\nThree", ["One here.", "Two here!", "Three"]),
    ("Overview\nThe service has two parts, which are deployed on their own in\neach region. Both are inter-\nnational.",
     ["Overview", "The service has two parts, which are deployed on their own in each region.", "Both are international."]),
    ("The service has two parts, which are deployed inter-\nnationally.", ["The service has two parts, which are deployed internationally."]),
    ("Steps:\n- first one\n- second one\n1. third", ["Steps:", "first one", "second one", "third"]),
    ("It was built in 1889.[12][a] See https://www.example.org/a/b?c=1, or not.", ["It was built in 1889.", "See example.org, or not."]),
    ("items[3] stays", ["items stays"]),
    (" \n--- \u2026\n", []),
])
def test_the_text_as_sentences(text, said):
    assert sentences(text) == said


def test_a_text_without_full_stops_comes_in_pieces_and_nothing_is_lost():
    text = " ".join(f"word{i}" for i in range(300))
    out = sentences(text)
    assert " ".join(out) == text and max(map(len, out)) <= readaloud.LONGEST
    assert "".join(sentences("x" * 1000)) == "x" * 1000


# ================================================================ the key

class Key:
    shift_r, shift, a = (SimpleNamespace(name=n) for n in ("shift_r", "shift", "a"))


@pytest.fixture
def press(monkeypatch):
    monkeypatch.setattr(readaloud, "keyboard", SimpleNamespace(Key=Key, Listener=MagicMock()))
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(readaloud, "time", SimpleNamespace(time=lambda: clock.now))
    said = []
    key = DoublePress("shift_r", lambda: said.append(1), on=lambda: said is not None)

    def press(*events):
        """("shift_r", held, pause after it) or the name of another key"""
        said.clear()
        clock.now += 10
        for e in events:
            if isinstance(e, str):
                key._on_press(getattr(Key, e))
                key._on_release(getattr(Key, e))
                continue
            held, pause, *between = e
            key._on_press(Key.shift_r)
            key._on_press(Key.shift_r)     # it repeats
            for other in between:
                key._on_press(getattr(Key, other))
            clock.now += held
            key._on_release(Key.shift_r)
            clock.now += pause
        return len(said)
    return press


def test_only_twice_quickly_counts(press):
    assert press((0.1, 0.1), (0.1, 0.1)) == 1
    assert press((0.1, 0.1)) == 0
    assert press((0.1, 1.0), (0.1, 0.1)) == 0
    assert press((0.5, 0.1), (0.1, 0.1)) == 0
    assert press((0.1, 0.1), (0.1, 0.1), (0.1, 0.1)) == 1
    assert press(*[(0.1, 0.1)] * 4) == 2


def test_typing_does_not_count(press):
    assert press((0.1, 0.1, "a"), (0.1, 0.1, "a")) == 0
    assert press((0.1, 0.05), "a", (0.1, 0.05)) == 0
    assert press("shift", "shift") == 0


# ================================================================ reading

class Voice:
    """A Speaker whose sentences play until they're let go."""
    say, interrupt, reset, wait = audio.Speaker.say, audio.Speaker.interrupt, audio.Speaker.reset, audio.Speaker.wait

    def __init__(self):
        self.q, self.round, self.cancelled, self.on_audio, self.played = queue.Queue(), 0, threading.Event(), None, []
        self.voice = SimpleNamespace(synthesize=lambda s: [SimpleNamespace(audio_int16_array=[0])])
        self.go = threading.Event()
        self.go.set()
        self.started = []
        threading.Thread(target=self.play, daemon=True).start()

    def play(self):
        while True:
            this_round, _, words = self.q.get()
            if this_round == self.round:
                self.started.append(words)
                while not self.go.wait(0.01) and this_round == self.round:
                    pass
                if this_round == self.round:
                    self.played.append(words)
            self.q.task_done()


def wait_for(check):
    end = time.time() + 3
    while time.time() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(readaloud, "keyboard", SimpleNamespace(Key=Key, Listener=MagicMock()))
    a = object.__new__(assistant.Assistant)
    a.selected, a.shown, a.notes, a.states = "One. Two. Three. Four. Five.", [], [], []
    monkeypatch.setattr(pasting, "selected", lambda: a.selected)
    a.running, a.speaker, a.jobs, a.last_activity = True, Voice(), queue.Queue(), 0
    a.hands_free, a.args = True, SimpleNamespace(model="m")
    a.talking, a.abort_followup, a.bg_cancel, a.busy = (threading.Event() for _ in range(4))
    a.home = SimpleNamespace(read_index=lambda: ((), ()), root="")
    a.convo, a.name, a.said = SimpleNamespace(turns=[]), "Gemma", []
    a.proactive = lambda kind, what: a.said.append(list(a.speaker.played))
    a._held_for_call = lambda *_: False
    a.shutdown = lambda: None
    a.presence = SimpleNamespace(face=SimpleNamespace(pill=lambda *s: a.shown.append(s), bar_open=threading.Event()), note=a.notes.append,
                                 set=lambda state, *_: a.states.append(state), refresh_menu=lambda: None)
    a.reader = SelectionReader(a)
    threading.Thread(target=a.run, daemon=True).start()
    yield a
    a.running = False
    a.speaker.go.set()


def press_twice(app):
    app.reader.presses.put(1)


def test_it_reads_all_of_it_and_tells_nobody(app):
    press_twice(app)
    assert wait_for(lambda: len(app.speaker.played) == 5 and app.reader.now is None and not app.busy.is_set())
    assert app.shown[0][0] == "reading" and app.shown[-1] == ("", "") and app.states[-1] == "idle"
    assert "listening" not in app.states and not any("Three" in n for n in app.notes)   # it doesn't wait for an answer to it


def test_twice_again_stops_it_and_the_next_text_is_read(app):
    app.speaker.go.clear()
    press_twice(app)
    assert wait_for(lambda: app.speaker.started == ["One."])
    press_twice(app)
    assert wait_for(lambda: not app.busy.is_set() and app.shown[-1] == ("", "")) and not app.speaker.played
    app.speaker.go.set()
    app.selected = "Another text."
    press_twice(app)
    assert wait_for(lambda: app.speaker.played == ["Another text."])


def test_a_tap_of_right_ctrl_stops_it_too(app):
    app.speaker.go.clear()
    press_twice(app)
    assert wait_for(lambda: app.speaker.started)
    app.stop_speaking()
    assert wait_for(lambda: app.reader.now is None and app.shown[-1] == ("", ""))
    app.speaker.go.set()
    time.sleep(0.1)
    assert not app.speaker.played


def test_a_reminder_comes_in_between_and_then_it_goes_on(app):
    app.speaker.go.clear()
    press_twice(app)
    assert wait_for(lambda: app.speaker.started)
    app.jobs.put(("proactive", "reminder", "tea"))
    app.speaker.go.set()
    assert wait_for(lambda: len(app.speaker.played) == 5 and not app.busy.is_set())
    assert app.speaker.played == ["One.", "Two.", "Three.", "Four.", "Five."] and 0 < len(app.said[0]) < 5


def test_stopped_before_it_began_it_says_nothing(app):
    app.running = False              # the main loop is at something else
    time.sleep(0.6)
    app.running = True
    app.reader.pressed()
    job = app.jobs.get_nowait()[1]
    app.stop_speaking()
    app.reader.read(job)
    assert not app.speaker.started and app.reader.now is None


@pytest.mark.parametrize("selected", [None, " --- "])
def test_without_words_you_are_told(app, selected):
    app.selected = selected
    press_twice(app)
    assert wait_for(lambda: app.shown) and app.shown[-1][0] == "told" and app.jobs.empty()


def test_not_while_you_talk(app):
    app.talking.set()
    app.reader.pressed()
    assert not app.shown and app.jobs.empty()


def test_turning_it_off_stops_it(app):
    app.home.change_settings = lambda **s: app.notes.append(s)
    app.speaker.go.clear()
    press_twice(app)
    assert wait_for(lambda: app.speaker.started)
    app.toggle_reader()
    assert not app.reader.on and app.reader.now is None and {"read_selected": False} in app.notes
    assert wait_for(lambda: not app.busy.is_set())
