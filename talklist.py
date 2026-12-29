"""The list of conversations on the left of the quick bar: pick one, rename it, delete it, or merge it into another.

Point at a conversation for its menu (the three dots, or a right click). What you do goes to
on_talk(action, id, value); what the list shows comes from talks.py. Use it only from the face window's thread.
"""

import time
import tkinter as tk
from datetime import datetime
from tkinter import font as tkfont

BG, CARD, BORDER = "#141821", "#242A35", "#343B49"
TEXT, SOFT, MUTED = "#E6EAF0", "#C9D1DC", "#9AA4B2"
ACCENT, ACCENT_SOFT, ERROR = "#6EE1FF", "#173842", "#FF8A7A"
WIDTH, HEIGHT = 236, 250     # at the normal screen scaling. It's as high as the quick bar, and at least this
IN_MENU = 25                 # conversations to choose from in "Merge into"


def cut(text, font, width):
    """The text, shortened to fit in this many pixels."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "\u2026") > width:
        text = text[:-1]
    return text.rstrip() + "\u2026"


def when(last, now=None):
    """The time today, else the day."""
    if not last:
        return ""
    now, t = datetime.fromtimestamp(now or time.time()), datetime.fromtimestamp(last)
    if t.date() == now.date():
        return f"{t:%H:%M}"
    return f"{t:%b} {t.day}" + (f", {t.year}" if t.year != now.year else "")


class TalkList(tk.Frame):
    def __init__(self, parent, font, scale, on_talk, tooltip=None):
        """tooltip(widget, text): shows the text while the mouse is on it, for a name that doesn't fit."""
        super().__init__(parent, bg=BG, width=round(WIDTH * scale), height=round(HEIGHT * scale))
        self.pack_propagate(False)
        self.k, self.on_talk, self.tooltip = scale, on_talk, tooltip
        self.look, self.small = tkfont.Font(font=font(10)), tkfont.Font(font=font(8))
        self.talks, self.current, self.rows = [], None, {}
        self.asking = self.editing = None   # the id of the one it asks about deleting, or that's being renamed
        self.menu = None
        tk.Label(self, text="CONVERSATIONS", bg=BG, fg=MUTED, font=font(8, "bold"), anchor="w").pack(
            fill="x", padx=10, pady=(14, 6))
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.inside = tk.Frame(self.canvas, bg=BG)
        self.window = self.canvas.create_window(0, 0, anchor="nw", window=self.inside)
        self.canvas.bind("<Configure>", lambda e: (self.canvas.itemconfigure(self.window, width=e.width), self._bounds()))
        self.inside.bind("<Configure>", lambda _e: self._bounds())
        self._wheel(self.canvas)

    def show(self, talks, current):
        """talks: [(id, name, when it was last used, kind)], in this order. current: the id of the one going on."""
        if (talks, current) == (self.talks, self.current) and self.rows:
            return
        moved = current != self.current
        self.talks, self.current = list(talks), current
        if self.editing is None:  # (not while you're typing a new name)
            self._draw(to_top=moved)

    def _bounds(self):
        high = max(self.inside.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), high))

    def _wheel(self, widget):
        widget.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        widget.bind("<Button-4>", lambda _e: self.canvas.yview_scroll(-1, "units"))
        widget.bind("<Button-5>", lambda _e: self.canvas.yview_scroll(1, "units"))

    def _draw(self, to_top=False):
        for child in self.inside.winfo_children():
            child.destroy()
        self.rows = {}
        for talk in self.talks:
            self.rows[talk[0]] = self._row(*talk)
        if to_top:
            self.canvas.yview_moveto(0)

    def _row(self, id, name, last, kind):
        here = id == self.current
        bg = ACCENT_SOFT if here else BG
        row = tk.Frame(self.inside, bg=bg, padx=10, pady=5, cursor="hand2")
        row.pack(fill="x")
        if id is not None and id == self.asking:
            self._ask(row, bg, id, name)
            return row
        if id is not None and id == self.editing:
            self._edit(row, id, name)
            return row
        room = round(WIDTH * self.k) - 20
        day = tk.Label(row, text=when(last), bg=bg, fg=MUTED, font=self.small)
        dots = tk.Label(row, text="\u22ef", bg=bg, fg=TEXT, font=self.look, cursor="hand2")
        title = tk.Label(row, text=cut(name, self.look, room - self.small.measure(when(last)) - 10), bg=bg,
                         fg=TEXT if here else SOFT, font=self.look, anchor="w")
        day.pack(side="right")
        title.pack(side="left", fill="x", expand=True)
        row.title, row.dots = title, dots
        if self.tooltip and title.cget("text") != name:
            self.tooltip(title, name)

        def paint(color):
            for w in (row, title, day, dots):
                w.configure(bg=color)

        def enter(_e):
            paint(bg if here else CARD)
            if id is not None:  # (a new one has nothing in it yet)
                day.pack_forget()
                dots.pack(side="right", before=title)

        def leave(e):
            under = row.winfo_containing(e.x_root, e.y_root)
            if under not in (row, title, day, dots):
                paint(bg)
                dots.pack_forget()
                day.pack(side="right", before=title)
        row.bind("<Enter>", enter)
        row.bind("<Leave>", leave)
        for w in (row, title, day):
            w.bind("<ButtonRelease-1>", lambda _e: self.pick(id))
        dots.bind("<ButtonRelease-1>", lambda e: self._popup(id, e))
        for w in (row, title, day, dots):
            self._wheel(w)
            w.bind("<Button-3>", lambda e: self._popup(id, e))
        return row

    def pick(self, id):
        if id is not None and id != self.current:
            self.on_talk("select", id)

    # ---- the menu of one conversation
    def options(self, id):
        """The menu for this conversation."""
        look = dict(bg=CARD, fg=TEXT, activebackground=ACCENT_SOFT, activeforeground=TEXT, font=self.look, tearoff=0, relief="flat", bd=0)
        menu = tk.Menu(self, **look)
        menu.add_command(label="Rename", command=lambda: self._start("editing", id))
        others = [t for t in self.talks if t[0] not in (None, id) and not t[3]][:IN_MENU]
        kind = next((t[3] for t in self.talks if t[0] == id), "")
        if others and not kind:  # (the check-ins stay on their own)
            into = tk.Menu(menu, **look)
            for other, name, *_ in others:
                into.add_command(label=cut(name, self.look, 320), command=lambda other=other: self.on_talk("merge", id, other))
            menu.add_cascade(label="Merge into", menu=into)
        menu.add_command(label="Delete", command=lambda: self._start("asking", id))
        return menu

    def _popup(self, id, event):
        if id is None:
            return
        if self.menu is not None:
            self.menu.destroy()
        self.menu = self.options(id)
        self.menu.tk_popup(event.x_root, event.y_root)

    def _start(self, what, id):
        self.asking = self.editing = None
        setattr(self, what, id)
        self._draw()

    def _stop(self):
        self.asking = self.editing = None
        self._draw()

    def _ask(self, row, bg, id, name):
        tk.Label(row, text=cut(f"Delete {name}", self.look, round(WIDTH * self.k) - 40) + "?", bg=bg, fg=TEXT, font=self.look, anchor="w").pack(fill="x")
        for text, color, command in (("Delete", ERROR, lambda: self._delete(id)), ("Keep", SOFT, self._stop)):
            b = tk.Label(row, text=text, bg=bg, fg=color, font=self.look, cursor="hand2")
            b.bind("<ButtonRelease-1>", lambda _e, command=command: command())
            b.pack(side="left", padx=(0, 14))

    def _delete(self, id):
        self._stop()
        self.on_talk("delete", id)

    def _edit(self, row, id, name):
        box = self.entry = tk.Entry(row, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", font=self.look, highlightthickness=1,
                                    highlightbackground=BORDER, highlightcolor=ACCENT)
        box.insert(0, name)
        box.pack(fill="x")

        def done(save):
            if self.editing != id:
                return "break"
            text = box.get().strip()
            self._stop()
            if save and text and text != name:
                self.on_talk("rename", id, text)
            return "break"
        box.bind("<Return>", lambda _e: done(True))
        box.bind("<KP_Enter>", lambda _e: done(True))
        box.bind("<Escape>", lambda _e: done(False))
        box.bind("<FocusOut>", lambda _e: done(True))
        box.after_idle(lambda: box.winfo_exists() and (box.focus_force(), box.select_range(0, "end")))
