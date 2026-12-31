"""Pasting into another app, for real: on Windows, with a window that has a menu and a text box. Skipped elsewhere."""

import threading
import time

import pytest

import pasting

if not pasting.WORKS:
    pytest.skip("only on Windows", allow_module_level=True)

import ctypes  # noqa: E402
import tkinter as tk  # noqa: E402

import pill  # noqa: E402
import quickbar  # noqa: E402

ALT_R = 0xA5


@pytest.fixture
def win(monkeypatch):
    monkeypatch.setattr(pasting, "RESTORE_AFTER", 0.5)
    root = tk.Tk()
    menu = tk.Menu(root)
    menu.add_cascade(label="File", menu=tk.Menu(menu))
    root.configure(menu=menu)
    root.box = tk.Text(root)
    root.box.pack()
    root.update()
    quickbar.bring_to_front(root)
    root.box.focus_force()
    root.update()
    root.handle = int(root.wm_frame(), 16)
    if pasting.front() != root.handle:
        pytest.skip("Windows didn't let the window come to the front")
    yield root
    root.destroy()


def meanwhile(root, work):
    """Does this in another thread, as the assistant does, while the window goes on."""
    out = []
    t = threading.Thread(target=lambda: out.append(work()))
    t.start()
    while t.is_alive():
        root.update()
        time.sleep(0.005)
    for _ in range(10):
        root.update()
    return out[0]


def text_in(root):
    return root.box.get("1.0", "end-1c")


def test_it_lands_at_the_cursor_and_the_clipboard_is_as_it_was(win):
    pasting.copy("what I had copied")
    win.box.insert("1.0", "before after")
    win.box.mark_set("insert", "1.7")
    assert meanwhile(win, lambda: pasting.paste("Hi \u20ac,\n\nnew ", win.handle)) is True
    assert text_in(win).replace("\r", "") == "before Hi \u20ac,\n\nnew after"
    assert quickbar.clipboard_text() == "what I had copied"


def test_it_takes_the_place_of_selected_text(win):
    win.box.insert("1.0", "old words")
    win.box.tag_add("sel", "1.0", "1.3")
    win.box.mark_set("insert", "1.3")  # where it is when you select something yourself
    meanwhile(win, lambda: pasting.paste("new", win.handle))
    assert text_in(win) == "new words"


def test_a_picture_on_the_clipboard_comes_back(win):
    picture = b"(\0\0\0" + b"\1\0\0\0" * 2 + b"\1\0\x18\0" + b"\0" * 24 + b"\1\2\3\0"  # one pixel
    pasting._put_back({pasting.DIB: picture})
    meanwhile(win, lambda: pasting.paste("text", win.handle))
    assert text_in(win) == "text"
    assert quickbar.clipboard_text() is None and pasting._u.IsClipboardFormatAvailable(pasting.DIB)


def test_in_another_window_it_is_only_copied(win):
    assert meanwhile(win, lambda: pasting.paste("secret", win.handle + 1)) is False
    assert text_in(win) == "" and quickbar.clipboard_text() == "secret"


def test_it_waits_until_you_let_go_of_alt_and_no_menu_opens(win):
    def hold():
        pasting._key(ALT_R)
        time.sleep(0.1)
        pasting.no_menu()
        threading.Timer(0.3, pasting._key, (ALT_R, True)).start()
        return pasting.paste("text", win.handle)
    assert meanwhile(win, hold) is True and text_in(win) == "text"


def test_the_small_window_leaves_the_keyboard_alone(win):
    p = pill.Pill(win)
    for what in ("listening", "writing", "told", "", "listening"):
        p.show(what)
        win.update()
        assert pasting.front() == win.handle
    assert p.win.winfo_viewable()
    p.show("words", "hello there")
    assert ctypes.WinDLL("user32").IsWindowVisible(int(p.win.wm_frame(), 16))


def test_the_selected_text_and_the_clipboard_is_as_it_was(win):
    picture = b"(\0\0\0" + b"\1\0\0\0" * 2 + b"\1\0\x18\0" + b"\0" * 24 + b"\1\2\3\0"
    pasting._put_back({pasting.DIB: picture})
    win.box.insert("1.0", "read \u20ac this, not that")
    win.box.tag_add("sel", "1.0", "1.11")
    assert meanwhile(win, pasting.selected) == "read \u20ac this"
    assert quickbar.clipboard_text() is None and pasting._u.IsClipboardFormatAvailable(pasting.DIB)
    assert text_in(win) == "read \u20ac this, not that"


def test_with_nothing_selected_the_clipboard_is_left_alone(win):
    pasting.copy("what I had copied")
    assert meanwhile(win, lambda: pasting.selected(0.3)) is None
    assert quickbar.clipboard_text() == "what I had copied"


def test_in_a_terminal_it_copies_with_another_key(win, monkeypatch):
    monkeypatch.setattr(pasting, "TERMINALS", {pasting._name(win.handle, pasting._u.GetClassNameW)})
    pressed = []
    win.box.bind("<Control-Insert>", lambda _e: pressed.append("insert"), add="+")
    win.box.bind("<Control-c>", lambda _e: pressed.append("c"), add="+")
    win.box.insert("1.0", "output")
    win.box.tag_add("sel", "1.0", "1.6")
    assert meanwhile(win, pasting.selected) == "output" and pressed == ["insert"]


def test_what_is_selected_goes_to_the_quick_bar_but_not_from_its_own_window(win):
    win.title("Gemma \u2013 chat")
    win.update()
    win.box.insert("1.0", "words")
    win.box.tag_add("sel", "1.0", "1.5")
    assert meanwhile(win, lambda: pasting.grab_selection("Gemma")) == (None, None)
    assert meanwhile(win, lambda: pasting.grab_selection("Friday")) == ("words", "Gemma \u2013 chat")
