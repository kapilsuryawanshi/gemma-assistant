"""What's happening on the computer: how long since you touched it, and a screenshot of the screen your
mouse pointer is on, and the window to pick a folder in.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import ctypes
import io
import os
import threading

SCREEN_MAX_SIDE = 1280        # the screenshot sent with a voice question is shrunk to this (longest side)
SCREEN_JPEG_QUALITY = 80


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    """Seconds since the last keyboard or mouse input anywhere in Windows."""
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(lii)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        return ((now - lii.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:
        return 0.0  # not on Windows


def _monitor_under_mouse_win(hide_hwnd=None):
    """Windows: (the box of the monitor under the mouse pointer, the box of hide_hwnd or None),
    in real pixels of the whole desktop. They're asked for in per-monitor DPI mode (for this
    thread only), the coordinates Pillow grabs in, so the box is right even when the monitors
    use different scaling."""
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    u32.MonitorFromPoint.restype = wintypes.HMONITOR
    u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    u32.IsWindowVisible.argtypes = [wintypes.HWND]
    u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    old = None
    try:
        u32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        old = u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor aware (v2)
    except AttributeError:
        pass  # older than Windows 10 1607: the process's own DPI mode is used
    try:
        pt = wintypes.POINT()
        u32.GetCursorPos(ctypes.byref(pt))
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not u32.GetMonitorInfoW(u32.MonitorFromPoint(pt, 2), ctypes.byref(info)):  # 2 = nearest
            raise OSError("couldn't find the monitor under the mouse pointer")
        r = info.rcMonitor
        hide = None
        if hide_hwnd and u32.IsWindowVisible(hide_hwnd):
            wr = wintypes.RECT()
            if u32.GetWindowRect(hide_hwnd, ctypes.byref(wr)):
                hide = (wr.left, wr.top, wr.right, wr.bottom)
        return (r.left, r.top, r.right, r.bottom), hide
    finally:
        if old:
            u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))


def grab_screen_under_mouse(hide_hwnd=None, hide_box=None, max_side=SCREEN_MAX_SIDE):
    """A screenshot of the monitor the mouse pointer is on, as (JPEG bytes, (width, height)).

    The face normally isn't in it at all (face.py asks Windows to leave it out of captures).
    Where that isn't possible, pass the face's window (hide_hwnd, Windows) or its box
    (hide_box = (x, y, w, h, screen_w, screen_h), elsewhere) and it's blacked out instead.
    Outside Windows the whole main screen is taken."""
    from PIL import ImageDraw, ImageGrab
    hide = None
    if os.name == "nt":
        box, hide = _monitor_under_mouse_win(hide_hwnd)
        img = ImageGrab.grab(bbox=box, all_screens=True)
        if hide:
            hide = tuple(v - box[i % 2] for i, v in enumerate(hide))
    else:
        img = ImageGrab.grab()
        if hide_box:
            x, y, w, h, sw, _sh = hide_box
            k = img.width / max(1, sw)  # e.g. 2 on a Retina screen
            hide = (x * k, y * k, (x + w) * k, (y + h) * k)
    if hide:
        ImageDraw.Draw(img).rectangle((hide[0], hide[1], hide[2] - 1, hide[3] - 1), fill=(0, 0, 0))
    size = img.size
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=SCREEN_JPEG_QUALITY)
    return buf.getvalue(), size


def folder_dialog(root, title, start):
    """Windows' own window to pick a folder in. Returns the path, or "" after Cancel. Only from the thread that root is in."""
    import tkinter as tk
    from tkinter import filedialog
    front = tk.Toplevel(root)  # belongs to a window on top, or it could open behind the others
    try:
        front.attributes("-alpha", 0.0)
        front.attributes("-topmost", True)
        front.geometry("1x1+%d+%d" % (front.winfo_screenwidth() // 2, front.winfo_screenheight() // 3))
        front.update_idletasks()
        front.focus_force()
        return filedialog.askdirectory(parent=front, title=title, initialdir=start, mustexist=True) or ""
    finally:
        front.destroy()


def ask_for_folder(title, start, done, face=None, note=print):
    """Lets you pick a folder, and calls done(path) when you have. face: the face window, which shows it if there is one."""
    if face is not None and face.choose_folder(title, start, done):
        return

    def alone():
        try:
            import tkinter as tk
            root = tk.Tk()
            root.withdraw()
            try:
                path = folder_dialog(root, title, start)
            finally:
                root.destroy()
            done(path)
        except Exception as e:
            note(f"[folder] couldn't open the window to pick one: {e}")
    threading.Thread(target=alone, daemon=True).start()
