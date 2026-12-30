"""Shared setup: lets the tests import assistant.py without a microphone, a voice, a desktop
session or Ollama, and keeps them away from your real Assistant folder."""

import http.client
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

# Replaced even when installed, so a test run never opens a device or listens to the keyboard.
for _name in ("sounddevice", "piper", "pynput"):
    sys.modules[_name] = MagicMock(name=_name)
# None makes the import fail, which assistant.py treats as "not available" (no tray icon, no beeps).
for _name in ("pystray", "winsound"):
    sys.modules[_name] = None

import assistant  # noqa: E402  (must come after the replacements above)

# Which features a request was offered to is only noted by the tests about that (test_choosing.py)
assistant.Assistant.choosing = SimpleNamespace(due=lambda: False, to_prepare=lambda: False, hear=lambda text: None, forget=lambda about: None)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A test that forgets to fake the model fails, instead of calling Ollama."""
    def blocked(method, url, **_kwargs):
        # pytest.fail isn't an Exception, so the assistant's "except Exception" can't swallow it
        pytest.fail(f"a test tried to call {url}: replace the model call with monkeypatch")

    monkeypatch.setattr(assistant.requests.api, "request", blocked)
    monkeypatch.setattr(http.client, "HTTPConnection", lambda host, **_kwargs: blocked("POST", host))  # the chat calls
    # Asked for on every turn: Ollama doesn't say how large the window is, and nothing is read ahead.
    monkeypatch.setattr(assistant, "context_room", lambda model: None)
    monkeypatch.setattr(assistant, "read_ahead", lambda *_: True)
    monkeypatch.setattr(assistant, "all_on_graphics_card", lambda model: False)


@pytest.fixture(autouse=True)
def suggest(monkeypatch):
    """No test gets suggestions for what to ask next without asking for them: this is the real one."""
    real = assistant.Assistant._suggest
    monkeypatch.setattr(assistant.Assistant, "_suggest", lambda *_: None)
    monkeypatch.setattr(assistant.Assistant, "_no_suggestions", lambda _: None)
    return real


@pytest.fixture
def home(tmp_path):
    """An empty Assistant folder, thrown away after the test."""
    script_dir = tmp_path / "script"
    script_dir.mkdir()
    return assistant.Home(tmp_path / "Assistant", script_dir)
