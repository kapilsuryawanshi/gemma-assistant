"""
quickbar.py - the quick bar: a small text box next to the assistant's face for typed requests.

    Click the face, or press Ctrl+Alt+Space in any app, and the bar opens beside it.
    Text you had selected comes along ("From Outlook: ..."), so you only say what to do with it.

    Type or say what you want done ("reply saying Thursday works", "summarize this").
    Enter ........... send            Shift+Enter ... new line            Esc ... close
    Right Ctrl ...... while the bar is open, hold it and speak: your words appear in the box while
                      you talk, ready to edit and send (see SEND_WHEN_SPOKEN below)
    Mic icon ........ the same with the mouse: hold the button while you talk, or click it once
                      to start and click again to stop
    Paste ........... a long text becomes the text to work on; a copied picture is attached
    Clip icon ....... attach a text file or an image
    Capture icon .... drag over part of the screen to attach it as a picture
    Camera icon ..... turn the webcam on (needs opencv-python): a small preview appears, and while
                      it's on, every request you send takes a fresh picture of what it sees.
                      Closing the bar turns it off.
    Expand .......... continue in the chat window (chat.py), taking this conversation along
Hover over an icon to see what it does.

The answer is written into the bar, not spoken. "Speak it" reads it out; while it's being read,
the button says "Stop speaking", and that button, Esc or a tap of Right Ctrl stops it.
Every request stands on its own: the assistant sees only what's in the box and what's attached at
that moment, never the bar's earlier requests or answers. Attachments stay in the bar and go with
every request until you remove them (x) or press New. The Shorter button sends the last answer
as the text to work on.

The assistant's name (shown in the bar's labels) comes from the assistant: see --name.
Pictures need a model that can see images; if it can't, the bar shows Ollama's error.
Everything here runs in the face window's tkinter thread: face.Face passes calls in.
"""

import base64
import ctypes
import io
import math
import os
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog

try:
    from PIL import Image, ImageGrab
except ImportError:
    Image = ImageGrab = None

try:
    from PIL import ImageTk
except ImportError:
    ImageTk = None

try:
    import cv2  # optional: the camera
except ImportError:
    cv2 = None

BG, PANEL, CARD, BORDER = "#10131A", "#1A1F28", "#242A35", "#343B49"
TEXT, SOFT, MUTED = "#E6EAF0", "#C9D1DC", "#9AA4B2"
ACCENT, ACCENT_SOFT, ON_ACCENT = "#6EE1FF", "#173842", "#0E1116"
WARN, ERROR = "#FFC864", "#FF8A7A"

CONTINUE_SECONDS = 180     # reopen the bar within this long and the last answer is still there
LONG_PASTE = 280            # pasted text longer than this becomes "the text to work on"
MAX_IMAGES = 4
MAX_FILE_CHARS = 200_000
TEXT_FILES = (".txt", ".md", ".csv", ".log", ".json", ".py", ".xml", ".html", ".htm", ".ini",
              ".yaml", ".yml", ".eml")
IMAGE_FILES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
SEND_WHEN_SPOKEN = False    # True: what you say is sent as soon as you stop talking
MIC_HOLD = 0.35             # a Mic press longer than this is hold-to-talk; a shorter one is a click


# ================================================================ Windows helpers

CF_UNICODETEXT = 13

if os.name == "nt":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.EmptyClipboard.restype = wintypes.BOOL
    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = wintypes.HANDLE
    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.BringWindowToTop.argtypes = [wintypes.HWND]
    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wintypes.HANDLE
    _kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    _kernel32.GlobalFree.argtypes = [wintypes.HANDLE]
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short


def _open_clipboard():
    for _ in range(25):  # another app may be holding it for a moment
        if _user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def clipboard_text():
    """The clipboard's text, or None (empty, a picture, or not Windows)."""
    if os.name != "nt" or not _open_clipboard():
        return None
    try:
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = _kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            _kernel32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def set_clipboard_text(text):
    if os.name != "nt":
        return
    data = (text + "\0").encode("utf-16-le")
    handle = _kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
    if not handle:
        return
    ptr = _kernel32.GlobalLock(handle)
    ctypes.memmove(ptr, data, len(data))
    _kernel32.GlobalUnlock(handle)
    if not _open_clipboard():
        _kernel32.GlobalFree(handle)
        return
    try:
        _user32.EmptyClipboard()
        if not _user32.SetClipboardData(CF_UNICODETEXT, handle):
            _kernel32.GlobalFree(handle)  # on success Windows owns the memory
    finally:
        _user32.CloseClipboard()


def foreground_title():
    if os.name != "nt":
        return ""
    buf = ctypes.create_unicode_buffer(300)
    _user32.GetWindowTextW(_user32.GetForegroundWindow(), buf, 300)
    return buf.value


def _wait_for_keys_up(timeout=1.0):
    """Wait until Alt, Shift and Space are let go, so our Ctrl+C isn't read as Ctrl+Alt+C."""
    end = time.time() + timeout
    while time.time() < end:
        if not any(_user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x12, 0x10, 0x20)):
            return
        time.sleep(0.02)


def grab_selection(wait=0.6, own_title=None):
    """Copy whatever is selected in the window in front, then put the clipboard back.

    Returns (text or None, that window's title). Called from a normal thread, never the
    tkinter one. Only text is put back: if the clipboard held a picture, it's replaced.
    own_title: the assistant's name; its own windows (titles starting with it) are skipped.
    """
    if os.name != "nt":
        return None, None
    title = foreground_title()
    if own_title and title.startswith(own_title):  # the face or the bar is in front: nothing to grab
        return None, None
    from pynput.keyboard import Controller, Key
    _wait_for_keys_up()
    time.sleep(0.05)
    before = _user32.GetClipboardSequenceNumber()
    old = clipboard_text()
    kb = Controller()
    with kb.pressed(Key.ctrl):
        kb.press("c")
        kb.release("c")
    end = time.time() + wait
    while time.time() < end and _user32.GetClipboardSequenceNumber() == before:
        time.sleep(0.02)
    if _user32.GetClipboardSequenceNumber() == before:
        return None, title  # nothing was selected, and the clipboard wasn't touched
    time.sleep(0.08)  # some apps put several formats on the clipboard one after another
    text = clipboard_text()
    if old is not None:
        set_clipboard_text(old)
    text = (text or "").strip()
    return (text or None), title


def bring_to_front(win):
    """Give a window keyboard focus, even though another app is in front."""
    win.deiconify()
    win.lift()
    if os.name == "nt":
        try:
            hwnd = int(win.wm_frame(), 16)
            fg = _user32.GetForegroundWindow()
            fg_thread = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
            me = _kernel32.GetCurrentThreadId()
            # Windows only lets the app in front hand over focus, so borrow its input queue
            attached = bool(fg_thread and fg_thread != me and _user32.AttachThreadInput(me, fg_thread, True))
            _user32.BringWindowToTop(hwnd)
            _user32.SetForegroundWindow(hwnd)
            if attached:
                _user32.AttachThreadInput(me, fg_thread, False)
        except Exception:
            pass
    win.focus_force()


def image_to_b64(img, max_side=1600):
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _short(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "\u2026"


def pick_screen_area(root, font, done):
    """Dim the main screen, let the user drag over an area, then call done(picture or None, error).
    Hide your own window first; this waits a moment so it's gone before the dimming starts."""
    def start():
        ov = tk.Toplevel(root)
        ov.overrideredirect(True)
        ov.attributes("-topmost", True)
        sw, sh = ov.winfo_screenwidth(), ov.winfo_screenheight()
        ov.geometry(f"{sw}x{sh}+0+0")
        try:
            ov.attributes("-alpha", 0.35)
        except tk.TclError:
            pass
        cv = tk.Canvas(ov, bg="black", highlightthickness=0, cursor="crosshair")
        cv.pack(fill="both", expand=True)
        cv.create_text(sw // 2, 48, text="Drag over the area to capture \u00b7 Esc to cancel",
                       fill="white", font=font(14, "bold"))
        st = {}

        def press(e):
            st.update(x0=e.x, y0=e.y, rx=e.x_root, ry=e.y_root)
            st["rect"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline=ACCENT, width=2)

        def move(e):
            if "rect" in st:
                cv.coords(st["rect"], st["x0"], st["y0"], e.x, e.y)

        def release(e):
            if "rect" not in st:
                return
            box = (min(st["rx"], e.x_root), min(st["ry"], e.y_root),
                   max(st["rx"], e.x_root), max(st["ry"], e.y_root))
            ov.destroy()
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                done(None)
                return
            root.after(150, lambda: grab(box))  # let the dark overlay vanish first

        def grab(box):
            try:
                img = ImageGrab.grab(bbox=box)
            except Exception as e:
                done(None, e)
                return
            done(img)

        def cancel(_e=None):
            ov.destroy()
            done(None)

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", move)
        cv.bind("<ButtonRelease-1>", release)
        ov.bind("<Escape>", cancel)
        bring_to_front(ov)

    root.after(200, start)


# ================================================================ icon buttons
# The icons are drawn as lines on a 24x24 grid, so they look the same on every computer
# (no icon font or emoji support needed) and stay sharp at any screen scaling.

def _arc(cx, cy, r, a0, a1, steps=10):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps))) for i in range(steps + 1)]


def _rounded_rect(x0, y0, x1, y1, r):
    pts = (_arc(x1 - r, y0 + r, r, -90, 0, 5) + _arc(x1 - r, y1 - r, r, 0, 90, 5) +
           _arc(x0 + r, y1 - r, r, 90, 180, 5) + _arc(x0 + r, y0 + r, r, 180, 270, 5))
    return pts + pts[:1]


def _rotate(pts, deg, cx=12, cy=12):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in pts]


def icon_attach():
    """A paper clip."""
    p = [(16, 7), (16, 17.5)] + _arc(12, 17.5, 4, 0, 180) + [(8, 6.5)]
    p += _arc(10.5, 6.5, 2.5, 180, 360) + [(13, 16)] + _arc(11.5, 16, 1.5, 0, 180) + [(10, 9)]
    return [_rotate([(x, y + 0.2) for x, y in p], 40)]


def icon_capture():
    """Four screen-grab corners around a crosshair."""
    lines, n = [], 5
    for x, y, dx, dy in ((4, 4, 1, 1), (20, 4, -1, 1), (20, 20, -1, -1), (4, 20, 1, -1)):
        lines.append([(x + dx * n, y), (x, y), (x, y + dy * n)])
    return lines + [[(12, 9), (12, 15)], [(9, 12), (15, 12)]]


def icon_camera():
    return [_rounded_rect(3, 8, 21, 19.5, 2.5),
            [(8.5, 8), (10, 5.5), (14, 5.5), (15.5, 8)],
            _arc(12, 13.6, 3.4, 0, 360, 24)]


def icon_mic():
    return [_rounded_rect(9, 3, 15, 14.5, 3), _arc(12, 11.5, 6, 0, 180, 14),
            [(12, 17.5), (12, 20.5)], [(8.5, 20.5), (15.5, 20.5)]]


class Tooltip:
    """A small label that appears under a widget while the mouse rests on it."""

    def __init__(self, widget, text, font, delay=450):
        self.widget, self.text, self.font, self.delay = widget, text, font, delay
        self.tip, self.job = None, None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def set_text(self, text):
        self.text = text
        if self.tip is not None:
            self.label.configure(text=text)

    def _schedule(self, _event=None):
        self._cancel()
        self.job = self.widget.after(self.delay, self.show)

    def _cancel(self):
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None

    def show(self):
        self.job = None
        if self.tip is not None or not self.widget.winfo_viewable():
            return
        tip = self.tip = tk.Toplevel(self.widget)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)  # the bar is always on top, so the tip must be too
        tip.configure(bg=BORDER)
        self.label = tk.Label(tip, text=self.text, bg=CARD, fg=TEXT, font=self.font, padx=7, pady=3)
        self.label.pack(padx=1, pady=1)
        tip.update_idletasks()
        w = self.widget
        tw, th = tip.winfo_reqwidth(), tip.winfo_reqheight()
        x = w.winfo_rootx() + (w.winfo_width() - tw) // 2
        y = w.winfo_rooty() + w.winfo_height() + 6
        if y + th > w.winfo_screenheight() - 4:  # no room below: show it above
            y = w.winfo_rooty() - th - 6
        x = min(max(4, x), w.winfo_screenwidth() - tw - 4)
        tip.geometry(f"+{x}+{y}")

    def hide(self, _event=None):
        self._cancel()
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class IconButton(tk.Canvas):
    """A flat square button showing a line icon, with a tooltip."""

    def __init__(self, parent, icon, tip, command, font, scale=1.0, size=32):
        k = scale
        super().__init__(parent, width=round(size * k), height=round((size - 2) * k), bg=PANEL,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.icon, self.command, self.k, self.size = icon, command, k, size
        self.fg, self.bg, self.hover_bg = SOFT, PANEL, CARD
        self.hover = False
        self.tip = Tooltip(self, tip, font)
        self.bind("<Enter>", lambda _e: self._set_hover(True), add="+")
        self.bind("<Leave>", lambda _e: self._set_hover(False), add="+")
        self.bind("<ButtonRelease-1>", self._click)
        self._draw()

    def set_look(self, fg=SOFT, bg=PANEL, hover_bg=CARD, tip=None):
        self.fg, self.bg, self.hover_bg = fg, bg, hover_bg
        if tip is not None:
            self.tip.set_text(tip)
        self._draw()

    def _set_hover(self, on):
        self.hover = on
        self.configure(bg=self.hover_bg if on else self.bg)

    def _click(self, event):
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        if inside and self.command is not None:
            self.command()

    def _draw(self):
        self.delete("all")
        self.configure(bg=self.hover_bg if self.hover else self.bg)
        k = self.k * 20 / 24                                  # the 24-grid drawn 20 px wide
        ox = (round(self.size * self.k) - 24 * k) / 2
        oy = (round((self.size - 2) * self.k) - 24 * k) / 2
        width = max(1.5, 1.8 * k)
        for pts in self.icon():
            flat = [v for x, y in pts for v in (ox + x * k, oy + y * k)]
            self.create_line(*flat, fill=self.fg, width=width, capstyle="round", joinstyle="round")


# ================================================================ the camera

class Camera:
    """One webcam shared by the quick bar and the chat window.

    Each window turns it on for itself with acquire(window) and off with release(window); the
    device opens for the first and closes (camera light off) when the last one lets go.
    Frames are read in a background thread; latest() gives the newest as a picture.
    Call acquire/release from the tkinter thread.
    """

    def __init__(self, index=0):
        self.index = index
        self.lock = threading.Lock()
        self.frame = None
        self.on = False
        self.generation = 0
        self.users = set()

    @property
    def available(self):
        return cv2 is not None and Image is not None

    def used_by(self, who):
        return who in self.users

    def acquire(self, who):
        if who in self.users:
            return
        if not self.on:
            self._start()  # raises if the camera can't be opened; nobody is added then
        self.users.add(who)

    def release(self, who):
        self.users.discard(who)
        if not self.users and self.on:
            self._stop()

    def _start(self):
        if cv2 is None:
            raise RuntimeError("the camera needs opencv-python (pip install opencv-python)")
        backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY  # DirectShow opens fast on Windows
        cap = cv2.VideoCapture(self.index, backend)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"couldn't open camera {self.index} (try --camera 1)")
        self.generation += 1
        self.on = True
        threading.Thread(target=self._loop, args=(cap, self.generation), daemon=True).start()

    def _loop(self, cap, generation):
        try:
            while self.on and generation == self.generation:
                ok, frame = cap.read()
                if ok:
                    with self.lock:
                        self.frame = frame
                else:
                    time.sleep(0.05)
        finally:
            cap.release()  # turns the camera light off

    def latest(self):
        with self.lock:
            frame = self.frame
        if frame is None or Image is None or cv2 is None:
            return None
        return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

    def _stop(self):
        self.on = False
        with self.lock:
            self.frame = None


# ================================================================ the bar

class QuickBar:
    """The window. Create it and call its methods only from the tkinter thread."""

    def __init__(self, root, anchor, on_submit, on_cancel=None, on_speak=None, open_flag=None,
                 on_expand=None, on_mic=None, camera=None, name="Assistant"):
        self.root, self.anchor = root, anchor          # anchor: the face window it sits next to
        self.name = name                               # the assistant's name, for the labels
        self.camera = camera                           # a shared Camera, or None for no camera
        self.cam_photo, self.cam_ticking = None, False
        self.on_mic = on_mic                           # on_mic(True) starts recording, (False) stops
        self.mic_button, self.mic_on, self.mic_t = None, False, 0.0
        self._mic_click_stop = False
        self.on_submit, self.on_cancel, self.on_speak = on_submit, on_cancel, on_speak
        self.on_expand = on_expand                     # opens the chat window with this conversation
        self.open_flag = open_flag                     # threading.Event, set while the bar shows
        self.context, self.source, self.images = None, None, []   # images: [[label, base64, sent]]
        self.context_sent = False      # the attached text already went to the model in this conversation
        self._just_sent = (False, [])  # what the request now being answered sent for the first time
        self.dictating, self.dictation_base = False, ""   # Right Ctrl held: live words in the box
        self.speaking_now = False      # "Speak it" is reading the answer out
        self.action = None
        self.fresh = True        # the next request starts a new little conversation
        self.busy = False
        self.shown = False
        self.result = ""
        self.question = ""       # what you sent, shown above the answer (Copy copies it too)
        self.out_lines = 0
        self.last_used = 0.0
        family = "Segoe UI" if os.name == "nt" else "DejaVu Sans"
        self.font = lambda size, weight="normal": (family, size, weight)
        try:
            self.k = max(1.0, root.winfo_fpixels("1i") / 96.0)   # screen scaling, for the icons
        except tk.TclError:
            self.k = 1.0
        self._build()

    # ------------------------------------------------------------ building
    def _button(self, parent, text, command, primary=False, small=False):
        return tk.Button(
            parent, text=text, command=command, relief="flat", bd=0, cursor="hand2",
            bg=ACCENT if primary else PANEL, fg=ON_ACCENT if primary else SOFT,
            activebackground="#B5F0FF" if primary else CARD,
            activeforeground=ON_ACCENT if primary else TEXT,
            font=self.font(9 if small else 10, "bold" if primary else "normal"),
            padx=8 if small else 12, pady=1 if small else 4, highlightthickness=0)

    def _icon_button(self, parent, icon, tip, command):
        return IconButton(parent, icon, tip, command, self.font(9), scale=self.k)

    def _build(self):
        w = self.win = tk.Toplevel(self.root)
        w.withdraw()
        w.title(f"{self.name} quick bar")
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=BORDER)
        w.bind("<Escape>", self._escape)
        body = tk.Frame(w, bg=BG, padx=14, pady=12)
        body.pack(padx=1, pady=1, fill="both", expand=True)

        head = tk.Frame(body, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text=f"Ask {self.name}", bg=BG, fg=TEXT, font=self.font(11, "bold")).pack(side="left")
        self._button(head, "\u00d7", self.close, small=True).pack(side="right")
        self._button(head, "New", self.new, small=True).pack(side="right", padx=(0, 6))
        if self.on_expand is not None:
            self._button(head, "Expand", self.expand, small=True).pack(side="right", padx=(0, 6))
        tk.Label(head, text="Esc to close", bg=BG, fg=MUTED, font=self.font(8)).pack(side="right", padx=(0, 10))

        self.attach_box = tk.Frame(body, bg=BG)
        self.attach_box.pack(fill="x", pady=(6, 0))

        # the camera preview (shown only while the camera is on)
        self.cam_box = tk.Frame(body, bg=BG)
        view_ring = tk.Frame(self.cam_box, bg=BORDER)
        view_ring.pack(side="left")
        view = tk.Frame(view_ring, bg="#000000", width=176, height=99)
        view.pack(padx=1, pady=1)
        view.pack_propagate(False)
        self.cam_view = tk.Label(view, bg="#000000", fg=MUTED, font=self.font(8), text="Starting\u2026")
        self.cam_view.pack(fill="both", expand=True)
        cam_text = tk.Frame(self.cam_box, bg=BG)
        cam_text.pack(side="left", fill="y", padx=(10, 0))
        tk.Label(cam_text, text="\u25cf Camera on", bg=BG, fg=ACCENT, font=self.font(9, "bold"),
                 anchor="w").pack(anchor="w")
        tk.Label(cam_text, text="A fresh picture goes with\neach request you send.", bg=BG, fg=MUTED,
                 font=self.font(8), justify="left", anchor="w").pack(anchor="w", pady=(2, 6))
        self._button(cam_text, "Turn off", self._camera_off, small=True).pack(anchor="w")

        tk.Label(body, text=f"What should {self.name} do?", bg=BG, fg=MUTED,
                 font=self.font(9)).pack(anchor="w", pady=(6, 3))
        box = tk.Frame(body, bg=BORDER)
        box.pack(fill="x")
        self.input = tk.Text(box, height=3, width=52, wrap="word", bg=PANEL, fg=TEXT, insertbackground=TEXT,
                             selectbackground="#2E5560", relief="flat", bd=0, padx=8, pady=6,
                             font=self.font(11), undo=True, highlightthickness=0)
        self.input.pack(padx=1, pady=1, fill="x")
        self.input.tag_configure("partial", foreground=MUTED)   # words still being heard
        self.input.bind("<Return>", self._enter)
        self.input.bind("<KP_Enter>", self._enter)
        self.input.bind("<<Paste>>", self._paste)
        tk.Label(body, text="Enter sends \u00b7 Shift+Enter for a new line \u00b7 hold Right Ctrl or the mic to say it",
                 bg=BG, fg=MUTED, font=self.font(8)).pack(anchor="w", pady=(4, 0))

        tools = tk.Frame(body, bg=BG)
        tools.pack(fill="x", pady=(8, 0))
        self._icon_button(tools, icon_attach, "Attach", self._attach).pack(side="left")
        self._icon_button(tools, icon_capture, "Capture screen area", self._capture).pack(side="left", padx=(4, 0))
        self.cam_button = None
        if self.camera is not None:
            self.cam_button = self._icon_button(tools, icon_camera, "Camera", self._camera_toggle)
            self.cam_button.pack(side="left", padx=(4, 0))
        self._button(tools, "Send", self.submit, primary=True).pack(side="right")
        if self.on_mic is not None:
            self.mic_button = self._icon_button(tools, icon_mic, "Mic (hold to talk, or click to start/stop)", None)
            self.mic_button.bind("<ButtonPress-1>", self._mic_press, add="+")
            self.mic_button.bind("<ButtonRelease-1>", self._mic_release, add="+")
            self.mic_button.pack(side="right", padx=(0, 6))

        self.note_box = tk.Frame(body, bg=BG)
        self.note_box.pack(fill="x")
        self.note = tk.Label(self.note_box, bg=BG, fg=WARN, font=self.font(9), justify="left",
                             anchor="w", wraplength=400)

        # the answer (hidden until the first request)
        self.res = tk.Frame(body, bg=BG)
        tk.Frame(self.res, bg=BORDER, height=1).pack(fill="x", pady=(12, 10))
        top = tk.Frame(self.res, bg=BG)
        top.pack(fill="x")
        tk.Label(top, text="ANSWER", bg=BG, fg=MUTED, font=self.font(8, "bold")).pack(side="left")
        self.res_status = tk.Label(top, text="", bg=BG, fg=ACCENT, font=self.font(9))
        self.res_status.pack(side="right")
        self.q_label = tk.Label(self.res, text="", bg=BG, fg=MUTED, font=self.font(9, "italic"),
                                justify="left", anchor="w", wraplength=420)
        self.q_label.pack(fill="x", pady=(6, 2))
        self.out = tk.Text(self.res, height=3, width=52, wrap="word", bg=BG, fg=TEXT, relief="flat", bd=0,
                           font=self.font(10), padx=0, pady=4, highlightthickness=0, cursor="arrow",
                           selectbackground="#2E5560", state="disabled")
        self.out.pack(fill="x")
        self.res_buttons = tk.Frame(self.res, bg=BG)
        self.res_buttons.pack(fill="x", pady=(8, 0))
        self.speak_button = self._button(self.res_buttons, "Speak it", self.speak)
        self.done_buttons = [
            self._button(self.res_buttons, "Copy", self.copy, primary=True),
            self.speak_button,
            self._button(self.res_buttons, "Shorter", lambda: self.followup("Make that shorter, keeping the key points.")),
        ]
        self.stop_button = self._button(self.res_buttons, "Stop", self.stop)

    # ------------------------------------------------------------ showing
    def open(self, text=None, source=None):
        """Show the bar. With text (a selection), start over with that text to work on."""
        if text:
            self.new()
            self._set_context(text, source)
        elif not self.busy and time.time() - self.last_used > CONTINUE_SECONDS:
            self.new(keep_attachments=True)  # it's been a while: a fresh conversation, same attachments
        self._show()

    def toggle(self):
        if self.shown:
            self.close()
        else:
            self.open()

    def _show(self):
        self.shown = True
        if self.open_flag is not None:
            self.open_flag.set()
        self.win.deiconify()
        self.place()
        bring_to_front(self.win)
        self.input.focus_set()

    def _escape(self, _event=None):
        if self.speaking_now:  # the first Esc stops the read-aloud; the next one closes the bar
            self.speak()
            return "break"
        return self.close()

    def close(self, _event=None):
        if self.busy:
            self.stop()
        self._mic_stop()
        self._camera_off()  # the camera light never stays on behind a closed bar
        self.shown = False
        if self.open_flag is not None:
            self.open_flag.clear()
        self.win.withdraw()
        return "break"

    def place(self):
        """Sit just above the face, right edges lined up (below it if there's no room above)."""
        w = self.win
        w.update_idletasks()
        bw, bh = w.winfo_reqwidth(), w.winfo_reqheight()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        a = self.anchor
        if a.winfo_viewable():
            ax, ay, aw, ah = a.winfo_rootx(), a.winfo_rooty(), a.winfo_width(), a.winfo_height()
        else:  # face hidden: use the bottom-right corner of the screen
            ax, ay, aw, ah = sw - 24, sh - 60, 0, 0
        x = min(max(8, ax + aw - bw), sw - bw - 8)
        y = ay - bh - 10
        if y < 8:
            y = min(ay + ah + 10, sh - bh - 8)
        w.geometry(f"+{x}+{max(8, y)}")

    # ------------------------------------------------------------ what to work on
    def _set_context(self, text, source):
        self.context, self.source = text, source
        self.context_sent = False
        self._refresh_attachments()

    def _clear_context(self):
        self.context = self.source = None
        self.context_sent = False
        self._refresh_attachments()

    def _add_image(self, img, label):
        if len(self.images) >= MAX_IMAGES:
            self.warn(f"Up to {MAX_IMAGES} pictures at a time.")
            return
        w, h = img.size
        self.images.append([f"{label} \u00b7 {w}\u00d7{h}", image_to_b64(img), False])
        self._refresh_attachments()

    def _remove_image(self, i):
        del self.images[i]
        self._refresh_attachments()

    def _card(self, text, detail, on_remove):
        card = tk.Frame(self.attach_box, bg=CARD, padx=8, pady=5)
        card.pack(fill="x", pady=(4, 0))
        tk.Label(card, text=text, bg=CARD, fg=TEXT, font=self.font(9), anchor="w").pack(side="left")
        self._button(card, "\u00d7", on_remove, small=True).pack(side="right")
        if detail:
            tk.Label(card, text=detail, bg=CARD, fg=MUTED, font=self.font(8)).pack(side="right", padx=(0, 6))

    def _refresh_attachments(self):
        for child in self.attach_box.winfo_children():
            child.destroy()
        if self.context:
            where = _short(self.source or "clipboard", 28)
            words = f"{len(self.context.split()):,} words"
            self._card(f"From {where}: \u201c{_short(self.context, 34)}\u201d",
                       words + (" \u00b7 goes with each request" if self.context_sent else ""),
                       self._clear_context)
        for i, (label, _b64, sent) in enumerate(self.images):
            self._card(f"Picture: {label}", "goes with each request" if sent else "",
                       lambda i=i: self._remove_image(i))
        if self.shown:
            self.place()

    def _enter(self, event):
        if event.state & 0x0001:  # Shift+Enter: a new line
            return None
        self.submit()
        return "break"

    def _paste(self, _event):
        if ImageGrab is not None:
            try:
                img = ImageGrab.grabclipboard()
            except Exception:
                img = None
            if Image is not None and isinstance(img, Image.Image):
                self._add_image(img, "pasted picture")
                return "break"
        try:
            clip = self.win.clipboard_get()
        except tk.TclError:
            return "break"
        if len(clip) > LONG_PASTE or clip.strip().count("\n") >= 2:
            self._set_context(clip, "pasted text")  # long text: it's the thing to work on
            return "break"
        return None  # a short paste goes into the instruction as usual

    def _attach(self):
        path = filedialog.askopenfilename(
            parent=self.win, title=f"Attach a file for {self.name}",
            filetypes=[("Text and pictures", " ".join("*" + e for e in TEXT_FILES + IMAGE_FILES)),
                       ("All files", "*.*")])
        self._show()  # the file dialog takes focus away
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
                self.warn(f"{self.name} can read text files and pictures for now, and {name} is neither. "
                          "For a PDF or Word file, copy the text and paste it here.")
                return
            self._set_context(raw.decode("utf-8", errors="replace")[:MAX_FILE_CHARS], name)
        except Exception as e:
            self.warn(f"Couldn't open {name}: {e}")

    def _capture(self):
        if ImageGrab is None:
            self.warn("Capturing the screen needs Pillow (pip install Pillow).")
            return
        self.win.withdraw()

        def done(img, err=None):
            if img is not None:
                self._add_image(img, "screen area")
            elif err:
                self.warn(f"Couldn't capture the screen: {err}")
            self._show()

        pick_screen_area(self.root, self.font, done)

    # ------------------------------------------------------------ the camera
    def _camera_live(self):
        return self.camera is not None and self.camera.used_by(self)

    def _camera_toggle(self):
        if self._camera_live():
            self._camera_off()
            return
        try:
            self.camera.acquire(self)
        except Exception as e:
            self.warn(f"Camera: {e}")
            return
        self.clear_note()
        self.cam_photo = None
        self.cam_view.configure(image="", text="Starting\u2026")
        self.cam_box.pack(fill="x", pady=(8, 0), after=self.attach_box)
        self.cam_button.set_look(fg=ACCENT, bg=ACCENT_SOFT, hover_bg=ACCENT_SOFT, tip="Turn camera off")
        if not self.cam_ticking:
            self.cam_ticking = True
            self._camera_tick()
        self.place()
        self.input.focus_set()

    def _camera_off(self):
        if not self._camera_live():
            return
        self.camera.release(self)
        self.cam_photo = None
        self.cam_view.configure(image="", text="")
        self.cam_box.pack_forget()
        self.cam_button.set_look(tip="Camera")
        if self.shown:
            self.place()

    def _camera_tick(self):
        if not self._camera_live():
            self.cam_ticking = False
            return
        frame = self.camera.latest()
        if frame is not None and ImageTk is not None and self.shown:
            view = frame.copy()
            view.thumbnail((176, 99))
            self.cam_photo = ImageTk.PhotoImage(view)
            self.cam_view.configure(image=self.cam_photo, text="")
        self.win.after(120, self._camera_tick)

    def _camera_picture(self):
        """What the camera sees right now, for the request being sent: (base64 or None, problem)."""
        if not self._camera_live():
            return None, None
        if len(self.images) >= MAX_IMAGES:
            return None, f"Up to {MAX_IMAGES} pictures at a time, so the camera's view was left out."
        frame = self.camera.latest()
        if frame is None:
            return None, "The camera was still starting, so this request went without its picture."
        return image_to_b64(frame), None

    # ------------------------------------------------------------ sending
    def submit(self):
        if self.busy:
            self.warn(f"{self.name} is still answering. Press Stop first, or wait a moment.")
            return
        instruction = self.input.get("1.0", "end").strip()
        shown = instruction      # as you typed it, for above the answer
        attached = bool(self.context or self.images or self._camera_live())
        # Every request stands on its own: the model gets this instruction and everything attached
        # right now, and none of the bar's earlier requests or answers.
        if not (instruction or attached):
            self.warn("Select or paste the text to work on first, or type it in the box.")
            return
        if not instruction:
            self.warn(f"Your attachments are still here. Type or say what {self.name} should do with them.")
            return
        images = [im[1] for im in self.images]
        frame, problem = self._camera_picture()   # camera on: a fresh picture with every request
        if frame is not None:
            images.append(frame)
            shown = (shown + " " if shown else "") + f"[camera {datetime.now():%H:%M:%S}]"
        self._send({"action": None, "instruction": instruction, "context": self.context,
                    "source": self.source if self.context else None,
                    "images": images, "new": True}, shown)
        if problem:
            self.warn(problem)

    def _send(self, request, shown=""):
        self.question = shown  # also copied by Copy
        self.fresh = False
        self._just_sent = (False, [])
        self.context_sent = bool(self.context)   # only changes the label: it goes with every request
        for im in self.images:
            im[2] = True
        self.action = None
        self.input.delete("1.0", "end")
        self._refresh_attachments()
        self._begin()
        self.on_submit(request)

    def followup(self, instruction):
        """The Shorter button: requests stand alone, so the last answer is sent as the text."""
        if self.busy or not self.result.strip():
            return
        self.input.delete("1.0", "end")
        self._send({"action": None, "instruction": instruction, "context": self.result.strip(),
                    "source": "the previous answer", "images": [], "new": True}, instruction)

    # ------------------------------------------------------------ talking into the bar
    def listening(self, on=True):
        """Right Ctrl went down with the bar open (on), or the recording was dropped (off)."""
        if on:
            if not self.shown:
                self._show()
            if not self.dictating:
                self.dictating = True
                self.dictation_base = self.input.get("1.0", "end-1c").rstrip()  # what you'd typed
            self.partial("")
        else:
            self._mic_reset()  # the recording ended without words (too short, or cancelled)
            if self.dictating:
                self.dictating = False
                self._set_input(self.dictation_base)

    def partial(self, text):
        """Your words so far, while you're still talking: grey, replaced by the final text."""
        if not self.dictating:
            return
        self.input.delete("1.0", "end")
        if self.dictation_base:
            self.input.insert("1.0", self.dictation_base + " ")
        self.input.insert("end", text.strip() or "Listening\u2026", "partial")
        self.input.see("end")

    def spoken(self, text):
        """What you said (Right Ctrl or the wake word) with the bar open: added to what was already
        in the box, then sent (unless SEND_WHEN_SPOKEN is False)."""
        if not self.shown:
            self._show()
        base = self.dictation_base if self.dictating else self.input.get("1.0", "end-1c").rstrip()
        self.dictating = False
        self._mic_reset()
        self._set_input(f"{base} {text.strip()}".strip())
        self.input.focus_set()  # ready for you to edit, then Enter or Send
        if SEND_WHEN_SPOKEN and not self.busy:
            self.submit()

    # the Mic button: hold it while talking, or click to start and click again to stop
    def _mic_press(self, _event=None):
        self.mic_button.tip.hide()
        if self.mic_on:                 # recording after a click: this click stops it
            self._mic_click_stop = True
            self._mic_stop()
            return "break"
        self.mic_on, self.mic_t = True, time.time()
        self._mic_paint()
        self.on_mic(True)
        return "break"

    def _mic_release(self, _event=None):
        if self._mic_click_stop:
            self._mic_click_stop = False
            return "break"
        if self.mic_on and time.time() - self.mic_t >= MIC_HOLD:
            self._mic_stop()            # held down while talking: letting go ends it
        return "break"                  # a quick click: keep recording until the next click

    def _mic_stop(self):
        if self.mic_on:
            self.mic_on = False
            self._mic_paint()
            self.on_mic(False)

    def _mic_reset(self):
        """The recording is over (words arrived, or nothing usable): back to the plain button."""
        if self.mic_on:
            self.mic_on = False
            self._mic_paint()

    def _mic_paint(self):
        if self.mic_button is None:
            return
        if self.mic_on:
            self.mic_button.set_look(fg=ON_ACCENT, bg=ERROR, hover_bg=ERROR, tip="Stop recording")
        else:
            self.mic_button.set_look(tip="Mic (hold to talk, or click to start/stop)")

    def _set_input(self, text):
        self.input.delete("1.0", "end")
        self.input.insert("1.0", text)
        self.input.mark_set("insert", "end")
        self.input.see("end")

    def expand(self):
        """Carry this little conversation into the chat window and continue there."""
        if self.busy:
            self.stop()
        self.close()
        self.on_expand()

    def new(self, keep_attachments=False):
        """Start over: forget the last answer and the little conversation, and (unless
        keep_attachments) what's attached."""
        if self.busy:
            self.stop()
        self.fresh = True
        if not keep_attachments:
            self.context, self.source, self.images = None, None, []
        self.context_sent = False
        for im in self.images:
            im[2] = False  # a new conversation: they're sent again with the next request
        self._just_sent = (False, [])
        self.action, self.result, self.question = None, "", ""
        self.input.delete("1.0", "end")
        self._refresh_attachments()
        self.clear_note()
        self.res.pack_forget()
        if self.shown:
            self.place()

    # ------------------------------------------------------------ the answer (calls from the assistant)
    def _begin(self):
        self.busy = True
        self.result = ""
        self.clear_note()
        self._set_out("")
        self.res_status.configure(text="Thinking\u2026", fg=ACCENT)
        q = self.question if len(self.question) <= 400 else self.question[:399].rstrip() + "\u2026"
        self.q_label.configure(text=f"You: {q}" if q else "",
                               wraplength=max(200, self.input.winfo_width() - 4))
        for b in self.done_buttons:
            b.pack_forget()
        self.stop_button.pack(side="left")
        if not self.res.winfo_ismapped():
            self.res.pack(fill="x")
        self._fit()
        self.place()

    def status(self, text):
        self.res_status.configure(text=text, fg=ACCENT)

    def stream(self, fragment):
        if not self.busy:
            return
        if not self.result:
            fragment = fragment.lstrip()
            self.res_status.configure(text="Writing\u2026")
        self.result += fragment
        self.out.configure(state="normal")
        self.out.insert("end", fragment)
        self.out.configure(state="disabled")
        self.out.see("end")
        self._fit()

    def done(self, stopped=False):
        self.busy = False
        self.last_used = time.time()
        if not self.result.strip():
            self._set_out("(no answer)" if not stopped else "")
            self._unsend()
        self.res_status.configure(text="Stopped" if stopped else "Text in, text out \u00b7 not spoken", fg=MUTED)
        self._end_buttons()

    def error(self, message):
        self.busy = False
        self.result = ""
        self._unsend()
        self._set_out(message)
        self.res_status.configure(text="Something went wrong", fg=ERROR)
        self._end_buttons()

    def warn(self, message):
        self.note.configure(text=message)
        self.note.pack(fill="x", pady=(8, 0))
        if self.shown:
            self.place()

    def clear_note(self):
        self.note.pack_forget()

    def stop(self):
        if self.busy and self.on_cancel:
            self.on_cancel()

    def copy(self):
        """Copy what you sent and the answer together."""
        if not self.result.strip():
            return
        text = f"User:\n{self.question}\n\nAssistant:\n{self.result.strip()}" if self.question \
            else self.result.strip()
        self.win.clipboard_clear()
        self.win.clipboard_append(text)
        self.res_status.configure(text="Copied", fg=ACCENT)

    def _unsend(self):
        """No answer was kept, so the model never saw these attachments: send them again next time."""
        ctx, imgs = self._just_sent
        self._just_sent = (False, [])
        if ctx:
            self.context_sent = False
        for im in imgs:
            im[2] = False
        self._refresh_attachments()

    def speak(self):
        """Speak it / Stop speaking."""
        if self.speaking_now:
            self.speaking(False)
            if self.on_speak:
                self.on_speak(None)  # None = stop
            return
        if self.result.strip() and self.on_speak:
            self.speaking(True)
            self.on_speak(self.result.strip())

    def speaking(self, on):
        """The answer started or stopped being read out loud."""
        self.speaking_now = on
        self.speak_button.configure(text="Stop speaking" if on else "Speak it")
        if on:
            self.res_status.configure(text="Speaking\u2026 Esc or tap Right Ctrl to stop", fg=ACCENT)
        elif not self.busy:
            self.res_status.configure(text="", fg=MUTED)

    def _end_buttons(self):
        self.stop_button.pack_forget()
        for i, b in enumerate(self.done_buttons):
            b.pack(side="left", padx=(0 if i == 0 else 6, 0))
        self._fit()
        self.place()

    def _set_out(self, text):
        self.out.configure(state="normal")
        self.out.delete("1.0", "end")
        self.out.insert("1.0", text)
        self.out.configure(state="disabled")
        self._fit()

    def _fit(self):
        """Grow the answer box with the text, up to 16 lines (then it scrolls)."""
        try:
            n = self.out.count("1.0", "end", "displaylines")
            n = n[0] if isinstance(n, tuple) else n
        except tk.TclError:
            n = None
        lines = max(3, min(16, n or 3))
        if lines != self.out_lines:
            self.out_lines = lines
            self.out.configure(height=lines)
            if self.shown:
                self.place()
