"""The rounded corners and the font of the answers (looks.py)."""
import os
import sys

import pytest

tk = pytest.importorskip("tkinter")
from tkinter import font as tkfont  # noqa: E402

import looks  # noqa: E402


@pytest.fixture
def root():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs a screen")
    yield root
    root.destroy()


def plain(size, weight="normal"):
    return "Segoe UI", size, weight


@pytest.mark.skipif(os.name != "nt", reason="elsewhere the font has to be installed")
def test_the_font_for_answers_comes_with_the_program(root):
    for weight in ("normal", "bold"):
        font = tkfont.Font(root, font=looks.reading_font(root, plain)(10, weight))
        assert font.actual("family") == looks.READING and font.actual("weight") == weight


def test_without_its_file_answers_look_like_the_rest(root, monkeypatch, tmp_path):
    monkeypatch.setattr(looks, "FONTS", tmp_path)
    monkeypatch.setattr(looks, "READING", "A font nobody has")
    assert looks.reading_font(root, plain) is plain


@pytest.mark.skipif(os.name != "nt" or sys.getwindowsversion().build < 22000, reason="only Windows 11 rounds corners")
def test_windows_takes_the_rounded_corners(root):
    win = tk.Toplevel(root)
    win.overrideredirect(True)
    win.update()
    assert looks.round_corners(win, "#6EE1FF")


@pytest.mark.skipif(os.name == "nt", reason="for the others")
def test_elsewhere_the_corners_stay_square(root):
    assert looks.round_corners(root, "#6EE1FF") is False
