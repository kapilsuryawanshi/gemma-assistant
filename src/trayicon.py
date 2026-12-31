"""
trayicon.py - a tray icon that can move.

pystray writes each new picture to a file for Windows to read, and deletes it again. That's fine for an icon that changes
now and then, but not many times a second. Here Windows gets the picture straight from memory.
"""

import io

import pystray
from PIL import Image


class TrayIcon(pystray.Icon):
    def _assert_icon_handle(self):  # (pystray only has this on Windows)
        if self._icon_handle:
            return
        try:
            self._icon_handle = handle_from(self.icon)
        except Exception:
            self._icon_handle = None
        if not self._icon_handle:
            super()._assert_icon_handle()


def handle_from(picture):
    """A Windows icon made of a picture, or None if Windows can't."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    size = user32.GetSystemMetrics(49) or 16  # how large icons in the tray are: Windows shrinks them less neatly
    picture = picture.resize((size, size), Image.LANCZOS)
    data = io.BytesIO()
    picture.save(data, "PNG")
    data = data.getvalue()
    make = user32.CreateIconFromResourceEx
    make.argtypes = [ctypes.c_char_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    make.restype = wintypes.HICON
    return make(data, len(data), True, 0x00030000, *picture.size, 0)
