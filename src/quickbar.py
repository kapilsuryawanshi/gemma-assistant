"""
quickbar.py - the quick bar: a small panel next to the assistant's face, for written answers.

    Click the face or the tray icon, and the bar opens beside it. Ctrl+Alt+Space in any app opens it as a small
    speech bubble, and pressing it again there opens the whole bar.
    Text you had selected comes along with the key ("From Outlook: ..."), so you only say what to do with it.

    Say what you want done ("reply saying Thursday works", "summarize this").
    Text box ........ always there: Enter sends, Shift+Enter is a new line. It grows as you write.
    Mic icon ........ click it (or hold it) and talk: your words appear in the box one by one. The
                      square stops, and they wait there to be edited; Enter sends them. The arrow,
                      or Enter while you talk, stops and sends in one go.
    Right Ctrl ...... hold it while you talk: your words are sent when you're
                      done, unless something was in the box already. Then they wait for Enter too.
    Plus icon ....... a menu: attach files (documents, texts, pictures), capture part of the screen (drag over
                      it), turn the camera on, use a skill (all that are found in the skills folders), and
                      whether answers are read aloud. A picked skill is a card in the box, for one request.
    List icon ....... at the top: an overview of what it keeps and does for you (tasks, reminders, scheduled jobs, goals,
                      memory, soul), in the place of the conversation (overview.py). Esc goes back.
    Camera .......... (needs opencv-python) a small preview appears, and while it's on, every
                      request you send takes a fresh picture of what it sees. Closing the bar
                      turns it off.
    Esc ............. drops what you're saying, stops the voice, or closes the bar
    Paste ........... a long text becomes the text to work on; a copied picture or file is attached
    Drag and drop ... files from Explorer, anywhere on the bar (needs tkinterdnd2)
    Resize .......... drag the grip in the top-left corner (up and left = bigger); double-click
                      it to go back to the normal size. The size is remembered (quickbar.json).
Hover over an icon to see what it does.

The bar holds a small conversation, laid out like a chat panel: the log at the top, with what you said in
grey bubbles on the right and the answers as plain text on the left, then the text box, with a card in it
for each attachment. Each request and its answer are added at the bottom of the
log, which gets a scroll bar once it's long. The last few exchanges go to the model with every request
(talks.py), so follow-ups like "make it friendlier" just work, and so does the page about what came before
those. Document, at the top, shows that page (page.py).
On the left is the list of conversations (talklist.py), which the icon next to the grip hides and shows.
Ctrl+F searches them.
What you say goes to the one that's selected, with its name at the top, until you pick another one or press
New. "Move this question", under the last answer, puts it in another conversation. Holding
Right Ctrl opens it as a small speech bubble (bubble.py), without taking the keyboard from the app you're in.
Attachments are sent once and then stay in the conversation; an attached text is sent again
when a question needs it and it isn't in the messages that go along any more. Remove one with its x.
Answers are read aloud while they're written; the plus menu turns that off (and on again), and it's
remembered. Esc or a tap of Right Ctrl stops the voice, and the text keeps coming. The finished
answer is put on the clipboard (the tray menu can turn that off); to copy part of it, select it with
the mouse and press Ctrl+C.
Answers can use simple formatting (**bold**, `code`, lists, headings, ``` code blocks): it's
shown once the answer is complete. Copy copies the text as the model wrote it.

Under the newest answer, up to three things you could ask next (suggest.py): a click sends one. They go
away with your next request, and are no part of the conversation. The tray menu turns them off.

The assistant's name (shown in the bar's labels) comes from the assistant: see --name.
Pictures need a model that can see images; if it can't, the bar shows Ollama's error.
Everything here runs in the face window's tkinter thread: face.Face passes calls in.
"""

import base64
import collections
import ctypes
import io
import math
import os
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog
from tkinter import font as tkfont

import filetext
from bubble import BUBBLE_LINES, BUBBLE_WIDTH, Bubble
from formatted import Formatted
from longtext import joined_texts
from looks import reading_font, round_corners
from onscreen import LIVE_SECONDS, WORKING, WordByWord, work_area
from phrases import count_label, counted
from store import JsonStore
from talklist import TalkList, cut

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

WRITING, SPEAKING = "Writing\u2026", "Speaking\u2026 Esc or tap Right Ctrl to stop"  # shown under your question, then under the answer
QUESTION_CHARS = 2000        # of a question, shown in the conversation
LOG_LINES = 18              # the conversation log's height in lines (normal size) ...
UNDER_LINES = 6             # ... and what the bar has room for besides: what you could ask next, for example
DEFAULT_COLS = 52           # the box's and the log's width in characters (normal size)
LONG_PASTE = 280            # pasted text longer than this becomes "the text to work on"
MAX_IMAGES = 4
MAX_FILES = 5               # attached at the same time, besides the pictures
MAX_FILE_CHARS = 200_000
MAX_DOCUMENT_CHARS = 1_000_000   # of a Word, PowerPoint or PDF file: about 400 pages
TEXT_FILES = (".txt", ".md", ".csv", ".log", ".json", ".py", ".xml", ".html", ".htm", ".ini",
              ".yaml", ".yml", ".eml")
IMAGE_FILES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
HEARD_MAX_CHARS = 700     # of what you say, shown while you talk: the newest part
MIC_HOLD = 0.35             # letting go of the mic sooner than this was a click: it records until the next one
def icon_list():
    """A panel with a list in its left part."""
    return [_rounded_rect(3, 4, 21, 20, 2.5), [(10, 4), (10, 20)], [(5.5, 8.5), (7.5, 8.5)], [(5.5, 12), (7.5, 12)]]


def icon_overview():
    """Three lines with a box in front of each."""
    return [stroke for y in (6, 12, 18) for stroke in (_rounded_rect(3.5, y - 1.5, 6.5, y + 1.5, 0.8), [(10, y), (20.5, y)])]


INPUT_MAX_LINES = 6         # the text box grows with what's in it up to this, then scrolls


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


def show_quietly(win):
    """Shows a window, and leaves the keyboard with the app you're in."""
    front = _user32.GetForegroundWindow() if os.name == "nt" else None
    win.deiconify()  # (Windows gives it the keyboard)
    win.lift()
    if front:
        win.update_idletasks()
        _user32.SetForegroundWindow(front)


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


def icon_plus():
    return [[(12, 5), (12, 19)], [(5, 12), (19, 12)]]


def icon_mic():
    return [_rounded_rect(9, 3, 15, 14.5, 3), _arc(12, 11.5, 6, 0, 180, 14),
            [(12, 17.5), (12, 20.5)], [(8.5, 20.5), (15.5, 20.5)]]


def icon_stop():
    return [_rounded_rect(12 - r, 12 - r, 12 + r, 12 + r, 0.5) for r in (4.5, 3.2, 1.9, 0.6)]  # a filled square


def icon_send():
    return [[(12, 19), (12, 5)], [(6, 11), (12, 5), (18, 11)]]


def icon_close():
    return [[(6, 6), (18, 18)], [(18, 6), (6, 18)]]


def icon_expand():
    return [[(14, 4), (20, 4), (20, 10)], [(20, 4), (13.5, 10.5)], [(10, 20), (4, 20), (4, 14)], [(4, 20), (10.5, 13.5)]]


def icon_grip():
    """Diagonal lines in the top-left corner: drag here to resize."""
    return [[(5, 15), (15, 5)], [(5, 21), (21, 5)], [(5, 9), (9, 5)]]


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
        self.label = tk.Label(tip, text=self.text, justify="left", bg=CARD, fg=TEXT, font=self.font, padx=7, pady=3)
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
    """A flat button with round corners showing a line icon, with a tooltip."""

    def __init__(self, parent, icon, tip, command, font, scale=1.0, size=32):
        k = scale
        super().__init__(parent, width=round(size * k), height=round((size - 2) * k), bg=PANEL,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.icon, self.command, self.k, self.size = icon, command, k, size
        self.fg, self.bg, self.hover_bg = SOFT, PANEL, CARD
        self.hover, self.count = False, 0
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

    def set_count(self, count):
        """A small number in the corner: something waits for you there. 0: none."""
        self.count = count
        self._draw()

    def _set_hover(self, on):
        self.hover = on
        self._draw()

    def _click(self, event):
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        if inside and self.command is not None:
            self.command()

    def _draw(self):
        self.delete("all")
        w, h = round(self.size * self.k), round((self.size - 2) * self.k)
        back = [v for p in _rounded_rect(0, 0, w - 1, h - 1, 7 * self.k) for v in p]
        color = self.hover_bg if self.hover else self.bg
        self.create_polygon(*back, fill=color, outline=color)
        k = self.k * 20 / 24                                  # the 24-grid drawn 20 px wide
        ox = (round(self.size * self.k) - 24 * k) / 2
        oy = (round((self.size - 2) * self.k) - 24 * k) / 2
        width = max(1.5, 1.8 * k)
        for pts in self.icon():
            flat = [v for x, y in pts for v in (ox + x * k, oy + y * k)]
            self.create_line(*flat, fill=self.fg, width=width, capstyle="round", joinstyle="round")
        if self.count:
            r = 6.5 * self.k
            self.create_oval(w - 1 - 2 * r, 0, w - 1, 2 * r, fill=WARN, outline=PANEL, tags="count")
            self.create_text(w - 1 - r, r, text=count_label(self.count), fill=BG, font=(self.tip.font[0], -round(9 * self.k), "bold"), tags="count")


class SoundWave(tk.Canvas):
    """How loud you've been in the last seconds, moving left: shows that it hears you."""

    EVERY = 70    # ms
    LOUD = 2500   # a level (int16 RMS) that gives a full bar

    def __init__(self, parent, level, scale=1.0):
        super().__init__(parent, width=1, height=round(30 * scale), bg=PANEL, highlightthickness=0, bd=0)
        self.level, self.k = level, scale
        self.heard, self.job = collections.deque(maxlen=400), None

    def start(self):
        self.stop()
        self.heard.clear()
        self._tick()

    def stop(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None

    def _tick(self):
        self.heard.append(min(1.0, self.level() / self.LOUD))
        self.delete("all")
        k, middle = self.k, self.winfo_height() / 2
        x = self.winfo_width() - 4 * k
        for loud in list(reversed(self.heard)) + [0.0] * self.heard.maxlen:
            if x < 4 * k:
                break
            half = max(1.0, 10 * loud) * k
            self.create_rectangle(x - k, middle - half, x + k, middle + half, width=0,
                                  fill=SOFT if loud > 0.1 else MUTED)
            x -= 6 * k
        self.job = self.after(self.EVERY, self._tick)


class RoundedBox(tk.Frame):
    """A frame with round corners. Pack things into it with at least PAD around them (times the scale)."""

    PAD = 5

    def __init__(self, parent, scale=1.0, radius=14):
        super().__init__(parent, bg=BG)
        self.r, self.color = radius * scale, BORDER
        self.back = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        self.back.place(x=0, y=0, relwidth=1, relheight=1)  # behind the rest; it takes no room of its own
        self.back.bind("<Configure>", self._draw)

    def edge(self, color):
        if color != self.color:
            self.color = color
            self._draw()

    def _draw(self, _event=None):
        c = self.back
        w, h = c.winfo_width(), c.winfo_height()
        c.delete("all")
        pts = _rounded_rect(0, 0, w - 1, h - 1, min(self.r, w / 2, h / 2))
        c.create_polygon(*[v for p in pts for v in p], fill=PANEL, outline=self.color)


class Said(tk.Canvas):
    """What you said, in a grey bubble in the conversation log. It's as wide as its text, up to most of the log's width,
    and the log puts it on the right. Its text can be selected with the mouse and copied with Ctrl+C."""
    SHARE = 0.82   # of the log's width

    def __init__(self, log, text, font, width, scale=1.0):
        super().__init__(log, bg=BG, highlightthickness=0, bd=0, cursor="arrow", selectbackground="#2E5560", selectforeground=TEXT)
        self.zoom, self.room = scale, 0
        self.words = self.create_text(0, 0, anchor="nw", text=text, font=font, fill=TEXT)
        self.fit(width)
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", lambda e: self.select_to(self.words, f"@{e.x},{e.y}"))
        self.bind("<<Copy>>", self._copy)
        for wheel in ("<MouseWheel>", "<Button-4>", "<Button-5>"):  # over a bubble, the log scrolls too
            self.bind(wheel, lambda e, wheel=wheel: log.event_generate(wheel, **({"delta": e.delta} if wheel == "<MouseWheel>" else {})))

    def fit(self, width):
        """The log is this wide now."""
        if width == self.room:
            return
        self.room, k = width, self.zoom
        side, above = round(13 * k), round(8 * k)
        self.itemconfigure(self.words, width=max(80, int(width * self.SHARE) - 2 * side))
        x0, y0, x1, y1 = self.bbox(self.words)
        w, h = x1 - x0 + 2 * side, y1 - y0 + 2 * above
        self.move(self.words, side - x0, above - y0)
        self.delete("back")
        pts = _rounded_rect(0, 0, w - 1, h - 1, min(12 * k, h / 2))
        self.create_polygon(*[v for p in pts for v in p], fill=CARD, outline=CARD, tags="back")
        self.tag_lower("back")
        self.configure(width=w, height=h)

    def _press(self, event):
        self.focus_set()  # so Ctrl+C copies from here
        self.select_clear()
        self.select_from(self.words, f"@{event.x},{event.y}")

    def _copy(self, _event=None):
        if self.select_item():
            first, last = self.index(self.words, "sel.first"), self.index(self.words, "sel.last")
            self.clipboard_clear()
            self.clipboard_append(self.itemcget(self.words, "text")[first:last + 1])
        return "break"


# ================================================================ the camera

class Camera:
    """One webcam, turned on and off by the windows that use it (the quick bar).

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

def _spoken(name):
    """'process-emails' -> 'Process emails'"""
    name = name.replace("-", " ")
    return name[:1].upper() + name[1:]


class QuickBar(Bubble, Formatted):
    """The window. Create it and call its methods only from the tkinter thread. It's also the speech bubble (bubble.py)."""

    BAR_EDGE, BUBBLE_EDGE = BORDER, ACCENT

    def __init__(self, root, anchor, on_submit, on_talk, on_cancel=None, on_quiet=None, open_flag=None,
                 on_mic=None, camera=None, name="Assistant", settings_path=None, on_reads=None, reads=True, on_open=None,
                 on_room=None, mic_level=None, on_email=None, skills=None, bubble_flag=None, on_close=None, on_overview=None, on_track=None):
        self.root, self.anchor = root, anchor          # anchor: the face window it sits next to
        self.name = name                               # the assistant's name, for the labels
        self.camera = camera                           # a shared Camera, or None for no camera
        self.cam_photo, self.cam_ticking = None, False
        self.on_mic = on_mic                           # on_mic(True) starts recording, (False) stops, (False, True) drops it
        self.mic_on, self.mic_t = False, 0.0
        self.mic_level = mic_level or (lambda: 0.0)    # how loud the microphone is right now (int16 RMS)
        self.then = None                               # what happens to your words: "edit", "send", or None (see spoken)
        self.on_reads, self.reads = on_reads, reads    # answers are read aloud; on_reads(False) = not any more
        self.on_submit, self.on_cancel, self.on_quiet = on_submit, on_cancel, on_quiet
        self.file = JsonStore(settings_path, note=lambda text: None) if settings_path else None   # where the bar's size is remembered (None: not)
        self.on_open = on_open                         # on_open(small, grown) each time it opens. small: as a bubble; grown: it was one
        self.on_close = on_close                       # called when you close the bubble
        self.on_email = on_email                       # called with the key of an email whose link was clicked
        self.on_overview, self.on_track = on_overview, on_track   # on_overview(tab) asks what's in it, on_track(run) does something there
        self.overview = None                           # what it keeps track of, in the place of the conversation (overview.py)
        self.page_path, self.page = None, None    # the page about the conversation, and its window (page.py)
        self.on_talk = on_talk                         # on_talk(action, id, value): you picked, renamed, ... a conversation
        self.talk_id, self.talk_name, self.movable = None, "", False   # the one that's selected (see conversations)
        self.others = []                               # the ones a question can be moved to
        self.by_voice = False                          # it opened because you started talking
        self.dictated = False                          # what's in the box is what you said
        self.told = ""                                 # said about the conversations themselves (see said)
        self.capture_hidden = self.hide_capture = False  # is it, and should it be, left out of screenshots
        self.on_room = on_room                         # asks what's left of the context window (see check_room)
        self.open_flag = open_flag                     # threading.Event, set while the bar shows
        self.bubble_flag = bubble_flag                 # the same for when it's a bubble
        self.texts = []                # what's attached: see _add_text. "sent": it's in this conversation already
        self.kept = (None, ([], []))   # (a conversation, what was attached to it) as it was saved last
        self.skills, self.skill = skills, None   # skills() gives [(name, what it does)]; the one picked for the next request
        self.problems = []             # with the files being attached (see _open_files)
        self.images = []               # [[label, base64, sent, a small one for its card]]
        self._just_sent = ([], [])     # the texts and pictures that the request now being answered sent for the first time
        self.dictating, self.dictation_base = False, ""   # Right Ctrl held: live words in the box
        self.reveal = WordByWord(root, self._draw_partial)  # they appear one by one
        self.speaking_now = False      # the answer is being read out
        self.end_status = ""           # shown once it's written and read
        self.menu = None         # the plus icon's menu, once it has been opened
        self.busy = False
        self.shown = False
        self.result = ""
        self.question = ""       # what you sent, shown above the answer
        family = "Segoe UI" if os.name == "nt" else "DejaVu Sans"
        self.font = lambda size, weight="normal": (family, size, weight)
        self.reading = reading_font(root, self.font)   # for answers
        try:
            self.k = max(1.0, root.winfo_fpixels("1i") / 96.0)   # screen scaling, for the icons
        except tk.TclError:
            self.k = 1.0
        size = self._load_size()
        self.cols = int(min(200, max(40, size.get("cols", DEFAULT_COLS))))
        self.lines = int(min(80, max(6, size.get("lines", LOG_LINES))))
        self.listed = size.get("list", True)           # the list of conversations is showing
        self.closed = set(size.get("closed", ()))      # the folders in it that are folded
        self.sized = "cols" in size  # resized by you, so the size is remembered
        self._grab, self._resize_job = None, None
        self._init_bubble()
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
        body = self.body = tk.Frame(w, bg=BG, padx=14, pady=12)
        body.pack(side="right", padx=1, pady=1, fill="both", expand=True)
        body.pack_propagate(False)  # its size is set in _fit_size, whatever is in it. The log takes what the rest leaves
        self.side = TalkList(w, self.font, self.k, self._talk_action, lambda row, name: Tooltip(row, name, self.font(9)),
                             self.closed, self._save_size)
        w.bind("<Control-f>", self._search)

        head = tk.Frame(body, bg=BG)
        head.pack(fill="x")
        # the bar sits above the face with its bottom-right corner fixed, so it grows up and left:
        # the resize grip is in the top-left corner
        grip = IconButton(head, icon_grip, "Drag to resize \u00b7 double-click for the normal size", None,
                          self.font(9), scale=self.k, size=22)
        grip.configure(cursor="size_nw_se" if os.name == "nt" else "top_left_corner")
        grip.bind("<ButtonPress-1>", self._resize_start, add="+")
        grip.bind("<B1-Motion>", self._resize_drag)
        grip.bind("<ButtonRelease-1>", self._resize_end, add="+")
        grip.bind("<Double-Button-1>", self._resize_reset)
        grip.pack(side="left", padx=(0, 6))
        self.list_button = IconButton(head, icon_list, "", self.toggle_list, self.font(9), scale=self.k, size=26)
        self.list_button.pack(side="left", padx=(0, 6))
        self.overview_button, self.waiting = None, 0
        if self.on_overview is not None:
            self.overview_button = IconButton(head, icon_overview, "", self.toggle_overview, self.font(9), scale=self.k, size=26)
            self.overview_button.pack(side="left", padx=(0, 6))
        self.head = head
        self.title = tk.Label(head, text=f"Ask {self.name}", bg=BG, fg=TEXT, font=self.font(11, "bold"))
        self.title.pack(side="left")
        self._button(head, "\u00d7", self.close, small=True).pack(side="right")
        self._button(head, "New", self._new_pressed, small=True).pack(side="right", padx=(0, 6))
        link = tk.Label(head, text="Document", bg=BG, fg=ACCENT, font=self.font(9, "underline"), cursor="hand2")
        link.bind("<ButtonRelease-1>", lambda _e: self.show_page())
        link.pack(side="right", padx=(0, 10))
        Tooltip(link, "What this conversation came to so far", self.font(9))
        self.room = tk.Label(head, bg=BG, fg=MUTED, font=self.font(8))  # how much of the context window is used
        self.room_tip = Tooltip(self.room, "", self.font(9))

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

        # From the bottom up: notes, the text box, the camera. What's packed last (the log) gets what's left.
        self.note_box = tk.Frame(body, bg=BG)
        self.note_box.pack(side="bottom", fill="x")
        self.note = tk.Label(self.note_box, bg=BG, fg=WARN, font=self.font(9), justify="left",
                             anchor="w", wraplength=400)

        # where you type, with the plus menu and the mic in it; your words show here while you talk.
        # While the mic icon records, the text sits above the icons (see _mic_paint).
        self.type_box = box = RoundedBox(body, scale=self.k)
        box.pack(side="bottom", fill="x", pady=(8, 0))
        self.attach_box = tk.Frame(box, bg=PANEL)  # the cards of what's attached, above the text (see _refresh_attachments)
        self.attach_box.columnconfigure((0, 1), weight=1, uniform="cards")
        pad = round(box.PAD * self.k)
        self.plus_button = self._icon_button(box, icon_plus, "Attach, capture, camera", self._plus_pressed)
        self.plus_button.grid(row=2, column=0, sticky="s", padx=(pad, 0), pady=pad)
        box.columnconfigure(1, weight=1)
        self.mic_button = None
        if self.on_mic is not None:
            self.mic_button = self._icon_button(box, icon_mic, "", None)
            self.mic_button.bind("<ButtonPress-1>", self._mic_press, add="+")
            self.mic_button.bind("<ButtonRelease-1>", self._mic_release, add="+")
            self.mic_button.grid(row=2, column=2, sticky="s", padx=(0, pad), pady=pad)
            self.wave = SoundWave(box, self.mic_level, self.k)
            self.send_button = self._icon_button(box, icon_send, "Stop and send", self._mic_send)
            self.send_button.set_look(fg=ON_ACCENT, bg=ACCENT, hover_bg="#B5F0FF")
        self.input = tk.Text(box, height=1, width=1, wrap="word", bg=PANEL, fg=TEXT, insertbackground=TEXT,
                             selectbackground="#2E5560", relief="flat", bd=0, padx=6, pady=4,
                             font=self.font(11), undo=True, highlightthickness=0)
        self._mic_paint()
        self.input.tag_configure("partial", foreground=MUTED)   # words still being heard
        self.input.bind("<Key>", self._key)
        self.input.bind("<Return>", self._enter)
        self.input.bind("<KP_Enter>", self._enter)
        self.input.bind("<<Paste>>", self._paste)
        self.input.bind("<<Modified>>", self._input_changed)
        self.input.bind("<Configure>", self._fit_input)
        self.hint_text = self.bar_hint = f"Ask {self.name} a question or start a task\u2026"
        self.hint = tk.Label(self.input, text=self.hint_text, bg=PANEL,
                             fg=MUTED, font=self.font(11), bd=0, padx=0, pady=0, cursor="xterm")
        self.hint.bind("<ButtonPress-1>", lambda _e: self._focus())
        self.hint.place(x=8, y=4, bordermode="outside")  # (a little to the right of the cursor)
        w.bind("<<Paste>>", self._paste_elsewhere)

        # the conversation log (hidden until the first request); a scroll bar appears once it's long.
        # Like a chat panel, it sits at the top, above the attachments, the box and the buttons
        # (see _begin), so the newest answer is right above where you type.
        self.main = tk.Frame(body, bg=BG)  # the overview covers what's in it (see open_overview)
        self.main.pack(fill="both", expand=True)
        self.res = tk.Frame(self.main, bg=BG)
        log_box = tk.Frame(self.res, bg=BG)
        tk.Frame(self.res, bg=BORDER, height=1).pack(side="bottom", fill="x", pady=(12, 4))  # divides it from the box
        log_box.pack(fill="both", expand=True, pady=(6, 0))  # (what comes under it is packed before it, from the bottom up)
        self.out = tk.Text(log_box, height=1, width=1, wrap="word", bg=BG, fg=TEXT, relief="flat", bd=0,
                           font=self.reading(10), padx=0, pady=4, highlightthickness=0, cursor="arrow",
                           spacing2=round(2 * self.k), spacing3=round(2 * self.k),
                           selectbackground="#2E5560", state="disabled", yscrollcommand=self._log_scrolled)
        self.log_bar = tk.Scrollbar(log_box, orient="vertical", command=self._drag_bar)
        self.out.pack(side="left", fill="both", expand=True)
        self.at_end = True  # the end of the log stays in sight, until you scroll up to read something
        for event in ("<Configure>", "<<WidgetViewSync>>"):  # (tkinter works out how high long texts are a moment later)
            self.out.bind(event, self._settle)
        self.out.bind("<Configure>", self._fit_said, add="+")
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>", "<Key>", "<B1-Motion>"):
            self.out.bind(event, lambda _e: self.out.after_idle(self._you_scrolled), add="+")
        self.out.bind("<Button-1>", lambda _e: self.out.focus_set(), add="+")  # so Ctrl+C copies a selection
        self.out.tag_configure("said", justify="right", spacing3=round(10 * self.k))  # the line with a bubble in it (see Said)
        self.out.tag_configure("next", spacing3=round(8 * self.k))   # the empty line between two exchanges
        self.out.tag_configure("note", foreground=MUTED, font=self.font(9, "italic"))
        self.out.tag_configure("err", foreground=ERROR, font=self.font(10))
        self.out.tag_configure("status", foreground=MUTED, font=self.font(9), spacing1=3)
        self.out.mark_set("status", "1.0")  # what it's doing now is written from here on (see _show_status)
        self._format_tags()
        self.res_buttons = tk.Frame(self.res, bg=BG)
        self.log_box = log_box
        self.stop_button = self._button(self.res_buttons, "Stop", self.stop)  # (while it's writing)
        self.stop_button.pack(side="left")
        self.next_box = tk.Frame(self.res, bg=BG)  # what you could ask next (see suggest)
        self.move_link = tk.Label(self.res, text="Move this question\u2026", bg=BG, fg=MUTED, font=self.font(9), cursor="hand2")
        self.move_link.bind("<ButtonRelease-1>", self._move_pressed)
        Tooltip(self.move_link, "Put your last question and its answer in another conversation", self.font(9))
        self._build_bubble(IconButton, icon_expand, icon_close)
        w.update_idletasks()
        self.rest = head.winfo_reqheight() + box.winfo_reqheight() + 56   # how high all but the log is (56: the space around them)
        self._fit_size()
        self._show_list()
        self._light_overview()
        self.drops = self._accept_drops()

    # ------------------------------------------------------------ the text box
    def _focus(self):
        self.input.focus_set()

    def _input_changed(self, _event=None):
        if self.input.edit_modified():
            self.input.edit_modified(False)  # so that the next change is reported too
            if self.input.get("1.0", "end-1c"):
                self.hint.place_forget()
            else:
                self.hint.place(x=8, y=4, bordermode="outside")
            self._fit_input()

    def _fit_input(self, _event=None):
        """As many lines as it needs, up to INPUT_MAX_LINES."""
        n = self.input.count("1.0", "end-1c", "displaylines") or 0
        lines = min(INPUT_MAX_LINES, (n[0] if isinstance(n, tuple) else n) + 1)
        if lines != int(self.input.cget("height")):
            self.input.configure(height=lines)
            self.input.see("insert")

    def _key(self, event):
        """What you type while you're talking would be overwritten by your words, so it's left out."""
        return "break" if self.dictating and event.keysym != "Escape" else None

    def _plus_menu(self):
        look = dict(bg=CARD, fg=TEXT, activebackground=ACCENT_SOFT, activeforeground=TEXT, font=self.font(10))
        menu = tk.Menu(self.win, tearoff=0, relief="flat", bd=0, selectcolor=ACCENT, **look)
        menu.add_command(label="Attach a file or picture\u2026", command=self._attach)
        menu.add_command(label="Capture part of the screen", command=self._capture)
        if self.camera is not None:
            menu.add_command(label="Turn camera off" if self._camera_live() else "Turn camera on",
                             command=self._camera_toggle)
        if found := self.skills() if self.skills is not None else []:
            menu.add_separator()
            more, small = tk.Menu(menu, tearoff=0, relief="flat", bd=0, selectcolor=ACCENT, **look), tkfont.Font(font=self.font(10))
            for name, what in found:
                more.add_command(label=f"{_spoken(name)}  \u2013  {cut(what, small, round(420 * self.k))}", command=lambda s=(name, what): self._pick_skill(s))
            menu.add_cascade(label="Skills", menu=more)
        if self.on_reads is not None:
            self.reads_var = tk.BooleanVar(self.win, self.reads)
            menu.add_separator()
            menu.add_checkbutton(label="Read answers aloud", variable=self.reads_var, command=self._toggle_reads)
        return menu

    def _pick_skill(self, skill):
        """The next request goes to this skill. None: to no skill after all."""
        self.skill = skill
        self._refresh_attachments()
        self.input.focus_set()

    def _plus_pressed(self):
        if self.menu is not None:
            self.menu.destroy()
        self.menu = self._plus_menu()
        self.menu.update_idletasks()
        b = self.plus_button
        self.menu.tk_popup(b.winfo_rootx(), max(0, b.winfo_rooty() - self.menu.winfo_reqheight() - 6))

    # ------------------------------------------------------------ what's left of the context window
    def check_room(self):
        """Ask how much of the context window the next request leaves free; show_room gets the answer."""
        if self.on_room is None or not self.shown or self.small or self.busy:
            return
        text = joined_texts(self._texts(sent=False))[0]
        self.on_room({"text": text, "pictures": sum(not im[2] for im in self.images)})

    def show_room(self, left, room, tight=False):
        """left: free tokens of the room there is (None: not known, so nothing is shown). tight: there's
        hardly any left for a question and its answer."""
        if not room:
            self.room.pack_forget()
            return
        left = max(0, left)
        self.room.configure(text=f"{100 - 100 * left // room}% used", fg=WARN if tight else MUTED)
        self.room_tip.set_text(
            f"Context window: about {room - left:,} of {room:,} tokens are used by {self.name}'s instructions,\n"
            f"your notes and this conversation. {left:,} are free for your next question and its answer.\n"
            + ("It's nearly full: New clears the conversation, or pick a larger one in the tray menu." if tight else
               "When it fills up, the oldest messages are left out."))
        if not self.room.winfo_manager():
            self.room.pack(side="left", padx=(10, 0))
        self._fit_name()

    # ------------------------------------------------------------ the conversations (talks.py)
    def conversations(self, state, exchanges=None):
        """state: "list" (see TalkList.show), and for the conversation that's selected: "current" (its id), "name",
        "page" (the file with its page), "movable" (can the last question go to another one?), "same" (it's the one that
        was selected before: a new one gets its id with the first question) and "attached" (see Talks.attached).
        "bubble": this is the one for the bubble, and "kind": see Talk.
        exchanges: what was said in it, to show instead of what's in the log now."""
        if bool(state.get("bubble")) != self.small:
            return  # it was meant for the other shape, which gets it again when it opens
        before = self.talk_id
        other = state["current"] != before and not state.get("same")
        self.talk_id, self.talk_name, self.page_path, self.movable = state["current"], state["name"], state["page"], state["movable"]
        self.others = [(id, name) for id, name, _last, kind, *_ in state["list"] if id not in (None, self.talk_id) and not kind]
        if self.small:  # it shows what was said since it opened, unless you asked for another conversation
            self.movable = False
            if other and not state.get("kind") and exchanges is not None:
                self._load(exchanges, False)
            if self.talk_id != before:
                self._keep_attachments()
            return
        self.side.show(state["list"], self.talk_id)
        if self.page is not None:
            self.page.follow(self.page_path)
        self._fit_name()
        if exchanges is not None and (other or not self.busy):
            self._load(exchanges, other, before, state.get("attached") or ([], []))
        if self.talk_id != before and not other:
            self._keep_attachments()  # it has an id now
        self._show_move()

    def _keep_attachments(self, id=None, sent=False):
        """What's attached stays with its conversation, also when it's closed. sent: only what was sent."""
        id = id or self.talk_id
        now = ([dict(t) for t in self.texts if t["sent"] or not sent], [list(im[:3]) for im in self.images if im[2] or not sent])
        if id and self.kept != (id, now) and (any(now) or self.kept[0] == id and any(self.kept[1])):
            self.kept = (id, now)
            self.on_talk("attached", id, now)

    def _load(self, exchanges, other, before=None, attached=([], [])):
        """Shows what was said in the conversation that's selected now. other: it's another one than before (that one's
        id). attached: what's attached to this one."""
        if other:  # what you attached and didn't send yet comes along; the rest stays with the other one
            texts, images = [t for t in self.texts if not t["sent"]], [im for im in self.images if not im[2]]
            if before and (texts or images):
                self._keep_attachments(before, sent=True)
            names, seen = [t["name"] for t in texts], [im[1] for im in images]
            self.texts = [dict(t) for t in attached[0] if t["name"] not in names] + texts
            self.images = [[*im, self._thumbnail(im[1])] for im in attached[1] if im[1] not in seen] + images
            self._just_sent, self.kept = ([], []), (self.talk_id, (attached[0], attached[1]))
            self._refresh_attachments()
        elif not self.only_new and not self.told and self.result and exchanges and self.result.strip().startswith(exchanges[-1][1].strip()):
            return  # it's all there already, with what you could ask next
        self.busy, self.result, self.question, self.end_status, self.only_new = False, "", "", "", False
        self._drop_suggestions()
        self.res_buttons.pack_forget()
        self._clear_log()
        o = self.out
        if exchanges:
            self._show_log()
            for question, answer in exchanges:
                self._write_question(question)
                o.configure(state="normal")
                self._render(answer.strip())
                o.configure(state="disabled")
        else:
            self._hide_log()
        self._to_end()
        if other or self.told:  # (it's loaded again each time the bar opens, also after you've picked a file: what's wrong
            self.clear_note()   # with that file has to stay)
        if not self.small and not self.told and not exchanges and self.page_path and os.path.exists(self.page_path):
            self.told = "What was said before isn't here word for word, but the AI knows its page: click Document to read it."
        if self.told:
            self.note.configure(text=self.told, fg=SOFT)
            self.note.pack(fill="x", pady=(8, 0))
            self.told = ""
        self.check_room()

    def _clear_log(self):
        self.out.configure(state="normal")
        self.out.delete("1.0", "end")
        self.out.configure(state="disabled")

    def said(self, text):
        """The answer to something about the conversations themselves ("new conversation"), which is no part of one.
        It shows up once the log is there again."""
        if self._is_dropped():
            return
        if self.small:
            if self.busy:
                self.stream(text)
                self.done()
            else:  # it shows another conversation already
                self.note.configure(text=text, fg=SOFT)
                self.note.pack(fill="x", pady=(8, 0))
            return
        self.busy, self.result, self.told = False, "", text

    def _talk_action(self, action, id=None, value=None):
        if action == "show":  # you clicked the one that's selected already
            return self.close_overview()
        if self.busy and action not in ("rename", "pin", "folder", "rename_folder", "search"):
            self.warn(f"{self.name} is still answering. Press Stop first, or wait a moment.")
            return None
        if action in ("select", "new", "move"):
            self.close_overview()
        return self.on_talk(action, id, value)

    def _search(self, _event=None):
        """Ctrl+F: to the search box, also when the list is hidden."""
        if not self.listed:
            self.toggle_list()
        self.side.search_box.focus_force()
        return "break"

    def toggle_list(self):
        self.listed = not self.listed
        self._show_list()
        self._save_size()
        if self.shown:
            self.place()

    def _show_list(self):
        if self.listed:
            self.side.pack(side="left", fill="y", padx=(1, 0), pady=1)
        else:
            self.side.pack_forget()
        self.list_button.set_look(fg=ACCENT if self.listed else SOFT, tip="Hide the conversations" if self.listed else "Show the conversations")

    # ------------------------------------------------------------ what it keeps track of (overview.py)
    def open_overview(self, tab=None):
        """Shows the overview in the place of the conversation. The text box stays: what you send goes to the
        conversation, which is there again then."""
        if self.on_overview is None:
            return
        if self.overview is None:
            from overview import Overview
            self.overview = Overview(self.main, self.font, self.k, self.on_overview, self.on_track, self._fill)
        if not self.shown or self.small:  # (a bubble has no room for it, so that goes on in the bar)
            self._show()
        self.overview.place(x=0, y=0, relwidth=1, relheight=1)
        self.overview.lift()
        self.win.update_idletasks()
        self.overview.open(tab)
        self._light_overview()
        self._fit_name()

    def close_overview(self):
        if self._in_overview():
            self.overview.close()
            self.overview.place_forget()
            self._light_overview()
            self._fit_name()

    def toggle_overview(self):
        self.close_overview() if self._in_overview() else self.open_overview()

    def _in_overview(self):
        return self.overview is not None and bool(self.overview.winfo_manager())

    def _light_overview(self):
        if self.overview_button is not None:
            on = self._in_overview()
            self.overview_button.set_look(fg=ACCENT if on else SOFT, tip="Back to the conversation" if on else "Tasks, reminders, jobs, goals, memory, soul" + (
                f"\n{counted(self.waiting, 'suggested task')} to accept or dismiss" if self.waiting else ""))

    def set_waiting(self, count):
        """How many suggested tasks wait for you: a number on the icon."""
        self.waiting = count
        if self.overview_button is not None:
            self.overview_button.set_count(count)
            self._light_overview()

    def tracked(self, tab, sections):
        """What's in a tab, for the overview."""
        if self._in_overview():
            self.overview.show(tab, sections)

    def track_said(self, text, back=None):
        """What came of something you did in the overview."""
        if self._in_overview():
            self.overview.said(text, back)

    def _fill(self, text):
        """Text for you to finish."""
        self._set_input(text)
        self._focus()

    def _fit_name(self):
        """The name of the conversation, as much of it as fits next to the rest of the top row."""
        if self._in_overview():
            self.title.configure(text="Overview")
            return
        if not self.talk_name:
            self.title.configure(text=f"Ask {self.name}")
            return
        self.head.update_idletasks()
        taken = sum(c.winfo_reqwidth() + 10 for c in self.head.pack_slaves() if c is not self.title)
        font = tkfont.Font(font=self.font(11, "bold"))
        self.title.configure(text=cut(self.talk_name, font, max(60, self.width - taken - 10)))

    def _show_move(self):
        if self.movable and not self.busy and self.res.winfo_manager():
            self.move_link.pack(side="bottom", anchor="e", pady=(6, 0), before=self.log_box)
        else:
            self.move_link.pack_forget()

    def _move_menu(self):
        look = dict(bg=CARD, fg=TEXT, activebackground=ACCENT_SOFT, activeforeground=TEXT, font=self.font(10), tearoff=0, relief="flat", bd=0)
        menu = tk.Menu(self.win, **look)
        menu.add_command(label="To a new conversation", command=lambda: self._talk_action("move"))
        if self.others:
            menu.add_separator()
        font = tkfont.Font(font=self.font(10))
        for id, name in self.others[:15]:
            menu.add_command(label=cut(name, font, 320), command=lambda id=id: self._talk_action("move", id))
        return menu

    def _move_pressed(self, event):
        if self.menu is not None:
            self.menu.destroy()
        self.menu = self._move_menu()
        self.menu.tk_popup(event.x_root, event.y_root)

    # ------------------------------------------------------------ showing
    def open(self, text=None, source=None):
        """Show the bar, with the conversation that's selected, however long ago that was. text: a selection to attach."""
        if text:
            self._add_text(text, source)
        self._show()

    def toggle(self):
        if self.shown and not self.small:
            self.close()
        else:
            self.open()

    def open_for_voice(self, small=False):
        """You've started talking, in whatever app you're in: open next to it, and show your words. small: as a bubble."""
        if not self.shown:
            self._show(quietly=True, small=small)
            self.by_voice = True
        self.listening(True)

    def exclude_from_capture(self, on):
        """Leave the bar out of screenshots, or not any more. capture_hidden says whether that worked."""
        self.hide_capture = on
        if self.shown:
            self._hide_capture()

    def _hide_capture(self):
        ok = False
        if os.name == "nt" and (self.hide_capture or self.capture_hidden):
            try:
                ok = bool(_user32.SetWindowDisplayAffinity(ctypes.c_void_p(int(self.win.wm_frame(), 16)), 0x11 if self.hide_capture else 0))
            except Exception:
                ok = False
        self.capture_hidden = self.hide_capture and ok

    def _show(self, quietly=False, small=False):
        """quietly: the keyboard stays with the app you're in. small: as a bubble."""
        grown = self.small and not small
        if grown:
            self._to_bar()
        elif small and not self.small:
            self._to_bubble()
        self.shown, self.by_voice = True, False
        if self.bubble_flag is not None:  # (before the other one: nobody may take a bubble for the bar)
            self.bubble_flag.set() if small else self.bubble_flag.clear()
        if self.open_flag is not None:
            self.open_flag.set()
        if self.on_open:
            self.on_open(small, grown)
        self.check_room()
        self.place()  # before it appears, so it never shows up somewhere else first
        if quietly:
            show_quietly(self.win)
        else:
            self.win.deiconify()
        round_corners(self.win, self.win.cget("bg"))
        self.place()
        self._hide_capture()
        if not quietly:
            bring_to_front(self.win)
            self._focus()

    def _escape(self, _event=None):
        if self.mic_on:  # never mind what you were saying
            self._mic_stop(drop=True)
            self._drop_dictation()
            return "break"
        if self.speaking_now:  # the first Esc stops the read-aloud; the next one closes the bar
            self._quiet()
            return "break"
        if self._in_overview():  # back to the conversation
            self.close_overview()
            return "break"
        return self.close()

    def close(self, _event=None):
        small = self.small
        if self.busy:
            self.stop()
        elif self.speaking_now or small:  # (after "Hey Kapil?" it's listening, and that ends too)
            self._quiet()
        self._mic_stop(drop=True)
        self._drop_dictation()
        self._camera_off()  # the camera light never stays on behind a closed bar
        self.side.clear_search()
        self.close_overview()
        self.shown = False
        if self.open_flag is not None:
            self.open_flag.clear()
        if self.bubble_flag is not None:
            self.bubble_flag.clear()
        self.win.withdraw()
        if small:
            self._to_bar(closing=True)
            if self.on_close:
                self.on_close()
        return "break"

    def place(self):
        """Sit just above the face, right edges lined up (below it if there's no room above). The bubble also gets its
        size here, in one go: it grows upwards while it's being written in."""
        w = self.win
        w.update_idletasks()
        bw, bh = w.winfo_reqwidth(), w.winfo_reqheight()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        a = self.anchor
        if a.winfo_viewable():
            ax, ay, aw, ah = a.winfo_rootx(), a.winfo_rooty(), a.winfo_width(), a.winfo_height()
        else:  # face hidden: the bottom-right corner, just above the taskbar
            _left, _top, right, bottom = work_area(self.root)
            ax, ay, aw, ah = right - 12, bottom - 2, 0, 0
        x = min(max(8, ax + aw - bw), sw - bw - 8)
        y = ay - bh - 10
        if y < 8:
            y = min(ay + ah + 10, sh - bh - 8)
        w.geometry((f"{bw}x{bh}" if self.small else "") + f"+{x}+{max(8, y)}")

    # ------------------------------------------------------------ what to work on
    def _add_text(self, text, source, size=None):
        """Attaches a text. size: what a file's card says under its name, such as "12 pages"; None: it's no file, but
        something you selected or pasted, and that takes the place of the one before it."""
        name = source or "clipboard"
        others = [t for t in self.texts if t["size"] is not None and t["name"] != name]
        if size is not None and len(others) >= MAX_FILES:
            self.problems.append(f"Up to {MAX_FILES} files at a time, so {name} isn't attached.")
            return
        self.texts = [t for t in self.texts if (t["name"] != name if size is not None else t["size"] is not None)]
        self.texts.append({"text": text, "name": name, "size": size, "sent": False})
        self._refresh_attachments()

    def _remove_text(self, t):
        self.texts = [x for x in self.texts if x is not t]
        self._refresh_attachments()

    def _add_image(self, img, label):
        if len(self.images) >= MAX_IMAGES:
            self.warn(f"Up to {MAX_IMAGES} pictures at a time.")
            return
        w, h = img.size
        b64 = image_to_b64(img)
        self.images.append([f"{label} \u00b7 {w}\u00d7{h}", b64, False, self._thumbnail(b64)])
        self._refresh_attachments()

    def _thumbnail(self, b64):
        """The small picture on its card, or None."""
        try:
            view = Image.open(io.BytesIO(base64.b64decode(b64)))
            view.thumbnail((round(30 * self.k), round(30 * self.k)))
            return ImageTk.PhotoImage(view, master=self.win)
        except Exception:  # no Pillow, or not a picture after all
            return None

    def _remove_image(self, i):
        del self.images[i]
        self._refresh_attachments()

    def _card(self, badge, name, detail, on_remove, sent=False):
        """One attachment, in the text box: what kind it is, its name and size, and a cross to take it off."""
        card = tk.Frame(self.attach_box, bg=CARD, padx=6, pady=5, highlightthickness=1, highlightbackground=BORDER)
        if isinstance(badge, str):
            tk.Label(card, text=badge, bg=BORDER, fg=MUTED if sent else ACCENT, font=self.font(8, "bold"), padx=4, pady=5).pack(side="left")
        else:
            tk.Label(card, image=badge, bg=CARD, bd=0).pack(side="left")
        self._button(card, "\u00d7", on_remove, small=True).pack(side="right")
        words = tk.Frame(card, bg=CARD)
        words.pack(side="left", fill="x", expand=True, padx=(7, 2))
        room = self._card_width() - round(80 * self.k)
        for text, color, size in ((name, SOFT if sent else TEXT, 9), ("in the conversation" if sent else detail, MUTED, 8)):
            tk.Label(words, text=cut(text, tkfont.Font(font=self.font(size)), room), bg=CARD, fg=color, font=self.font(size),
                     anchor="w", pady=0, bd=0).pack(fill="x")
        Tooltip(words, f"{name}\n{detail}", self.font(9))
        for label in words.winfo_children():
            Tooltip(label, f"{name}\n{detail}", self.font(9))
        return card

    def _card_width(self):
        """Two next to each other in the box."""
        return max(150, (self.width - round(2 * self.type_box.PAD * self.k)) // 2 - 4)

    def _refresh_attachments(self):
        for child in self.attach_box.winfo_children():
            child.destroy()
        cards = []
        if self.skill:
            cards.append(self._card("SKILL", _spoken(self.skill[0]), self.skill[1], lambda: self._pick_skill(None)))
        for t in self.texts:
            kind = os.path.splitext(t["name"])[1][1:].upper()[:4] if t["size"] is not None else ""
            detail = " \u00b7 ".join(filter(None, [t["size"], f"{len(t['text'].split()):,} words"]))
            name = t["name"] if t["size"] is not None else f"\u201c{_short(t['text'], 60)}\u201d"
            cards.append(self._card(kind or "TEXT", name, detail if t["size"] is not None else f"{detail} from {t['name']}",
                                    lambda t=t: self._remove_text(t), t["sent"]))
        for i, (label, _b64, sent, small) in enumerate(self.images):
            name, _, size = label.rpartition(" \u00b7 ")
            cards.append(self._card(small or "IMG", name, size, lambda i=i: self._remove_image(i), sent))
        for i, card in enumerate(cards):
            card.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, 6), pady=(0, 5))
        if cards:
            pad = round(self.type_box.PAD * self.k)
            self.attach_box.grid(row=0, column=0, columnspan=4, sticky="ew", padx=(pad + 2, pad), pady=(pad + 2, 0))
        else:
            self.attach_box.grid_remove()
        self._keep_attachments()
        self.check_room()

    # files dragged onto the bar
    def _accept_drops(self):
        """Files can be dropped anywhere on the bar. Without the package for it (tkinterdnd2), everything else works."""
        try:
            from tkinterdnd2 import COPY, DND_FILES, TkinterDnD
            TkinterDnD._require(self.root)
            self.win.drop_target_register(DND_FILES)
        except Exception:  # not installed, or not for this computer
            return False

        def over(_event):
            self.type_box.edge(ACCENT)
            self.hint.configure(text="Drop it here to attach it")
            return COPY

        def left(_event=None):
            self.type_box.edge(WARN if self.dictating else BORDER)
            self.hint.configure(text=self.hint_text)

        def drop(event):
            left()
            paths = self.root.tk.splitlist(event.data)
            self.win.after_idle(lambda: self._open_files(paths))  # (the other program waits until this returns)
            return COPY
        self.win.dnd_bind("<<DropEnter>>", over)
        self.win.dnd_bind("<<DropLeave>>", left)
        self.win.dnd_bind("<<Drop>>", drop)
        return True

    def _enter(self, event):
        if event.state & 0x0001:  # Shift+Enter: a new line
            return "break" if self.dictating else None
        if self.dictating:
            self._mic_send()
        else:
            self.submit()
        return "break"

    def _paste_elsewhere(self, event):
        """Ctrl+V with the focus on the log: the same as in the text box."""
        if event.widget in (self.win, self.out) and self._paste(event) is None:
            self.input.insert("insert", self.win.clipboard_get())
            self._focus()

    def _paste(self, _event):
        if ImageGrab is not None:
            try:
                img = ImageGrab.grabclipboard()
            except Exception:
                img = None
            if Image is not None and isinstance(img, Image.Image):
                self._add_image(img, "pasted picture")
                return "break"
            if isinstance(img, list) and img:  # files copied in Explorer
                self._open_files(img)
                return "break"
        try:
            clip = self.win.clipboard_get()
        except tk.TclError:
            return "break"
        if len(clip) > LONG_PASTE or clip.strip().count("\n") >= 2:
            self._add_text(clip, "pasted text")  # long text: it's the thing to work on
            return "break"
        if self.dictating:
            return "break"  # your words would overwrite it (see _key)
        return None  # a short paste goes into the instruction as usual

    def _attach(self):
        paths = filedialog.askopenfilenames(
            parent=self.win, title=f"Attach files for {self.name}",
            filetypes=[("Documents, text and pictures", " ".join("*" + e for e in filetext.KINDS + TEXT_FILES + IMAGE_FILES)),
                       ("All files", "*.*")])
        self._show(small=self.small)  # the file dialog takes focus away
        self._open_files(paths)

    def _open_files(self, paths):
        """Attaches these files. What's wrong with any of them is said under the box."""
        self.clear_note()
        self.problems = []
        for path in paths or ():
            self._open_file(path)
        if self.problems:
            self.warn("\n".join(self.problems))
        if self.shown and paths:
            self._focus()

    def _open_file(self, path):
        """Attaches a file: its text, or the picture."""
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        try:
            if ext in IMAGE_FILES:
                if Image is None:
                    self.problems.append("Pictures need Pillow (pip install Pillow).")
                else:
                    self._add_image(Image.open(path), name)
                return
            if filetext.is_document(path):
                self._open_document(path, name)
                return
            with open(path, "rb") as fh:
                raw = fh.read(MAX_FILE_CHARS * 4)
            if b"\0" in raw[:4096]:
                self.problems.append(f"{self.name} can read Word, PowerPoint, PDF and text files, and pictures, and {name} is none of "
                          "those. Copy the text and paste it here.")
                return
            self._add_text(raw.decode("utf-8", errors="replace")[:MAX_FILE_CHARS], name, "")
        except Exception as e:
            self.problems.append(f"Couldn't open {name}: {e}")

    def _open_document(self, path, name):
        try:
            found = filetext.read(path)
        except filetext.Unreadable as e:
            self.problems.append(str(e))
            return
        if found.pictures:  # a short scan: it's looked at
            if len(self.images) + len(found.pictures) > MAX_IMAGES:
                self.problems.append(f"{name} is a scan of {found.size}, and up to {MAX_IMAGES} pictures fit at a time. Remove some first.")
                return
            for number, page in enumerate(found.pictures, 1):
                self._add_image(page, f"{_short(name, 28)}, page {number}")
            return
        size = [found.size, f"{found.images} picture{'s' if found.images > 1 else ''} not read" if found.images else ""]
        self._add_text(found.text[:MAX_DOCUMENT_CHARS], name, " \u00b7 ".join(filter(None, size)))
        if len(found.text) > MAX_DOCUMENT_CHARS:
            self.problems.append(f"{name} is very long, so only the first {100 * MAX_DOCUMENT_CHARS // len(found.text)}% is attached.")
        elif found.missing:
            self.problems.append(found.missing)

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
            self._show(small=self.small)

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
        self.cam_box.pack(side="bottom", fill="x", pady=(8, 0), after=self.type_box)
        if not self.cam_ticking:
            self.cam_ticking = True
            self._camera_tick()
        self._focus()

    def _camera_off(self):
        if not self._camera_live():
            return
        self.camera.release(self)
        self.cam_photo = None
        self.cam_view.configure(image="", text="")
        self.cam_box.pack_forget()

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
    def submit(self, text=None):
        """Send what's in the text box, or this text (a suggestion you clicked)."""
        if self.busy:
            self.warn(f"{self.name} is still answering. Press Stop first, or wait a moment.")
            return
        instruction = text or self.input.get("1.0", "end").strip()
        shown = instruction      # as you typed it, for the conversation log
        attached = bool(self.texts or self.images or self._camera_live())
        if text:
            skill = None  # a suggestion that you clicked
        else:
            skill = self.skill
        if not (instruction or attached or skill):
            self.warn("Select or paste the text to work on first, or say what you want.")
            return
        if not instruction and not skill:
            self.warn(f"Your attachments are still here. Type or say what {self.name} should do with them.")
            return
        # Earlier exchanges go with every request (the assistant keeps them), so attachments are
        # sent once. "files" has all texts, for when one is needed that isn't in those any more.
        new_texts = [t for t in self.texts if not t["sent"]]
        context, source = joined_texts(self._texts(sent=False))
        new_images = [im for im in self.images if not im[2]]
        images = [im[1] for im in new_images]
        frame, problem = self._camera_picture()   # camera on: a fresh picture with every request
        if frame is not None:
            images.append(frame)
            shown = (shown + " " if shown else "") + f"[camera {datetime.now():%H:%M:%S}]"
        if skill:
            shown = f"{shown} (skill: {_spoken(skill[0]).lower()})".strip()
            self.skill = None
        self._send({"skill": skill and skill[0], "shown": shown if skill else None, "instruction": instruction, "context": context or None, "source": source or None,
                    "files": self._texts(),
                    "images": images, "voice": self.dictated and not text}, shown, sent=(new_texts, new_images))
        if problem:
            self.warn(problem)

    def _texts(self, sent=None):
        """[(text, where it's from)] of what's attached. sent: only what the conversation has already, or hasn't yet."""
        return [(t["text"], t["name"]) for t in self.texts if sent is None or t["sent"] == sent]

    def _send(self, request, shown="", sent=([], [])):
        """sent: (the texts, the pictures) that go along for the first time, so they're marked as in the conversation (and unmarked if it fails)."""
        self.question = shown
        self.dictated = False
        texts, imgs = sent
        self._just_sent = (list(texts), list(imgs))
        for t in texts:
            t["sent"] = True
        for im in imgs:
            im[2] = True
        self.input.delete("1.0", "end")
        self._refresh_attachments()
        self._begin()
        self.asked += 1
        self.on_submit({**request, "number": self.asked})

    # ------------------------------------------------------------ talking into the bar
    def listening(self, on=True):
        """Right Ctrl went down with the bar open (on), or the recording was dropped (off)."""
        if on:
            if not self.shown:
                self._show()
            if not self.dictating:
                self.dictating, self.then = True, None
                self.dictation_base = self.input.get("1.0", "end-1c").rstrip()  # what you'd typed
                self.type_box.edge(WARN)
                self.clear_note()
                self.partial("")
        else:
            self._mic_reset()  # the recording ended without words (too short, or cancelled)
            self._drop_dictation()
            if self.by_voice and not self.busy and not self.input.get("1.0", "end").strip():
                self.close()  # it was only open for that

    def _drop_dictation(self):
        self.reveal.stop()
        self.then = None
        if self.dictating:
            self.dictating = False
            self.type_box.edge(BORDER)
            self._set_input(self.dictation_base)

    def partial(self, text):
        """Your words so far, while you're still talking: grey, replaced by the final text."""
        if not self.dictating:
            return
        if not text.strip():  # a new recording
            self.reveal.start()
            self._draw_partial("")
        else:
            self.reveal.set(text.rstrip(".\u2026 "), LIVE_SECONDS)

    def _draw_partial(self, text):
        if len(text) > HEARD_MAX_CHARS:
            text = "\u2026" + text[-HEARD_MAX_CHARS:].partition(" ")[2]
        self.input.delete("1.0", "end")
        if self.dictation_base:
            self.input.insert("1.0", self.dictation_base + " ")
        self.input.insert("end", text or "Listening\u2026", "partial")
        self.input.see("end")

    def spoken(self, text):
        """What you said with the bar open, added to what you'd typed. With the mic icon it waits in the box
        to be edited, unless you chose to send it (self.then). With Right Ctrl it's sent,
        unless you'd typed something. While an answer is still being written it can't be sent, so it waits."""
        if not self.shown:
            self._show()
        base = self.dictation_base if self.dictating else self.input.get("1.0", "end-1c").rstrip()
        self.dictating = False
        self.reveal.stop()
        self._mic_reset()
        self.type_box.edge(BORDER)
        self._set_input(f"{base} {text.strip()}".strip())
        self._focus()
        self.by_voice, self.dictated = False, True
        send = self.then == "send" or (self.then is None and not base)
        self.then = None
        if send and not self.busy:
            self.submit()

    # the mic icon: click to start and click to stop, or hold it while you talk; then you can edit
    def _mic_press(self, _event=None):
        if self.mic_on:
            self._mic_stop()
            return "break"
        self.clear_note()
        self.mic_on, self.mic_t = True, time.time()
        self._mic_paint()
        self.on_mic(True)
        self.listening(True)  # "Listening..." right away, then your words
        self.then = "edit"
        self._focus()
        return "break"

    def _mic_release(self, _event=None):
        if self.mic_on and time.time() - self.mic_t >= MIC_HOLD:  # (sooner was a click: it goes on)
            self._mic_stop()
        return "break"

    def _mic_send(self):
        """Done talking: your words are sent as soon as they're written out."""
        self.then = "send"
        self._mic_stop()

    def _mic_stop(self, drop=False):
        """Stop recording. drop: what was said isn't used."""
        if self.mic_on:
            self.mic_on = False
            self._mic_paint()
            if drop:
                self.on_mic(False, True)
            else:
                self.on_mic(False)

    def _mic_reset(self):
        """The recording is over (words arrived, or nothing usable): back to the plain button."""
        if self.mic_on:
            self.mic_on = False
            self._mic_paint()

    def _mic_paint(self):
        """The text box while the mic icon records (sound wave, stop, send), or as it normally is."""
        pad = round(self.type_box.PAD * self.k)
        if self.mic_on:
            self.input.grid(row=1, column=0, columnspan=4, sticky="ew", padx=pad, pady=(pad, 0))
            self.wave.grid(row=2, column=1, sticky="ew", padx=pad, pady=pad)
            self.send_button.grid(row=2, column=3, sticky="s", padx=(0, pad), pady=pad)
            self.wave.start()
        else:
            self.input.grid(row=2, column=1, columnspan=1, sticky="ew", padx=(0, 0 if self.mic_button else pad),
                            pady=pad)
        if self.mic_button is not None:  # (the same button, so that letting go of it is still noticed)
            self.mic_button.icon = icon_stop if self.mic_on else icon_mic
            if self.mic_on:
                self.mic_button.set_look(fg=TEXT, bg=BORDER, tip="Stop, so you can edit \u00b7 Esc to cancel")
            else:
                self.wave.stop()
                self.wave.grid_remove()
                self.send_button.grid_remove()
                self.mic_button.set_look(tip="Talk: click, or hold it down")

    def _set_input(self, text):
        self.input.delete("1.0", "end")
        self.input.insert("1.0", text)
        self.input.mark_set("insert", "end")
        self.input.see("end")

    # ------------------------------------------------------------ resizing
    def _load_size(self):
        """{'cols': .., 'lines': ..} saved last time, or {} for the normal size."""
        data = self.file.load() if self.file else {}
        return {**{k: int(data[k]) for k in ("cols", "lines") if isinstance(data.get(k), (int, float))},
                **({"list": False} if data.get("list") is False else {}),
                **({"closed": [str(f) for f in data["closed"]]} if isinstance(data.get("closed"), list) else {})}

    def _save_size(self):
        if not self.file:
            return
        try:
            data = {**({"cols": self.cols, "lines": self.lines} if self.sized else {}), **({} if self.listed else {"list": False}),
                    **({"closed": sorted(self.closed)} if self.closed else {})}
            if not data:  # back to the normal size: nothing to remember
                self.file.remove()
            else:
                self.file.save(data)
        except OSError:
            pass

    def _resize_start(self, e):
        char_w = max(1, tkfont.Font(font=self.font(11)).measure("0"))
        line_h = max(1, tkfont.Font(font=self.font(10)).metrics("linespace"))
        self._grab = (e.x_root, e.y_root, self.cols, self.lines, char_w, line_h)

    def _resize_drag(self, e):
        """Dragging the grip up and left makes the bar wider and its conversation taller."""
        if self._grab is None:
            return
        x0, y0, cols, lines, char_w, line_h = self._grab
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        max_cols = max(40, int((sw - 120) / char_w))
        max_lines = max(6, int((sh - 18 - self.rest) / line_h) - UNDER_LINES)
        self.cols = int(min(max_cols, max(40, cols + (x0 - e.x_root) / char_w)))
        self.lines = int(min(max_lines, max(6, lines + (y0 - e.y_root) / line_h)))
        self.sized = True
        if self._resize_job is None:  # redraw at most every 30 ms while dragging
            self._resize_job = self.win.after(30, self._apply_size)

    def _resize_end(self, _e=None):
        if self._grab is None:
            return
        self._grab = None
        self._apply_size()
        self._save_size()

    def _resize_reset(self, _e=None):
        self.cols, self.lines, self.sized = DEFAULT_COLS, LOG_LINES, False
        self._apply_size()
        self._save_size()

    def _apply_size(self):
        self._resize_job = None
        self._fit_size()
        if self.shown:
            self.place()

    def _fit_size(self):
        """The bar is as wide as self.cols characters in the text box's font, and has room for self.lines lines of the
        conversation and what's under them. What's in it doesn't change that: it would jump while you read, or when you
        pick another conversation."""
        if self.small:
            self.width = round(BUBBLE_WIDTH * self.k)
            self.note.configure(wraplength=self.width - 24)
            return
        self.width = self.cols * tkfont.Font(font=self.font(11)).measure("0") + 18
        self.note.configure(wraplength=max(300, self.width - 24))
        high = self.rest + (self.lines + UNDER_LINES) * tkfont.Font(font=self.font(10)).metrics("linespace")
        self.body.configure(width=self.width + 28, height=min(high, self.win.winfo_screenheight() - 18))
        self._fit_name()

    def _new_pressed(self):
        self._talk_action("new")
        self._focus()

    def show_page(self):
        """The page about the conversation, in a window that follows along while you talk."""
        if self.page is None:
            from page import PageWindow
            self.page = PageWindow(self.root, self.page_path, f"{self.name} conversation", self.font)
        self.page.open(beside=self.win if self.shown else None)

    # ------------------------------------------------------------ the answer (calls from the assistant)
    def _begin(self):
        """A request went out: add it to the log; the answer is written in under it."""
        self.busy, self.call_there = True, False
        self.result = ""
        if self.small:
            self._set_hint("Reply\u2026")
        self.close_overview()  # the answer comes in the conversation
        self.clear_note()
        self._drop_suggestions()
        self.move_link.pack_forget()
        self._show_log()
        self._write_question(self.question or "(help with this)")
        self._show_status(WORKING + "\u2026")
        self._to_end()
        self.res_buttons.pack(side="bottom", fill="x", pady=(8, 0), before=self.log_box)

    def _hide_log(self):
        self.res.pack_forget()
        self.main.configure(height=1)  # (or an empty frame keeps the height it had)

    def _show_log(self):
        if not self.res.winfo_manager():
            self.res.pack(fill="both", expand=True)

    def _write_question(self, q):
        """Your question, in a bubble on the right, and where the answer to it starts. "": it spoke up by itself."""
        q, o = q if len(q) <= QUESTION_CHARS else q[:QUESTION_CHARS - 1].rstrip() + "\u2026", self.out
        self._show_status("")
        o.configure(state="normal")
        if o.get("1.0", "end-1c"):
            o.insert("end", "\n")
            o.insert("end", "\n", "next")
        if q:
            o.window_create("end", window=Said(o, q, self.font(10), self._log_width(), self.k))
            o.insert("end", "\n")
            o.tag_add("said", "end-2l", "end-1c")
        o.mark_set("answer", "end-1c")   # where the answer starts (redrawn with formatting when done)
        o.mark_gravity("answer", "left")
        o.configure(state="disabled")

    def _log_width(self):
        wide = self.out.winfo_width()
        return wide if wide > 50 else self.width  # (else it isn't laid out yet)

    def _fit_said(self, _event=None):
        """The log got wider or narrower, and so do the bubbles in it."""
        for name in self.out.window_names():
            self.out.nametowidget(name).fit(self._log_width())

    def status(self, text):
        if self.busy and not self._is_dropped():  # (else it's too late: the answer is there, or you pressed Stop)
            self._show_status(text)

    def _show_status(self, text):
        """What it's doing now, as the last line of the log: right under your question, or under what it has written
        so far. It's no part of the answer, which is written in above it (see _append). "": nothing."""
        o = self.out
        o.configure(state="normal")
        o.delete("status", "end-1c")
        if text and o.get("1.0", "end-1c"):
            o.mark_gravity("status", "left")
            o.insert("end", ("" if o.compare("status", "==", "answer") else "\n") + text, "status")
            o.mark_gravity("status", "right")  # what's written there comes before it
        o.configure(state="disabled")
        if self.at_end:
            o.see("end")

    def stream(self, fragment):
        if not self.busy or self._is_dropped():
            return
        first = not self.result
        if first:
            fragment = fragment.lstrip()
        self.result += fragment
        self._append(fragment)
        if first and fragment:
            self._show_status(SPEAKING if self.speaking_now else WRITING)

    def _append(self, text, tag=None):
        """Add to the end of the answer; follow along only if you haven't scrolled up to read."""
        self.out.configure(state="normal")
        self.out.insert("status", text, tag or "")
        self.out.configure(state="disabled")
        if self.at_end:
            self.out.see("end")

    def _log_scrolled(self, first, last):
        """The log's scroll position changed. The scroll bar is there when there's more than fits."""
        self.log_bar.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.log_bar.pack_forget()
        elif not self.log_bar.winfo_manager() and not (self.small and int(self.out.cget("height")) < BUBBLE_LINES):  # (a bubble grows first)
            self.log_bar.pack(side="right", fill="y", before=self.out)
        self._fit_soon()

    def _settle(self, _event=None):
        """The log got higher or lower, or it's known now how high its text is."""
        if self.at_end:
            self.out.see("end")
        self._log_scrolled(*self.out.yview())
        self._fit_soon()

    def _to_end(self):
        self.at_end = True
        self.out.see("end")

    def _drag_bar(self, *how):
        self.out.yview(*how)
        self._you_scrolled()

    def _you_scrolled(self):
        self.at_end = self.out.yview()[1] >= 0.999

    def done(self, stopped=False):
        if self._is_dropped() or not self.busy:
            return
        self.busy = False
        self._show_status("")
        if self.result.strip():
            self._format_answer()
        else:
            self._append("(stopped)" if stopped else "(no answer)", "note")
            self._unsend()
        self.end_status = "Stopped" if stopped and self.result.strip() else ""  # (else it says so already)
        if self.speaking_now:  # still being read out: how to stop that is more useful
            self._show_status(SPEAKING)
        else:
            self._show_status(self.end_status)
        self._written()

    def error(self, message):
        if self._is_dropped():
            return
        self.busy = False
        self.result = self.end_status = ""
        self._unsend()
        self._show_status("")
        self._append(message, "err")
        self._written()

    def warn(self, message):
        self.note.configure(text=message, fg=WARN)
        self.note.pack(fill="x", pady=(8, 0))

    def clear_note(self):
        self.note.pack_forget()
        self.note_box.configure(height=1)  # (or an empty frame keeps the height it had)

    def stop(self):
        if self.busy and self.on_cancel:
            self.on_cancel()

    def _unsend(self):
        """No answer was kept, so the model never saw these attachments: send them again next time."""
        texts, imgs = self._just_sent
        self._just_sent = ([], [])
        for t in texts:
            t["sent"] = False
        for im in imgs:
            im[2] = False
        self._refresh_attachments()

    def _toggle_reads(self):
        self.reads = not self.reads
        self.on_reads(self.reads)

    def _quiet(self):
        """Stop reading the answer out; the text stays, and keeps coming if it isn't finished."""
        self.speaking(False)
        if self.on_quiet:
            self.on_quiet()

    def speaking(self, on):
        """The answer started or stopped being read out loud."""
        self.speaking_now = on
        if on:
            self._show_status(SPEAKING)
        elif not self.busy:
            self._show_status(self.end_status)
        elif self.result:
            self._show_status(WRITING)

    def _written(self):
        """The answer is complete: nothing left to stop."""
        self.res_buttons.pack_forget()
        self._show_move()

    # ------------------------------------------------------------ what you could ask next
    def suggest(self, prompts):
        """Shows these under the newest answer. A click sends one, like any other request."""
        if self.busy or not self.result or not self.res.winfo_manager():
            return  # you've gone on already
        self._drop_suggestions()
        width = max(300, self.width - 24)
        for text in prompts:
            b = self._button(self.next_box, text, lambda text=text: self._pick(text), small=True)
            b.configure(fg=ACCENT, anchor="w", justify="left", wraplength=width, pady=3)
            b.pack(fill="x", pady=(4, 0))
        if prompts:
            self.next_box.pack(side="bottom", fill="x", pady=(6, 0), before=self.log_box)

    def _pick(self, text):
        draft = self.input.get("1.0", "end-1c")  # (sending empties the box, and this isn't what was in it)
        self.submit(text)
        if draft.strip():
            self._set_input(draft)

    def _drop_suggestions(self):
        for child in self.next_box.winfo_children():
            child.destroy()
        self.next_box.pack_forget()

    # ------------------------------------------------------------ formatting
    def _format_answer(self):
        """Redraw the streamed (plain) answer with its formatting, keeping the scroll position."""
        o = self.out
        top = o.yview()[0]
        o.configure(state="normal")
        o.delete("answer", "end-1c")
        self._render(self.result.strip())
        o.configure(state="disabled")
        if self.at_end:
            o.see("end")
        else:
            o.yview_moveto(top)
