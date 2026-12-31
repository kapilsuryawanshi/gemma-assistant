"""The tray icon's left click."""

import importlib
import sys
import threading
import time
from types import SimpleNamespace

import pytest

import face
import presence


def test_a_left_click_on_the_tray_icon_opens_the_quick_bar(monkeypatch):
    items, clicks = [], []

    class Menu:
        SEPARATOR = None

        def __init__(self, *menu):
            items.extend(menu)

    tray = SimpleNamespace(Menu=Menu, Icon=lambda *_: SimpleNamespace(run_detached=lambda: None),
                           MenuItem=lambda text, action, **options: SimpleNamespace(action=action, **options))
    monkeypatch.setattr(presence, "pystray", tray)
    monkeypatch.setattr(presence, "TrayIcon", tray.Icon, raising=False)
    monkeypatch.setattr(presence.Presence, "_image", lambda *_: None)
    monkeypatch.setattr(presence.threading, "Thread", lambda **_: SimpleNamespace(start=lambda: None))
    p = presence.Presence(SimpleNamespace(name="Jarvis", args=SimpleNamespace(ask_key="none", stt="whisper")), face=False)
    p.face = SimpleNamespace(toggle_bar=lambda: clicks.append(1))
    left_click, = [i for i in items if getattr(i, "default", False)]  # pystray runs this one
    left_click.action()
    assert clicks == [1]


def test_the_tray_icon_counts_what_waits_for_you(monkeypatch):
    for name in ("Image", "ImageDraw", "ImageFont"):  # presence.py has them only together with pystray
        monkeypatch.setattr(presence, name, importlib.import_module(f"PIL.{name}"), raising=False)
    p = object.__new__(presence.Presence)
    counts = []
    p.app, p.state, p.label, p.waiting = SimpleNamespace(name="Jarvis", dnd=False, in_call=""), "idle", None, 0
    p.icon, p.face = SimpleNamespace(), SimpleNamespace(set_state=lambda _: None, bar_waiting=counts.append, tray_picture=lambda *_: None)
    p.icon_lock, p.moving = threading.Lock(), threading.Event()
    p._update_icon()
    plain = p.icon.icon
    p.set_waiting(2)
    assert p.icon.title == "Jarvis - idle, 2 suggested tasks" and p.icon.icon != plain
    p.set_waiting(2)
    p.set_waiting(0)
    assert p.icon.title == "Jarvis - idle" and p.icon.icon == plain and counts == [2, 0]


def test_the_wave_ring_moves_in_the_tray_while_it_is_busy_and_then_stands_still(monkeypatch):
    for name in ("Image", "ImageDraw", "ImageFont"):
        monkeypatch.setattr(presence, name, importlib.import_module(f"PIL.{name}"), raising=False)
    monkeypatch.setattr(presence, "ICON_RATE", 100)
    monkeypatch.setattr(presence, "ICON_SETTLES", 0.2)
    shown = []

    class Icon:
        title = ""
        icon = property(lambda self: shown[-1], lambda self, picture: shown.append(picture.tobytes()))
    model = face.FaceModel()
    model.pick("wave")
    p = object.__new__(presence.Presence)
    p.app, p.state, p.label, p.waiting = SimpleNamespace(name="Gemma", dnd=False, in_call=""), "thinking", None, 0
    p.icon, p.face = Icon(), SimpleNamespace(set_state=model.set_state, tray_picture=model.tray_picture)
    p.icon_lock, p.moving = threading.Lock(), threading.Event()
    p._update_icon()
    threading.Thread(target=p._animate, daemon=True).start()

    def wait(done):
        end = time.monotonic() + 10
        while not done() and time.monotonic() < end:
            time.sleep(0.01)
        assert done()
    wait(lambda: len(set(shown)) > 5)
    p.state = "idle"
    p._update_icon()
    wait(lambda: not p.moving.is_set())
    time.sleep(0.1)
    count = len(shown)
    time.sleep(0.2)
    assert len(shown) == count
    model.pick("eyes")  # which has no small version: the colored dot
    p._update_icon()
    wait(lambda: not p.moving.is_set())
    assert shown[-1] == p._image("idle").tobytes()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_takes_the_icon_from_memory(monkeypatch):
    import ctypes
    monkeypatch.setitem(sys.modules, "pystray", SimpleNamespace(Icon=object))  # (the tests go without the real one)
    monkeypatch.delitem(sys.modules, "trayicon", raising=False)
    from trayicon import handle_from
    model = face.FaceModel()
    model.pick("wave")
    handle = handle_from(model.tray_picture("thinking", 64))
    assert handle
    destroy = ctypes.WinDLL("user32").DestroyIcon
    destroy.argtypes = [ctypes.c_void_p]
    assert destroy(handle)
