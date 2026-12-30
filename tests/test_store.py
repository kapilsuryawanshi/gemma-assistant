"""Files that can't be read are never overwritten, and one mistake doesn't stop the background work."""
import json
import queue
import threading
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import assistant
import commands
import store
from store import JsonStore, NotRead


@pytest.fixture
def locked(monkeypatch):
    """locked(name) makes reading that file fail, as when a virus scanner holds it, until locked.names is emptied."""
    monkeypatch.setattr(store, "WAITS", ())
    real = Path.read_text

    def read(self, *args, **kwargs):
        if self.name in locked.names:
            raise PermissionError(13, "locked")
        return real(self, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", read)

    def locked(name):
        locked.names.add(name)
    locked.names = set()
    return locked


def test_a_locked_file_is_read_from_memory_and_not_overwritten(tmp_path, locked):
    s = JsonStore(tmp_path / "a.json", note=lambda _: None)
    s.save({"n": 1})
    locked("a.json")
    assert s.load() == {"n": 1}
    with pytest.raises(NotRead):
        s.change(lambda data: data.update(n=2))
    locked.names.clear()
    s.change(lambda data: data.update(m=3))
    assert json.loads(s.path.read_text()) == {"n": 1, "m": 3}


def test_a_short_lock_goes_unnoticed(tmp_path, monkeypatch):
    s = JsonStore(tmp_path / "a.json")
    s.path.write_text('{"n": 1}')
    real, fails = Path.read_text, [PermissionError(), PermissionError()]
    monkeypatch.setattr(Path, "read_text", lambda self, **k: (_ for _ in ()).throw(fails.pop()) if fails else real(self, **k))
    assert s.load() == {"n": 1} and not s.unread


def test_a_damaged_file_is_kept(tmp_path):
    s = JsonStore(tmp_path / "a.json", note=lambda _: None)
    s.path.write_text('{"n": 1')
    assert s.load() == {}
    s.save({"n": 2})
    [kept] = tmp_path.glob("a.unreadable-*.json")
    assert kept.read_text() == '{"n": 1'


def test_a_typing_mistake_in_the_settings_loses_nothing(home):
    home.settings_path.write_text('{"name": "Friday", "folders": ["C:/Work"], "mission_added": true, "formal_soul": true}')
    home = assistant.Home(home.root, home.root)
    home.settings_path.write_text('{"name": "Friday", "folders": ["C:/Work"],}')
    again = assistant.Home(home.root, home.root)  # the next start
    assert again.load_settings()["folders"] == ["C:/Work"] and again.load_settings()["name"] == "Friday"
    assert list(home.root.glob("settings.unreadable-*.json"))
    assert not (home.root / "soul.before-formal.md").exists()


def test_settings_that_change_at_the_same_time_are_all_kept(home):
    threads = [threading.Thread(target=lambda k=k: home.change_settings(**{k: 1})) for k in "abcdefgh"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert set("abcdefgh") <= home.load_settings().keys()


def test_no_part_overwrites_what_it_could_not_read(tmp_path, locked):
    import checkins
    import emails
    import finished
    import triage
    import wrapup
    tasks = MagicMock()
    parts = [
        (emails.Emails(tmp_path / "emails.json", tasks), {"waiting": [{"id": 1, "who": "Tom"}]}, lambda p: p._change(lambda d: None)),
        (triage.Sorter(tmp_path / "triage.json", tasks, MagicMock()), {"drafts": [{"id": 1}]}, lambda p: p._change(lambda d: None)),
        (checkins.Checkins(tmp_path / "checkins.json", tasks), {"quiet": {"x": "always"}}, lambda p: p._change(lambda d: None)),
        (wrapup.WrapUp(tmp_path / "wrapup.json", tasks), {"off": True}, lambda p: p._keep(done="2026-12-30")),
        (finished.Finished(tmp_path / "finished.json", MagicMock(), MagicMock(), MagicMock()), {"files": [{"path": "a", "last": "b"}]}, lambda p: p._save(p._load()))]
    for part, data, write in parts:
        part.path.write_text(json.dumps(data))
        locked(part.path.name)
        with pytest.raises(NotRead):
            write(part)
        locked.names.clear()
        assert json.loads(part.path.read_text()) == data


# ---------------------------------------------------------------- the background thread

@pytest.fixture
def loop(home, monkeypatch):
    """An assistant that only has the background thread, which loop.start() starts."""
    a = object.__new__(assistant.Assistant)
    a.home, a.presence, a.args = home, MagicMock(), types.SimpleNamespace(model="m", quiet="", no_proactive=False)
    a.background, a.running, a.bg_idle, a.bg_cancel = queue.Queue(), True, threading.Event(), threading.Event()
    a._read_ahead_due = lambda: False
    a.emails = a.sorter = a.checkins = a.finished = a.goals = None
    a.next_scan = a.next_goals = a.next_documents = 0.0
    a.housekeeping_at = time.time() + 9e9
    a._quiet_for_background, a._catch_up = lambda: True, lambda: None
    a.memory, a.convo = MagicMock(), MagicMock()
    a.convo.needs_compaction.return_value = False
    a.memory.learn_from.return_value = []
    monkeypatch.setattr(assistant, "LEARN_AGAIN", 0)

    def start():
        a.thread = threading.Thread(target=a._background_loop, daemon=True)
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
    assert all(len(c.args[0]) <= assistant.LEARN_AT_ONCE for c in loop.memory.learn_from.call_args_list)


def test_what_could_not_be_learned_is_tried_again(loop):
    loop.memory.learn_from.side_effect = [None, None, ["lives in Pune"]]
    loop.start()
    loop.background.put(("learn", "I moved to Pune", "Noted."))
    loop.until(lambda: loop.memory.learn_from.call_count == 3)
    assert {str(c.args[0]) for c in loop.memory.learn_from.call_args_list} == {"[('I moved to Pune', 'Noted.')]"}


# ---------------------------------------------------------------- quiet hours, and what it says it did

@pytest.mark.parametrize("text, hours", [
    ("22-7", (1320, 420)), ("22:30-7:00", (1350, 420)), ("10pm-7am", (1320, 420)), ("12am - 6am", (0, 360)), ("0-24", (0, 1440)),
    ("", None), (None, None), ("22", None), ("25-7", None), ("13pm-7am", None), ("late", None)])
def test_quiet_hours(text, hours):
    assert assistant.quiet_hours(text) == hours


@pytest.mark.parametrize("text, claims", [
    ("Add buy milk to my to-do list", True), ("Please mark the report as done", True),
    ("How do I make a good to-do list?", False), ("Write a mail: please add this to your tasks", False)])
def test_what_the_model_may_not_answer_by_itself(text, claims):
    assert commands.claims_a_change(text) is claims


def test_a_list(tmp_path):
    s = JsonStore(tmp_path / "a.json", note=lambda _: None, kind=list)
    assert s.load() == []
    s.save([1])
    assert s.load() == [1]
    s.path.write_text('{"n": 1}')
    assert s.load() == [] and list(tmp_path.glob("a.unreadable-*.json"))


def test_what_does_not_fit_is_kept(tmp_path):
    s = JsonStore(tmp_path / "a.json", note=lambda _: None, fits=lambda data: "n" in data)
    s.path.write_text('{"m": 1}')
    assert s.load() == {} and list(tmp_path.glob("a.unreadable-*.json"))


def test_remove(tmp_path, locked):
    s = JsonStore(tmp_path / "new folder" / "a.json", note=lambda _: None)
    s.save({"n": 1})
    locked("a.json")
    s.load()
    with pytest.raises(NotRead):
        s.remove()
    locked.names.clear()
    s.load()
    s.remove()
    s.remove()
    assert s.load() == {} and not s.path.exists()


def test_a_locked_list_of_tasks_or_reminders_loses_nothing(home, tmp_path, locked):
    from datetime import datetime

    from reminders import Reminders
    from tasks import Tasks
    tasks, reminders = Tasks(tmp_path / "tasks.json"), Reminders(home, "test-model")
    tasks.add_task(["buy milk"])
    reminders.add(datetime(2027, 1, 4, 9), "stretch")
    locked("tasks.json")
    locked("reminders.json")
    assert [t["title"] for t in tasks.store.load()] == ["buy milk"] and len(reminders.pending()) == 1
    with pytest.raises(NotRead):
        tasks.add_task(["buy bread"])
    with pytest.raises(NotRead):
        reminders.add(datetime(2027, 1, 5, 9), "walk")
    locked.names.clear()
    assert len(tasks.store.load()) == 1 and len(reminders.pending()) == 1
