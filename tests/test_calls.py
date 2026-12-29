"""Staying quiet while another app uses the microphone (calls.py). Windows' notes about it are made up here."""

import queue
import types
from datetime import date

import pytest

import assistant
import calls
from calls import Calls

ZOOM = r"C:\Users\K\AppData\Roaming\Zoom\bin\Zoom.exe"
TEAMS = r"C:\Program Files\WindowsApps\MSTeams_25.1.2.3_x64__8wekyb3d8bbwe\ms-teams.exe"


@pytest.fixture
def windows(monkeypatch):
    """Windows' notes (app, since), the running programs (path, started) and the clock."""
    w = types.SimpleNamespace(noted=[], programs=[(ZOOM, 50), (TEAMS, 50)], clock=1000.0)
    monkeypatch.setattr(calls, "winreg", object())
    monkeypatch.setattr(calls, "noted", lambda: w.noted)
    monkeypatch.setattr(calls, "programs", lambda: w.programs)
    monkeypatch.setattr(calls.time, "monotonic", lambda: w.clock)
    return w


@pytest.mark.parametrize("app, name", [("zoom.exe", "Zoom"), ("msteams_8wekyb3d8bbwe", "Teams"), ("ms-teams.exe", "Teams")])
def test_another_app_with_the_microphone_is_a_call(windows, app, name):
    windows.noted = [(app, 100)]
    assert Calls().now() == name


@pytest.mark.parametrize("app", ["python.exe", "pythonw.exe", "pythonsoftwarefoundation.python.3.12_qbz5n2kfra8p0"])
def test_its_own_microphone_is_not_a_call(windows, app):
    windows.noted, windows.programs = [(app, 100)], [(rf"C:\Python\{app}", 50)]
    assert Calls().now() is None


def test_an_app_that_crashed_during_a_call_is_not_in_one(windows):
    windows.noted, windows.programs = [("zoom.exe", 100)], []
    assert Calls().now() is None
    windows.programs = [(ZOOM, 200)]  # started again since
    assert Calls().now() is None


def test_an_app_can_be_left_out(windows):
    windows.noted = [("zoom.exe", 100)]
    assert Calls(lambda: ["Zoom.exe"]).now() is None


def test_the_call_is_over_a_minute_after_the_microphone_is_free(windows):
    c, windows.noted = Calls(), [("zoom.exe", 100)]
    assert c.now() == "Zoom"
    windows.noted, windows.clock = [], 1059.0
    assert c.now() == "Zoom"
    windows.clock = 1060.0
    assert c.now() is None


def test_when_programs_cannot_be_listed_the_note_counts(windows, monkeypatch):
    windows.noted = [("zoom.exe", 100)]
    monkeypatch.setattr(calls, "programs", lambda: (_ for _ in ()).throw(OSError()))
    assert Calls().now() == "Zoom"


def test_outside_windows_it_is_never_a_call(monkeypatch):
    monkeypatch.setattr(calls, "winreg", None)
    assert Calls().now() is None


# ---------------------------------------------------------------- what the assistant does with it

@pytest.fixture
def busy(monkeypatch):
    """An assistant that would have everything to say. tick(idle): one round of its scheduler."""
    a = assistant.Assistant.__new__(assistant.Assistant)
    flag = lambda: types.SimpleNamespace(is_set=lambda: False)
    a.args = types.SimpleNamespace(away=10, quiet="", no_proactive=False, checkin=45)
    a.busy, a.talking, a.wake_listening, a.jobs = flag(), flag(), flag(), queue.Queue()
    a.ask_history, a.ask_end_queued, a.dnd, a.away, a.greeted_on = [], False, False, False, date.today()
    a.last_activity = a.last_proactive = a.last_interaction = a.next_checkin = 0.0
    a.bar_is_open = lambda: False
    a.reminders_queued, a.reminders_called = set(), set()
    a.reminder = {"when": "2026-01-01 10:00", "what": "stretch"}
    a.reminders = types.SimpleNamespace(due=lambda: [], pending=lambda: [a.reminder])
    a.routines = types.SimpleNamespace(due=lambda *_, **__: None, due_soon=lambda: False)
    a.notes = []
    a.presence = types.SimpleNamespace(note=a.notes.append, show_state=lambda: None)
    a.app = "Teams"
    a.call_watch = types.SimpleNamespace(now=lambda: a.app)

    def tick(idle=0):
        a.running = True
        monkeypatch.setattr(assistant, "idle_seconds", lambda: idle)
        monkeypatch.setattr(assistant.time, "sleep", lambda _: setattr(a, "running", False))
        a._proactive_loop()
        return [a.jobs.get()[1] for _ in range(a.jobs.qsize())]
    a.tick = tick
    return a


def test_a_reminder_waits_until_the_call_is_over(busy):
    busy.reminders.due = lambda: [busy.reminder]
    assert busy.tick() == []
    busy.app = None
    assert busy.tick() == ["reminder"]
    assert [n.split("]")[0] for n in busy.notes] == ["[call", "[call"]  # said once each, not every round


def test_a_routine_waits_until_the_call_is_over(busy):
    busy.routines.due = lambda *_, **__: {"id": 1}
    assert busy.tick() == []
    busy.app = None
    assert busy.tick() == ["routine"]


def test_a_check_in_waits_until_the_call_is_over(busy):
    assert busy.tick() == []
    busy.app = None
    assert busy.tick() == ["checkin"]


def test_the_daily_greeting_waits_until_the_call_is_over(busy, monkeypatch):
    class Noon(assistant.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 5, 12)
    monkeypatch.setattr(assistant, "datetime", Noon)
    busy.greeted_on = None
    assert busy.tick() == [] and busy.greeted_on is None
    busy.app = None
    assert busy.tick() == ["morning"]


def test_no_welcome_back_for_a_call_you_only_listened_to(busy):
    busy.next_checkin = float("inf")
    busy.tick(idle=1200)
    assert busy.tick() == []
    busy.app = None
    assert busy.tick() == []


def test_what_was_already_queued_is_held_too(busy):
    key = (busy.reminder["when"], busy.reminder["what"])
    busy.reminders_queued.add(key)
    assert busy._held_for_call("reminder", busy.reminder) and not busy.reminders_queued
    assert busy._held_for_call("morning", "") and busy.greeted_on is None
    assert busy._held_for_call("routine", (1, False))
    assert not busy._held_for_call("routine", (1, True))  # you started this one yourself
    busy.app = None
    assert not busy._held_for_call("checkin", 45)


def test_it_does_not_call_your_name_when_a_call_starts_meanwhile(busy):
    busy.has_a_moment = lambda: pytest.fail("called your name")
    assert busy.may_start("routine", (1, False)) is False
    assert busy.hold_until == 0.0  # so it comes right after the call


@pytest.mark.parametrize("saved, listed", [({}, []), ({"not_a_call": "a.exe"}, ["a.exe"]), ({"not_a_call": ["a.exe"]}, ["a.exe"])])
def test_apps_left_out_come_from_the_settings(busy, saved, listed):
    busy.home = types.SimpleNamespace(load_settings=lambda: saved)
    assert busy._not_calls() == listed


def test_reminders_still_come_when_looking_fails(busy):
    busy.call_watch.now = lambda: 1 / 0
    busy.reminders.due = lambda: [busy.reminder]
    assert busy.tick()[0] == "reminder"
