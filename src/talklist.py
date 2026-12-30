"""The list of conversations on the left of the quick bar: pick one, search, pin, rename or delete it, put it in a
folder, or merge it into another.

Pinned ones are at the top, then the folders, then the rest. Without pins and folders it's one plain list.
Point at a conversation or a folder for its menu (the three dots, or a right click). What you do goes to
on_talk(action, id, value); what the list shows comes from talks.py. Use it only from the face window's thread.
"""

import time
import tkinter as tk
from datetime import datetime
from tkinter import font as tkfont
from typing import NamedTuple

BG, CARD, BORDER = "#141821", "#242A35", "#343B49"
TEXT, SOFT, MUTED = "#E6EAF0", "#C9D1DC", "#9AA4B2"
ACCENT, ACCENT_SOFT, ERROR = "#6EE1FF", "#173842", "#FF8A7A"
WIDTH, HEIGHT = 236, 250     # at the normal screen scaling. It's as high as the quick bar, and at least this
HIGHEST = 400                # ... or this, when there's more in it
IN_MENU = 25                 # conversations to choose from in "Merge into"


SEARCH_AFTER = 120           # milliseconds after the last key


class Talk(NamedTuple):
    """What the list knows about a conversation."""
    id: str
    name: str
    last: float      # when it was last used
    kind: str = ""
    pinned: bool = False
    folder: str = ""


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
    def __init__(self, parent, font, scale, on_talk, tooltip=None, closed=None, on_fold=None):
        """tooltip(widget, text): shows the text while the mouse is on it, for a name that doesn't fit. closed: the names
        of the folders that are folded, a set that it changes; then it calls on_fold()."""
        super().__init__(parent, bg=BG, width=round(WIDTH * scale), height=round(HEIGHT * scale))
        self.pack_propagate(False)
        self.k, self.on_talk, self.tooltip = scale, on_talk, tooltip
        self.look, self.small = tkfont.Font(font=font(10)), tkfont.Font(font=font(8))
        self.talks, self.current, self.rows = [], None, {}
        self.asking = self.editing = None   # the id of the one it asks about deleting, or that you're typing a name for;
        self.for_folder = False             # ... which is that of a new folder to put it in. ("folder", name): a folder
        self.closed, self.on_fold = set() if closed is None else closed, on_fold
        self.found, self.search_job = None, None    # [(id, the piece it's in)], while you're searching
        self.menu = None
        self.bold = font(8, "bold")
        self._search_field(font)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.inside = tk.Frame(self.canvas, bg=BG)
        self.window = self.canvas.create_window(0, 0, anchor="nw", window=self.inside)
        self.canvas.bind("<Configure>", lambda e: (self.canvas.itemconfigure(self.window, width=e.width), self._bounds()))
        self.inside.bind("<Configure>", lambda _e: self._bounds())
        self._wheel(self.canvas)

    def show(self, talks, current):
        """talks: a Talk, or a tuple like it, for each, in this order. current: the id of the one going on."""
        talks = [Talk(*t) for t in talks]
        if (talks, current) == (self.talks, self.current) and self.rows:
            return
        moved = current != self.current
        self.talks, self.current = talks, current
        if moved and self.query.get():
            self.query.set("")   # you picked one of what was found, or started a new one
            self.after_cancel(self.search_job)
            self.found = self.search_job = None
        elif self.found is not None:
            self.found = self._look()
        if self.editing is None:  # (not while you're typing a new name)
            self._draw(see=moved)
            self._fit()

    def _fit(self):
        """Room for what's in it, up to a point. Not while you search or fold: the bar would jump."""
        if self.found is None:
            self.inside.update_idletasks()
            need = self.inside.winfo_reqheight() + self.search_box.master.winfo_reqheight() + round(18 * self.k)
            self.configure(height=max(round(HEIGHT * self.k), min(need, round(HIGHEST * self.k))))

    # ---- searching
    def _search_field(self, font):
        edge = tk.Frame(self, bg=CARD, padx=6, pady=3)
        edge.pack(fill="x", padx=8, pady=(12, 6))
        self.query = tk.StringVar(self)
        self.search_box = box = tk.Entry(edge, textvariable=self.query, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat",
                                         font=self.look, highlightthickness=0, bd=0, width=1)
        self.clear = tk.Label(edge, text="\u00d7", bg=CARD, fg=SOFT, font=self.look, cursor="hand2")
        self.clear.bind("<ButtonRelease-1>", lambda _e: self.clear_search())
        box.pack(side="left", fill="x", expand=True)
        self.search_hint = tk.Label(box, text="Search conversations", bg=CARD, fg=MUTED, font=font(10), cursor="xterm", bd=0, padx=0, pady=0)
        self.search_hint.place(x=2, rely=0.5, anchor="w")
        for w in (box, self.search_hint):
            w.bind("<Button-1>", lambda _e: box.focus_force())
        self.query.trace_add("write", lambda *_: self._typed())
        box.bind("<Return>", lambda _e: self._first())
        box.bind("<KP_Enter>", lambda _e: self._first())
        box.bind("<Escape>", lambda _e: self.clear_search())

    def _typed(self):
        if self.query.get():
            self.search_hint.place_forget()
            self.clear.pack(side="right")
        else:
            self.search_hint.place(x=2, rely=0.5, anchor="w")
            self.clear.pack_forget()
        if self.search_job is not None:
            self.after_cancel(self.search_job)
        self.search_job = self.after(SEARCH_AFTER, self.search)

    def _look(self):
        return list(self.on_talk("search", None, self.query.get()) or ())

    def search(self):
        """Shows what's found for what's in the box, or the whole list when that's empty."""
        if self.search_job is not None:
            self.after_cancel(self.search_job)
            self.search_job = None
        self.found = self._look() if self.query.get().strip() else None
        self.asking = self.editing = None
        self._draw()
        self.canvas.yview_moveto(0)

    def clear_search(self):
        """"break" if there was something to clear, so that Esc doesn't close the bar too."""
        if not self.query.get():
            return None
        self.query.set("")
        self.search()
        return "break"

    def _first(self):
        self.search()
        if self.found:
            self.pick(self.found[0][0])
        return "break"

    def _bounds(self):
        high = max(self.inside.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), high))

    def _wheel(self, widget):
        widget.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        widget.bind("<Button-4>", lambda _e: self.canvas.yview_scroll(-1, "units"))
        widget.bind("<Button-5>", lambda _e: self.canvas.yview_scroll(1, "units"))

    def folders(self):
        """Their names, from A to Z."""
        return sorted({t.folder for t in self.talks if t.folder}, key=str.lower)

    def _draw(self, see=False):
        """see: scrolls to the one that's going on."""
        for child in self.inside.winfo_children():
            child.destroy()
        self.rows, self.heads = {}, {}
        if self.found is not None:
            known = {t.id: t for t in self.talks}
            for id, piece in self.found:
                if id in known:
                    self.rows[id] = self._row(known[id], piece=piece)
            if not self.rows:
                tk.Label(self.inside, text="Nothing found", bg=BG, fg=MUTED, font=self.look, anchor="w").pack(fill="x", padx=10, pady=5)
        else:
            self._draw_all()
        if see and self.current in self.rows:
            self._see(self.rows[self.current])

    def _draw_all(self):
        pinned = [t for t in self.talks if t.pinned]
        if pinned:
            self._heading("PINNED")
            for talk in pinned:
                self.rows[talk.id] = self._row(talk)
        inside = {f: [t for t in self.talks if t.folder == f and not t.pinned] for f in self.folders()}
        inside = {f: some for f, some in inside.items() if some}
        if inside:
            self._heading("FOLDERS")
        for folder, some in inside.items():
            self.heads[folder] = self._folder(folder, len(some))
            for talk in some:  # (in a folded one, you still see the one that's going on)
                if folder not in self.closed or talk.id == self.current:
                    self.rows[talk.id] = self._row(talk, indent=14)
        rest = [t for t in self.talks if not t.pinned and not t.folder]
        if rest and (pinned or inside):
            self._heading("CONVERSATIONS")
        for talk in rest:
            self.rows[talk.id] = self._row(talk)

    def _heading(self, text):
        label = tk.Label(self.inside, text=text, bg=BG, fg=MUTED, font=self.bold, anchor="w")
        label.pack(fill="x", padx=10, pady=(8, 2))
        self._wheel(label)

    def _see(self, row):
        self.inside.update_idletasks()
        self._bounds()
        top, high, whole = self.canvas.canvasy(0), self.canvas.winfo_height(), max(1, self.inside.winfo_reqheight())
        y = row.winfo_y()
        if y < top or y + row.winfo_reqheight() > top + high:
            self.canvas.yview_moveto(max(0, y - high // 3) / whole)

    def _folder(self, name, count):
        """The line with the name of a folder. A click folds it."""
        row = tk.Frame(self.inside, bg=BG, padx=10, pady=5, cursor="hand2")
        row.pack(fill="x")
        if self.editing == ("folder", name):
            self._edit(row, self.editing, name, lambda new: self._rename_folder(name, new))
            return row
        room = round(WIDTH * self.k) - 20
        fold = tk.Label(row, text="\u25b8" if name in self.closed else "\u25be", bg=BG, fg=MUTED, font=self.look)
        number = tk.Label(row, text=str(count), bg=BG, fg=MUTED, font=self.small)
        text = cut(name, self.look, room - self.look.measure("\u25be") - self.small.measure("000") - 14)
        title = tk.Label(row, text=text, bg=BG, fg=SOFT, font=self.look, anchor="w")
        fold.pack(side="left")
        self._hover(row, title, number, [fold], BG, CARD, lambda: self.fold(name), lambda: self.folder_options(name))
        if self.tooltip and text != name:
            self.tooltip(title, name)
        return row

    def fold(self, name):
        self.closed.symmetric_difference_update({name})
        self._folded()
        self._draw()

    def _folded(self):
        self.closed &= set(self.folders())  # (without the ones that are gone)
        if self.on_fold:
            self.on_fold()

    def _rename_folder(self, old, new):
        if old in self.closed:
            self.closed.discard(old)
            if new:
                self.closed.add(new)
        self.on_talk("rename_folder", old, new)
        self._folded()

    def _put_in(self, id, folder):
        self.on_talk("folder", id, folder)
        opened = {f for f in self.closed if f.lower() == folder.lower()}
        if opened:  # so that you see where it went
            self.closed -= opened
            self._folded()
            self._draw()

    def _row(self, talk, indent=0, piece=""):
        """piece: where the words you're looking for are."""
        id, name, last = talk.id, talk.name, talk.last
        here = id == self.current
        bg = ACCENT_SOFT if here else BG
        row = tk.Frame(self.inside, bg=bg, padx=10, pady=5, cursor="hand2")
        row.pack(fill="x")
        if id is not None and id == self.asking:
            self._ask(row, bg, id, name)
            return row
        if id is not None and id == self.editing:
            if self.for_folder:
                tk.Label(row, text="Name of the new folder", bg=bg, fg=MUTED, font=self.small, anchor="w").pack(fill="x")
                self._edit(row, id, "", lambda text: self._put_in(id, text))
            else:
                self._edit(row, id, name, lambda text: self.on_talk("rename", id, text))
            return row
        indent = round(indent * self.k)
        room = round(WIDTH * self.k) - 20 - indent
        under = []
        if piece:
            under = [tk.Label(row, text=cut(piece, self.small, room), bg=bg, fg=MUTED, font=self.small, anchor="w")]
            under[0].pack(side="bottom", fill="x")
        if indent:
            space = tk.Frame(row, bg=bg, width=indent, height=1)
            space.pack(side="left")
            under.append(space)
        day = tk.Label(row, text=when(last), bg=bg, fg=MUTED, font=self.small)
        title = tk.Label(row, text=cut(name, self.look, room - self.small.measure(when(last)) - 10), bg=bg,
                         fg=TEXT if here else SOFT, font=self.look, anchor="w")
        if self.tooltip and title.cget("text") != name:
            self.tooltip(title, name)
        # (a new one has nothing in it yet, so there's no menu)
        self._hover(row, title, day, under, bg, bg if here else CARD, lambda: self.pick(id), (lambda: self.options(id)) if id is not None else None)
        return row

    def _hover(self, row, title, right, others, bg, lit, click, menu):
        """What's the same for a conversation and a folder: right (the day) makes room for the three dots while the
        mouse is there. menu() makes the menu."""
        dots = tk.Label(row, text="\u22ef", bg=bg, fg=TEXT, font=self.look, cursor="hand2")
        right.pack(side="right")
        title.pack(side="left", fill="x", expand=True)
        row.title, row.dots, parts = title, dots, (row, title, right, dots, *others)

        def paint(color):
            for w in parts:
                w.configure(bg=color)

        def enter(_e):
            paint(lit)
            if menu:
                right.pack_forget()
                dots.pack(side="right", before=title)

        def leave(e):
            if row.winfo_containing(e.x_root, e.y_root) not in parts:
                paint(bg)
                dots.pack_forget()
                right.pack(side="right", before=title)
        row.bind("<Enter>", enter)
        row.bind("<Leave>", leave)
        for w in parts:
            self._wheel(w)
            if w is not dots:
                w.bind("<ButtonRelease-1>", lambda _e: click())
            if menu:
                w.bind("<Button-3>", lambda e: self._popup(menu(), e))
        if menu:
            dots.bind("<ButtonRelease-1>", lambda e: self._popup(menu(), e))

    def pick(self, id):
        if id is not None and id != self.current:
            self.on_talk("select", id)
        elif id is not None:
            self.clear_search()

    # ---- the menu of one conversation
    def options(self, id):
        """The menu for this conversation."""
        menu, talk = self._menu(self), next((t for t in self.talks if t.id == id), Talk(id, "", 0.0))
        menu.add_command(label="Unpin" if talk.pinned else "Pin", command=lambda: self.on_talk("pin", id, not talk.pinned))
        menu.add_command(label="Rename", command=lambda: self._start("editing", id))
        folder = self._menu(menu)
        for name in self.folders():
            if name != talk.folder:
                folder.add_command(label=cut(name, self.look, 320), command=lambda name=name: self._put_in(id, name))
        folder.add_command(label="New folder\u2026", command=lambda: self._start("editing", id, for_folder=True))
        if talk.folder:
            folder.add_command(label="No folder", command=lambda: self._put_in(id, ""))
        menu.add_cascade(label="Move to folder", menu=folder)
        others = [t for t in self.talks if t.id not in (None, id) and not t.kind][:IN_MENU]
        if others and not talk.kind:  # (the check-ins stay on their own)
            into = self._menu(menu)
            for other in others:
                into.add_command(label=cut(other.name, self.look, 320), command=lambda other=other.id: self.on_talk("merge", id, other))
            menu.add_cascade(label="Merge into", menu=into)
        menu.add_command(label="Delete", command=lambda: self._start("asking", id))
        return menu

    def folder_options(self, name):
        menu = self._menu(self)
        menu.add_command(label="New conversation here", command=lambda: self.on_talk("new", None, name))
        menu.add_command(label="Rename", command=lambda: self._start("editing", ("folder", name)))
        menu.add_command(label="Remove folder, keep conversations", command=lambda: self._rename_folder(name, ""))
        return menu

    def _menu(self, parent):
        return tk.Menu(parent, bg=CARD, fg=TEXT, activebackground=ACCENT_SOFT, activeforeground=TEXT, font=self.look, tearoff=0, relief="flat", bd=0)

    def _popup(self, menu, event):
        if self.menu is not None:
            self.menu.destroy()
        self.menu = menu
        self.menu.tk_popup(event.x_root, event.y_root)

    def _start(self, what, id, for_folder=False):
        self.asking, self.editing, self.for_folder = None, None, for_folder
        setattr(self, what, id)
        self._draw()
        row = self.heads.get(id[1]) if isinstance(id, tuple) else self.rows.get(id)
        if row is not None:
            self._see(row)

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

    def _edit(self, row, id, name, save):
        """A box to type a name in, instead of the name. save(text) is called when it's a different one."""
        box = self.entry = tk.Entry(row, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", font=self.look, highlightthickness=1,
                                    highlightbackground=BORDER, highlightcolor=ACCENT)
        box.insert(0, name)
        box.pack(fill="x")

        def done(keep):
            if self.editing != id:
                return "break"
            text = box.get().strip()
            self._stop()
            if keep and text and text != name:
                save(text)
            return "break"
        box.bind("<Return>", lambda _e: done(True))
        box.bind("<KP_Enter>", lambda _e: done(True))
        box.bind("<Escape>", lambda _e: done(False))
        box.bind("<FocusOut>", lambda _e: done(True))
        box.after_idle(lambda: box.winfo_exists() and (box.focus_force(), box.select_range(0, "end")))
