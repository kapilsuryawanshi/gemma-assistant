"""What it reports while it runs, in a file for each day: logs/2026-12-31.log, next to src. Files older than a week
are deleted.

Everything that is printed goes there, also by packages and when something breaks. Started from a terminal
(python src/assistant.py), it's shown there as well. "Start Assistant.bat" starts it without a window, and then the
file is the only place.
"""

import io
import sys
import threading
from collections import deque
from datetime import date, datetime, timedelta

from paths import PROGRAM

FOLDER = PROGRAM / "logs"
KEEP_DAYS = 7    # today's file included

log = None       # the DayLog in use, once start() was called


class DayLog:
    def __init__(self, folder=FOLDER, now=datetime.now):
        self.folder, self.now = folder, now
        self.path = None               # the file that's being written to
        self.recent = deque(maxlen=8)  # the last lines, to show when it can't start
        self._day = self._file = None
        self._lock = threading.Lock()

    def add(self, line):
        """Write one line. A full disk or a locked file must never stop the assistant, so then the line is lost."""
        with self._lock:
            now = self.now()
            self.recent.append(line)
            try:
                if self._file is None or now.date() != self._day:
                    self._open(now.date())
                self._file.write(f"{now:%H:%M:%S} {line}\n" if line.strip() else "\n")
                self._file.flush()
            except (OSError, ValueError):
                pass

    def _open(self, day):
        self.close()
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{day.isoformat()}.log"
        self._file = open(path, "a", encoding="utf-8", errors="replace")
        self._day, self.path = day, path
        self._delete_old(day)

    def _delete_old(self, today):
        for path in self.folder.glob("*.log"):
            try:
                if date.fromisoformat(path.stem) <= today - timedelta(days=KEEP_DAYS):
                    path.unlink()
            except (OSError, ValueError):  # it's open somewhere, or not one of these files
                pass

    def close(self):
        file, self._file = self._file, None
        if file is not None:
            file.close()


class Stream(io.TextIOBase):
    """Takes the place of sys.stdout or sys.stderr: whole lines go to the log, and all of it to the console if there is one."""

    def __init__(self, log, console=None):
        self.log, self.console = log, console
        self._line = ""
        self._lock = threading.Lock()

    def write(self, text):
        with self._lock:
            *lines, self._line = (self._line + text).replace("\r\n", "\n").split("\n")
            if not self._line.endswith("\r"):  # (that can be the first half of "\r\n")
                self._line = _shown(self._line)
        for line in lines:
            self.log.add(_shown(line))
        if self.console is not None:
            self.console.write(text)
        return len(text)

    def flush(self):
        if self.console is not None:
            self.console.flush()

    def writable(self):
        return True

    def isatty(self):
        return self.console is not None and self.console.isatty()

    def fileno(self):
        return self.console.fileno() if self.console is not None else super().fileno()

    @property
    def encoding(self):
        return getattr(self.console, "encoding", None) or "utf-8"


def _shown(line):
    """What's left of a line that is written over itself with "\\r", as progress bars do."""
    return line.rstrip("\r").rsplit("\r", 1)[-1]


def start(folder=FOLDER):
    """From now on, everything that is printed goes to today's file too."""
    global log
    if log is None:
        log = DayLog(folder)
        # both are None when Windows runs it without a window (pythonw)
        sys.stdout, sys.stderr = Stream(log, sys.stdout), Stream(log, sys.stderr)
    return log
