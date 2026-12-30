"""On which days the files in your folders changed. A file itself only knows the last time, so this keeps the days before that.

    file-history.json   {path: {"size", "changed", "made", "days": {"2026-12-29": the last time on that day}}}

It's filled from what fileindex.py sees, so what changed while the assistant was off is known by its last change only. A file
with a new name or place keeps its days: it's known by its size and the exact time it was last written, whoever moved it.

Nothing in here needs a window, the model or assistant.py, and it never opens your files.
"""

import os
import threading
import time
from collections import Counter
from datetime import date, datetime, timedelta

from store import JsonStore

KEPT_DAYS = 60
AT_ONCE = 20       # this many files written or made in the same minute aren't work: an archive, a copy, a download


def _day(when):
    return f"{datetime.fromtimestamp(when):%Y-%m-%d}"


class FileHistory:
    def __init__(self, path, note=lambda text: None):
        self.path, self.note = path, note
        self.lock = threading.RLock()
        self.unsaved = False
        self.file = JsonStore(path, note)
        self.files = {k: v for k, v in self.file.load().items() if isinstance(v, dict) and isinstance(v.get("days"), dict)}

    @staticmethod
    def _key(path):
        return os.path.normcase(str(path))

    def saw(self, files):
        """files: [(path, Entry)] as they are now."""
        oldest = time.time() - KEPT_DAYS * 86400
        with self.lock:
            moved = None
            for path, e in files:
                if e.is_folder or max(e.changed, e.made) < oldest:
                    continue
                key = self._key(path)
                known = self.files.get(key)
                if known is None:
                    if moved is None:
                        moved = {(f["size"], f["changed"]): k for k, f in self.files.items() if f["size"]}
                    old = moved.get((e.size, e.changed))
                    if old and old in self.files and not os.path.exists(old):
                        known = self.files[key] = self.files.pop(old)
                    else:
                        known = self.files[key] = {"size": e.size, "changed": e.changed, "made": e.made, "days": {}}
                    self.unsaved = True
                if known["changed"] != e.changed or _day(e.changed) not in known["days"]:
                    if e.changed >= oldest:
                        known["days"][_day(e.changed)] = e.changed
                    known.update(size=e.size, changed=e.changed)
                    self.unsaved = True

    def of(self, path):
        """{"days", "made", ...} of a file, or None if nothing is known about it."""
        with self.lock:
            known = self.files.get(self._key(path))
            return {**known, "days": dict(known["days"])} if known else None

    def at_once(self):
        """The minutes in which many files were written or made together."""
        with self.lock:
            count = Counter()
            for f in self.files.values():
                count.update({int(t // 60) for t in (*f["days"].values(), f["made"]) if t})
        return {m for m, n in count.items() if n >= AT_ONCE}

    def save(self):
        with self.lock:
            if not self.unsaved:
                return
            first = f"{date.today() - timedelta(days=KEPT_DAYS):%Y-%m-%d}"
            for f in self.files.values():
                f["days"] = {d: t for d, t in f["days"].items() if d >= first}
            made_since = time.time() - KEPT_DAYS * 86400
            self.files = {k: f for k, f in self.files.items() if f["days"] or f["made"] > made_since}
            files, self.unsaved = {k: {**f, "days": dict(f["days"])} for k, f in self.files.items()}, False
        try:
            self.file.save(files)
        except OSError as e:
            self.unsaved = True
            self.note(f"[folder] couldn't save the file history: {e}")
