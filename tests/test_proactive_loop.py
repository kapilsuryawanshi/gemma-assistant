"""When it says something by itself (Assistant._look_around)."""

import queue
import threading
import time
import types
from datetime import datetime
from unittest.mock import MagicMock

import pytest

import assistant


@pytest.fixture
def a(monkeypatch):
    """Nothing going on for a while, and a check-in is due."""
    a = object.__new__(assistant.Assistant)
    a.args = types.SimpleNamespace(away=5, quiet="", no_proactive=False)
    a.busy, a.talking, a.wake_listening = (threading.Event() for _ in range(3))
    a.jobs, a.routines = queue.Queue(), MagicMock()
    a.routines.due_soon.return_value = False
    a.meetings = a.emails = a.debriefs = a.wrapup = None
    a.away, a.dnd, a.checkin_waiting, a.greeted_on, a.idle = False, False, False, datetime.now().date(), 10
    a.next_checkin = a.last_activity = a.last_proactive = a.last_interaction = a.hold_until = a.yes_until = 0.0
    a.queued = []
    a._queue_reminders = lambda away: a.queued.append(away)
    a._queue_routine = lambda returned: False
    a.on_a_call = a.bar_is_open = lambda: False
    monkeypatch.setattr(assistant, "idle_seconds", lambda: a.idle)
    return a


def said(a):
    a._look_around()
    return a.jobs.get_nowait()[1] if not a.jobs.empty() else None


def test_a_check_in_when_it_is_due(a):
    assert said(a) == "checkin"
    a.next_checkin = time.time() + 60
    assert said(a) is None


@pytest.mark.parametrize("change", [
    {"dnd": True}, {"idle": 90}, {"last_proactive": time.time() + 9}, {"on_a_call": lambda: True}, {"_queue_routine": lambda returned: True}])
def test_no_check_in_now(a, change):
    for name, value in change.items():
        setattr(a, name, value)
    assert said(a) is None


@pytest.mark.parametrize("event", ["busy", "talking", "wake_listening"])
def test_nothing_while_you_talk_to_it(a, event):
    getattr(a, event).set()
    assert said(a) is None and a.queued == [False]  # reminders have their own rules


def test_away_and_back(a):
    a.idle = 6 * 60
    assert said(a) is None and a.away and a.queued == [True]
    a.idle, a.next_checkin = 1, time.time() + 60
    assert said(a) == "welcome" and not a.away


def test_the_first_time_today(a):
    a.greeted_on, a.idle = None, 1
    assert said(a) == ("morning" if datetime.now().hour >= 5 else "checkin")


def test_the_wrap_up(a):
    a.next_checkin, a.wrapup = time.time() + 60, MagicMock()
    a.wrapup.due.return_value = True
    assert said(a) == "checkin"
    a.last_activity = time.time() - 40  # you just did something
    assert said(a) is None


def test_after_the_wrap_up_it_waits_until_tomorrow(a):
    a.wrapup = MagicMock()
    a.wrapup.over.return_value, a.wrapup.due.return_value = True, False
    assert said(a) is None


def test_the_icons_show_how_many_suggestions_wait_also_when_you_are_away(a):
    a.emails, a.presence, a.idle = MagicMock(), MagicMock(), 6 * 60
    a.emails.suggested.return_value = [1, 2]
    a._look_around()
    a.presence.set_waiting.assert_called_once_with(2)
