"""Knows every file in the folders you gave the assistant, at any depth, so that finding one by its name takes no time.

It goes through the folders once, in the background, and from then on hears from Windows what changes: a new file, a new name,
one that's gone. That needs pywin32 (which the calendar uses too). Without it, or when a drive can't tell, it looks again
from time to time. The list is only kept in memory.

Nothing in here needs a window, the model or assistant.py. It never changes a file.
"""

import sys
import threading
import time

AGAIN_AFTER = 60          # seconds between looks when nothing tells it about changes
AGAIN_ANYWAY = 600        # ... and when something does, just to be sure: network drives don't tell everything
SURE = 60                 # seconds: when you ask and the last look is older, it looks again, also when it was told about changes
SAVE_AFTER = 10           # seconds in which changes to the history are saved together
QUICK = 1.5               # seconds: when a look takes less, it looks right when you ask
FRESH = 3                 # seconds in which it doesn't look again
WAIT = 20                 # longest that a question waits for the first look
MANY = 500                # more changes than this at once (unpacking a zip): it goes through everything again


class FileIndex:
    def __init__(self, folders, note=lambda text: None, watch=True, history=None):
        """folders: a workfolder.WorkFolders. history: a FileHistory that's told what it sees."""
        self.history = history
        self.folders, self.note = folders, note
        self.lock = threading.RLock()
        self.looking = threading.Lock()      # held while it goes through everything
        self.found = {}                      # {place: Entry}
        self.listed = None                   # the same in order; None: something changed
        self.names = None                    # all names in one text, to see quickly if a word is in one of them
        self.version = 0
        self.looked = 0.0                    # when it last went through everything, and how long that took
        self.took = 0.0
        self.changes = {}                    # places that changed while it was going through everything
        self.ready, self.closed, self.wake = threading.Event(), threading.Event(), threading.Event()
        self.watched = set()                 # the folders that Windows tells it about
        if watch:
            threading.Thread(target=self._keep_up, daemon=True).start()
            if sys.platform == "win32":
                for label in folders.roots:
                    threading.Thread(target=self._watch, args=(label,), daemon=True).start()

    def close(self):
        self.closed.set()
        self.wake.set()
        self._save()

    # ---------------------------------------------------------------- asking
    def entries(self, wait=True):
        """All of them, by folder and then by name. wait=False: only what it knows by now."""
        if wait:
            if not self.ready.is_set():
                self.ready.wait(WAIT)
            elif time.time() - self.looked > max(SURE if self._told() else FRESH, 5 * self.took):
                if self.took < QUICK:
                    self.look()
                elif not self._told():
                    self.wake.set()
        with self.lock:
            if self.listed is None:
                self.listed = sorted(self.found.values(), key=lambda e: (e.place.count("/"), e.folder.lower(), e.name.lower()))
            return self.listed

    def all_names(self):
        with self.lock:
            if self.names is None:
                self.names = "\n".join(self.found).lower()
            return self.names

    def _told(self):
        return bool(self.watched) and self.watched >= set(self.folders.roots)

    # ---------------------------------------------------------------- looking
    def look(self):
        """Goes through everything."""
        with self.looking:
            started = time.time()
            with self.lock:
                self.changes = {}
            found = {e.place: e for e in self.folders.scan(stop=self.closed.is_set)}
            if self.closed.is_set():
                return
            with self.lock:
                changes, self.changes = self.changes, {}
                self._set(found)
                self.looked, self.took = time.time(), time.time() - started
            self._tell(found.values())
            if not self.ready.is_set():
                self.note(f"[folder] {len(found):,} files and folders found in {self.took:.1f}s")
            self.ready.set()
        for place, deep in changes.items():  # what happened behind its back
            self.refresh(place, deep)

    def _tell(self, entries):
        if self.history:
            path = self.folders.where
            self.history.saw([(path(e.place), e) for e in entries if not e.is_folder])

    def _set(self, found):
        self.found, self.listed, self.names = found, None, None
        self.version += 1

    def refresh(self, place, deep=True):
        """Looks again at one file or folder. deep: also at what's in it."""
        entry = self.folders.entry(place)
        inside = {e.place: e for e in self.folders.scan(place)} if entry and entry.is_folder and deep else {}
        with self.lock:
            self.changes[place] = deep or self.changes.get(place, False)
            old = self.found.get(place)
            if entry == old and not inside:
                return
            found = self.found
            if deep and (old.is_folder if old else entry and entry.is_folder):
                below = place + "/"
                found = {p: e for p, e in found.items() if not p.startswith(below)}
            else:
                found = dict(found) if len(found) < 2000 else found
            found.pop(place, None)
            if entry:
                found[place] = entry
                found.update(inside)
            self._set(found)
        self._tell([entry, *inside.values()] if entry else [])

    def _keep_up(self):
        while not self.closed.is_set():
            try:
                self.look()
            except Exception as e:
                self.note(f"[folder] couldn't go through your folders: {e}")
                self.ready.set()
            self.wake.clear()
            while not self.wake.wait(SAVE_AFTER):
                self._save()
                if time.time() - self.looked > (AGAIN_ANYWAY if self._told() else max(AGAIN_AFTER, 20 * self.took)):
                    break
        self._save()

    def _save(self):
        if self.history:
            self.history.save()

    # ---------------------------------------------------------------- what Windows tells
    def _watch(self, label):
        try:
            import pywintypes
            import win32con
            import win32event
            import win32file
        except ImportError:
            self.note("[folder] without pywin32 it looks for changes once a minute: pip install pywin32")
            return
        folder = None
        try:
            folder = win32file.CreateFile(str(self.folders.roots[label]), 1, 7, None, win32con.OPEN_EXISTING,  # 1: list it. 7: others may do anything with it
                                          win32con.FILE_FLAG_BACKUP_SEMANTICS | win32con.FILE_FLAG_OVERLAPPED, None)
            what = 0x1 | 0x2 | 0x8 | 0x10 | 0x40   # names of files and folders, sizes, when they were written and made
            buffer, asked = win32file.AllocateReadBuffer(65536), pywintypes.OVERLAPPED()
            asked.hEvent = win32event.CreateEvent(None, True, False, None)
            win32file.ReadDirectoryChangesW(folder, buffer, True, what, asked)
            self.watched.add(label)
            while not self.closed.is_set():
                if win32event.WaitForSingleObject(asked.hEvent, 1000) != win32event.WAIT_OBJECT_0:
                    continue
                size = win32file.GetOverlappedResult(folder, asked, True)
                told = win32file.FILE_NOTIFY_INFORMATION(buffer, size) if size else []
                win32event.ResetEvent(asked.hEvent)
                win32file.ReadDirectoryChangesW(folder, buffer, True, what, asked)  # (first, so nothing is missed meanwhile)
                if not size or len(told) > MANY:
                    self.wake.set()
                    continue
                places = {}
                for action, path in told:
                    place = self.folders.place(label, path)
                    places[place] = places.get(place, False) or action != 3   # 3: changed, so what's in it is told apart
                for place, deep in places.items():
                    self.refresh(place, deep)
            win32file.CancelIo(folder)
        except Exception as e:  # such as a drive that was taken out, or a network drive that can't tell
            self.note(f"[folder] Windows doesn't tell what changes in {label or 'the folder'}, so I look from time to time: {e}")
        finally:
            self.watched.discard(label)
            self.wake.set()
            if folder:
                folder.Close()
