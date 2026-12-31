"""The log file for each day (daylog.py), and starting without a window (start.py)."""

import io
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

import daylog
import start
from daylog import DayLog, Stream
from single import ALREADY_RUNNING

SRC = Path(daylog.__file__).parent


@pytest.fixture
def log(tmp_path):
    made = DayLog(tmp_path / "logs", now=lambda: made.time)
    made.time = datetime(2026, 12, 31, 23, 59, 58)
    yield made
    made.close()


def lines(log, day="2026-12-31"):
    return (log.folder / f"{day}.log").read_text(encoding="utf-8").splitlines()


def test_each_line_has_its_time(log):
    out = Stream(log)
    print("one", end="", file=out)
    print(" and two\n\ncafé 😀", file=out)
    assert lines(log) == ["23:59:58 one and two", "", "23:59:58 café 😀"]


def test_a_new_day_gets_a_new_file(log):
    log.add("old")
    log.time = datetime(2027, 1, 1, 0, 0, 1)
    log.add("new")
    assert lines(log) == ["23:59:58 old"] and lines(log, "2027-01-01") == ["00:00:01 new"]
    assert log.path.name == "2027-01-01.log"


def test_only_a_week_is_kept_and_nothing_else_is_deleted(log):
    log.folder.mkdir()
    for name in ("2026-12-24.log", "2026-12-25.log", "2025-01-01.log", "mine.log", "2026-01-01.txt"):
        (log.folder / name).touch()
    log.add("x")
    assert sorted(p.name for p in log.folder.iterdir()) == ["2026-01-01.txt", "2026-12-25.log", "2026-12-31.log", "mine.log"]


def test_of_a_progress_bar_only_the_end_is_kept(log):
    out = Stream(log)
    for text in ("\r10%", "\r50%", "\r100%", "\n", "windows\r", "\n", "ends\r\n"):
        out.write(text)
    assert lines(log) == ["23:59:58 100%", "23:59:58 windows", "23:59:58 ends"]


def test_a_terminal_still_shows_everything(log):
    console = io.StringIO()
    out = Stream(log, console)
    out.write("\r| Working")
    out.write("\rdone\n")
    assert console.getvalue() == "\r| Working\rdone\n" and lines(log) == ["23:59:58 done"]


def test_a_folder_that_cannot_be_written_does_not_stop_it(tmp_path):
    (tmp_path / "logs").touch()
    log = DayLog(tmp_path / "logs")
    print("still fine", file=Stream(log))
    assert list(log.recent) == ["still fine"]


@pytest.fixture
def started(tmp_path, monkeypatch):
    """start.run() with an assistant whose main() is this one; gives the exit code and what was told."""
    monkeypatch.setattr(daylog, "log", None)
    monkeypatch.setattr(sys, "stdout", None)  # as with pythonw
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(daylog, "start", lambda real=daylog.start: real(tmp_path))

    def go(main):
        told = []
        monkeypatch.setattr("assistant.main", main)
        code = start.run(tell=told.append)
        return code, told, daylog.log.path.read_text(encoding="utf-8")
    yield go
    if daylog.log:
        daylog.log.close()


def test_quitting_and_a_second_start_show_no_message(started):
    assert started(lambda: print("bye"))[:2] == (0, [])
    assert started(lambda: sys.exit(ALREADY_RUNNING))[:2] == (ALREADY_RUNNING, [])


def test_an_error_is_shown_and_its_details_are_in_the_log(started):
    code, (told,), written = started(lambda: {}["voice"])
    assert code == 1 and "KeyError: 'voice'" in told and str(daylog.log.path) in told and "Traceback" in written


def test_a_start_that_gives_up_shows_why(started):
    def main():
        print("The assistant that's already running doesn't answer.")
        sys.exit(1)
    code, (told,), _ = started(main)
    assert code == 1 and "doesn't answer" in told


@pytest.mark.skipif(os.name != "nt", reason="only Windows has pythonw")
def test_without_a_window_it_logs_and_can_still_ask_outlook(tmp_path):
    """The programs that talk to Outlook are run with the same pythonw, and answer through a pipe."""
    pythonw = Path(sys.base_prefix) / "pythonw.exe"
    (tmp_path / "echo.py").write_text("import sys\nsys.stdout.write(sys.stdin.buffer.read().decode())\nsys.stderr.write('warned')")
    (tmp_path / "go.py").write_text(
        f"import sys\nsys.path.insert(0, {str(SRC)!r})\nfrom pathlib import Path\nimport daylog, outlook\n"
        f"print('lost without a log')\ndaylog.start(Path({str(tmp_path / 'logs')!r}))\n"
        f"done = outlook.run_apart({str(tmp_path / 'echo.py')!r}, {{'a': 1}}, 30)\n"
        "print(done.stdout.decode(), done.stderr.decode())\nraise ValueError('the end')\n")
    # "start" as in Start Assistant.bat, so that it gets no console and no handles from this test
    subprocess.run(f'start "" /wait "{pythonw}" "{tmp_path / "go.py"}"', shell=True, timeout=60)
    time.sleep(0.2)
    written = next((tmp_path / "logs").glob("*.log")).read_text(encoding="utf-8")
    assert '{"a": 1} warned' in written and "ValueError: the end" in written and "lost" not in written
