"""The face window goes on when something in it fails. Needs a screen."""
import subprocess
import sys
from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

# In a program of its own: the window lives on a thread, and Tk crashes when what's left of it is cleaned up on another one.
PROGRAM = """
import os, sys, time
import face
said, calls = [], []
def on_visible():
    calls.append(1)
    if len(calls) == 1:
        raise RuntimeError("the tray icon is gone")
f = face.Face(on_error=said.append, settings_path=sys.argv[1], on_visible=on_visible)
f.show()
time.sleep(0.5)
f.hide()  # carried out after the error
end = time.time() + 10
while len(calls) < 2 and time.time() < end:
    time.sleep(0.05)
print(len(calls), f.visible, said, flush=True)
os._exit(0)
"""


def test_an_error_does_not_freeze_the_window(tmp_path):
    try:
        tk.Tk().destroy()
    except tk.TclError as e:
        pytest.skip(str(e))
    done = subprocess.run([sys.executable, "-c", PROGRAM, str(tmp_path / "face.json")], cwd=Path(__file__).resolve().parent.parent / "src",
                          capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "2 False ['[face] RuntimeError: the tray icon is gone']", done.stderr
