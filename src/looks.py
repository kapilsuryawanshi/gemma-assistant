"""How the windows look: Windows rounds their corners, and answers are in a font that reads like Claude's."""

import ctypes
import os
from tkinter import font as tkfont

from paths import PROGRAM

FONTS = PROGRAM / "fonts"         # comes with the program, so nothing is installed on the computer
READING = "Source Serif 4"        # its license is in there too
ROUND, BORDER_COLOR = 33, 34      # DWMWA_WINDOW_CORNER_PREFERENCE, DWMWA_BORDER_COLOR


def round_corners(win, edge):
    """Rounded corners for a window without a title bar, with a line in this color ("#RRGGBB") around it.
    False if that can't be done: only Windows 11 can. Call it once the window has been shown."""
    if os.name != "nt":
        return False
    try:
        handle = ctypes.c_void_p(int(win.wm_frame(), 16))
        red, green, blue = (int(edge[i:i + 2], 16) for i in (1, 3, 5))
        done = []
        for what, value in ((ROUND, 2), (BORDER_COLOR, blue << 16 | green << 8 | red)):  # 2: round
            value = ctypes.c_uint(value)
            done.append(ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, what, ctypes.byref(value), 4) == 0)
        return all(done)
    except (OSError, AttributeError, ValueError):
        return False


def _load_fonts():
    """Lets this program use the fonts in FONTS. Only on Windows: elsewhere they have to be installed."""
    if os.name == "nt":
        for file in FONTS.glob("*.ttf"):
            ctypes.windll.gdi32.AddFontResourceExW(str(file), 0x10, None)  # FR_PRIVATE: only for this program, until it ends


def reading_font(root, font):
    """The font for answers, as a function like font(size, weight), which is the one for everything else.
    That one is used for answers too if READING can't be loaded."""
    if READING not in tkfont.families(root):
        _load_fonts()
        if READING not in tkfont.families(root):
            return font
    return lambda size, weight="normal": (READING, size + 1, weight)  # (its letters are smaller at the same size)
