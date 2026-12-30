"""Keeping things in files: replacing a file in one step, and JsonStore for what the assistant keeps as JSON.

One rule goes for all of it: what couldn't be read is never overwritten. A file with a mistake in it is kept
under another name, and one that's locked for a moment, by a virus scanner for instance, is left alone.
"""

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

WAITS = (0.05, 0.1, 0.2, 0.4)   # seconds before trying a locked file again


def patiently(do):
    """do(), and again when the file is locked: on Windows, a scanner or a backup program can hold it for a moment."""
    for wait in WAITS:
        try:
            return do()
        except PermissionError:
            time.sleep(wait)
    return do()


def write_safely(path, text):
    """Replaces a file in one step: a crash halfway leaves the old one, never half of the new one. text: as bytes when its
    encoding and line ends have to stay as they are."""
    tmp = path.with_name(path.name + ".tmp")
    with (tmp.open("wb") if isinstance(text, bytes) else tmp.open("w", encoding="utf-8")) as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())  # or the new name could reach the disk before the words do
    patiently(lambda: os.replace(tmp, path))


class NotRead(OSError):
    """The file is there but can't be read now, so it isn't written either."""


class JsonStore:
    """A JSON file that holds one object, or one list. To change it, use change(), or load() and save() while you hold the lock."""

    def __init__(self, path, note=print, backup=False, kind=dict, fits=None, indent=1):
        """note(text) writes to the console. backup: also keep a copy of what was in it last, to go on with when the file
        has a mistake in it. For a file that you edit yourself. kind: dict or list. fits(data): is it what this file
        should have? If not, it's kept under another name like one with a mistake in it."""
        self.path, self.note, self.kind, self.fits, self.indent = Path(path), note, kind, fits, indent
        self.backup = self.path.with_name(f"{self.path.stem}.backup.json") if backup else None
        self.lock = threading.RLock()
        self.unread = None      # why the last load() couldn't read the file
        self._last = None       # the text it had when it was last read or written

    def load(self):
        """What's in the file, {} or [] when there's none. When it's locked: what was in it before."""
        with self.lock:
            self.unread = None
            try:
                text = patiently(lambda: self.path.read_text(encoding="utf-8-sig"))
                data = self._parsed(text)
            except FileNotFoundError:
                return self.kind()
            except OSError as e:
                self.unread = str(e)
                self.note(f"Couldn't read {self.path.name} just now ({e})")
                return self._before()
            except ValueError as e:
                return self._damaged(e)
            if text != self._last:
                self._keep(text)
            return data

    def _keep(self, text):
        """Remembers what the file has now, to go on with when it can't be read later."""
        self._last = text
        if self.backup:
            try:
                write_safely(self.backup, text)
            except OSError as e:
                self.note(f"Couldn't write {self.backup.name}: {e}")

    def _parsed(self, text):
        data = json.loads(text)
        if not isinstance(data, self.kind):
            raise ValueError("not a list" if self.kind is list else "not an object")
        if self.fits and not self.fits(data):
            raise ValueError("not what it should have")
        return data

    def _before(self):
        """What was in the file when it was last read, or else in the backup."""
        if self._last is not None:
            return self._parsed(self._last)
        try:
            return self._parsed(self.backup.read_text(encoding="utf-8")) if self.backup else self.kind()
        except (OSError, ValueError):
            return self.kind()

    def _damaged(self, e):
        kept = self.path.with_name(f"{self.path.stem}.unreadable-{datetime.now():%Y%m%d-%H%M%S}.json")
        try:
            patiently(lambda: os.replace(self.path, kept))
        except OSError as why:
            self.unread = str(why)
            return self._before()
        data = self._before() if self.backup else self.kind()
        self.note(f"Couldn't read {self.path.name} ({e}). It's kept as {kept.name}" + (", and I go on with what was in it before." if data else "."))
        if data:
            self.save(data)
        return data

    def save(self, data):
        """Raises OSError when it can't be written, and NotRead when data comes from a load() that couldn't read the file."""
        with self.lock:
            self._may_write()
            text = json.dumps(data, indent=self.indent, ensure_ascii=False)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_safely(self.path, text)
            self._keep(text)

    def _may_write(self):
        if self.unread:
            raise NotRead(f"{self.path.name} can't be read now, so nothing was saved ({self.unread})")

    def remove(self):
        """Deletes the file, because there's nothing left to keep. Raises like save()."""
        with self.lock:
            self._may_write()
            patiently(lambda: self.path.unlink(missing_ok=True))
            self._last = None

    def change(self, change):
        """change(data) edits what's in the file, and what it returns is returned."""
        with self.lock:
            data = self.load()
            out = change(data)
            self.save(data)
            return out
