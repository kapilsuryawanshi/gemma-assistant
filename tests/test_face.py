"""The face window goes on when something in it fails. Needs a screen."""
import time

import pytest

tk = pytest.importorskip("tkinter")

import face  # noqa: E402


def test_an_error_does_not_freeze_the_window(tmp_path):
    try:
        tk.Tk().destroy()
    except tk.TclError as e:
        pytest.skip(str(e))
    said, calls = [], []

    def on_visible():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the tray icon is gone")
    f = face.Face(on_error=said.append, settings_path=tmp_path / "face.json", on_visible=on_visible)
    f.show()
    f.hide()  # carried out after the error
    end = time.time() + 10
    while len(calls) < 2 and time.time() < end:
        time.sleep(0.05)
    f.close()
    assert len(calls) == 2 and not f.visible
    assert said == ["[face] RuntimeError: the tray icon is gone"]
