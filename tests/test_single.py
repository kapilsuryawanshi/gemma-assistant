"""Only one assistant runs at a time (single.py)."""

import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import assistant
import single
from single import ALREADY_RUNNING, SingleInstance

HOLD = """
import sys, time
from single import SingleInstance
one = SingleInstance(sys.argv[1])  # (keeps the lock as long as it's kept itself)
assert one.acquire()
print("held", flush=True)
time.sleep(60)
"""


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(single, "LOOK_EVERY", 0.02)


@pytest.fixture
def other(tmp_path):
    """Another program that holds the lock."""
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(tmp_path)], stdout=subprocess.PIPE, text=True,
                         cwd=Path(single.__file__).parent)
    assert p.stdout.readline().strip() == "held"
    yield p
    p.kill()
    p.wait()
    p.stdout.close()


def test_the_first_start_runs(tmp_path):
    assert SingleInstance(tmp_path / "new" / "folder").start() is None


def test_a_second_start_opens_the_chat_of_the_first_and_stops(tmp_path):
    first, opened, running = SingleInstance(tmp_path), [], [True]
    assert first.start() is None
    first.watch(lambda: opened.append(1), lambda: running[0])
    assert SingleInstance(tmp_path).start(wait=5) == ALREADY_RUNNING
    assert SingleInstance(tmp_path).start(wait=5) == ALREADY_RUNNING
    running[0] = False
    time.sleep(0.1)
    assert opened == [1, 1]


def test_a_start_while_the_first_is_still_loading_is_answered_once_it_is_ready(tmp_path):
    first, opened = SingleInstance(tmp_path), []
    assert first.start() is None
    threading.Timer(0.2, lambda: first.watch(lambda: opened.append(1), lambda: not opened)).start()
    assert SingleInstance(tmp_path).start(wait=5) == ALREADY_RUNNING


def test_a_crash_does_not_block_the_next_start(tmp_path, other):
    assert not SingleInstance(tmp_path).acquire()
    other.kill()
    other.wait()
    assert SingleInstance(tmp_path).start() is None


def test_a_start_while_the_first_is_quitting_waits_and_then_runs(tmp_path, other):
    threading.Timer(0.2, other.kill).start()
    second = SingleInstance(tmp_path)
    assert second.start(wait=5) is None
    assert not second.knocked()  # it doesn't open its own chat


def test_a_first_that_hangs_is_reported(tmp_path, other):
    said = []
    second = SingleInstance(tmp_path)
    assert second.start(say=said.append, wait=0.1) == 1
    assert "doesn't answer" in said[-1]
    assert not second.knocked()


def test_an_old_request_is_not_answered_by_a_new_start(tmp_path):
    first = SingleInstance(tmp_path)
    first.knock_path.touch()
    assert first.start() is None
    assert not first.knocked()


def test_it_starts_anyway_when_it_cannot_check(tmp_path):
    (tmp_path / "file").touch()
    said = []
    assert SingleInstance(tmp_path / "file").start(say=said.append) is None
    assert "Starting anyway" in said[0]


def test_a_second_start_never_loads_the_assistant(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["assistant.py"])
    monkeypatch.setattr(assistant, "SingleInstance", lambda: SimpleNamespace(start=lambda: ALREADY_RUNNING))
    monkeypatch.setattr(assistant, "Assistant", lambda args: pytest.fail("a second assistant was made"))
    with pytest.raises(SystemExit) as stop:
        assistant.main()
    assert stop.value.code == ALREADY_RUNNING
