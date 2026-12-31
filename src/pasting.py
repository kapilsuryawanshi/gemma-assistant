"""Gets the text you've selected (selected), and puts a text where your cursor is (paste), in whichever app you're in: through the clipboard and Ctrl+C or Ctrl+V, the only way that works
nearly everywhere and keeps new lines from being typed as Enter, which would send a chat message half finished. What was on
the clipboard is put back after that. Windows only; elsewhere nothing here does anything.

An app that runs as administrator doesn't take keys from one that doesn't. Windows doesn't tell us so.
"""

import ctypes
import os
import time

try:
    import quickbar as win    # its clipboard helpers for Windows
except ImportError:           # no tkinter
    win = None

WORKS = os.name == "nt" and win is not None
RESTORE_AFTER = 1.5   # seconds that an app gets to read the clipboard: a slow one would get what was on it before
KEYS_UP = 60.0        # how long it waits for you to let go of the keys
MOST = 50_000_000     # bytes of what's on the clipboard that are kept

CTRL, C, V, INSERT, NOTHING_KEY = 0x11, 0x43, 0x56, 0x2D, 0xE8   # the last one isn't assigned to any key, so no app does anything with it
HELD = (0x10, 0x11, 0x12, 0x5B, 0x5C)     # Shift, Ctrl, Alt and both Windows keys
SPACE = 0x20
# In these, Ctrl+C stops the program that's running when nothing is selected. Ctrl+Insert only copies.
TERMINALS = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "PuTTY"}
TEXT, DIB, FILES, DIBV5 = 13, 8, 15, 17
NAMED = ("HTML Format", "Rich Text Format", "PNG", "Preferred DropEffect")
# Windows leaves a text with these out of the clipboard history (Win+V) and doesn't send it to your other devices
PRIVATE = {"ExcludeClipboardContentFromMonitorProcessing": b"\0\0\0\0", "CanIncludeInClipboardHistory": b"\0\0\0\0",
           "CanUploadToCloudClipboard": b"\0\0\0\0"}

if WORKS:
    from ctypes import wintypes
    _u, _k = win._user32, win._kernel32
    _u.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
    _u.keybd_event.restype = None
    _u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    _u.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    _u.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    _u.RegisterClipboardFormatW.restype = wintypes.UINT
    _k.GlobalSize.argtypes = [wintypes.HANDLE]
    _k.GlobalSize.restype = ctypes.c_size_t


def _key(vk, up=False):
    # (the 1: the Insert key itself, and not the one of the number pad)
    _u.keybd_event(vk, _u.MapVirtualKeyW(vk, 0), (2 if up else 0) | (vk == INSERT), 0)


def no_menu():
    """Call this while Alt is held: when it's let go, the app doesn't open its menu, because another key came in between."""
    if WORKS:
        _key(NOTHING_KEY)
        _key(NOTHING_KEY, up=True)


def front():
    """The window you're in."""
    return _u.GetForegroundWindow() if WORKS else None


def _read(kind):
    handle = _u.GetClipboardData(kind)
    size = _k.GlobalSize(handle) if handle else 0
    if not 0 < size <= MOST or not (at := _k.GlobalLock(handle)):
        return None
    try:
        return ctypes.string_at(at, size)
    finally:
        _k.GlobalUnlock(handle)


def _write(kind, data):
    if not (handle := _k.GlobalAlloc(0x0002, len(data))):  # GMEM_MOVEABLE
        return False
    ctypes.memmove(_k.GlobalLock(handle), data, len(data))
    _k.GlobalUnlock(handle)
    if _u.SetClipboardData(kind, handle):
        return True             # it's Windows' now
    _k.GlobalFree(handle)
    return False


def _kept():
    """What's on the open clipboard, to put it back later: text, pictures and files."""
    kinds = [TEXT, DIBV5 if _u.IsClipboardFormatAvailable(DIBV5) else DIB, FILES, *map(_u.RegisterClipboardFormatW, NAMED)]
    return {k: data for k in kinds if _u.IsClipboardFormatAvailable(k) and (data := _read(k))}


def _as_text(text):
    # each new line the way that Windows apps expect it
    return ("\r\n".join(text.splitlines()) + ("\r\n" if text.endswith("\n") else "") + "\0").encode("utf-16-le")


def _put(text, private=False):
    """The text on the clipboard. Returns what was on it, or None if that didn't work."""
    if not win._open_clipboard():
        return None
    try:
        before = _kept()
        _u.EmptyClipboard()
        if not _write(TEXT, _as_text(text)):
            return None
        if private:
            for name, data in PRIVATE.items():
                _write(_u.RegisterClipboardFormatW(name), data)
        return before
    finally:
        _u.CloseClipboard()


def _put_back(before):
    if win._open_clipboard():
        try:
            _u.EmptyClipboard()
            for kind, data in before.items():
                _write(kind, data)
        finally:
            _u.CloseClipboard()


def copy(text):
    """Leaves a text on the clipboard."""
    return WORKS and _put(text) is not None


def _keys_are_up(seconds=KEYS_UP, keys=HELD):
    end = time.time() + seconds
    while any(_u.GetAsyncKeyState(vk) & 0x8000 for vk in keys):
        if time.time() > end:
            return False
        time.sleep(0.02)
    return True


def _name(window, ask):
    buf = ctypes.create_unicode_buffer(300)
    ask(window, buf, 300)
    return buf.value


def title():
    """Of the window you're in."""
    return _name(front(), _u.GetWindowTextW) if WORKS else ""


def selected(wait=1.0):
    """The text you've selected in the window you're in, or None. What was on the clipboard is put back.
    wait: seconds that the app gets to copy it. Never call this from the tkinter thread: it may be one of our own windows."""
    if not WORKS or not _keys_are_up(2.0, (*HELD, SPACE)):  # they'd make another shortcut of it
        return None
    before = None
    if win._open_clipboard():
        try:
            before = _kept()
        finally:
            _u.CloseClipboard()
    number = _u.GetClipboardSequenceNumber()
    key = INSERT if _name(front(), _u.GetClassNameW) in TERMINALS else C
    _key(CTRL)
    _key(key)
    _key(key, up=True)
    _key(CTRL, up=True)
    end = time.time() + wait
    while _u.GetClipboardSequenceNumber() == number:
        if time.time() > end:
            return None         # nothing was selected, and the clipboard wasn't touched
        time.sleep(0.02)
    time.sleep(0.08)            # some apps put several formats on the clipboard one after another
    text = win.clipboard_text()
    if before is not None:
        _put_back(before)
    return (text or "").strip() or None


def grab_selection(own_title=None):
    """(the selected text or None, that window's title), for the quick bar. own_title: the assistant's name. In its own windows,
    whose titles start with that, there's nothing to get."""
    if not WORKS or own_title and title().startswith(own_title):
        return None, None
    name = title()
    return selected(0.6), name


def paste(text, window):
    """Pastes the text into this window. If you've gone to another one meanwhile, it's only put on the clipboard: it must never
    end up somewhere it isn't meant for. True when it was pasted."""
    if not WORKS:
        return False
    # a key that you're holding, such as for the next dictation, would make another shortcut of it
    if not _keys_are_up() or not window or front() != window:
        copy(text)
        return False
    before = _put(text, private=True)
    if before is None:
        raise OSError("another app keeps the clipboard to itself")
    number = _u.GetClipboardSequenceNumber()
    _key(CTRL)
    _key(V)
    _key(V, up=True)
    _key(CTRL, up=True)
    time.sleep(RESTORE_AFTER)
    if _u.GetClipboardSequenceNumber() == number:  # (not if you've copied something meanwhile)
        _put_back(before)
    return True
