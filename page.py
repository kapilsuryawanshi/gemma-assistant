"""The window with the page about the conversation (conversation.md): it follows along while you talk.

Only the file is read here, so the window can't get in the way of the assistant. When the conversation is over,
the page stays readable until the next one has a page. Use it only from the face window's thread.
"""

import os
import re
import subprocess
import sys
import tkinter as tk

from formatted import MUTED, Formatted

BG, BORDER, TEXT, ACCENT = "#10131A", "#343B49", "#E6EAF0", "#6EE1FF"
LOOK_EVERY = 700        # ms between two looks at the file
EMPTY = "Nothing here yet. While you talk, what the conversation comes to is written down here, at quiet moments."
OVER = "This conversation is over. Its page is with the earlier ones."


def open_outside(path):
    """In whatever program opens this kind of file (or folder)."""
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


class PageWindow(Formatted):
    def __init__(self, root, path, title, font):
        self.path, self.font, self.text, self.job = path, font, None, None
        w = self.win = tk.Toplevel(root)
        w.withdraw()
        w.title(title)
        w.configure(bg=BG)
        w.minsize(320, 240)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda _e: self.close())
        foot = tk.Frame(w, bg=BG, padx=18, pady=10)
        foot.pack(side="bottom", fill="x")
        self.file_link = self._link(foot, "Open the file", lambda: self._outside(self.path))
        self._link(foot, "Earlier conversations", lambda: self._outside(self.path.with_name("conversations"))).pack(side="right")
        self.status = tk.Label(w, bg=BG, fg=MUTED, font=font(9), anchor="w", justify="left", padx=18)
        self.status.pack(side="bottom", fill="x")
        box = tk.Frame(w, bg=BG)
        box.pack(fill="both", expand=True)
        bar = tk.Scrollbar(box, orient="vertical")
        self.out = tk.Text(box, wrap="word", width=58, height=26, bg=BG, fg=TEXT, relief="flat", bd=0, padx=18, pady=14,
                           font=font(10), highlightthickness=0, cursor="arrow", selectbackground="#2E5560", spacing3=3,
                           state="disabled", yscrollcommand=bar.set)
        bar.configure(command=self.out.yview)
        bar.pack(side="right", fill="y")
        self.out.pack(side="left", fill="both", expand=True)
        self.out.bind("<Button-1>", lambda _e: self.out.focus_set(), add="+")  # so Ctrl+C copies a selection
        self._format_tags()
        self.out.tag_configure("h", foreground=ACCENT)
        self.out.tag_configure("title", font=font(15, "bold"))
        self.out.tag_configure("note", foreground=MUTED, font=font(9))

    def _link(self, parent, text, command):
        link = tk.Label(parent, text=text, bg=BG, fg=ACCENT, font=self.font(9, "underline"), cursor="hand2")
        link.bind("<ButtonRelease-1>", lambda _e: command())
        return link

    def _outside(self, path):
        try:
            open_outside(path)
        except OSError as e:  # no program for this kind of file, for example
            self.status.configure(text=f"Couldn't open it: {e.strerror or e}")

    def open(self, beside=None):
        """beside: the quick bar's window, to sit to the left of."""
        self.text = None  # so an old page from an earlier talk doesn't come back
        self.look()
        w = self.win
        if beside is not None and w.state() == "withdrawn":
            w.update_idletasks()
            x = beside.winfo_rootx() - w.winfo_reqwidth() - 12
            y = beside.winfo_rooty() + beside.winfo_height() - w.winfo_reqheight()
            w.geometry(f"+{max(8, x)}+{max(8, y)}")
        w.deiconify()
        w.lift()

    def close(self):
        if self.job is not None:
            self.win.after_cancel(self.job)
            self.job = None
        self.win.withdraw()

    def look(self):
        """Shows what's in the file now, if that changed, and looks again in a moment."""
        if self.job is not None:
            self.win.after_cancel(self.job)
        self.job = self.win.after(LOOK_EVERY, self.look)
        try:
            text = self.path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            text = ""
        except (OSError, UnicodeDecodeError):
            return  # it's being written: the next look has it
        if text:
            if not self.file_link.winfo_manager():
                self.file_link.pack(side="left")
            self.status.configure(text="")
        else:
            self.file_link.pack_forget()
            if self.text:
                self.status.configure(text=OVER)
                return
        if text != self.text:
            self.text = text
            self._write(text or f"_{EMPTY}_")

    def _write(self, text):
        o, top = self.out, self.out.yview()[0]
        o.configure(state="normal")
        o.delete("1.0", "end")
        title, note = re.match(r"#\s+(.*)", text), re.search(r"^_(.*)_$", text, re.M)
        if title:
            o.insert("end", title[1] + "\n", "title")
        if note:
            o.insert("end", note[1] + "\n", "note")
        o.mark_set("answer", "end-1c")
        o.mark_gravity("answer", "left")
        self._render(re.sub(r"\n{2,}(?!#)", "\n", text[max(m.end() for m in (title, note) if m) if title or note else 0:].strip()))
        o.configure(state="disabled")
        o.yview_moveto(top)  # where you were reading
