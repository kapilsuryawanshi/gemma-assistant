"""Only one assistant at a time: two would both hear the wake word, answer over each other and write to the
same files. Starting it again opens the chat of the one that's already running.

The running one holds a lock on a file. The operating system lets go of it when the program ends, however it
ends, so a crash never leaves anything behind that would stop the next start.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import errno
import os
import threading
import time
from pathlib import Path

ALREADY_RUNNING = 3    # the exit code of a second start; "Start Assistant.bat" closes its window on it
ANSWER_SECONDS = 90    # longest a second start waits: the first may still be loading, or saving before it quits
LOOK_EVERY = 0.5       # seconds between looks for a second start (and for its answer)

# One per user, not one per assistant folder: the microphone and the hotkeys are shared by all of them.
FOLDER = Path.home() / ".cache" / "voice-assistant"


def _lock(file):
    """Lock the open file without waiting. Raises OSError when another program has it."""
    if os.name == "nt":
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


class SingleInstance:
    def __init__(self, folder=FOLDER):
        self.lock_path = Path(folder) / "running.lock"
        self.knock_path = Path(folder) / "open-chat"  # a second start makes this file, the first removes it
        self._file = None

    def acquire(self):
        """True if this is the only one running. Raises OSError if that can't be found out."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        file = open(self.lock_path, "a")
        try:
            _lock(file)
        except OSError as e:
            file.close()
            if e.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                return False
            raise
        self._file = file  # kept open: closing it lets go of the lock
        return True

    def release(self):
        if self._file is not None:
            self._file.close()
            self._file = None

    def knocked(self):
        """Did a second start ask for the chat? (Asking takes the request away.)"""
        try:
            self.knock_path.unlink()
            return True
        except OSError:
            return False

    def start(self, say=print, wait=ANSWER_SECONDS):
        """None if this one may run. Otherwise the running one has been asked to open its chat, and this is the
        exit code to stop with. If the running one was just quitting, this waits for it and then may run."""
        try:
            if self.acquire():
                self.knocked()  # left behind by a start that nobody answered
                return None
            self.knock_path.touch()
            say("The assistant is already running. Opening its chat...")
            until = time.monotonic() + wait
            while time.monotonic() < until:
                time.sleep(LOOK_EVERY)
                if not self.knock_path.exists():
                    return ALREADY_RUNNING
                if self.acquire():  # it was on its way out
                    self.knocked()
                    return None
        except OSError as e:
            say(f"Couldn't check whether the assistant is already running ({e}). Starting anyway.")
            return None
        self.knocked()
        say("The assistant that's already running doesn't answer. Quit it from its tray icon, or end its Python "
            "process, and start again.")
        return 1

    def watch(self, on_knock, running):
        """Call on_knock each time a second start asks for the chat, for as long as running() is true."""
        def loop():
            while running():
                if self.knocked():
                    on_knock()
                time.sleep(LOOK_EVERY)

        threading.Thread(target=loop, daemon=True).start()
