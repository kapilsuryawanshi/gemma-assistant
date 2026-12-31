"""The speech bubble: the quick bar (quickbar.py) in a small shape, for a quick exchange.

    It opens when the assistant speaks up by itself (a check-in, a reminder, ...), when you hold Right Ctrl,
    and with Ctrl+Alt+Space, ready to type. What it says is typed out in step with its voice, and you answer right there: the text box is
    the quick bar's own, with the plus menu and the mic.
    It never goes away by itself. The cross in the corner (or Esc) closes it, and the arrows next to that open the
    same exchange in the quick bar.

It's the same window as the quick bar, so everything that works there works here too, and an answer that's still being
written goes on when you open it in the bar. What you had in the bar (a draft, attachments) is put aside meanwhile.
Which conversation it belongs to is up to the assistant (see Assistant._choose_for_bubble and Talks.start_quick).
"""

import time
import tkinter as tk
from tkinter import font as tkfont

BUBBLE_WIDTH = 360       # of what's in it, at the normal screen scaling
BUBBLE_LINES = 14        # it's as high as what was said, up to this many lines. Then it scrolls
TYPING_EVERY = 40        # ms

# What belongs to the conversation in the bar, and what's empty in a new bubble
PUT_ASIDE = {"texts": list, "images": list, "skill": lambda: None, "dictated": bool, "talk_id": lambda: None, "talk_name": str,
             "movable": bool, "kept": lambda: (None, ([], [])), "page_path": lambda: None, "_just_sent": lambda: ([], [])}


class Bubble:
    """The part of QuickBar that's about this shape."""

    def _init_bubble(self):
        self.small = False       # it's a bubble now
        self.aside = None        # what was in the bar before that
        self.asked = self.answered = 0   # the numbers of the request you sent last, and of the one that's being answered
        self.dropped = -1        # requests up to this number aren't shown any more
        self.telling = None      # what it's saying by itself: {"now": (sentence, start, seconds, characters shown), "call", "there"}
        self.call_there = False  # the last thing in it is only "Hey Kapil?": the next one takes its place
        self.only_new = False    # it was opened from the bubble, so only what was said there is shown yet
        self.type_job = self.fit_job = None

    # ------------------------------------------------------------ the two shapes
    def _to_bubble(self):
        self._forget_answer()
        self.aside = {"draft": self.input.get("1.0", "end-1c"), **{name: getattr(self, name) for name in PUT_ASIDE}}
        for name, empty in PUT_ASIDE.items():
            setattr(self, name, empty())
        self.small, self.call_there = True, False
        self._empty()
        self.head.pack_forget()
        self.side.pack_forget()
        self.small_head.pack(fill="x", before=self.note_box)
        self.win.configure(bg=self.BUBBLE_EDGE)
        self._set_hint("Reply\u2026")
        self._fit_size()
        self.body.pack_propagate(True)  # as high as what's in it

    def _to_bar(self, closing=False):
        """closing: what was in the bar comes back. Else this exchange goes on in the bar, with what you hadn't sent there."""
        self._stop_telling()
        aside, self.aside, self.small, self.only_new = self.aside, None, False, not closing
        if closing:
            self._forget_answer()
            for name in PUT_ASIDE:
                setattr(self, name, aside[name])
            self._empty(aside["draft"])
        else:
            self.texts += [t for t in aside["texts"] if not t["sent"]]
            self.images += [im for im in aside["images"] if not im[2]]
            self.skill = self.skill or aside["skill"]
            if aside["draft"].strip() and not self.dictating and not self.input.get("1.0", "end").strip():
                self._set_input(aside["draft"])
        self.small_head.pack_forget()
        self.head.pack(fill="x", before=self.note_box)
        self.body.pack_propagate(False)
        self.win.geometry("")  # its size is what's asked for again
        self.win.configure(bg=self.BAR_EDGE)
        self._set_hint(self.bar_hint)
        self.out.configure(height=1)
        self._fit_size()
        self._show_list()
        self._refresh_attachments()

    def _set_hint(self, text):
        """What the empty text box says."""
        self.hint_text = text
        self.hint.configure(text=text)

    def open_to_ask(self, text=None, source=None, small=True):
        """You pressed Ctrl+Alt+Space: a bubble that's ready to type in, or the one that's open already. The second time,
        when you're in the bubble, it goes on in the bar. That's also used when it's open, or when small is False.
        text: what you had selected, to attach."""
        if not small or self.shown and not self.small or self.shown and not text and self._has_keyboard():
            return self.open(text, source)
        new = not self.shown
        self._show(small=True)
        if new:
            self._set_hint(f"Ask {self.name}\u2026")
        if text:  # (after it has become a bubble: what was in the bar is put aside then)
            self._add_text(text, source)

    def _has_keyboard(self):
        """Does what you type go to this window?"""
        return str(self.win.tk.call("focus", "-displayof", self.win)).startswith(str(self.win))

    def _empty(self, draft=""):
        """Nothing said, and this in the text box."""
        self.result, self.question, self.end_status = "", "", ""
        self._drop_suggestions()
        self.clear_note()
        self.res_buttons.pack_forget()
        self.move_link.pack_forget()
        self._clear_log()
        self._hide_log()
        self._set_input(draft)
        self._refresh_attachments()

    def _forget_answer(self):
        """The answer that's being written isn't shown any more: what still comes of it is left out."""
        if self.busy:
            self.busy, self.dropped = False, self.asked

    def answering(self, number):
        """What comes now is the answer to the request with this number."""
        self.answered = number

    def _is_dropped(self):
        return self.answered <= self.dropped

    def close_bubble(self):
        if self.small and self.shown:
            self.close()

    # ------------------------------------------------------------ its size
    def _fit_soon(self, _event=None):
        """Something in it got higher or lower."""
        if self.small and self.fit_job is None:
            self.fit_job = self.win.after_idle(self._fit_bubble)

    def _fit_bubble(self):
        self.fit_job = None
        if not (self.small and self.shown):
            return
        if self.res.winfo_manager() and self.out.winfo_width() > 50:  # (else it isn't laid out yet)
            high = self.out.count("1.0", "end", "update", "ypixels") or 0
            high = high[0] if isinstance(high, tuple) else high
            line = tkfont.Font(font=self.reading(10)).metrics("linespace")
            lines = max(1, min(BUBBLE_LINES, -(-high // line)))
            if lines != int(self.out.cget("height")):
                self.out.configure(height=lines)
        self.place()

    # ------------------------------------------------------------ what it says by itself, in step with its voice
    def tell_begin(self, call=False):
        """It's going to say something. The bubble opens with the first words. call: it only calls your name."""
        self._stop_telling()
        if not (self.shown and not self.small or self.busy):  # (the bar shows the conversation itself)
            self.telling = {"now": None, "call": call, "there": False}

    def tell(self, text, seconds):
        """A sentence starts playing now and lasts so long: it's typed out over that time."""
        text = " ".join(str(text).split())
        if self.telling is None or not text:
            return
        if self.telling["there"]:
            self._type(whole=True)
            text = f" {text}" if self.result else text
        else:
            self._start_telling()
        self.telling["now"] = (text, time.monotonic(), max(0.3, float(seconds) * 0.95), 0)
        self._type()

    def tell_done(self, text=""):
        """It's done. text: all of it, also what you didn't hear because you stopped the voice."""
        telling = self.telling
        if telling is None:
            return
        if text and not telling["there"]:  # there was no sound
            self._start_telling()
        self._type(whole=True)
        self._stop_telling()
        if telling["there"]:
            self.result = text or self.result
            self._format_answer()
            self.call_there = telling["call"]

    def tell_more(self, text):
        """Goes under what it said: links, for example."""
        if self.small and self.shown and self.result and not self.busy:
            self.result += f"\n\n{text}"
            self._format_answer()

    def _start_telling(self):
        self.telling["there"] = True
        if not self.shown:
            self._show(quietly=True, small=True)
        if self.small:
            self._set_hint("Reply\u2026")
        self.by_voice = False  # it stays, also when nothing comes of what you're saying
        self._drop_suggestions()
        self._show_status("")
        if self.call_there:
            self.out.configure(state="normal")
            self.out.delete("told", "end-1c")
            self.out.configure(state="disabled")
        self.out.mark_set("told", "end-1c")
        self.out.mark_gravity("told", "left")
        self.call_there, self.result, self.speaking_now = False, "", True
        self._show_log()
        self._write_question("")
        self._to_end()

    def _type(self, whole=False):
        """The next characters of the sentence that's being said, or all that's left of it."""
        if self.type_job is not None:
            self.win.after_cancel(self.type_job)
            self.type_job = None
        if self.telling is None or self.telling["now"] is None:
            return
        text, start, seconds, shown = self.telling["now"]
        n = len(text) if whole else min(len(text), int(len(text) * (time.monotonic() - start) / seconds))
        if n > shown:
            self.result += text[shown:n]
            self._append(text[shown:n])
        self.telling["now"] = (text, start, seconds, n) if n < len(text) else None
        if n < len(text):
            self.type_job = self.win.after(TYPING_EVERY, self._type)

    def _stop_telling(self):
        if self.type_job is not None:
            self.win.after_cancel(self.type_job)
            self.type_job = None
        if self.telling is not None:
            self.telling, self.speaking_now = None, False

    # ------------------------------------------------------------ building
    def _build_bubble(self, icon_button, expand, close):
        """The top row it has instead of the bar's: the assistant's name, open in the bar, close."""
        self.small_head = tk.Frame(self.body, bg=self.head.cget("bg"))
        tk.Frame(self.small_head, bg=self.head.cget("bg"), width=round(BUBBLE_WIDTH * self.k), height=1).pack()  # makes it this wide
        tk.Label(self.small_head, text=self.name, bg=self.title.cget("bg"), fg=self.title.cget("fg"), font=self.font(10, "bold")).pack(side="left")
        for icon, tip, do in ((close, "Close", self.close), (expand, "Go on in the sidebar", self.open)):
            b = icon_button(self.small_head, icon, tip, do, self.font(9), scale=self.k, size=26)
            b.set_look(bg=self.head.cget("bg"))
            b.configure(bg=self.head.cget("bg"))
            b.pack(side="right", padx=(2, 0))
        for widget in (self.out, self.type_box, self.note_box, self.next_box, self.res_buttons):
            widget.bind("<Configure>", self._fit_soon, add="+")
