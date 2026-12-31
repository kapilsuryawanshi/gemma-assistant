"""The overview in the sidebar: tabs with everything the assistant keeps and does for you, in the place of the conversation.

What's in it comes from tracked.py. The panel asks for the tab that's showing, again every few seconds, and draws it when
something changed. Point at an entry for its menu (the three dots, or a right click), like in the list of conversations.
Use it only from the face window's thread.
"""

import tkinter as tk
from tkinter import font as tkfont

from talklist import cut
from tracked import TABS

BG, CARD, BORDER = "#10131A", "#242A35", "#343B49"
TEXT, SOFT, MUTED = "#E6EAF0", "#C9D1DC", "#9AA4B2"
ACCENT, ACCENT_SOFT, WARN = "#6EE1FF", "#173842", "#FFC864"
LOOK_EVERY = 3000     # ms between two looks at whether something changed


class Overview(tk.Frame):
    def __init__(self, parent, font, scale, ask, act, fill):
        """ask(tab): wants what's in a tab, which comes with show(). act(action): does it, and what came of it comes with
        said(). fill(text): puts text in the text box, for you to finish."""
        super().__init__(parent, bg=BG)
        self.k, self.ask, self.act, self.fill = scale, ask, act, fill
        self.look, self.small, self.bold = tkfont.Font(font=font(10)), tkfont.Font(font=font(8)), tkfont.Font(font=font(8, "bold"))
        self.tab, self.pages = TABS[0][0], {}   # what was in each tab the last time
        self.turned = {}                        # {(tab, section): open}, for those that you opened or closed
        self.job = self.menu = None
        self.rows = []
        top = tk.Frame(self, bg=BG)
        top.bind("<Configure>", lambda e: self._fit_tabs(e.width, font))
        top.pack(fill="x", pady=(8, 0))
        self.tabs = {}
        for id, name in TABS:
            label = self.tabs[id] = tk.Label(top, text=name, bg=BG, fg=MUTED, font=font(9), cursor="hand2", bd=0, padx=0, pady=round(4 * scale))
            label.line = tk.Frame(top, bg=BG, height=max(2, round(2 * scale)))
            column = len(self.tabs) - 1
            label.grid(row=0, column=column)
            label.line.grid(row=1, column=column, sticky="ew", padx=round(3 * scale))
            top.columnconfigure(column, weight=1)
            label.bind("<ButtonRelease-1>", lambda _e, id=id: self.open(id))
            label.bind("<Enter>", lambda _e, label=label: label.configure(fg=TEXT))
            label.bind("<Leave>", lambda _e: self._light())
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")
        self.foot = tk.Frame(self, bg=BG)
        self.told = tk.Label(self.foot, bg=BG, fg=SOFT, font=font(9), anchor="w", justify="left")
        self.undo = tk.Label(self.foot, text="Undo", bg=BG, fg=ACCENT, font=font(9, "underline"), cursor="hand2")
        self.undo.bind("<ButtonRelease-1>", lambda _e: self._undo())
        self.back = None        # takes back what you did last
        tk.Frame(self, bg=BORDER, height=1).pack(side="bottom", fill="x", pady=(6, 4))  # divides it from the text box
        box = self.box = tk.Frame(self, bg=BG)
        box.pack(fill="both", expand=True)
        self.bar = tk.Scrollbar(box, orient="vertical")
        self.canvas = tk.Canvas(box, bg=BG, highlightthickness=0, bd=0, width=1, height=1, yscrollcommand=self._scrolled)
        self.bar.configure(command=self.canvas.yview)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inside = tk.Frame(self.canvas, bg=BG)
        self.window = self.canvas.create_window(0, 0, anchor="nw", window=self.inside)
        self.canvas.bind("<Configure>", self._resized)
        self.inside.bind("<Configure>", lambda _e: self._bounds())
        self._wheel(self.canvas)
        self.width = 0

    # ---------------------------------------------------------------- showing
    def open(self, tab=None):
        """Shows this tab, or the one that you looked at last."""
        moved = bool(tab) and tab != self.tab
        self.tab = tab or self.tab
        if moved:
            self._say("")
        self._light()
        self._draw()
        if moved:
            self.canvas.yview_moveto(0)
        self._look()

    def close(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        self._say("")

    def _look(self):
        """Asks for what's in the tab now, and again in a moment."""
        if self.job is not None:
            self.after_cancel(self.job)
        self.job = self.after(LOOK_EVERY, self._look)
        self.ask(self.tab)

    def show(self, tab, sections):
        """What's in a tab (see Tracked.page)."""
        if self.pages.get(tab) != sections:
            self.pages[tab] = sections
            if tab == self.tab:
                self._draw()

    def _light(self):
        for id, label in self.tabs.items():
            label.configure(fg=ACCENT if id == self.tab else MUTED)
            label.line.configure(bg=ACCENT if id == self.tab else BG)

    def _fit_tabs(self, width, font):
        """In a narrow sidebar the names get smaller."""
        size = next((n for n in (9, 8, 7) if sum(tkfont.Font(font=font(n)).measure(name) for _, name in TABS) + 8 * self.k * len(TABS) <= width), 7)
        for label in self.tabs.values():
            label.configure(font=font(size))

    # ---------------------------------------------------------------- drawing
    def _resized(self, e):
        self.canvas.itemconfigure(self.window, width=e.width)
        if e.width != self.width:
            self.width = e.width
            self._draw()
        self._bounds()

    def _bounds(self):
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), max(self.inside.winfo_reqheight(), self.canvas.winfo_height())))

    def _scrolled(self, first, last):
        """The scroll bar covers the edge of the list instead of taking room, so that nothing moves when it appears."""
        self.bar.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.bar.place_forget()
        else:
            self.bar.place(relx=1, rely=0, relheight=1, anchor="ne", width=round(10 * self.k))

    def _wheel(self, widget):
        widget.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        widget.bind("<Button-4>", lambda _e: self.canvas.yview_scroll(-1, "units"))
        widget.bind("<Button-5>", lambda _e: self.canvas.yview_scroll(1, "units"))

    def _draw(self):
        if self.width < 50:
            return  # it isn't on the screen yet
        top = self.canvas.yview()[0] * max(1, self.inside.winfo_reqheight())
        for child in self.inside.winfo_children():
            child.destroy()
        self.rows, self.heads = [], {}
        for n, section in enumerate(self.pages.get(self.tab, ())):
            self._section(section, first=n == 0)
        self.inside.update_idletasks()
        self._bounds()
        self.canvas.yview_moveto(top / max(1, self.inside.winfo_reqheight()))  # where you were

    def _section(self, s, first=False):
        key = (self.tab, s.key or s.title)
        folds, is_open = s.folded, self.turned.get(key, not s.folded)
        head = self.heads[key[1]] = tk.Frame(self.inside, bg=BG, cursor="hand2" if folds else "")
        head.pack(fill="x", pady=(round((10 if first or not folds else 6) * self.k), round(2 * self.k)))
        room = self.width - round(24 * self.k)
        for action in reversed(s.links):
            link = tk.Label(head, text=action.label, bg=BG, fg=ACCENT, font=self.small, cursor="hand2")
            link.pack(side="right", padx=(8, round(12 * self.k)), anchor="n")
            link.bind("<ButtonRelease-1>", lambda _e, action=action: self._do(action))
            room -= link.winfo_reqwidth() + 8
        if folds:
            words = [tk.Label(head, text="\u25be" if is_open else "\u25b8", bg=BG, fg=MUTED, font=self.look)]
            words[0].pack(side="left", anchor="n", padx=(0, round(4 * self.k)))
            lines = tk.Frame(head, bg=BG)
            lines.pack(side="left", fill="x", expand=True)
            words += [lines, tk.Label(lines, text=s.title, bg=BG, fg=TEXT, font=self.look, anchor="w", justify="left", wraplength=room - 16)]
        else:
            lines, words = head, []
            words.append(tk.Label(head, text=s.title.upper(), bg=BG, fg=MUTED, font=self.bold, anchor="w", justify="left", wraplength=room))
        words[-1].pack(fill="x")
        if s.detail:
            words.append(tk.Label(lines, text=s.detail, bg=BG, fg=MUTED, font=self.small, anchor="w", justify="left", wraplength=room - 16))
            words[-1].pack(fill="x")
        for w in (head, *words):
            self._wheel(w)
            if folds:
                w.bind("<ButtonRelease-1>", lambda _e: self._fold(key, not is_open))
        if is_open:
            for item in s.items:
                self._row(item, indent=round(14 * self.k) if folds else 0)

    def _fold(self, key, is_open):
        self.turned[key] = is_open
        self._draw()

    def _row(self, item, indent):
        opens = (lambda: self.open(item.tab)) if item.tab else None
        row = tk.Frame(self.inside, bg=BG, padx=round(6 * self.k), pady=round(4 * self.k), cursor="hand2" if opens else "")
        row.pack(fill="x", padx=(indent, round(10 * self.k)))
        row.item = item
        self.rows.append(row)
        parts, room = [row], self.width - indent - round(26 * self.k)
        if item.tick:
            box = row.tick = tk.Label(row, text="\u2713" if item.off else "\u25cb", bg=BG, fg=MUTED if item.off else ACCENT, font=self.look, cursor="hand2", width=2, bd=0, padx=0, pady=0)
            box.grid(row=0, column=0, sticky="n", padx=(0, round(4 * self.k)))
            box.bind("<ButtonRelease-1>", lambda _e: (box.configure(text="\u25cb" if item.off else "\u2713"), self._do(item.tick)))
            room -= box.winfo_reqwidth() + round(4 * self.k)
            parts.append(box)
        row.columnconfigure(1, weight=1)
        side = tk.Frame(row, bg=BG, width=1, height=1)   # a time, or the three dots while you point at it
        side.grid(row=0, column=2, sticky="ne", padx=(round(8 * self.k), 0))
        right = tk.Label(side, text=cut(item.right, self.small, room // 2), bg=BG, fg=WARN if item.late else MUTED, font=self.small, bd=0, padx=0)
        dots = row.dots = tk.Label(side, text="\u22ef", bg=BG, fg=TEXT, font=self.look, cursor="hand2", bd=0, padx=2, pady=0)
        wide = max(right.winfo_reqwidth(), dots.winfo_reqwidth() if item.actions else 0)
        side.configure(width=wide, height=self.look.metrics("linespace"))
        side.pack_propagate(False)
        right.pack(side="right")
        room -= wide + round(8 * self.k)
        title = tk.Label(row, text=item.title, bg=BG, fg=MUTED if item.off else TEXT, font=self.look, anchor="w", justify="left", wraplength=max(80, room), bd=0, padx=0, pady=0)
        title.grid(row=0, column=1, sticky="ew")
        parts += [side, right, dots, title]
        if item.detail:
            detail = tk.Label(row, text=item.detail, bg=BG, fg=MUTED, font=self.small, anchor="w", justify="left", wraplength=max(80, room), bd=0, padx=0, pady=0)
            detail.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(round(2 * self.k), 0))
            parts.append(detail)
        if item.link:
            link = row.link = tk.Label(row, text=cut(item.link.label, self.small, max(80, room)), bg=BG, fg=ACCENT, font=self.small, anchor="w", cursor="hand2", bd=0, padx=0, pady=0)
            link.grid(row=2, column=1, columnspan=2, sticky="w", pady=(round(2 * self.k), 0))
            link.bind("<ButtonRelease-1>", lambda _e: self._do(item.link))
            parts.append(link)
        inside = parts
        if item.buttons:
            choice = tk.Frame(row, bg=BG)
            choice.grid(row=3, column=1, columnspan=2, sticky="w", pady=(round(5 * self.k), round(2 * self.k)))
            parts.append(choice)
            row.buttons = [tk.Label(choice, text=b.label, bg=ACCENT_SOFT if n == 0 else BORDER, fg=ACCENT if n == 0 else TEXT, font=self.small, cursor="hand2", bd=0,
                                    padx=round(10 * self.k), pady=round(3 * self.k)) for n, b in enumerate(item.buttons)]
            for label, b in zip(row.buttons, item.buttons):
                label.pack(side="left", padx=(0, round(6 * self.k)))
                label.bind("<ButtonRelease-1>", lambda _e, b=b: self._do(b))
                self._wheel(label)
            inside = parts + row.buttons  # (they keep their own color)

        def paint(color):
            for w in parts:
                w.configure(bg=color)

        def enter(_e):
            paint(CARD)
            if item.actions:
                right.pack_forget()
                dots.pack(side="right")

        def leave(e):
            if row.winfo_containing(e.x_root, e.y_root) not in inside:
                paint(BG)
                dots.pack_forget()
                right.pack(side="right")
        for w in parts:
            self._wheel(w)
            if opens and w is not dots:
                w.bind("<ButtonRelease-1>", lambda _e: opens())
            if item.actions:
                w.bind("<Button-3>", lambda e: self._popup(item, e))
        if item.actions or opens:
            row.bind("<Enter>", enter)
            row.bind("<Leave>", leave)
        dots.bind("<ButtonRelease-1>", lambda e: self._popup(item, e))

    # ---------------------------------------------------------------- doing something
    def options(self, item):
        menu = tk.Menu(self, bg=CARD, fg=TEXT, activebackground=ACCENT_SOFT, activeforeground=TEXT, font=self.look, tearoff=0, relief="flat", bd=0)
        for action in item.actions:
            menu.add_command(label=action.label, command=lambda action=action: self._do(action))
        return menu

    def _popup(self, item, event):
        if self.menu is not None:
            self.menu.destroy()
        self.menu = self.options(item)
        self.menu.tk_popup(event.x_root, event.y_root)

    def _do(self, action):
        if action.fill:
            self.fill(action.fill)
        else:
            if action.wait:
                self._say(action.wait)
            self.act(action.run)

    def said(self, text, back=None):
        """What came of it. back(): takes it back."""
        self._say(text, back)
        self._look()

    def _say(self, text, back=None):
        self.back = back
        self.undo.pack_forget()
        self.told.pack_forget()
        if not text:
            self.foot.pack_forget()
            return
        if back:
            self.undo.pack(side="right", padx=(8, 0))
        self.told.configure(text=text, wraplength=max(80, self.width - round(60 * self.k)))
        self.told.pack(side="left", fill="x", expand=True)
        self.foot.pack(side="bottom", fill="x", pady=(4, 0), before=self.box)

    def _undo(self):
        back, self.back = self.back, None
        if back:
            self.act(back)
