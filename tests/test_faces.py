"""The faces you can choose from (faces.py)."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

import face
import presence
from faces import FACES, STATES
from glass import pixels

ABSTRACT = [name for name, look in FACES.items() if not look.alive]
LOUD = np.full(22050 * 4, 9000, dtype=np.int16)


def frames(name, state, audio=None, mic=0, round_frame=True, seconds=2):
    """What a face shows after some time in a state."""
    model = face.FaceModel(seed=1)
    model.pick(name)
    model.set_state(state, now=0)
    if audio is not None:
        model.feed_audio(audio, now=0)
    for i in range(seconds * 30):
        model.mic_level(mic)
        picture = model.render(i / 30, scale=0.5, round_frame=round_frame)
    return picture


def outer_edge(picture):
    """How far from the middle the drawing reaches."""
    a = np.asarray(picture).max(axis=2)
    y, x = np.nonzero((a > 60) & (np.asarray(picture) != face.KEY).any(axis=2))
    return np.hypot(x - a.shape[1] / 2, y - a.shape[0] / 2).max()


@pytest.mark.parametrize("name", FACES)
@pytest.mark.parametrize("round_frame", [True, False])
def test_every_face_shows_every_state_differently_and_fits_the_window(name, round_frame):
    pictures = [frames(name, state, round_frame=round_frame) for state in STATES]
    assert {p.size for p in pictures} == {face.FaceModel.frame_size(0.5, round_frame or not FACES[name].alive)}  # (no rectangle)
    assert len({p.tobytes() for p in pictures}) == len(STATES)


def test_the_particle_sphere_scatters_with_the_voice_and_the_microphone():
    assert outer_edge(frames("sphere", "speaking", LOUD)) > outer_edge(frames("sphere", "speaking")) + 5
    assert outer_edge(frames("sphere", "listening", mic=2500)) > outer_edge(frames("sphere", "listening")) + 2


@pytest.mark.parametrize("name", ABSTRACT)
def test_an_abstract_face_has_a_small_one_for_the_tray_that_is_see_through_around_it(name):
    model = face.FaceModel()
    model.pick(name)
    pictures = [model.tray_picture("thinking", 64, t / 10) for t in range(5)]
    assert all(p.mode == "RGBA" and p.size == (64, 64) and p.getpixel((0, 0))[3] == 0 for p in pictures)
    assert len({p.tobytes() for p in pictures}) == 5


def test_the_wave_ring_ripples_with_the_voice_and_the_microphone():
    assert outer_edge(frames("wave", "speaking", LOUD)) > outer_edge(frames("wave", "speaking")) + 5
    assert outer_edge(frames("wave", "listening", mic=2500)) > outer_edge(frames("wave", "listening")) + 2


@pytest.mark.parametrize("name", ABSTRACT)
def test_an_abstract_face_has_no_background_but_can_be_clicked_anywhere(name):
    model = face.FaceModel()
    model.pick(name)
    picture = model.see_through(0, scale=1)
    opacity = np.asarray(picture)[..., 3]
    assert opacity[0, 0] == opacity[150, 5] == 0 and opacity.max() > 200
    solid = Image.new("L", picture.size)
    solid.paste(1, (50, 50, 250, 250))
    blue, green, red, seen = np.moveaxis(np.frombuffer(pixels(picture, solid), np.uint8).reshape(300, 300, 4), 2, 0)
    assert (seen[50:250, 50:250] >= 1).all() and seen[0, 0] == 0  # Windows sends the mouse to pixels that are above 0
    assert (np.maximum(np.maximum(blue, green), red) <= seen).all()  # the colors as Windows wants them: times the opacity


def test_a_face_that_does_not_exist_is_the_first_one():
    model = face.FaceModel()
    for name in ("gone", None, ["wave"]):
        model.pick("wave")
        model.pick(name)
        assert model.style.name == "eyes"


def test_the_tray_menu_lists_the_faces(monkeypatch):
    monkeypatch.setattr(presence, "pystray", SimpleNamespace(
        MenuItem=lambda text, action, **options: SimpleNamespace(text=text, action=action, **options)))
    p, picked = object.__new__(presence.Presence), []
    p.face = SimpleNamespace(picked="wave", pick=picked.append)
    items = p._face_items()
    assert [(i.text, i.checked(i)) for i in items] == [("Eyes and mouth", False), ("Wave ring", True), ("Particle sphere", False)]
    items[0].action()
    assert picked == ["eyes"]


# in a program of its own, like in test_face.py
PROGRAM = """
import os, sys, time
import face
said = []
f = face.Face(on_error=said.append, settings_path=sys.argv[1])
before = f.picked
if len(sys.argv) > 2:
    f.pick(sys.argv[2])
    end = time.time() + 10
    while not f.visible and time.time() < end:
        time.sleep(0.05)
    time.sleep(0.3)
print(before, f.picked, f.visible, said, flush=True)
os._exit(0)
"""


def test_picking_a_face_shows_it_and_is_remembered(tmp_path):
    tk = pytest.importorskip("tkinter")
    try:
        tk.Tk().destroy()
    except tk.TclError as e:
        pytest.skip(str(e))
    settings = tmp_path / "face.json"

    def run(*args):
        done = subprocess.run([sys.executable, "-c", PROGRAM, str(settings), *args], capture_output=True, text=True, timeout=60,
                              cwd=Path(__file__).resolve().parent.parent / "src")
        return done.stdout.strip() or done.stderr
    assert run("wave") == "eyes wave True []"
    assert json.loads(settings.read_text())["face"] == "wave"
    assert run() == "wave wave True []"
