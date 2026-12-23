"""
chat.py - the chat window: a focused working session with the assistant.

    Open it ......... double-click the face, press Expand in the quick bar, right-click the face
                      or the tray icon -> Open chat, or say "open the chat"
    A session ....... opening the window starts one. What's said and typed in it, and only that,
                      is what the assistant has in mind (its personality and what it knows about
                      you still apply). The last 10 exchanges go to the model; older ones stay on
                      screen.
    End session ..... closing the window. The assistant goes back to normal. Reopen within
                      5 minutes and the session continues; after that, a one-line summary goes
                      into the journal (untick the box to skip it).
    Talking ......... hold Right Ctrl (or say the wake word) while the window is open: what you
                      say joins the session and the answer is spoken as well as written. Typed
                      messages get written answers, unless "Read replies aloud" is ticked.
    Pictures ........ paste one, Attach..., Capture area, or the camera (needs opencv-python).
                      While the camera is on, every message you send, typed or spoken, takes a
                      fresh picture of what it sees. No snapshot button to press.

The assistant's name (shown in the title and labels) comes from the assistant: see --name.
Everything here runs in the face window's tkinter thread: face.Face passes calls in.
"""

import os
import re
import tkinter as tk
from datetime import datetime
from tkinter import filedialog

from quickbar import (ACCENT, BG, BORDER, CARD, ERROR, IMAGE_FILES, MAX_FILE_CHARS, MAX_IMAGES,
                      MUTED, ON_ACCENT, PANEL, SOFT, TEXT, TEXT_FILES, WARN, Camera, _short,
                      bring_to_front, image_to_b64, pick_screen_area)

try:
    from PIL import Image, ImageGrab, ImageTk
except ImportError:
    Image = ImageGrab = ImageTk = None

try:
    import cv2  # optional: the camera
except ImportError:
    cv2 = None

SIDE = "#0F1217"
USER_BG = "#1F3A44"
INLINE = re.compile(r"(\*\*[^*\n]+\*\*|`[^`\n]+`)")
CAM_OFF_NOTE = "Turn it on and every message you send includes what it sees. Frames stay on this computer."
CAM_ON_NOTE = ("On: each message you send, typed or spoken, takes a fresh picture from it. "
               "Frames stay on this computer.")
# the Camera class lives in quickbar.py, so the bar and this window share one webcam


class ChatWindow:
    """The window. Create it and call its methods only from the tkinter thread."""

    def __init__(self, root, dpi, on_send, on_cancel, on_end, on_speak, open_flag=None,
                 camera_index=0, keep_exchanges=10, camera=None, name="Assistant"):
        self.root, self.s = root, dpi
        self.name = name
        self.on_send, self.on_cancel, self.on_end, self.on_speak = on_send, on_cancel, on_end, on_speak
        self.open_flag = open_flag
        self.keep = keep_exchanges
        self.shown = False
        self.busy = False
        self.images = []        # pending attachments: (label, picture, base64)
        self.photos = []        # keeps the conversation's thumbnails alive
        self.answer = ""
        self.camera = camera if camera is not None else Camera(camera_index)
        self.cam_photo = None
        self.cam_ticking = False
        family = "Segoe UI" if os.name == "nt" else "DejaVu Sans"
        self.font = lambda size, weight="normal": (family, size, weight)
        self._build()

    def px(self, n):
        return int(n * self.s)

    # ------------------------------------------------------------ building
    def _button(self, parent, text, command, primary=False, small=False, bg=None):
        base = bg or PANEL
        return tk.Button(
            parent, text=text, command=command, relief="flat", bd=0, cursor="hand2",
            bg=ACCENT if primary else base, fg=ON_ACCENT if primary else SOFT,
            activebackground="#B5F0FF" if primary else CARD,
            activeforeground=ON_ACCENT if primary else TEXT,
            font=self.font(9 if small else 10, "bold" if primary else "normal"),
            padx=8 if small else 12, pady=1 if small else 4, highlightthickness=0)

    def _label(self, parent, text="", fg=TEXT, size=10, weight="normal", bg=None, **kw):
        return tk.Label(parent, text=text, bg=bg or parent["bg"], fg=fg, font=self.font(size, weight), **kw)

    def _build(self):
        w = self.win = tk.Toplevel(self.root)
        w.withdraw()
        w.title(f"{self.name} - chat")
        w.configure(bg=BG)
        w.geometry(f"{self.px(1040)}x{self.px(740)}")
        w.minsize(self.px(700), self.px(480))
        w.protocol("WM_DELETE_WINDOW", self.end)

        head = tk.Frame(w, bg=SIDE, padx=16, pady=10)
        head.pack(fill="x")
        self._label(head, self.name, size=12, weight="bold").pack(side="left")
        self.state_lbl = self._label(head, "", fg=WARN, size=9)
        self.state_lbl.pack(side="left", padx=(12, 0))
        self.session_lbl = self._label(head, "", fg=SOFT, size=9)
        self.session_lbl.pack(side="left", padx=(12, 0))
        self._button(head, "End session", self.end, bg=SIDE).pack(side="right")
        self._label(head, f"last {self.keep} exchanges in context", fg=MUTED, size=8).pack(side="right", padx=(0, 14))
        tk.Frame(w, bg=BORDER, height=1).pack(fill="x")

        main = tk.Frame(w, bg=BG)
        main.pack(fill="both", expand=True)
        side = tk.Frame(main, bg=SIDE, width=self.px(300), padx=16, pady=14)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)
        tk.Frame(main, bg=BORDER, width=1).pack(side="right", fill="y")
        center = tk.Frame(main, bg=BG)
        center.pack(side="left", fill="both", expand=True)

        # the conversation
        conv = tk.Frame(center, bg=BG)
        conv.pack(fill="both", expand=True, padx=(20, 0), pady=(10, 0))
        self.log = tk.Text(conv, wrap="word", bg=BG, fg=TEXT, relief="flat", bd=0, highlightthickness=0,
                           font=self.font(11), padx=4, pady=4, cursor="arrow", state="disabled",
                           spacing1=2, spacing3=2, selectbackground="#2E5560", width=10, height=5)
        bar = tk.Scrollbar(conv, command=self.log.yview)
        self.log.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self._tags()

        # the composer
        outer = tk.Frame(center, bg=BG, padx=20, pady=14)
        outer.pack(fill="x")
        ring = tk.Frame(outer, bg=BORDER)
        ring.pack(fill="x")
        box = tk.Frame(ring, bg=PANEL, padx=10, pady=8)
        box.pack(fill="x", padx=1, pady=1)
        self.attach_row = tk.Frame(box, bg=PANEL)
        self.attach_row.pack(fill="x")
        self.input = tk.Text(box, height=3, wrap="word", bg=PANEL, fg=TEXT, insertbackground=TEXT,
                             relief="flat", bd=0, font=self.font(11), highlightthickness=0, undo=True,
                             selectbackground="#2E5560", width=10)
        self.input.pack(fill="x")
        self.input.bind("<Return>", self._enter)
        self.input.bind("<KP_Enter>", self._enter)
        self.input.bind("<<Paste>>", self._paste)
        tools = tk.Frame(box, bg=PANEL)
        tools.pack(fill="x", pady=(6, 0))
        self._button(tools, "Attach\u2026", self._attach, bg=CARD).pack(side="left")
        self._button(tools, "Capture area", self._capture, bg=CARD).pack(side="left", padx=(6, 0))
        self.cam_tool = self._button(tools, "Camera", self._camera_toggle, bg=CARD)
        self.cam_tool.pack(side="left", padx=(6, 0))
        self.send_btn = self._button(tools, "Send", self._send_or_stop, primary=True)
        self.send_btn.pack(side="right")
        self.read_aloud = tk.BooleanVar(value=False)
        tk.Checkbutton(tools, text="Read replies aloud", variable=self.read_aloud, bg=PANEL, fg=SOFT,
                       selectcolor=PANEL, activebackground=PANEL, activeforeground=TEXT, bd=0,
                       highlightthickness=0, font=self.font(9)).pack(side="right", padx=(0, 12))
        self._label(outer, "Enter sends \u00b7 Shift+Enter for a new line \u00b7 hold Right Ctrl to talk",
                    fg=MUTED, size=8).pack(anchor="w", pady=(4, 0))
        self.note = self._label(outer, "", fg=WARN, size=9, justify="left", anchor="w",
                                wraplength=self.px(600))

        # the side panel: camera, then what happens when the session ends
        self._label(side, "Camera", size=10, weight="bold").pack(anchor="w")
        cam_box = tk.Frame(side, bg="#000000", width=self.px(268), height=self.px(200))
        cam_box.pack(fill="x", pady=(8, 8))
        cam_box.pack_propagate(False)
        self.cam_view = tk.Label(cam_box, bg="#000000", fg=MUTED, font=self.font(9), justify="center",
                                 text="Camera is off" if cv2 is not None else
                                 "The camera needs opencv-python:\npip install opencv-python")
        self.cam_view.pack(fill="both", expand=True)
        cam_buttons = tk.Frame(side, bg=SIDE)
        cam_buttons.pack(fill="x")
        self.cam_btn = self._button(cam_buttons, "Turn on", self._camera_toggle, bg=CARD)
        if cv2 is not None:
            self.cam_btn.pack(side="left")
        self.cam_note = self._label(side, CAM_OFF_NOTE, fg=MUTED, size=8, justify="left",
                                    wraplength=self.px(260))
        self.cam_note.pack(anchor="w", pady=(8, 0))

        tk.Frame(side, bg=SIDE).pack(fill="both", expand=True)
        tk.Frame(side, bg=BORDER, height=1).pack(fill="x", pady=(0, 12))
        self._label(side, "WHEN THIS SESSION ENDS", fg=MUTED, size=8, weight="bold").pack(anchor="w")
        self._label(side, f"This conversation leaves {self.name}'s working context, and {self.name} "
                    "goes back to normal.", fg=SOFT, size=9, justify="left",
                    wraplength=self.px(260)).pack(anchor="w", pady=(6, 6))
        self.save_journal = tk.BooleanVar(value=True)
        tk.Checkbutton(side, text="Save a short summary to the journal", variable=self.save_journal, bg=SIDE,
                       fg=TEXT, selectcolor=SIDE, activebackground=SIDE, activeforeground=TEXT, bd=0,
                       highlightthickness=0, font=self.font(9)).pack(anchor="w")
        self._label(side, "Reopen within 5 minutes to continue this session.", fg=MUTED, size=8,
                    justify="left", wraplength=self.px(260)).pack(anchor="w", pady=(6, 0))

    def _tags(self):
        L, px = self.log, self.px
        L.tag_configure("a", lmargin1=px(4), lmargin2=px(4), rmargin=px(110))
        L.tag_configure("u", background=USER_BG, lmargin1=px(170), lmargin2=px(170), rmargin=px(16),
                        spacing1=px(3), spacing3=px(3))
        L.tag_configure("meta", foreground=MUTED, font=self.font(8), spacing1=px(14), lmargin1=px(4))
        L.tag_configure("meta_u", foreground=MUTED, font=self.font(8), spacing1=px(14), justify="right",
                        rmargin=px(16))
        L.tag_configure("img_u", justify="right", rmargin=px(16))
        L.tag_configure("note", foreground=MUTED, font=self.font(9), justify="center",
                        spacing1=px(10), spacing3=px(6))
        L.tag_configure("bullet", lmargin1=px(16), lmargin2=px(30))
        L.tag_configure("h", font=self.font(12, "bold"), spacing1=px(6))
        L.tag_configure("b", font=self.font(11, "bold"))
        L.tag_configure("code", font=("Consolas", 10), background=PANEL)
        L.tag_configure("err", foreground=ERROR)
        L.tag_configure("pending", foreground=MUTED)

    # ------------------------------------------------------------ opening and ending
    def open(self, info):
        """info: entries to show (the session so far), when it started, whether it's continuing."""
        started = info.get("started", "")
        self.session_lbl.configure(text=("Session \u00b7 continued, started " if info.get("continued")
                                         else "Session \u00b7 started ") + started)
        if not (self.shown and self.busy):
            self._render_all(info.get("entries", []), started, info.get("continued"))
        self.shown = True
        if self.open_flag is not None:
            self.open_flag.set()
        bring_to_front(self.win)
        self.input.focus_set()

    def end(self):
        """End session (the window's close button too)."""
        if self.busy:
            self.on_cancel()
            self.busy = False
            self.send_btn.configure(text="Send")
        self._camera_off()
        self.shown = False
        if self.open_flag is not None:
            self.open_flag.clear()
        self.win.withdraw()
        self.on_end(bool(self.save_journal.get()))

    def _render_all(self, entries, started, continued):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.photos = []
        self.add_note(f"Session started {started} \u00b7 {self.name}'s memory and reminders apply, "
                      "earlier chatter doesn't")
        for e in entries:
            if e["role"] == "note":
                self.add_note(e["text"])
            elif e["role"] == "user":
                n = e.get("images", 0)
                text = e.get("text", "")
                if n:
                    text = f"[{n} picture{'s' if n > 1 else ''}] " + text
                self.add_user(text, e.get("spoken"), when=e.get("time"))
            else:
                self._write(f"{self.name} \u00b7 {e.get('time', '')}\n", ("meta",))
                self._render(e["text"])
                self._message_buttons(e["text"])
        if continued:
            self.add_note("Continued")

    # ------------------------------------------------------------ the conversation
    def _write(self, text, tags=()):
        self.log.configure(state="normal")
        self.log.insert("end", text, tags)
        self.log.configure(state="disabled")

    def _scroll(self):
        self.log.see("end")

    def add_note(self, text):
        self._write(text + "\n", ("note",))
        self._scroll()

    def add_user(self, text, spoken=False, images=(), when=None):
        when = when or datetime.now().strftime("%H:%M")
        self._write("You" + (" \u00b7 spoken" if spoken else "") + f" \u00b7 {when}\n", ("meta_u",))
        for img in images:
            self._thumb(img)
        if text:
            self._write(text.rstrip() + "\n", ("u",))
        self._scroll()

    def _thumb(self, img):
        if ImageTk is None:
            return
        th = img.copy()
        th.thumbnail((self.px(240), self.px(170)))
        photo = ImageTk.PhotoImage(th)
        self.photos.append(photo)
        self.log.configure(state="normal")
        start = self.log.index("end-1c")
        self.log.image_create("end", image=photo)
        self.log.insert("end", "\n")
        self.log.tag_add("img_u", start, "end-1c")
        self.log.configure(state="disabled")

    def _render(self, text):
        """Show an answer with simple formatting: **bold**, `code`, lists, headings, code blocks."""
        in_code = False
        for line in text.rstrip().split("\n"):
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                self._write(line + "\n", ("a", "code"))
                continue
            m = re.match(r"\s*#{1,6}\s+(.*)", line)
            if m:
                self._inline(m.group(1), ("a", "h"))
                self._write("\n", ("a",))
                continue
            m = re.match(r"\s*(?:[-*\u2022]|(\d+[.)]))\s+(.*)", line)
            if m:
                self._write((m.group(1) or "\u2022") + "  ", ("a", "bullet"))
                self._inline(m.group(2), ("a", "bullet"))
                self._write("\n", ("a", "bullet"))
                continue
            self._inline(line, ("a",))
            self._write("\n", ("a",))

    def _inline(self, line, tags):
        for part in INLINE.split(line):
            if not part:
                continue
            if len(part) > 4 and part.startswith("**") and part.endswith("**"):
                self._write(part[2:-2], tags + ("b",))
            elif len(part) > 2 and part.startswith("`") and part.endswith("`"):
                self._write(part[1:-1], tags + ("code",))
            else:
                self._write(part, tags)

    def _message_buttons(self, text):
        row = tk.Frame(self.log, bg=BG)
        self._button(row, "Copy", lambda: self._copy(text), small=True).pack(side="left")
        self._button(row, "Speak it", lambda: self.on_speak(text), small=True).pack(side="left", padx=(6, 0))
        self.log.configure(state="normal")
        self.log.window_create("end", window=row, padx=self.px(4))
        self.log.insert("end", "\n", ("a",))
        self.log.configure(state="disabled")

    def _copy(self, text):
        self.win.clipboard_clear()
        self.win.clipboard_append(text)
        self.status("Copied")
        self.win.after(1500, lambda: self.status("") if not self.busy else None)

    # ------------------------------------------------------------ answers (calls from the assistant)
    def begin(self):
        self.busy = True
        self.answer = ""
        self.send_btn.configure(text="Stop")
        self._write(f"{self.name} \u00b7 {datetime.now():%H:%M}\n", ("meta",))
        self.log.mark_set("answer", "end-1c")
        self.log.mark_gravity("answer", "left")
        self._write("\u2026", ("a", "pending"))
        self._scroll()

    def stream(self, fragment):
        if not self.busy:
            return
        if not self.answer:
            fragment = fragment.lstrip()
            self.log.configure(state="normal")
            self.log.delete("answer", "end-1c")  # the "..." placeholder
            self.log.configure(state="disabled")
        self.answer += fragment
        at_bottom = self.log.yview()[1] > 0.98
        self._write(fragment, ("a",))
        if at_bottom:
            self._scroll()

    def done(self, stopped=False):
        if not self.busy:
            return
        self.busy = False
        self.send_btn.configure(text="Send")
        self.log.configure(state="normal")
        self.log.delete("answer", "end-1c")
        self.log.configure(state="disabled")
        text = self.answer.strip()
        if text:
            self._render(text)  # redraw the plain streamed text with its formatting
            self._message_buttons(text)
        else:
            self._write("(stopped)\n" if stopped else "(no answer)\n", ("a", "pending"))
        self._scroll()

    def error(self, message):
        if self.busy:
            self.busy = False
            self.send_btn.configure(text="Send")
            self.log.configure(state="normal")
            self.log.delete("answer", "end-1c")
            self.log.configure(state="disabled")
        self._write(message + "\n", ("a", "err"))
        self.status("")
        self._scroll()

    def status(self, text):
        self.state_lbl.configure(text=text)

    def warn(self, message):
        self.note.configure(text=message)
        self.note.pack(anchor="w", pady=(4, 0))
        self.win.after(6000, self.note.pack_forget)

    # ------------------------------------------------------------ sending
    def _enter(self, event):
        if event.state & 0x0001:  # Shift+Enter: a new line
            return None
        self._send()
        return "break"

    def _send_or_stop(self):
        if self.busy:
            self.on_cancel()
        else:
            self._send()

    def _send(self, spoken_text=None):
        if self.busy:
            return
        text = spoken_text if spoken_text is not None else self.input.get("1.0", "end").strip()
        if not text and not self.images:
            return
        problem = self._camera_frame()  # camera on: what it sees right now goes with the message
        images, self.images = self.images, []
        self._refresh_attachments()
        if spoken_text is None:
            self.input.delete("1.0", "end")
        self.add_user(text, spoken=spoken_text is not None, images=[img for _l, img, _b in images])
        self.begin()
        self.on_send({"text": text or "What do you see in this picture?",
                      "images": [b for _l, _i, b in images], "spoken": spoken_text is not None,
                      "read_aloud": bool(self.read_aloud.get())})
        if problem:
            self.warn(problem)

    def spoken(self, text):
        """What you said (Right Ctrl or the wake word): it joins the session (with any attached pictures)."""
        if self.busy:
            self.input.delete("1.0", "end")
            self.input.insert("1.0", text)
            self.warn(f"{self.name} is still answering: your words are in the box. "
                      "Press Enter when the answer is done.")
            return
        self._send(spoken_text=text)

    # ------------------------------------------------------------ attachments
    def _add_image(self, img, label):
        if len(self.images) >= MAX_IMAGES:
            self.warn(f"Up to {MAX_IMAGES} pictures per message.")
            return
        w, h = img.size
        self.images.append((f"{label} \u00b7 {w}\u00d7{h}", img, image_to_b64(img)))
        self._refresh_attachments()

    def _remove_image(self, i):
        del self.images[i]
        self._refresh_attachments()

    def _refresh_attachments(self):
        for child in self.attach_row.winfo_children():
            child.destroy()
        for i, (label, _img, _b) in enumerate(self.images):
            chip = tk.Frame(self.attach_row, bg=CARD, padx=8, pady=3)
            chip.pack(side="left", padx=(0, 6), pady=(0, 6))
            self._label(chip, f"Picture: {label}", size=9).pack(side="left")
            self._button(chip, "\u00d7", lambda i=i: self._remove_image(i), small=True, bg=CARD).pack(side="left", padx=(6, 0))

    def _paste(self, _event):
        if ImageGrab is not None:
            try:
                img = ImageGrab.grabclipboard()
            except Exception:
                img = None
            if Image is not None and isinstance(img, Image.Image):
                self._add_image(img, "pasted picture")
                return "break"
        return None  # text pastes normally, however long

    def _attach(self):
        path = filedialog.askopenfilename(
            parent=self.win, title=f"Attach a file for {self.name}",
            filetypes=[("Text and pictures", " ".join("*" + e for e in TEXT_FILES + IMAGE_FILES)),
                       ("All files", "*.*")])
        if not path:
            return
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        try:
            if ext in IMAGE_FILES:
                if Image is None:
                    self.warn("Pictures need Pillow (pip install Pillow).")
                else:
                    self._add_image(Image.open(path), name)
                return
            with open(path, "rb") as fh:
                raw = fh.read(MAX_FILE_CHARS * 4)
            if b"\0" in raw[:4096]:
                self.warn(f"{self.name} can read text files and pictures for now, and {name} is neither.")
                return
            text = raw.decode("utf-8", errors="replace")[:MAX_FILE_CHARS]
            current = self.input.get("1.0", "end").strip()
            self.input.delete("1.0", "end")
            self.input.insert("1.0", (current + "\n\n" if current else "") + f"--- {name} ---\n{text}\n--- end of {name} ---")
        except Exception as e:
            self.warn(f"Couldn't open {name}: {e}")

    def _capture(self):
        if ImageGrab is None:
            self.warn("Capturing the screen needs Pillow (pip install Pillow).")
            return
        self.win.withdraw()

        def done(img, err=None):
            self.win.deiconify()
            bring_to_front(self.win)
            if img is not None:
                self._add_image(img, "screen area")
            elif err:
                self.warn(f"Couldn't capture the screen: {err}")

        pick_screen_area(self.root, self.font, done)

    # ------------------------------------------------------------ the camera
    def _camera_toggle(self):
        if self.camera.used_by(self):
            self._camera_off()
            return
        try:
            self.camera.acquire(self)
        except Exception as e:
            self.warn(f"Camera: {e}")
            return
        self.cam_btn.configure(text="Turn off")
        self.cam_tool.configure(text="\u25cf Camera on", fg=ACCENT)
        self.cam_view.configure(text="Starting\u2026")
        self.cam_note.configure(text=CAM_ON_NOTE)
        if not self.cam_ticking:
            self.cam_ticking = True
            self._camera_tick()
        self.input.focus_set()

    def _camera_off(self):
        if not self.camera.used_by(self):
            return
        self.camera.release(self)
        self.cam_photo = None
        self.cam_view.configure(image="", text="Camera is off")
        self.cam_btn.configure(text="Turn on")
        self.cam_tool.configure(text="Camera", fg=SOFT)
        self.cam_note.configure(text=CAM_OFF_NOTE)

    def _camera_tick(self):
        if not self.camera.used_by(self):
            self.cam_ticking = False
            return
        frame = self.camera.latest()
        if frame is not None and ImageTk is not None:
            view = frame.copy()
            view.thumbnail((self.px(268), self.px(200)))
            self.cam_photo = ImageTk.PhotoImage(view)
            self.cam_view.configure(image=self.cam_photo, text="")
        self.win.after(100, self._camera_tick)

    def _camera_frame(self):
        """Camera on: add what it sees right now to the message being sent. Returns a problem
        to show, or None."""
        if not self.camera.used_by(self):
            return None
        if len(self.images) >= MAX_IMAGES:
            return f"Up to {MAX_IMAGES} pictures per message, so the camera's view was left out."
        frame = self.camera.latest()
        if frame is None:
            return "The camera was still starting, so this message went without its picture."
        self._add_image(frame, f"camera {datetime.now():%H:%M:%S}")
        return None
