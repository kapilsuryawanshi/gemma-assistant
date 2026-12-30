"""The tray icon's left click."""

import importlib
from types import SimpleNamespace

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
    p.icon, p.face = SimpleNamespace(), SimpleNamespace(set_state=lambda _: None, bar_waiting=counts.append)
    p._update_icon()
    plain = p.icon.icon
    p.set_waiting(2)
    assert p.icon.title == "Jarvis - idle, 2 suggested tasks" and p.icon.icon != plain
    p.set_waiting(2)
    p.set_waiting(0)
    assert p.icon.title == "Jarvis - idle" and p.icon.icon == plain and counts == [2, 0]
