"""The tray icon's left click."""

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
