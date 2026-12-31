"""
glass.py - shows a picture with real transparency as a whole window (Windows only).

tkinter can make one color of a window see-through, all or nothing, which leaves jagged edges and no glow. Here Windows gets
the picture with how see-through each pixel is, and blends it with whatever is behind the window.
"""

import ctypes
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw

EXTENDED_STYLE, LAYERED = -20, 0x80000
COLOR_KEY = 1               # for SetLayeredWindowAttributes
PER_PIXEL, SOURCE_ALPHA = 2, 1


class _Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("opacity", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]


class _Bitmap(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD),
                ("bits", wintypes.WORD), ("compression", wintypes.DWORD), ("image_size", wintypes.DWORD),
                ("x_density", wintypes.LONG), ("y_density", wintypes.LONG), ("used", wintypes.DWORD), ("important", wintypes.DWORD)]


def pixels(picture, solid):
    """A picture as Windows wants it. solid: where the mouse has to find the window (a mask): Windows lets clicks through
    where a window is fully see-through, so there it's just not quite."""
    picture = picture.copy()
    picture.putalpha(ImageChops.lighter(picture.getchannel("A"), solid))
    return picture.convert("RGBa").tobytes("raw", "BGRa")


class Glass:
    """Use it only from the window's own thread."""

    def __init__(self):
        self.user32, self.gdi32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
        handle, number = ctypes.c_void_p, ctypes.c_int
        for function, result, *arguments in (
                (self.user32.GetWindowLongW, wintypes.LONG, handle, number),
                (self.user32.SetWindowLongW, wintypes.LONG, handle, number, wintypes.LONG),
                (self.user32.SetLayeredWindowAttributes, wintypes.BOOL, handle, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD),
                (self.user32.UpdateLayeredWindow, wintypes.BOOL, handle, handle, handle, handle, handle, handle, wintypes.DWORD,
                 handle, wintypes.DWORD),
                (self.gdi32.CreateCompatibleDC, handle, handle),
                (self.gdi32.CreateDIBSection, handle, handle, handle, wintypes.UINT, handle, handle, wintypes.DWORD),
                (self.gdi32.SelectObject, handle, handle, handle),
                (self.gdi32.DeleteObject, wintypes.BOOL, handle)):
            function.restype, function.argtypes = result, arguments
        self.canvas = self.gdi32.CreateCompatibleDC(None)
        self.bitmap, self.memory, self.size, self.solid = None, None, None, None
        self.active = False

    def show(self, hwnd, picture):
        """Makes this (RGBA) picture what the window shows. Raises OSError if Windows can't."""
        if picture.size != self.size:
            self._make_room(picture.size)
        data = pixels(picture, self.solid)
        ctypes.memmove(self.memory, data, len(data))
        if not self._update(hwnd):
            self._start_over(hwnd)  # tkinter has used the window's other kind of transparency
            if not self._update(hwnd):
                raise ctypes.WinError(ctypes.get_last_error())
        self.active = True

    def stop(self, hwnd, key):
        """Back to a window that tkinter draws, with one see-through color."""
        if self.active:
            self._start_over(hwnd)
            self.user32.SetLayeredWindowAttributes(hwnd, key[0] | key[1] << 8 | key[2] << 16, 255, COLOR_KEY)
            self.active = False

    def _start_over(self, hwnd):
        style = self.user32.GetWindowLongW(hwnd, EXTENDED_STYLE)
        self.user32.SetWindowLongW(hwnd, EXTENDED_STYLE, style & ~LAYERED)
        self.user32.SetWindowLongW(hwnd, EXTENDED_STYLE, style | LAYERED)

    def _update(self, hwnd):
        size, start = wintypes.SIZE(*self.size), wintypes.POINT(0, 0)
        blend = _Blend(0, 0, 255, SOURCE_ALPHA)
        return self.user32.UpdateLayeredWindow(hwnd, None, None, ctypes.byref(size), self.canvas, ctypes.byref(start), 0,
                                               ctypes.byref(blend), PER_PIXEL)

    def _make_room(self, size):
        w, h = size
        info = _Bitmap(ctypes.sizeof(_Bitmap), w, -h, 1, 32)  # (a negative height: the first row is the top one)
        memory = ctypes.c_void_p()
        bitmap = self.gdi32.CreateDIBSection(self.canvas, ctypes.byref(info), 0, ctypes.byref(memory), None, 0)
        if not bitmap:
            raise ctypes.WinError(ctypes.get_last_error())
        self.gdi32.SelectObject(self.canvas, bitmap)
        if self.bitmap:
            self.gdi32.DeleteObject(self.bitmap)
        self.bitmap, self.memory, self.size = bitmap, memory, size
        self.solid = Image.new("L", size)
        ImageDraw.Draw(self.solid).ellipse((0, 0, w - 1, h - 1), fill=1)
