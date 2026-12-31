"""What it does while you don't need it (background.py)."""

import queue
import threading
import time
import types
from unittest.mock import MagicMock

import pytest

import assistant
import background
from ollama_client import Interrupted


@pytest.fixture
def loop(home, monkeypatch):
    """An assistant that only has the background thread, which loop.start() starts."""
    a = object.__new__(assistant.Assistant)
    a.home, a.presence, a.args = home, MagicMock(), types.SimpleNamespace(model="m", quiet="", no_proactive=False, no_learn=False)
    a.background, a.running, a.bg_idle, a.bg_cancel = queue.Queue(), True, threading.Event(), threading.Event()
    a._read_ahead_due = lambda: False
    a.emails = a.sorter = a.checkins = a.finished = a.goals = a.focus = None
    a._quiet_for_background, a._catch_up = lambda: True, lambda: None
    a.memory, a.convo = MagicMock(), MagicMock()
    a.convo.needs_compaction.return_value, a.convo.left_to_learn.return_value = False, []
    a.memory.learn_from.return_value = []
    monkeypatch.setattr(background, "LEARN_AGAIN", 0)
    a.worker = background.Background(a)
    a.worker.tidy_at = time.time() + 9e9
    for look in a.worker.looks:
        look.at = 0.0

    def start():
        a.thread = threading.Thread(target=a.worker.loop, daemon=True)
        a.thread.start()

    def until(true):
        end = time.time() + 10
        while not true() and time.time() < end:
            time.sleep(0.02)
        assert true()
    a.start, a.until = start, until
    yield a
    a.goals = a.emails = None
    a.memory.learn_from.side_effect = None


def test_a_file_error_does_not_end_the_background_thread(loop):
    loop.goals = MagicMock()
    loop.goals.settled.side_effect = PermissionError(13, "goals.md is locked")
    loop.start()
    loop.until(lambda: loop.goals.settled.called)
    loop.background.put(("learn", "I moved to Pune", "Noted."))
    loop.until(lambda: loop.memory.learn_from.called)
    assert loop.thread.is_alive()
    assert "[goals] PermissionError" in str(loop.presence.note.call_args_list)


def test_everything_that_was_said_is_learned(loop):
    for n in range(10):
        loop.background.put(("learn", f"fact {n}", "ok"))
    quiet = []
    loop._quiet_for_background = lambda: loop.background.empty() and bool(quiet or not quiet.append(1))
    loop.start()
    learned = lambda: [u for c in loop.memory.learn_from.call_args_list for u, _ in c.args[0]]  # noqa: E731
    loop.until(lambda: len(learned()) == 10)
    assert learned() == [f"fact {n}" for n in range(10)]
    assert all(len(c.args[0]) <= background.LEARN_AT_ONCE for c in loop.memory.learn_from.call_args_list)


def test_what_could_not_be_learned_is_tried_again(loop):
    loop.memory.learn_from.side_effect = [None, None, ["lives in Pune"]]
    loop.start()
    loop.background.put(("learn", "I moved to Pune", "Noted."))
    loop.until(lambda: loop.memory.learn_from.call_count == 3)
    assert {str(c.args[0]) for c in loop.memory.learn_from.call_args_list} == {"[('I moved to Pune', 'Noted.')]"}


def test_what_you_interrupted_is_looked_at_again_at_once(loop):
    loop.checkins = MagicMock()
    loop.checkins.scan.side_effect = [Interrupted(), []]
    for _ in range(2):
        loop.worker.turn()
    assert loop.checkins.scan.call_count == 2


def test_what_failed_waits_before_it_is_tried_again(loop):
    loop.checkins = MagicMock()
    loop.checkins.scan.side_effect = ValueError("no sense")
    for _ in range(2):
        loop.worker.turn()
    assert loop.checkins.scan.call_count == 1
    assert loop.bg_idle.is_set()


def test_nothing_starts_until_it_is_quiet(loop):
    loop.goals, quiet = MagicMock(), [False]
    loop._quiet_for_background = lambda: quiet[0]
    loop.worker.turn()
    assert not loop.goals.sort_lines.called and not loop.memory.learn_from.called
    quiet[0] = True
    loop.worker.turn()
    assert loop.goals.sort_lines.called


def test_what_you_said_goes_first(loop):
    loop.goals, order = MagicMock(), []
    loop.memory.learn_from.side_effect = lambda *_: order.append("learn") or []
    loop.goals.sort_lines.side_effect = lambda *_: order.append("goals")
    for n in range(background.LEARN_AT_ONCE + 1):
        loop.worker.pending.append((f"fact {n}", "ok", "talk"))
    loop.worker.turn()
    assert order == ["learn"]
    loop.worker.turn()
    assert order == ["learn", "learn", "goals"]


def test_quitting_learns_what_was_said_and_leaves_the_rest(loop):
    loop.goals, loop.running = MagicMock(), False
    loop._quiet_for_background = lambda: False
    loop.background.put(("learn", "I moved to Pune", "Noted."))
    loop.worker.turn()
    assert loop.memory.learn_from.call_args.args == ([("I moved to Pune", "Noted.")], None, "")  # nothing may stop it
    assert loop.bg_idle.is_set() and not loop.goals.sort_lines.called


def test_the_weekly_tidy(loop):
    loop.memory.housekeeping.return_value = 1
    loop.worker.tidy_at = 0.0
    loop.worker.turn()
    assert loop.memory.housekeeping.called and loop.worker.tidy_at > time.time()
    assert background.Background(loop).tidy_at > time.time()  # also after the next start


def test_what_today_went_to_is_judged_at_a_quiet_moment(loop):
    loop.focus = MagicMock()
    loop.focus.due.side_effect = lambda _now: not loop.focus.work.called
    loop.focus.work.return_value = [types.SimpleNamespace(text="fixing the printer", goal=None, verdict="other")]
    loop.start()
    loop.until(lambda: "[focus] fixing the printer: other" in str(loop.presence.note.call_args_list))


def test_the_examples_for_choosing_are_read_when_you_are_not_talking(loop):
    loop.choosing, talking = MagicMock(), [True]
    loop.choosing.due.return_value = False
    loop._in_use = lambda: talking[0]
    loop.worker.turn()
    assert not loop.choosing.prepare.called
    talking[0] = False
    loop.worker.turn()
    assert loop.choosing.prepare.called
