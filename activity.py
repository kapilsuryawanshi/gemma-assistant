"""What came up on which day: for each day the conversations you had, and what was new in them. The page of a
conversation is about its subject and changes in place, so it doesn't say when something came up.

    activity/2026-12.json   {"2026-12-28": [{"id", "name", "from", "to", "lines"}]}, one file for each month

No model is needed for this: when a page is updated, the code sees which lines are new (document.news). Days from
before this was there are in the journal folder, which is only read (Home.read_journal).

Nothing in here needs the microphone, the voice or assistant.py.
"""

import json
import threading

from home import write_safely

LONGEST_LINE = 240      # characters
MOST_LINES = 40         # of one conversation on one day


def short(text, longest=LONGEST_LINE):
    text = " ".join(str(text or "").split())
    return text if len(text) <= longest else text[:longest].rsplit(" ", 1)[0].rstrip(",;:-") + "\u2026"


def told(entry, most=None):
    """One line about a conversation on a day: when, its name, and what was new. most: only so many of its lines."""
    when = entry["from"] if entry["from"] == entry["to"] else f"{entry['from']} to {entry['to']}"
    lines = entry["lines"][-most:] if most else entry["lines"]
    return f"{when} {entry['name']}: " + (". ".join(ln.rstrip(".") for ln in lines) + "." if lines else "this came up again, with nothing new.")


class Activity:
    def __init__(self, folder):
        self.folder, self.lock = folder, threading.RLock()

    def _path(self, day):
        return self.folder / f"{day[:7]}.json"

    def _read(self, path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except ValueError:  # damaged: it's kept, but not written over
            path.replace(path.with_suffix(".damaged"))
            return {}

    def _write(self, path, data):
        self.folder.mkdir(parents=True, exist_ok=True)
        write_safely(path, json.dumps(data, indent=0, ensure_ascii=False))

    def add(self, start, end, id, name, lines, gone=()):
        """What was new in a conversation. gone: the lines that aren't true any more. If they're from the same day,
        only what came of it stays. Returns what there was for that day before, for put_back."""
        day = f"{start:%Y-%m-%d}"
        with self.lock:
            data = self._read(self._path(day))
            entries = data.setdefault(day, [])
            was = next((e for e in entries if e["id"] == id), None)
            gone = {short(ln) for ln in gone}
            kept = [ln for ln in was["lines"] if ln not in gone] if was else []
            new = [ln for ln in map(short, lines) if ln not in kept]
            entry = {"id": id, "name": name, "from": min(f"{start:%H:%M}", was["from"] if was else "24"),
                     "to": max(f"{end:%H:%M}", was["to"] if was else ""), "lines": [*kept, *new][-MOST_LINES:]}
            data[day] = sorted([*(e for e in entries if e is not was), entry], key=lambda e: e["from"])
            self._write(self._path(day), data)
            return {"day": day, "entry": was}

    def put_back(self, id, before):
        """Undoes the last add for this conversation. before: what that returned."""
        with self.lock:
            path = self._path(before["day"])
            data = self._read(path)
            entries = [e for e in data.get(before["day"], []) if e["id"] != id] + ([before["entry"]] if before["entry"] else [])
            data[before["day"]] = sorted(entries, key=lambda e: e["from"])
            self._write(path, data)

    def day(self, day):
        """The conversations of a day, in order of time."""
        with self.lock:
            return self._read(self._path(f"{day:%Y-%m-%d}")).get(f"{day:%Y-%m-%d}", [])

    def _change(self, change):
        """change(entries of a day) changes them and returns True if it did."""
        with self.lock:
            for path in sorted(self.folder.glob("*.json")):
                data = self._read(path)
                if any([change(entries) for entries in data.values()]):
                    self._write(path, data)

    def merged(self, id, into):
        """The one conversation is part of the other now."""
        def change(entries):
            entry = next((e for e in entries if e["id"] == id), None)
            other = next((e for e in entries if e["id"] == into), None)
            if entry and other:
                other["lines"] += [ln for ln in entry["lines"] if ln not in other["lines"]]
                other["from"], other["to"] = min(entry["from"], other["from"]), max(entry["to"], other["to"])
                entries.remove(entry)
                entries.sort(key=lambda e: e["from"])
            elif entry:
                entry["id"] = into
            return bool(entry)
        self._change(change)

    def forget(self, about):
        """Leaves out the lines that about(text) is true for."""
        def change(entries):
            changed = False
            for e in entries:
                kept = [ln for ln in e["lines"] if not about(ln)]
                changed, e["lines"] = changed or len(kept) != len(e["lines"]), kept
            return changed
        self._change(change)
