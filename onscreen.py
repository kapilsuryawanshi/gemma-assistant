"""Shared by the face's speech bubble (face.py) and the quick bar (quickbar.py): what they say while you
wait, showing your words one by one while you talk, and finding the part of the screen above the taskbar."""

import os

# While you wait for an answer. THINKING is only for when the model really thinks first (thinking.py).
WORKING, THINKING = "Working on it", "Thinking"
WORD_GAP = 0.25       # longest pause between two words appearing, in seconds
LIVE_SECONDS = 0.5    # the new words of one live transcription appear within this long


class WordByWord:
    """Lets a growing text appear one word at a time, the way it was said.

    While you talk, everything so far is transcribed again and again, and each time a few words are
    added and earlier ones may be corrected. Words that are already showing are corrected in place;
    the new ones follow one by one."""

    def __init__(self, root, draw):
        self.root, self.draw = root, draw   # draw(text): show these words
        self.job = None
        self.start()

    def start(self):
        """A new recording: nothing said yet."""
        self.stop()
        self.words, self.count, self.gap, self.then = [], 0, 0, None

    def stop(self):
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None

    def set(self, text, seconds, then=None):
        """This is what's been said. The words not showing yet appear within `seconds`, then then()."""
        self.words, self.then = text.split(), then
        self.count = min(self.count, len(self.words))
        self.gap = int(1000 * min(WORD_GAP, seconds / max(1, len(self.words) - self.count)))
        if self.count:
            self.draw(" ".join(self.words[:self.count]))
        if self.job is None:
            self._next()

    def _next(self):
        self.job = None
        if self.count < len(self.words):
            self.count += 1
            self.draw(" ".join(self.words[:self.count]))
            self.job = self.root.after(self.gap, self._next)
        elif self.then:
            then, self.then = self.then, None
            then()


def work_area(root):
    """(left, top, right, bottom) of the main screen without the taskbar."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 48
