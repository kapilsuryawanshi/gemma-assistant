"""The small window at the bottom of the screen while you dictate into another app: that it's listening, your words, and that
it's writing. It also shows that a selected text is being read aloud. It never takes the keyboard: that has to stay with the app that gets the text."""

import ctypes
import os
import tkinter as tk
from tkinter import font as tkfont

from looks import round_corners
from onscreen import LIVE_SECONDS, WordByWord, work_area
from quickbar import BORDER, MUTED, PANEL, TEXT, show_quietly

DOTS = {"listening": "#DC3232", "writing": "#F0AA00", "reading": "#28AA50", "told": "#6EE1FF"}   # the first three as on the tray icon
LONGEST = 160          # characters of what you say: the newest
TOLD_SECONDS = 6
WIDTH, FROM_BOTTOM = 460, 24   # at normal size


class Pill:
    def __init__(self, root):
        self.root, self.job = root, None
        k = self.k = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.win = win = tk.Toplevel(root, bg=BORDER)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        inside = tk.Frame(win, bg=PANEL)
        inside.pack(padx=1, pady=1)
        self.dot = tk.Canvas(inside, width=round(10 * k), height=round(10 * k), bg=PANEL, highlightthickness=0)
        self.dot.pack(side="left", padx=(round(12 * k), round(8 * k)), pady=round(9 * k))
        self.text = tk.Label(inside, bg=PANEL, fg=TEXT, font=tkfont.Font(root, family="Segoe UI", size=10), justify="left", wraplength=round(WIDTH * k))
        self.text.pack(side="left", padx=(0, round(14 * k)), pady=round(6 * k))
        self.reveal = WordByWord(root, self._say)
        self.what = ""
        if os.name == "nt":
            self._never_active()

    def _never_active(self):
        """A click on it doesn't take the keyboard either."""
        u = ctypes.WinDLL("user32")
        u.GetWindowLongPtrW.argtypes, u.GetWindowLongPtrW.restype = [ctypes.c_void_p, ctypes.c_int], ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes, u.SetWindowLongPtrW.restype = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t], ctypes.c_ssize_t
        self.win.update_idletasks()
        handle = int(self.win.wm_frame(), 16)
        u.SetWindowLongPtrW(handle, -20, u.GetWindowLongPtrW(handle, -20) | 0x08000000 | 0x80)  # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW

    def show(self, what, text=""):
        """what: "listening", "writing", "reading", "told" (goes away by itself), "words" (what you've said so far) or "" (gone)."""
        if what == "words":
            if self.what == "listening":
                self.reveal.set(text if len(text) <= LONGEST else "\u2026" + text[-LONGEST:].split(" ", 1)[-1], LIVE_SECONDS)
            return
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None
        self.what = what
        self.reveal.start()
        if not what:
            self.win.withdraw()
            return
        self.dot.delete("all")
        size = round(10 * self.k)
        self.dot.create_oval(1, 1, size - 1, size - 1, fill=DOTS[what], outline="")
        self._say(text or {"listening": "Listening\u2026", "writing": "Writing\u2026"}.get(what, ""), soft=not text or what == "reading")
        if not self.win.winfo_viewable():
            show_quietly(self.win)
            round_corners(self.win, BORDER)
        if what == "told":
            self.job = self.root.after(TOLD_SECONDS * 1000, self.show, "")

    def _say(self, text, soft=False):
        self.text.configure(text=text, fg=MUTED if soft else TEXT)
        self.win.update_idletasks()
        left, _top, right, bottom = work_area(self.root)
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        self.win.geometry(f"+{(left + right - w) // 2}+{bottom - h - round(FROM_BOTTOM * self.k)}")
