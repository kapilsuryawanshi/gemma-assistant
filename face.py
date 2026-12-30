"""
face.py - a little animated face for the assistant: two eyes and a dot of a mouth.

A small always-on-top window that shows what the assistant is doing, like the screen on a desk robot:

  idle ........ blinks and glances around (and follows your mouse pointer when it moves);
                after a while it gets bored and yawns (with a yawning sound), and if nobody
                talks to it for a few minutes it dozes off (floating z's, soft snoring, and
                now and then a snort that half wakes it up)
  listening ... wide, attentive eyes that pulse with your voice
  thinking .... eyes roll up and wander, amber tint, three little "thinking" dots
  speaking .... the mouth moves with the actual voice (it follows the audio being played)
  dnd ......... asleep, purple, and completely silent

Plus short reactions:
  happy ....... squinty smiling eyes when it's done answering
  confused .... one eye squints and it looks around when it didn't catch you
  wake ........ startled wide eyes ("huh?") when you talk to it while it's dozing, or say the
                wake word

And some silliness:
  pet it ...... rub the mouse pointer back and forth over the face: it blushes, smiles,
                hums and floats little hearts (and it perks up when bored).
                Pet it while it's asleep and it smiles in its sleep.
  shake it .... drag the face back and forth quickly: spiral eyes, wobbly mouth, "woooah"
  sneezes ..... "ah... ah... CHOO!" with >_< eyes, every now and then when idle
  hiccups ..... a little fit of hiccups now and then when idle

The speech bubble: while the assistant speaks, a bubble next to the face types out what it's
saying in step with the voice (for when you have no headphones on), and goes away by itself a
fixed few seconds (BUBBLE_HOLD) after the voice stops. Hover over it to keep it; click it to close it. It never
takes the keyboard focus. While you talk, it shows your own words as they're understood (amber
edge). The assistant's tray menu turns it on and off.

Right-click > "Do something silly" plays any of these on demand. Right-click > "Sounds" mutes
it, and "Random antics" stops the surprise sneezes, hiccups and snorts. Sounds only ever play
while it's idle (never while you're talking, while it speaks, or in do not disturb).

The sounds are made in code, so there's nothing to download. To use your own instead, put WAV
files in a "sounds" folder next to face.json (in the assistant's folder), named after the sound:
yawn.wav, sneeze.wav, hiccup.wav, snore.wav, snort.wav, huh.wav, woah.wav, hum.wav.

Frames are drawn with Pillow (smooth, anti-aliased) and shown with tkinter, which comes with
Python on Windows. Drag the face to move it; right-click it for options. Click it (without
dragging) to open the quick bar, the chat panel for typed requests and conversations
(quickbar.py).

Screenshots: with Face(hide_from_capture=True) (while the assistant's "Send my screen when I
talk" is on), Windows is asked to leave the face out of every screen capture (Windows 10 2004 or newer),
so the screenshots sent with voice questions show what's behind it. This also keeps it out of
screen sharing, recordings and the Snipping Tool; you still see it on your screen. Where Windows
can't do that, the assistant blacks out the face's spot in the picture instead.

The window title and menu labels use the assistant's name (Face(name=...), from --name).
The face is hidden until you turn it on in the tray menu ("Show face"). Then the speech bubble and the
quick bar sit next to it; while it's hidden, they sit at the bottom right, above the taskbar.
The face remembers whether it's showing, its size, round/rectangle frame, keep-on-top, position, sounds and antics
across restarts, in face.json in the assistant's folder (delete that file to go back to the defaults).

Run this file on its own for a demo that cycles through every mood:
    python face.py
"""

import json
import math
import os
import queue
import random
import tempfile
import threading
import time
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from onscreen import LIVE_SECONDS, THINKING, WORKING, WordByWord, work_area
from streams import close_stream, open_stream

W, H = 320, 200          # logical size of the face; the window is this times `scale`
BORED_AFTER = 45         # seconds of idle before it starts looking bored
ASLEEP_AFTER = 180       # seconds of idle before it dozes off
BG = (0, 0, 0)

PALETTE = {
    "idle": (110, 225, 255),       # soft cyan
    "listening": (120, 255, 200),  # mint
    "thinking": (255, 200, 100),   # amber
    "speaking": (110, 225, 255),
    "dnd": (165, 125, 245),        # purple
}

REACTION_SECONDS = {"happy": 1.6, "confused": 2.2, "wake": 0.8, "sneeze": 2.4, "hiccup": 0.45,
                    "snort": 1.9, "dizzy": 2.8, "pet": 1.2, "dreamy": 1.5}
# reactions that only make sense while it's idle: they stop when it starts listening etc.
IDLE_REACTIONS = {"sneeze", "hiccup", "snort", "pet", "dreamy"}
YAWN_SECONDS = 3.0

ROUND_D = 300            # diameter of the round frame (logical size)
ROUND_FIT = 0.9          # how much the face shrinks to sit nicely inside the circle
ROUND_CY = 110           # the face's visual middle (in face coordinates) goes to the circle's middle
KEY = (255, 0, 255)      # "see-through" color painted outside the circle

# where the face's size, frame, keep-on-top and position are kept between runs: the assistant's
# folder (the assistant passes its own --home folder; this default matches the assistant's default)
SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Assistant", "face.json")

EYE_Y = 86
EYE_GAP = 64             # distance from the center line to each eye's center
MOUTH_Y = 156

SOUND_RATE = 22050
SOUND_VOLUME = 0.6       # 0..1; face.json can override it with "volume"

# the speech bubble (what the assistant says, typed out as it speaks)
BUBBLE_TEXT_W = 340      # widest the bubble's text gets, in logical pixels
BUBBLE_MAX_CHARS = 360   # a longer reply shows its newest part, with "..." in front
BUBBLE_HOLD = 3.0        # seconds it stays after the voice stops, however long the reply was
BUBBLE_MARGIN = 12       # with the face hidden: its distance from the taskbar and the screen's edge
BUBBLE_FILL, BUBBLE_EDGE, BUBBLE_TEXT = "#101820", "#6ee1ff", "#e6f7ff"
HEARD_EDGE, HEARD_LIVE = "#ffc864", "#a9b6c2"   # your own words: amber edge, grey until they're final
HEARD_FINAL_SECONDS = 0.4  # what's still missing when you're done appears within this long
HEARD_HOLD = 1.5           # seconds your final words stay before it shows that it's working on them


def _smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


# ================================================================ sounds
# Every sound is built from a little "voice": the harmonics of a pitch curve, shaped by the
# resonances of the mouth (formants), plus filtered breath noise. Pure numpy, no files.

def _env(t, *points):
    xs, ys = zip(*points)
    return np.interp(t, xs, ys)


def _bandnoise(n, lo, hi, rng, rate=SOUND_RATE):
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / rate)
    mid, half = (lo + hi) / 2, (hi - lo) / 2
    out = np.fft.irfft(spec / (1 + ((f - mid) / half) ** 4), n)
    return out / (np.abs(out).max() + 1e-9)


def _voice(t, f0, formants, rate=SOUND_RATE):
    """Harmonics of the pitch curve f0 (Hz per sample), shaped by [(freq, width, gain), ...]."""
    phase = np.cumsum(2 * np.pi * f0 / rate)
    out = np.zeros_like(t)
    for k in range(1, int(4500 / max(60.0, float(f0.min()))) + 1):
        fk = k * f0
        a = sum(g / (1 + ((fk - F) / bw) ** 2) for F, bw, g in formants) / k
        out += a * (fk < 5000) * np.sin(k * phase)
    return out / (np.abs(out).max() + 1e-9)


def _timeline(seconds):
    return np.arange(int(seconds * SOUND_RATE)) / SOUND_RATE


def _vibrato(t, depth=0.012, rate=5.3):
    return 1 + depth * np.sin(2 * np.pi * rate * t)


def _glottal(f0, rng, rate=SOUND_RATE, open_q=0.6, jitter=0.015):
    """A real voice source: puffs of air from the vocal folds (a Rosenberg pulse train), with the
    tiny wobbles in pitch and loudness that make a voice sound human rather than synthetic."""
    n = len(f0)
    wobble = np.interp(np.arange(n), np.linspace(0, n, n // 400 + 2), rng.standard_normal(n // 400 + 2))
    phase = np.cumsum(f0 * (1 + jitter * wobble) / rate) % 1.0
    rise, fall = open_q * 0.66, open_q * 0.34
    flow = np.where(phase < rise, 0.5 * (1 - np.cos(np.pi * phase / rise)),
                    np.where(phase < open_q, np.cos(0.5 * np.pi * (phase - rise) / fall), 0.0))
    shimmer = 1 + 0.08 * np.interp(np.arange(n), np.linspace(0, n, n // 300 + 2),
                                   rng.standard_normal(n // 300 + 2))
    return np.diff(flow, prepend=0.0) * shimmer, phase


def _vocal_tract(x, formants, rate=SOUND_RATE):
    """Run a sound through the mouth: a chain of resonators [(freq, bandwidth), ...] whose
    values can change sample by sample (arrays), like a mouth opening and closing."""
    n = len(x)
    coefs = []
    for F, bw in formants:
        F, bw = np.broadcast_to(F, (n,)), np.broadcast_to(bw, (n,))
        r = np.exp(-np.pi * bw / rate)
        coefs.append(((1 - r) * np.sqrt(1 + r * r - 2 * r * np.cos(4 * np.pi * F / rate)),
                      2 * r * np.cos(2 * np.pi * F / rate), -r * r))
    y = np.asarray(x, dtype=np.float64)
    for g, a1, a2 in coefs:
        g, a1, a2 = g.tolist(), a1.tolist(), a2.tolist()
        src, out, y1, y2 = y.tolist(), [0.0] * n, 0.0, 0.0
        for i in range(n):
            v = g[i] * src[i] + a1[i] * y1 + a2[i] * y2
            out[i], y2, y1 = v, y1, v
        y = np.array(out)
    return y


def _snd_yawn(rng):
    """A big, breathy yawn: a long gasping breath in through an open mouth, a voiced
    "aaAAHH-ohh" that squeaks up high and slides down, then a closing "mm" and a sigh out."""
    t = _timeline(3.0)
    n = len(t)
    f0 = _env(t, (0, 250), (0.8, 260), (0.95, 330), (1.15, 440), (1.35, 420), (1.7, 300),
              (2.1, 205), (2.45, 165), (3.0, 140))
    f0 = f0 * (1 + 0.02 * np.sin(2 * np.pi * 4.8 * t) * _env(t, (1.1, 0), (1.4, 1), (2.2, 0.3)))
    src, phase = _glottal(f0, rng)
    src /= np.abs(src).max() + 1e-9
    # mouth shape over time: wide open "ah", rounding to "oh", lips closing to "mm"
    f1 = _env(t, (0, 650), (0.6, 850), (1.3, 900), (1.8, 700), (2.15, 520), (2.4, 330), (2.6, 280))
    f2 = _env(t, (0, 1300), (1.2, 1350), (1.8, 1050), (2.2, 880), (2.6, 1000))
    f3 = _env(t, (0, 2600), (1.8, 2500), (2.6, 2400))
    bw1 = _env(t, (0, 110), (2.2, 90), (2.5, 140))   # wider when the lips close: muffled
    voiced = _env(t, (0, 0), (0.82, 0), (0.98, 0.6), (1.2, 0.8), (1.75, 0.8), (2.15, 0.55),
                  (2.45, 0.28), (2.75, 0.08), (2.9, 0))
    breathy = _env(t, (0, 0.6), (1.1, 0.35), (1.6, 0.3), (2.2, 0.45), (3.0, 0.7))
    noise = rng.standard_normal(n)
    # breath noise comes in puffs with each vocal-fold pulse while voicing, steady otherwise
    puffed = noise * (0.55 + 0.45 * (phase < 0.6))
    inhale = _env(t, (0, 0), (0.12, 0.25), (0.45, 0.55), (0.75, 0.7), (0.88, 0.25), (1.0, 0))
    sigh = _env(t, (2.3, 0), (2.55, 0.12), (2.75, 0.3), (2.95, 0))
    excite = src * voiced * (1 - 0.5 * breathy) + puffed * voiced * breathy * 0.3 \
        + noise * (inhale * 0.45 + sigh * 0.3)
    y = _vocal_tract(excite, [(f1, bw1), (f2, 130), (f3, 200), (3600, 300)])
    return y

def _snd_sneeze(rng):
    t = _timeline(2.3)
    n = len(t)
    f0 = _env(t, (0, 240), (0.55, 300), (0.7, 280), (1.3, 390), (1.6, 380), (1.95, 220), (2.3, 200))
    f1 = _env(t, (0, 760), (1.4, 780), (1.55, 360), (2.3, 340))
    f2 = _env(t, (0, 1250), (1.4, 1300), (1.55, 800), (2.3, 800))
    v = _voice(t, f0 * _vibrato(t, 0.01, 6), [(f1, 120, 1.0), (f2, 150, 0.45), (2700, 250, 0.1)])
    voiced = _env(t, (0.12, 0), (0.25, 0.5), (0.5, 0.5), (0.6, 0), (0.72, 0), (0.85, 0.75),
                  (1.25, 0.7), (1.38, 0), (1.6, 0), (1.64, 0.9), (1.8, 0.5), (1.98, 0))
    inhale = _bandnoise(n, 400, 2500, rng) * _env(t, (0.1, 0), (0.2, 0.25), (0.55, 0.2), (0.62, 0),
                                                   (0.7, 0), (0.8, 0.3), (1.3, 0.25), (1.4, 0))
    choo = _bandnoise(n, 1800, 7000, rng) * _env(t, (1.53, 0), (1.555, 1.4), (1.65, 0.7),
                                                  (1.85, 0.1), (1.95, 0))
    return v * voiced + inhale + choo


def _snd_hiccup(rng):
    t = _timeline(0.3)
    v = _voice(t, _env(t, (0, 430), (0.1, 540)), [(450, 100, 1.0), (1900, 180, 0.5)])
    click = _bandnoise(len(t), 300, 6000, rng) * _env(t, (0, 0), (0.003, 1), (0.02, 0))
    return v * _env(t, (0, 0), (0.012, 1), (0.06, 0.6), (0.12, 0)) + click * 0.5


def _snd_snore(rng):
    t = _timeline(1.9)
    n = len(t)
    shape = _env(t, (0, 0), (0.3, 0.6), (0.9, 0.8), (1.15, 0))
    flutter = 0.55 + 0.45 * np.sin(2 * np.pi * 27 * t)
    rumble = _bandnoise(n, 80, 600, rng) * flutter * shape
    hum = _voice(t, np.full(n, 95.0), [(380, 90, 1.0)]) * flutter * shape * 0.3
    exhale = _bandnoise(n, 400, 1800, rng) * _env(t, (1.2, 0), (1.4, 0.18), (1.85, 0))
    return (rumble + hum + exhale) * 0.55


def _snd_snort(rng):
    t = _timeline(1.0)
    n = len(t)
    flutter = 0.5 + 0.5 * np.sin(2 * np.pi * 34 * t)
    rumble = _bandnoise(n, 90, 900, rng) * flutter * _env(t, (0, 0), (0.15, 0.6), (0.42, 1.0),
                                                          (0.46, 0), (0.55, 0), (0.57, 0.9),
                                                          (0.62, 0), (0.68, 0), (0.7, 0.7), (0.75, 0))
    hmm = _voice(t, _env(t, (0.75, 170), (1.0, 240)), [(300, 80, 1.0), (2200, 300, 0.04)])
    return rumble + hmm * _env(t, (0.76, 0), (0.82, 0.45), (0.95, 0.4), (1.0, 0))


def _snd_huh(rng):
    t = _timeline(0.42)
    v = _voice(t, _env(t, (0.05, 190), (0.38, 330)), [(650, 110, 1.0), (1500, 150, 0.45)])
    h = _bandnoise(len(t), 600, 3000, rng) * _env(t, (0, 0), (0.03, 0.35), (0.08, 0))
    return v * _env(t, (0.04, 0), (0.09, 0.9), (0.3, 0.8), (0.4, 0)) + h


def _snd_woah(rng):
    t = _timeline(1.3)
    f0 = (330 + 70 * np.sin(2 * np.pi * 4.5 * t)) * _env(t, (0, 1.05), (1.3, 0.62))
    v = _voice(t, f0, [(_env(t, (0, 360), (0.4, 420), (1.0, 700)), 110, 1.0),
                       (_env(t, (0, 820), (1.0, 1150)), 150, 0.4)])
    return v * _env(t, (0, 0), (0.08, 0.85), (0.9, 0.8), (1.25, 0))


def _snd_hum(rng):
    t = _timeline(1.1)
    f0 = _env(t, (0, 250), (0.35, 300), (0.75, 330), (1.1, 270)) * _vibrato(t, 0.01, 5)
    v = _voice(t, f0, [(260, 80, 1.0), (2200, 300, 0.05)])  # lips closed: "mm-hmm~"
    return v * _env(t, (0, 0), (0.1, 0.7), (0.5, 0.8), (0.6, 0.45), (0.7, 0.85), (1.0, 0.5), (1.1, 0))


SOUNDS = {"yawn": (_snd_yawn, 1.0), "sneeze": (_snd_sneeze, 1.0), "hiccup": (_snd_hiccup, 0.7),
          "snore": (_snd_snore, 0.45), "snort": (_snd_snort, 0.6), "huh": (_snd_huh, 0.75),
          "woah": (_snd_woah, 0.7), "hum": (_snd_hum, 0.6)}


def make_sound(name, seed=7):
    """One of the built-in sounds as float32 samples at SOUND_RATE, peak at its own loudness."""
    build, gain = SOUNDS[name]
    a = build(np.random.default_rng(seed))
    fade = int(0.01 * SOUND_RATE)
    a[:fade] *= np.linspace(0, 1, fade)
    a[-fade:] *= np.linspace(1, 0, fade)
    return (a / (np.abs(a).max() + 1e-9) * 0.9 * gain).astype(np.float32)


class SoundBox:
    """Plays the face's little sounds on their own audio stream, so they never cut off the
    assistant's voice. Your own WAV files in `folder` (yawn.wav, ...) replace the built-in ones."""

    def __init__(self, folder=None, volume=SOUND_VOLUME, on_error=print):
        self.folder, self.volume, self.on_error = folder, volume, on_error
        self.cache = {}
        self.q = queue.Queue(maxsize=2)
        self.halt = threading.Event()
        self.playing = False
        threading.Thread(target=self._worker, daemon=True).start()

    def play(self, name):
        try:
            self.q.put_nowait(name)
        except queue.Full:
            pass  # it's busy making noise already: skip this one

    def stop(self):
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
        if self.playing:
            self.halt.set()
            if self._backend == "winsound":
                try:
                    import winsound
                    winsound.PlaySound(None, 0)
                except Exception:
                    pass

    def _get(self, name):
        if name not in self.cache:
            audio = self._load_wav(name) if self.folder else None
            if audio is None and name in SOUNDS:
                audio = make_sound(name)
            self.cache[name] = audio
        return self.cache[name]

    def _load_wav(self, name):
        path = os.path.join(self.folder, name + ".wav")
        if not os.path.isfile(path):
            return None
        try:
            with wave.open(path, "rb") as w:
                ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
                raw = w.readframes(w.getnframes())
            if width != 2:
                raise ValueError("only 16-bit WAV files are supported")
            a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            a = a.reshape(-1, ch).mean(axis=1)
            if rate != SOUND_RATE:
                a = np.interp(np.arange(0, len(a), rate / SOUND_RATE), np.arange(len(a)), a)
            return a.astype(np.float32)
        except Exception as e:
            self.on_error(f"[face] couldn't use {path} ({e}); using the built-in {name} sound")
            return None

    def _worker(self):
        self._backend = None
        try:
            import sounddevice as sd
            self._backend = "sounddevice"
        except Exception:
            try:
                import winsound  # noqa: F401
                self._backend = "winsound"
            except ImportError:
                return  # nothing to play sounds with: stay quiet
        for name in SOUNDS:  # build them all up front so the first yawn isn't late
            self._get(name)
        while True:
            name = self.q.get()
            audio = self._get(name)
            if audio is None:
                continue
            self.halt.clear()
            self.playing = True
            try:
                audio = audio * self.volume
                if self._backend == "sounddevice":
                    # its own stream: the assistant's voice keeps going untouched
                    s = open_stream(sd.OutputStream, samplerate=SOUND_RATE, channels=1, dtype="float32")
                    try:
                        for i in range(0, len(audio), 1024):
                            if self.halt.is_set():
                                break
                            s.write(audio[i:i + 1024].reshape(-1, 1))
                    finally:
                        close_stream(s, now=self.halt.is_set())
                else:
                    self._play_winsound(name, audio)
            except Exception as e:
                self.on_error(f"[face] sound: {e}")
            finally:
                self.playing = False

    def _play_winsound(self, name, audio):
        import winsound
        folder = os.path.join(tempfile.gettempdir(), "assistant_face_sounds")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name + ".wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SOUND_RATE)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_NODEFAULT)


# ================================================================ the face
class FaceModel:
    """All the face's behavior and drawing, with no window. render() returns a Pillow image."""

    NEUTRAL = dict(look_x=0.0, look_y=0.0, eye_w=58.0, eye_h=74.0, lid_l=0.0, lid_r=0.0,
                   tilt=0.0, smile=0.0, scale_l=1.0, scale_r=1.0, mouth_w=12.0, mouth_h=12.0,
                   mouth_dx=0.0, mouth_dy=0.0, mouth_curve=0.0, bob=0.0, dots=0.0, glow=1.0,
                   dizzy=0.0, squeeze=0.0, blush=0.0, r=110.0, g=225.0, b=255.0)

    def __init__(self, bored_after=BORED_AFTER, asleep_after=ASLEEP_AFTER, seed=None):
        self.bored_after, self.asleep_after = bored_after, asleep_after
        self.lock = threading.Lock()
        self.rng = random.Random(seed)
        now = time.monotonic()
        self.state, self.state_since = "idle", now
        self.reaction, self.reaction_since, self.reaction_until = None, 0.0, 0.0
        self.audio = None                      # (start time, seconds per value, envelope)
        self.mic = 0.0
        self.cur = dict(self.NEUTRAL)
        self.last_t = None
        self.next_blink, self.blink_start, self.blink_twice = now + 2.0, -10.0, False
        self.next_glance, self.look = now + 1.5, (0.0, 0.0)
        self.next_yawn, self.yawn_start = None, -10.0
        self.zs, self.next_z = [], 0.0
        self.hearts, self.next_heart = [], 0.0
        self.events = []                       # sounds to play, collected by the window
        self.antics = True                     # surprise sneezes, hiccups and snorts
        self.ptr, self.ptr_t, self.ptr_moved_at, self.stroke = None, None, -10.0, 0.0
        self.last_hum = -10.0
        self.next_quirk = None
        self.hiccups_left, self.next_hiccup = 0, 0.0
        self.next_snore, self.snore_start = None, -10.0
        self._fonts = {}

    # ------------------------------------------------------------ inputs (any thread)
    def set_state(self, state, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            if state == self.state:
                return
            dozing = self.state == "dnd" or self._idle_mood(now) == "asleep"
            if self.reaction in IDLE_REACTIONS:
                self.reaction = None
            if dozing and state in ("listening", "thinking", "speaking"):
                self._react("wake", now)
                self.zs = []
                if state == "thinking":  # (not while listening: the mic would hear it)
                    self.events.append("huh")
            self.state, self.state_since = state, now
            self.next_yawn = self.next_quirk = self.next_snore = None
            self.hiccups_left = 0
            if state != "speaking":
                self.audio = None

    def react(self, name, now=None):
        with self.lock:
            self._react(name, time.monotonic() if now is None else now)

    def _react(self, name, now):
        self.reaction, self.reaction_since = name, now
        self.reaction_until = now + REACTION_SECONDS.get(name, 1.5)

    def trigger(self, name, now=None):
        """Do something silly right now: yawn, sneeze, hiccups, dizzy or snort."""
        now = time.monotonic() if now is None else now
        with self.lock:
            if name == "yawn":
                self.yawn_start = now
                self.events.append("yawn")
            elif name == "hiccups":
                self.hiccups_left, self.next_hiccup = self.rng.randint(3, 5), now
            elif name == "dizzy":
                self._dizzy(now)
            elif name in ("sneeze", "snort"):
                self._react(name, now)
                self.events.append(name)

    def shake(self, now=None):
        """The face is being shaken around by the mouse."""
        with self.lock:
            self._dizzy(time.monotonic() if now is None else now)

    def _dizzy(self, now):
        if self.reaction != "dizzy":
            self._react("dizzy", now)
            self.events.append("woah")
            self.zs = []
        if self.state == "idle":
            self.state_since = now  # well, it's awake now

    def pointer(self, dx, dy, inside, now=None):
        """Where the mouse pointer is, in face units from the spot between the eyes. inside:
        it's over the face (and no button is held)."""
        now = time.monotonic() if now is None else now
        with self.lock:
            dt = 0.0 if self.ptr_t is None else min(0.2, max(0.0, now - self.ptr_t))
            self.ptr_t = now
            if self.ptr is not None:
                dist = math.hypot(dx - self.ptr[0], dy - self.ptr[1])
                if dist > 2:
                    self.ptr_moved_at = now
                if inside and self.ptr[2]:
                    self.stroke += min(dist, 60.0)
            self.stroke *= math.exp(-1.6 * dt)
            if not inside:
                self.stroke *= 0.9
            self.ptr = (dx, dy, inside)
            if self.stroke > 350 and self.state == "idle":
                self._pet(now)

    def _pet(self, now):
        name = "dreamy" if self._idle_mood(now) == "asleep" else "pet"
        if self.reaction == name:
            self.reaction_until = now + REACTION_SECONDS[name]
        elif self.reaction in (None, "pet", "dreamy", "happy"):
            self._react(name, now)
            if name == "pet" and now - self.last_hum > 5:
                self.events.append("hum")
                self.last_hum = now
        if name == "pet":
            self.state_since = now  # petting cheers it up: back to bright-eyed

    def pop_events(self):
        with self.lock:
            ev, self.events = self.events, []
        return ev

    def feed_audio(self, audio, rate=22050, now=None):
        """Call right before a chunk of the assistant's voice starts playing (None = playback stopped)."""
        if audio is None:
            self.audio = None
            return
        a = np.asarray(audio, dtype=np.float32).ravel()
        hop = max(1, int(rate * 0.03))
        n = len(a) // hop
        if n == 0:
            return
        rms = np.sqrt((a[:n * hop].reshape(n, hop) ** 2).mean(axis=1))
        env = (np.clip(rms / 3500.0, 0, 1) ** 0.6).tolist()
        self.audio = (time.monotonic() if now is None else now, hop / rate, env)

    def mic_level(self, rms):
        """Loudness of the microphone (int16 RMS) while it's listening."""
        self.mic = max(self.mic * 0.7, min(1.0, rms / 2500.0))

    # ------------------------------------------------------------ behavior
    def _idle_mood(self, t):
        if self.state != "idle":
            return None
        d = t - self.state_since
        return "awake" if d < self.bored_after else "bored" if d < self.asleep_after else "asleep"

    def _glance(self, t, kind):
        if t < self.next_glance:
            return
        r = self.rng
        if kind == "awake":
            self.look = (0.0, 0.0) if r.random() < 0.4 else (r.uniform(-0.9, 0.9), r.uniform(-0.6, 0.45))
            self.next_glance = t + r.uniform(1.2, 3.6)
        elif kind == "bored":
            self.look = (r.uniform(-0.9, 0.9), r.uniform(0.15, 0.6))
            self.next_glance = t + r.uniform(3.0, 7.0)
        else:  # speaking: small movements near the middle
            self.look = (r.uniform(-0.3, 0.3), r.uniform(-0.2, 0.15))
            self.next_glance = t + r.uniform(0.8, 2.2)

    def _follow(self, t, lazy=False):
        """Look at the mouse pointer while it's moving. False when there's nothing to follow."""
        if self.ptr is None or t - self.ptr_moved_at > (1.5 if lazy else 3.0):
            return False
        dx, dy, _ = self.ptr
        if math.hypot(dx, dy) > 1400:
            return False  # far away on another screen: not interesting
        self.look = (max(-1.0, min(1.0, dx / (abs(dx) + 260) * 1.25)),
                     max(-0.7, min(0.6, dy / (abs(dy) + 200) * 1.1)))
        self.next_glance = t + 0.8  # glance around again a moment after it stops
        return True

    def _quirks(self, t, mood, yawning):
        """Random sneezes and hiccup fits while awake or bored, snores while asleep."""
        r = self.rng
        if mood in ("awake", "bored") and self.antics:
            if self.next_quirk is None:
                self.next_quirk = t + r.uniform(20, 60)
            elif t >= self.next_quirk and not self.reaction and not yawning and not self.hiccups_left:
                self.next_quirk = t + r.uniform(60, 150)
                if r.random() < 0.55:
                    self._react("sneeze", t)
                    self.events.append("sneeze")
                else:
                    self.hiccups_left, self.next_hiccup = r.randint(3, 6), t
        if self.hiccups_left and t >= self.next_hiccup and self.reaction in (None, "hiccup"):
            self._react("hiccup", t)
            self.events.append("hiccup")
            self.hiccups_left -= 1
            self.next_hiccup = t + r.uniform(1.3, 3.0)
        if mood == "asleep":
            if self.next_snore is None:
                self.next_snore = t + r.uniform(3, 6)
            elif t >= self.next_snore and not self.reaction:
                if self.antics and r.random() < 0.15:
                    self._react("snort", t)
                    self.events.append("snort")
                else:
                    self.snore_start = t
                    self.events.append("snore")
                self.next_snore = t + r.uniform(7, 18)

    def _targets(self, t):
        T = dict(self.NEUTRAL)
        breathe = math.sin(t * 1.6)
        T["bob"] = 1.2 * breathe
        flags = {"zs": False, "blink": True, "mouth_speed": 12.0, "hearts": False}
        mood = self._idle_mood(t)
        state = self.state
        yawning = 0 <= t - self.yawn_start <= YAWN_SECONDS
        if state == "idle":
            self._quirks(t, mood, yawning)

        if mood == "awake":
            if not self._follow(t):
                self._glance(t, "awake")
            T["look_x"], T["look_y"] = self.look

        elif mood == "bored":
            if not self._follow(t, lazy=True):
                self._glance(t, "bored")
            T["look_x"], T["look_y"] = self.look
            T.update(lid_l=0.42, lid_r=0.42, tilt=0.15, mouth_w=14, mouth_h=6, glow=0.92)
            if self.next_yawn is None:
                self.next_yawn = t + self.rng.uniform(3, 8)
            if t >= self.next_yawn and self.yawn_start < self.next_yawn and not self.reaction:
                self.yawn_start = t
                self.next_yawn = t + self.rng.uniform(14, 28)
                self.events.append("yawn")
                yawning = True

        elif mood == "asleep" or state == "dnd":
            T.update(lid_l=0.86, lid_r=0.86, tilt=0.0, look_y=0.35, glow=0.72,
                     mouth_w=10, mouth_h=7 + 2.5 * breathe, bob=3.5 * math.sin(t * 1.1))
            k = t - self.snore_start
            if mood == "asleep" and 0 <= k < 1.9:  # the mouth puffs with each snore
                s = _smooth(k / 0.9) * (1 - _smooth((k - 1.0) / 0.6))
                T.update(mouth_w=10 + 5 * s, mouth_h=7 + 9 * s, bob=T["bob"] - 2 * s)
            flags.update(zs=True, blink=False)

        elif state == "listening":
            pulse = self.mic
            self.mic *= 0.92
            T.update(eye_w=62, eye_h=84, look_y=-0.15, bob=-3 + 0.6 * breathe,
                     scale_l=1 + 0.12 * pulse, scale_r=1 + 0.12 * pulse,
                     mouth_w=14 + 4 * pulse, mouth_h=14 + 6 * pulse)

        elif state == "thinking":
            T.update(look_x=0.55 * math.sin(t * 1.1) + 0.15, look_y=-0.65 + 0.12 * math.sin(t * 2.3),
                     scale_r=0.9, mouth_w=20, mouth_h=5, mouth_dx=14, dots=1.0)

        elif state == "speaking":
            self._glance(t, "speaking")
            T["look_x"], T["look_y"] = self.look
            e = 0.0
            if self.audio:
                start, hop, env = self.audio
                i = int((t - start) / hop)
                if 0 <= i < len(env):
                    e = max(env[i], env[i + 1] if i + 1 < len(env) else 0.0)
            T.update(smile=0.18, mouth_w=16 + 14 * e, mouth_h=7 + 34 * e, bob=-2 * e + 0.8 * breathe)
            flags["mouth_speed"] = 30.0

        # a yawn, on top of awake or bored (the bored mood starts them; the menu can too)
        p = (t - self.yawn_start) / YAWN_SECONDS
        if state == "idle" and mood != "asleep" and 0 <= p <= 1:
            amt = _smooth(min(1.0, math.sin(math.pi * p) * 1.6))
            base = T["lid_l"]
            T.update(lid_l=base + (0.9 - base) * amt, lid_r=base + (0.9 - base) * amt,
                     look_y=-0.35 * amt, mouth_w=16 + 18 * amt, mouth_h=6 + 36 * amt,
                     mouth_dx=0, bob=-5 * amt)
            flags["blink"] = False

        col = PALETTE.get(state, PALETTE["idle"])
        T["r"], T["g"], T["b"] = col

        # short reactions on top of the current mood
        if self.reaction and t < self.reaction_until:
            k = t - self.reaction_since
            rx = self.reaction
            if rx == "happy":
                T.update(smile=0.62, lid_l=0, lid_r=0, look_x=0, look_y=-0.1, bob=-3, glow=1.0)
                if state != "speaking":
                    T.update(mouth_curve=1.0, mouth_w=34, mouth_h=14, mouth_dx=0)
                flags["blink"] = False
            elif rx == "confused":
                T.update(scale_l=1.04, scale_r=0.74, lid_l=0.0, lid_r=0.38, tilt=-0.6,
                         look_x=0.55 * math.sin(k * 5.0) if k < 1.2 else 0.25, look_y=-0.25,
                         mouth_w=16, mouth_h=6, mouth_dx=-12, mouth_dy=2, glow=1.0)
                flags.update(zs=False, blink=False)
            elif rx == "wake":
                T.update(eye_w=66, eye_h=92, lid_l=0, lid_r=0, tilt=0, look_x=0, look_y=-0.1,
                         mouth_w=16, mouth_h=18, mouth_curve=0, bob=-6, glow=1.0)
                flags.update(zs=False, blink=False)
            elif rx == "sneeze":
                if k < 1.5:  # "ah... ah..." head tipping back, eyes fluttering shut
                    b = _smooth(k / 1.45)
                    lid = min(0.75, 0.55 * b + 0.12 * b * math.sin(k * 13))
                    T.update(lid_l=lid, lid_r=lid, tilt=0, look_x=0, look_y=-0.6 * b, bob=-7 * b,
                             mouth_w=14 + 8 * b, mouth_h=8 + 20 * b * (0.75 + 0.25 * math.sin(k * 4.2)),
                             mouth_dx=0, mouth_curve=0, smile=0, glow=1.0)
                elif k < 1.85:  # "CHOO!" >_<
                    T.update(squeeze=1.0, lid_l=0, lid_r=0, look_x=0, look_y=0.35, bob=10,
                             mouth_w=12, mouth_h=7, mouth_dx=0, mouth_dy=3, smile=0, glow=1.0)
                else:  # sniff, back to normal
                    T.update(lid_l=0.3, lid_r=0.3, look_x=0, look_y=0.1, bob=2, mouth_w=14, mouth_h=8)
                flags.update(blink=False, zs=False)
            elif rx == "hiccup":
                if k < 0.14:
                    T.update(bob=-10, eye_w=62, eye_h=86, lid_l=0, lid_r=0, look_y=-0.2,
                             mouth_w=11, mouth_h=13, mouth_dx=0, mouth_curve=0, smile=0)
                flags["blink"] = False
            elif rx == "snort":
                if k < 0.3:  # huh? what? who's there?
                    T.update(lid_l=0.15, lid_r=0.15, eye_h=82, look_x=0, look_y=-0.1, bob=-5,
                             mouth_w=12, mouth_h=12, glow=0.95)
                elif k < 1.3:
                    T.update(lid_l=0.5, lid_r=0.5, look_x=0.7 * math.sin((k - 0.3) * 5.5),
                             look_y=0.0, bob=0, mouth_w=12, mouth_h=6, glow=0.85)
                flags.update(zs=k > 1.3, blink=False)
            elif rx == "dizzy":
                w = 1 - _smooth((k - 2.2) / 0.6)
                T.update(dizzy=w, look_x=0.35 * math.sin(k * 5) * w, look_y=0.15 * math.cos(k * 5) * w,
                         bob=3 * math.sin(k * 7) * w, lid_l=0, lid_r=0, tilt=0, smile=0,
                         mouth_w=26, mouth_h=8, mouth_dx=0, mouth_curve=0, glow=1.0)
                flags.update(blink=False, zs=False)
            elif rx == "pet":
                T.update(smile=0.62, lid_l=0, lid_r=0, tilt=0, look_x=0.15 * math.sin(k * 3),
                         look_y=-0.1, bob=-2 + 1.5 * math.sin(k * 7), glow=1.0, blush=1.0,
                         mouth_curve=1.0, mouth_w=30, mouth_h=12, mouth_dx=0)
                flags.update(blink=False, hearts=True)
            elif rx == "dreamy":  # petted in its sleep: a sleepy smile
                T.update(blush=0.8, mouth_curve=1.0, mouth_w=22, mouth_h=9, mouth_dx=0)
                flags["hearts"] = True
        else:
            self.reaction = None
        return T, flags

    def _blink(self, t, allowed):
        if not allowed:
            self.next_blink = max(self.next_blink, t + 0.6)
            return 0.0
        if t >= self.next_blink:
            self.blink_start = t
            self.blink_twice = self.rng.random() < 0.2
            self.next_blink = t + self.rng.uniform(2.5, 6.0)
        k = t - self.blink_start
        dur = 0.17
        if k < dur:
            return 1 - abs(2 * k / dur - 1)
        if self.blink_twice and dur + 0.08 <= k < 2 * dur + 0.08:
            k -= dur + 0.08
            return 1 - abs(2 * k / dur - 1)
        return 0.0

    def _update_zs(self, t, on):
        if on and t >= self.next_z:
            self.zs.append((t, self.rng.uniform(-6, 6)))
            self.next_z = t + 1.5
        self.zs = [z for z in self.zs if t - z[0] < 3.2]
        return list(self.zs)

    def _update_hearts(self, t, on):
        if on and t >= self.next_heart:
            self.hearts.append((t, self.rng.uniform(-30, 30)))
            self.next_heart = t + (1.2 if self.reaction == "dreamy" else 0.55)
        self.hearts = [h for h in self.hearts if t - h[0] < 2.4]
        return list(self.hearts)

    # ------------------------------------------------------------ drawing
    def _font(self, px):
        px = max(6, int(px))
        if px not in self._fonts:
            f = None
            for name in ("arialbd.ttf", "arial.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"):
                try:
                    f = ImageFont.truetype(name, px)
                    break
                except OSError:
                    continue
            if f is None:
                try:
                    f = ImageFont.load_default(size=px)
                except TypeError:
                    f = ImageFont.load_default()
            self._fonts[px] = f
        return self._fonts[px]

    @staticmethod
    def frame_size(scale=1.0, round_frame=True):
        if round_frame:
            return round(ROUND_D * scale), round(ROUND_D * scale)
        return round(W * scale), round(H * scale)

    @staticmethod
    def eye_anchor(scale=1.0, round_frame=True):
        """(x, y) in window pixels of the spot between the eyes, and window pixels per face unit."""
        if round_frame:
            k = scale * ROUND_FIT
            D = round(ROUND_D * scale)
            fw, fh = round(W * k), round(H * k)
            left, top = (D - fw) // 2, round(D / 2 - fh * ROUND_CY / H)
            return left + W / 2 * k, top + EYE_Y * k, k
        return W / 2 * scale, EYE_Y * scale, scale

    def render(self, t=None, scale=1.0, round_frame=False, key=KEY):
        """One frame. With round_frame, a circle on a `key`-colored square (the key gets made
        see-through by the window, so only the circle shows on screen)."""
        if not round_frame:
            return self._render_face(t, scale)
        face = self._render_face(t, scale * ROUND_FIT)
        D = round(ROUND_D * scale)
        layer = Image.new("RGB", (D, D), BG)
        layer.paste(face, ((D - face.width) // 2, round(D / 2 - face.height * ROUND_CY / H)))
        # a faint ring tinted with the current mood color, like the bezel of a little screen
        c = self.cur
        ring = tuple(int(max(0, min(255, v * c["glow"] * 0.28))) for v in (c["r"], c["g"], c["b"]))
        w = max(2, round(3 * scale))
        ImageDraw.Draw(layer).ellipse((w // 2, w // 2, D - 1 - w // 2, D - 1 - w // 2), outline=ring, width=w)
        out = Image.new("RGB", (D, D), key)
        out.paste(layer, (0, 0), self._circle_mask(D))
        return out

    def _circle_mask(self, D):
        if getattr(self, "_mask", None) is None or self._mask.width != D:
            # hard edge on purpose: a see-through key color can't be blended with the desktop
            self._mask = Image.new("L", (D, D), 0)
            ImageDraw.Draw(self._mask).ellipse((0, 0, D - 1, D - 1), fill=255)
        return self._mask

    def _render_face(self, t=None, scale=1.0):
        t = time.monotonic() if t is None else t
        with self.lock:
            target, flags = self._targets(t)
            dt = 0.0 if self.last_t is None else min(0.1, max(0.0, t - self.last_t))
            self.last_t = t
            for k, v in target.items():
                speed = (flags["mouth_speed"] if k.startswith("mouth") else
                         4.0 if k in ("r", "g", "b", "glow", "blush") else
                         7.0 if k.startswith("look") else
                         18.0 if k == "squeeze" else 10.0)
                self.cur[k] += (v - self.cur[k]) * (1 - math.exp(-speed * dt))
            blink = self._blink(t, flags["blink"])
            p = dict(self.cur)
            zs = self._update_zs(t, flags["zs"])
            hearts = self._update_hearts(t, flags["hearts"])

        S = scale * 2  # draw at twice the size, then shrink: smooth edges
        img = Image.new("RGB", (round(W * S), round(H * S)), BG)
        d = ImageDraw.Draw(img)
        g = p["glow"]
        col = tuple(int(max(0, min(255, c * g))) for c in (p["r"], p["g"], p["b"]))
        line_w = max(2, int(5 * S))

        ox, oy = p["look_x"] * 22, p["look_y"] * 14 + p["bob"]
        for side, lid, sc in ((-1, p["lid_l"], p["scale_l"]), (1, p["lid_r"], p["scale_r"])):
            # eyes nearer the direction it looks get a touch bigger, like turning its head
            persp = 1 + 0.06 * side * p["look_x"]
            cx, cy = W / 2 + side * EYE_GAP + ox, EYE_Y + oy
            if p["dizzy"] > 0.5:      # @ @ spinning spirals, each eye the other way round
                self._spiral(d, S, col, cx, cy, p["eye_w"] * 0.5, side * t * 7, line_w)
            elif p["squeeze"] > 0.5:  # > <
                self._chevron(d, S, col, cx, cy, p["eye_w"], 36, side, line_w)
            else:
                self._eye(d, S, col, cx, cy,
                          p["eye_w"] * sc * persp, p["eye_h"] * sc * persp * (1 - 0.9 * blink),
                          lid, p["tilt"], p["smile"], side)

        if p["blush"] > 0.05:  # rosy cheeks
            pink = tuple(int(v * p["blush"] * g * 0.75) for v in (255, 110, 150))
            for side in (-1, 1):
                bx, by = W / 2 + side * (EYE_GAP + 16) + ox, EYE_Y + 44 + oy
                d.ellipse(((bx - 14) * S, (by - 6) * S, (bx + 14) * S, (by + 6) * S), fill=pink)

        mx, my = (W / 2 + p["mouth_dx"] + ox * 0.5) * S, (MOUTH_Y + p["mouth_dy"] + oy * 0.6) * S
        mw, mh = max(4, p["mouth_w"]) * S, max(4, p["mouth_h"]) * S
        if p["dizzy"] > 0.5:  # wobbly squiggle
            pts = [(mx + (i / 15 - 0.5) * mw * 1.3, my + math.sin(i / 15 * 3 * math.pi + t * 9) * 5 * S)
                   for i in range(16)]
            d.line(pts, fill=col, width=line_w, joint="curve")
        elif p["mouth_curve"] > 0.5:
            d.arc((mx - mw / 2, my - mh, mx + mw / 2, my + mh * 0.6), start=25, end=155,
                  fill=col, width=line_w)
        else:
            d.rounded_rectangle((mx - mw / 2, my - mh / 2, mx + mw / 2, my + mh / 2),
                                radius=min(mw, mh) / 2, fill=col)

        if p["dots"] > 0.05:  # thinking dots, lighting up one after another
            for i, (dx, dy, r) in enumerate(((236, 24, 4), (251, 15, 5.5), (268, 7, 7))):
                k = p["dots"] * (0.25 + 0.75 * max(0.0, math.sin(t * 4.0 - i * 0.9)))
                c = tuple(int(v * k) for v in col)
                d.ellipse(((dx - r) * S, (dy - r) * S, (dx + r) * S, (dy + r) * S), fill=c)

        for t0, jitter in zs:  # floating z's while asleep
            a = t - t0
            fade = min(1.0, a * 2.5) * max(0.0, 1 - a / 3.2)
            c = tuple(int(v * fade) for v in col)
            x = (222 + jitter + a * 12 + 4 * math.sin(a * 3)) * S
            y = (72 - a * 15) * S
            d.text((x, y), "z", fill=c, font=self._font((11 + a * 5) * S), anchor="mm")

        for t0, jitter in hearts:  # little hearts rising when it's petted
            a = t - t0
            fade = min(1.0, a * 3) * max(0.0, 1 - a / 2.4)
            c = tuple(int(v * fade * g) for v in (255, 105, 150))
            self._heart(d, S, c, W / 2 + jitter + 6 * math.sin(a * 4), 120 - a * 45, 5 + a * 2.5)

        return img.resize((round(W * scale), round(H * scale)), Image.LANCZOS)

    @staticmethod
    def _eye(d, S, col, cx, cy, w, h, lid, tilt, smile, side):
        cx, cy, w, h = cx * S, cy * S, w * S, max(h, 4.5) * S
        x0, y0, x1, y1 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
        d.rounded_rectangle((x0, y0, x1, y1), radius=min(w, h) * 0.42, fill=col)
        if lid > 0.01:
            # eyelid: a black shape over the top. tilt > 0 droops the outer corner (tired),
            # tilt < 0 drops the inner corner (skeptical / cross)
            drop, lean = lid * h, tilt * h * 0.22
            y_out, y_in = y0 + drop + lean, y0 + drop - lean
            yl, yr = (y_out, y_in) if side < 0 else (y_in, y_out)
            pad = 4 * S
            d.polygon([(x0 - pad, y0 - h), (x1 + pad, y0 - h), (x1 + pad, yr), (x0 - pad, yl)], fill=BG)
        if smile > 0.01:
            # a black oval rising from below turns the eye into a happy crescent
            top = y1 - smile * h * 0.8
            d.ellipse((x0 - w * 0.35, top, x1 + w * 0.35, top + h * 1.6), fill=BG)

    @staticmethod
    def _spiral(d, S, col, cx, cy, r, rot, width):
        pts = []
        for i in range(70):
            a = i / 69 * 4.5 * math.pi
            rr = r * (0.08 + 0.92 * i / 69)
            pts.append(((cx + rr * math.cos(a + rot)) * S, (cy + rr * math.sin(a + rot)) * S))
        d.line(pts, fill=col, width=width, joint="curve")

    @staticmethod
    def _chevron(d, S, col, cx, cy, w, h, side, width):
        # left eye ">" and right eye "<": both point in toward the nose
        x_open, x_tip = cx + side * w * 0.35, cx - side * w * 0.35
        d.line([(x_open * S, (cy - h / 2) * S), (x_tip * S, cy * S), (x_open * S, (cy + h / 2) * S)],
               fill=col, width=width, joint="curve")

    @staticmethod
    def _heart(d, S, col, cx, cy, r):
        d.ellipse(((cx - 2 * r) * S, (cy - r) * S, cx * S, (cy + r) * S), fill=col)
        d.ellipse((cx * S, (cy - r) * S, (cx + 2 * r) * S, (cy + r) * S), fill=col)
        d.polygon([((cx - 1.95 * r) * S, (cy + 0.3 * r) * S), ((cx + 1.95 * r) * S, (cy + 0.3 * r) * S),
                   (cx * S, (cy + 2.4 * r) * S)], fill=col)

def _reversals(trail, axis, min_swing=40):
    """How many times a dragged window changed direction along one axis (a shake)."""
    count, direction, ext = 0, 0, trail[0][axis]
    for p in trail[1:]:
        v = p[axis]
        if direction == 0:
            if abs(v - ext) > min_swing:
                direction, ext = (1 if v > ext else -1), v
        elif direction == 1:
            if v > ext:
                ext = v
            elif ext - v > min_swing:
                direction, ext, count = -1, v, count + 1
        else:
            if v < ext:
                ext = v
            elif v - ext > min_swing:
                direction, ext, count = 1, v, count + 1
    return count


class SpeechBubble:
    """What the assistant is saying, typed out in a speech bubble next to the face in step with
    its voice: for when you can't hear it. Each new reply replaces the last one. It goes away by
    itself BUBBLE_HOLD seconds after the voice stops, whatever the reply's length; hover over it
    to keep it, click it to close it. A long reply shows its newest part.

    While you talk it shows your words instead (heard), one by one and with an amber edge, so you
    can see what's being understood. Then it shows "Working on it" until the reply's first words, or
    "Thinking" if the model thinks before it answers.

    With the face hidden it sits at the bottom right of the screen, just above the taskbar.

    It never takes the keyboard focus from the app you're typing in. It lives entirely in the
    face's tkinter thread; Face.bubble_*() are the thread-safe way in."""

    def __init__(self, root, face_box, screen_area, dpi=1.0, name="Assistant", on_error=print):
        import tkinter as tk
        import tkinter.font as tkfont
        self.root, self.face_box, self.screen_area = root, face_box, screen_area
        self.on_error = on_error
        self.k = max(1.0, dpi)
        self.visible = self.hover = self.below = False
        self.finished = self.stopped = self.dismissed = False
        self.done_text, self.cur, self.last = "", None, ""   # cur: (sentence, start, seconds)
        # what the bubble shows before a reply: your words "live" while you talk, then "final", then
        # "waiting" for the reply. None: a reply (or nothing).
        self.words = None
        self.wait_next = False        # show that it's working on it after your final words
        self.wait_job = None
        self.wait_label = WORKING     # what it shows then
        self.room = None              # the bubble keeps the width of this text (see _show)
        self.reveal = WordByWord(root, self._draw_heard)
        self.edge, self.fg = BUBBLE_EDGE, BUBBLE_TEXT
        self.tick_job = self.hide_job = None
        self.hwnd = None
        self.win = win = tk.Toplevel(root)
        win.title(f"{name} speech bubble")  # starts with the name: the quick bar's grab skips it
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        key_hex = "#%02x%02x%02x" % KEY
        try:  # Windows: the key color is see-through, so only the bubble's shape shows
            win.attributes("-transparentcolor", key_hex)
            self.bg = key_hex
        except tk.TclError:
            self.bg = "#%02x%02x%02x" % BG
        win.configure(bg=self.bg)
        self.font = tkfont.Font(root=root, family="Segoe UI", size=11)
        self.canvas = tk.Canvas(win, bg=self.bg, bd=0, highlightthickness=0, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", lambda _e: self.close())
        self.canvas.bind("<Enter>", lambda _e: setattr(self, "hover", True))
        self.canvas.bind("<Leave>", lambda _e: setattr(self, "hover", False))
        if os.name == "nt":
            # Shown and hidden by hand with "show, don't activate", so it never takes the focus
            # from what you're typing in. It's mapped once, off-screen, to get its window handle.
            win.geometry("1x1+-32000+-32000")
            win.update_idletasks()
            try:
                import ctypes
                u32 = ctypes.windll.user32
                self.hwnd = int(win.wm_frame(), 16)
                h = ctypes.c_void_p(self.hwnd)
                style = u32.GetWindowLongW(h, -20)                    # GWL_EXSTYLE
                u32.SetWindowLongW(h, -20, style | 0x08000000 | 0x80)  # NOACTIVATE | TOOLWINDOW
                u32.ShowWindow(h, 0)                                    # SW_HIDE
            except Exception:
                self.hwnd = None
        if self.hwnd is None:
            win.withdraw()

    # ------------------------------------------------------------ called from the face's tick
    def begin(self):
        """A new reply is starting: the old bubble goes away. (Your words and "Working on it" stay
        until the reply's first words.)"""
        if self.words is not None:
            return
        self._reset()

    def _reset(self):
        self._cancel_jobs()
        self.words = None
        self.done_text, self.cur, self.last = "", None, ""
        self.finished = self.stopped = self.dismissed = False
        self.hide(force=True)

    def heard(self, text, final=False):
        """What you're saying, as understood so far ("": nothing yet)."""
        if self.words != "live" or not text:  # a new recording
            self._cancel_jobs()
            self.reveal.start()
            self.dismissed = False
        self.done_text, self.cur, self.room = "", None, None
        self.words = "final" if final else "live"
        self.edge, self.fg = HEARD_EDGE, HEARD_LIVE
        if not text:
            self.last = "Listening\u2026"
            self._show(self.last)
        elif final:
            self.wait_next, self.wait_label = True, WORKING
            self.reveal.set(text, HEARD_FINAL_SECONDS, then=self._heard_all)
        else:
            self.reveal.set(text.rstrip(".\u2026 "), LIVE_SECONDS)

    def _draw_heard(self, text):
        self.last = f"You: {text}"
        self._show(self.last)

    def _heard_all(self):
        """Your final words are all there: a moment to read them, then it's working on it."""
        self.fg = BUBBLE_TEXT
        self._show(self.last)
        self.wait_job = self.root.after(int(HEARD_HOLD * 1000), self._wait)

    def thinking(self):
        """The model thinks before it answers this one: say so while you wait."""
        self.wait_label = THINKING

    def _wait(self, dots=1):
        self.wait_job = None
        if not self.wait_next:  # it's done already, without a reply
            self.unheard()
            return
        self.words = "waiting"
        self.edge, self.fg = BUBBLE_EDGE, HEARD_LIVE
        self.last, self.room = self.wait_label + "." * dots, self.wait_label + "..."
        self._show(self.last)
        self.wait_job = self.root.after(400, lambda: self._wait(dots % 3 + 1))

    def settled(self):
        """What you said has been dealt with. If there was no reply, "Working on it" goes away (your
        final words still get their moment)."""
        self.wait_next = False
        if self.words == "waiting":
            self.unheard()

    def unheard(self):
        """Nothing usable was said, or nothing came of it: the bubble goes away."""
        if self.words is not None:
            self._cancel_jobs()
            self.words, self.last = None, ""
            self.hide(force=True)

    def say(self, text, seconds):
        """A sentence starts playing now and lasts `seconds`: type it out over that time."""
        text = " ".join(str(text).split())
        if not text:
            return
        if self.words == "live":
            return  # you're talking: your words have the bubble
        if self.words is not None:  # the reply's first words take over from "Working on it"
            self._cancel_jobs()
            self.words, self.done_text, self.cur, self.last = None, "", None, ""
            self.finished = self.stopped = self.dismissed = False
        if self.cur is not None:  # the previous sentence has finished playing: show all of it
            self.done_text = f"{self.done_text} {self.cur[0]}".strip()
        self.cur = (text, time.monotonic(), max(0.3, float(seconds) * 0.95))
        if self.hide_job is not None:
            self.root.after_cancel(self.hide_job)
            self.hide_job = None
        if self.tick_job is None:
            self._tick()

    def done(self, stopped=False):
        """The voice is finished (stopped: it was cut off, so the rest is never shown)."""
        if self.words is not None:
            self.settled()  # there was nothing to say (if you're talking again, your words stay)
            return
        self.finished, self.stopped = True, stopped
        if stopped and self.cur is not None:
            text, t0, dur = self.cur
            self.cur = None
            said = f"{self.done_text} {text[:self._chars(text, t0, dur)].rstrip()}".strip()
            self.done_text = said + "\u2026" if said else ""
        if self.tick_job is None:
            self._tick()

    def close(self):
        """Clicked (or the quick bar opened): gone for the rest of this reply."""
        self.dismissed = True
        self.hide(force=True)

    def refresh(self):
        """The face moved: move the bubble with it."""
        if self.visible and self.last:
            self._show(self.last)

    def exclude_from_capture(self, on):
        """Leave the bubble out of screenshots too (see Face's hide_from_capture)."""
        if self.hwnd:
            try:
                import ctypes
                ok = ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(self.hwnd), 0x11 if on else 0)
            except Exception:
                ok = False
            if on and not ok:
                self.on_error("[face] Windows can't leave the speech bubble out of screenshots; it's "
                              "closed whenever you start talking instead")

    def hide(self, force=False):
        if self.hide_job is not None:
            self.root.after_cancel(self.hide_job)
            self.hide_job = None
        if not self.visible:
            return
        if self.hover and not force:  # you're reading it: wait until the pointer leaves
            self.hide_job = self.root.after(800, self.hide)
            return
        self.visible = self.hover = False
        if self.hwnd:
            import ctypes
            ctypes.windll.user32.ShowWindow(ctypes.c_void_p(self.hwnd), 0)  # SW_HIDE
        else:
            self.win.withdraw()

    # ------------------------------------------------------------ inside
    @staticmethod
    def _chars(text, t0, dur):
        return int(len(text) * min(1.0, (time.monotonic() - t0) / dur))

    def _cancel_jobs(self):
        for job in (self.tick_job, self.hide_job, self.wait_job):
            if job is not None:
                self.root.after_cancel(job)
        self.tick_job = self.hide_job = self.wait_job = None
        self.reveal.stop()

    def _tick(self):
        self.tick_job = None
        shown = self.done_text
        if self.cur is not None:
            text, t0, dur = self.cur
            n = self._chars(text, t0, dur)
            if n >= len(text):
                self.done_text = f"{self.done_text} {text}".strip()
                self.cur = None
                shown = self.done_text
            else:
                shown = f"{self.done_text} {text[:n]}".strip()
        if shown and shown != self.last:
            self.last = shown
            self.edge, self.fg, self.room = BUBBLE_EDGE, BUBBLE_TEXT, None
            self._show(shown)
        elif not shown and self.finished:
            self.last = ""
        if self.cur is not None:
            self.tick_job = self.root.after(40, self._tick)
        elif self.finished:
            self._hide_later()

    def _hide_later(self):
        if self.hide_job is not None or not self.visible:
            return
        if not self.last:
            self.hide(force=True)
            return
        self.hide_job = self.root.after(int(BUBBLE_HOLD * 1000), self.hide)

    def _measure(self, text):
        tid = self.canvas.create_text(0, 0, text=text, anchor="nw", font=self.font,
                                      width=int(BUBBLE_TEXT_W * self.k))
        x0, y0, x1, y1 = self.canvas.bbox(tid)
        self.canvas.delete(tid)
        return x1 - x0, y1 - y0

    def _show(self, text):
        if self.dismissed or not text:
            return
        if len(text) > BUBBLE_MAX_CHARS:  # a long reply: its newest part, from a word boundary
            tail = text[-BUBBLE_MAX_CHARS:]
            cut = tail.find(" ")
            text = "\u2026" + (tail[cut + 1:] if 0 <= cut < 30 else tail)
        k = self.k
        pad, t, r = round(12 * k), round(12 * k), round(14 * k)
        tw, th = self._measure(self.room or text)
        bw, bh = max(tw + 2 * pad, 2 * r + 3 * t), th + 2 * pad
        box = self.face_box()
        if box is None:  # the face is hidden: bottom right, just above the taskbar, without a tail
            W, H, m = bw + 4, bh + 4, round(BUBBLE_MARGIN * k)
            _left, _top, right, bottom = work_area(self.root)
            self._draw(text, W, H, bw, bh, pad, t, r, None, False)
            self._put(W, H, right - W - m, bottom - H - m)
            return
        W, H = bw + 4, bh + t + 4
        fx, fy, fw, fh = box
        sx, sy, sw, sh = self.screen_area()
        mid = fx + fw / 2
        # up and to the left of the face, with its tail pointing down at it
        x = int(max(sx, min(mid + 40 * k - W, sx + sw - W)))
        gap = round(2 * k)
        below = fy - H - gap < sy  # no room above the face: underneath it instead
        y = int(fy + fh + gap if below else fy - H - gap)
        tail_x = max(r + t, min(mid - x, bw - r - t))
        self._draw(text, W, H, bw, bh, pad, t, r, tail_x, below)
        self._put(W, H, x, y)

    def _put(self, W, H, x, y):
        self.win.geometry(f"{W}x{H}+{x}+{y}")
        if not self.visible:
            self.visible = True
            if self.hwnd:
                import ctypes
                ctypes.windll.user32.ShowWindow(ctypes.c_void_p(self.hwnd), 4)  # SW_SHOWNOACTIVATE
            else:
                self.win.deiconify()
                self.win.lift()

    def _draw(self, text, W, H, bw, bh, pad, t, r, tail_x, below):
        c = self.canvas
        c.delete("all")
        c.config(width=W, height=H)
        lw = max(1, round(1.5 * self.k))
        x0, y0 = 2, 2 + (t if below else 0)
        x1, y1 = x0 + bw, y0 + bh
        if tail_x is None:
            c.create_polygon(self._rounded(x0, y0, x1, y1, r), smooth=True, fill=BUBBLE_FILL,
                             outline=self.edge, width=lw)
            self._write(text, x0 + pad, y0 + pad)
            return
        tx = x0 + tail_x
        if below:
            base = y0
            tail = [tx - t * 0.6, base + lw, tx - t * 0.1, base - t + lw, tx + t * 0.6, base + lw]
        else:
            base = y1
            tail = [tx - t * 0.6, base - lw, tx + t * 0.1, base + t - lw, tx + t * 0.6, base - lw]
        # the tail, the bubble over it, then a patch hiding the bubble's edge where they join
        c.create_polygon(tail, fill=BUBBLE_FILL, outline=self.edge, width=lw)
        c.create_polygon(self._rounded(x0, y0, x1, y1, r), smooth=True, fill=BUBBLE_FILL,
                         outline=self.edge, width=lw)
        c.create_line(tail[0] + lw, base, tail[4] - lw, base, fill=BUBBLE_FILL, width=lw + 2)
        self._write(text, x0 + pad, y0 + pad)

    def _write(self, text, x, y):
        self.canvas.create_text(x, y, text=text, anchor="nw", font=self.font, fill=self.fg,
                                width=int(BUBBLE_TEXT_W * self.k))

    @staticmethod
    def _rounded(x0, y0, x1, y1, r):
        return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
                x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]


class Face:
    """The window. Every method is safe to call from any thread."""

    def __init__(self, scale=1.0, on_error=print, round_frame=True,
                 on_ask=None, on_bar_quiet=None, on_bar_cancel=None, camera_index=0,
                 settings_path=SETTINGS_FILE, on_bar_mic=None, on_bar_open=None, name="Assistant",
                 ask_key_label="Ctrl+Alt+Space", hide_from_capture=False, on_visible=None,
                 on_bar_reads=None, bar_reads=True, on_bar_room=None, on_bar_new=None, on_bar_talk=None,
                 on_bar_voice=None, on_bar_email=None, on_bar_skills=None):
        self.model = FaceModel()
        self.on_error = on_error
        self.name = name                    # the assistant's name: window titles and menu labels
        self.ask_key_label = ask_key_label  # shown next to "Ask <name>" in the menu
        # size, frame, keep-on-top and position from last time win over the arguments
        # (settings_path=None: remember nothing)
        self.settings_path = str(settings_path) if settings_path else None
        self.saved = self._load_settings()
        self.scale = self._number(self.saved.get("scale"), scale, 0.3, 3.0)
        self.round_frame = bool(self.saved.get("round_frame", round_frame))
        self.on_top = bool(self.saved.get("on_top", True))
        self.sounds_on = bool(self.saved.get("sounds", True))
        self.model.antics = bool(self.saved.get("antics", True))
        sounds_dir = os.path.join(os.path.dirname(self.settings_path), "sounds") \
            if self.settings_path else None
        self.sounds = SoundBox(sounds_dir, self._number(self.saved.get("volume"), SOUND_VOLUME, 0, 1),
                               on_error=on_error)
        self.cmds = queue.Queue()
        self.visible = bool(self.saved.get("visible", False))  # hidden until you ask for it
        self.on_visible = on_visible        # called after the face was shown or hidden
        # the quick bar (only when the assistant passes on_ask): see quickbar.py
        self.on_ask, self.on_bar_quiet, self.on_bar_cancel = on_ask, on_bar_quiet, on_bar_cancel
        self.on_bar_reads, self.bar_reads = on_bar_reads, bar_reads  # in its plus menu: read answers aloud?
        self.on_bar_new = on_bar_new        # its New button
        self.on_bar_talk = on_bar_talk      # its list of conversations: (action, id, value). None: there's no list
        self.on_bar_voice = on_bar_voice    # the bar shows your last spoken question and its answer
        self.on_bar_email = on_bar_email    # a link to an email was clicked
        self.on_bar_skills = on_bar_skills  # gives the skills for its plus menu: [(name, what it does)]
        self.on_bar_room = on_bar_room      # the bar asks how much of the context window is left
        self.on_bar_open = on_bar_open      # called each time the bar opens
        self.mic_rms = 0.0                  # how loud the microphone is, for the bar's sound wave
        self.on_bar_mic = on_bar_mic        # the bar's mic icon: on_bar_mic(True), (False), or (False, True) to drop it
        self.bar_open = threading.Event()   # set while the quick bar is showing
        self.bar_ready = threading.Event()  # set once there is one
        self.bar_capture_hidden = False     # Windows leaves the quick bar out of screenshots
        self.camera_index = camera_index    # the webcam the quick bar uses (--camera)
        # screenshots: leave the face out of them (see the module docstring)
        self.hide_from_capture = hide_from_capture
        self.capture_hidden = False         # True once Windows really leaves it out of captures
        self.hwnd = None                    # the window's handle (Windows), once it's open
        self.box = None                     # (x, y, w, h, screen_w, screen_h) while it's showing
        threading.Thread(target=self._run, daemon=True).start()

    # remembered settings
    def _load_settings(self):
        if not self.settings_path:
            return {}
        try:
            with open(self.settings_path, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            self.on_error(f"[face] ignoring the saved face settings ({e})")
            return {}

    def _save_settings(self, data):
        if not self.settings_path:
            return
        try:
            os.makedirs(os.path.dirname(self.settings_path) or ".", exist_ok=True)
            tmp = self.settings_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=1)
            os.replace(tmp, self.settings_path)  # all at once: a crash can't leave half a file
        except OSError as e:
            self.on_error(f"[face] couldn't save the face settings: {e}")

    @staticmethod
    def _number(value, default, lo, hi):
        try:
            v = float(value)
        except (TypeError, ValueError):
            return default
        return min(hi, max(lo, v)) if math.isfinite(v) else default

    # passthroughs
    def set_state(self, state):
        self.model.set_state(state)

    def react(self, name):
        self.model.react(name)

    def feed_audio(self, audio, rate=22050):
        self.model.feed_audio(audio, rate)

    def mic_level(self, rms):
        self.model.mic_level(rms)
        self.mic_rms = rms

    def show(self):
        self.cmds.put("show")

    def hide(self):
        self.cmds.put("hide")

    def toggle(self):
        self.cmds.put("toggle")

    def close(self):
        self.cmds.put("close")

    def choose_folder(self, title, start, done):
        """Shows the window to pick a folder in, and calls done(path). False if the face's window isn't there."""
        if not self.bar_ready.is_set():
            return False
        self.cmds.put(("folder", title, start, done))
        return True

    # the quick bar: all of these are safe from any thread
    def open_bar(self, text=None, source=None):
        """Open the bar; with text (a selection), start over with that text to work on."""
        self.cmds.put(("bar", "open", (text, source)))

    def toggle_bar(self):
        """Open or close the bar, like clicking the face."""
        self.cmds.put(("bar", "toggle", ()))

    def bar_open_for_voice(self):
        """You've started talking: open the bar without taking the keyboard, and show your words."""
        self.cmds.put(("bar", "open_for_voice", ()))

    def bar_conversations(self, state, exchanges=None):
        """The list of conversations, and the one that's selected (see QuickBar.conversations)."""
        self.cmds.put(("bar", "conversations", (state, exchanges)))

    def bar_said(self, text):
        """The answer to "new conversation" and the like, which isn't part of a conversation."""
        self.cmds.put(("bar", "said", (text,)))

    def bar_stream(self, fragment):
        self.cmds.put(("bar", "stream", (fragment,)))

    def bar_status(self, text):
        self.cmds.put(("bar", "status", (text,)))

    def bar_done(self, stopped=False):
        self.cmds.put(("bar", "done", (stopped,)))

    def bar_error(self, message):
        self.cmds.put(("bar", "error", (message,)))

    def bar_warn(self, message):
        self.cmds.put(("bar", "warn", (message,)))

    def bar_spoken(self, text):
        """Something you said with the bar open: it's sent (or put in the text box, if that's showing)."""
        self.cmds.put(("bar", "spoken", (text,)))

    def bar_voice(self, question, answer):
        """Your last spoken question and the answer to it: they're in the bar when you open it."""
        self.cmds.put(("bar", "voice", (question, answer)))

    def bar_listening(self, on=True):
        """Right Ctrl is held with the bar open (on), or that recording was dropped (off)."""
        self.cmds.put(("bar", "listening", (on,)))

    def bar_partial(self, text):
        """What you've said so far, shown in the bar while you're still talking."""
        self.cmds.put(("bar", "partial", (text,)))

    def show_page(self):
        """Open the page about the conversation (page.py)."""
        self.cmds.put(("bar", "show_page", ()))

    def bar_speaking(self, on):
        """Reading aloud started or stopped (the bar says how to stop it)."""
        self.cmds.put(("bar", "speaking", (on,)))

    def bar_check_room(self):
        """How much of the context window is left may have changed: the bar asks for it (on_bar_room)."""
        self.cmds.put(("bar", "check_room", ()))

    def bar_room(self, left, room, tight=False):
        """The answer to that (see QuickBar.show_room)."""
        self.cmds.put(("bar", "show_room", (left, room, tight)))

    def bar_suggest(self, prompts):
        """What you could ask next: shown under the newest answer, and a click sends one."""
        self.cmds.put(("bar", "suggest", (prompts,)))

    def set_capture_hidden(self, on):
        """Leave the face out of screenshots (on), or let it be captured again (off)."""
        self.cmds.put(("capture", on))

    # the speech bubble (what the assistant says, typed out as it speaks): safe from any thread
    def bubble_begin(self):
        """A new spoken reply is starting: the old bubble goes away."""
        self.cmds.put(("bubble", "begin", ()))

    def bubble_say(self, text, seconds):
        """A sentence starts playing now and lasts `seconds`: it's typed out over that time."""
        self.cmds.put(("bubble", "say", (text, seconds)))

    def bubble_done(self, stopped=False):
        """The reply is over (stopped: cut off). The bubble goes away a few seconds later."""
        self.cmds.put(("bubble", "done", (stopped,)))

    def bubble_heard(self, text, final=False):
        """What you're saying, as understood so far. final: you're done, this is what it heard."""
        self.cmds.put(("bubble", "heard", (text, final)))

    def bubble_thinking(self):
        """The model thinks before it answers this one: show "Thinking" instead of "Working on it"."""
        self.cmds.put(("bubble", "thinking", ()))

    def bubble_unheard(self):
        """Nothing usable was said: take your words out of the bubble again."""
        self.cmds.put(("bubble", "unheard", ()))

    def bubble_settled(self):
        """What you said has been dealt with: stop showing "Working on it" if there was no reply."""
        self.cmds.put(("bubble", "settled", ()))

    def bubble_hide(self):
        self.cmds.put(("bubble", "close", ()))

    def copy_text(self, text):
        """Put text on the clipboard (for systems where the assistant can't do it itself)."""
        self.cmds.put(("clip", text))

    # tkinter lives entirely in this thread
    def _run(self):
        try:
            import tkinter as tk
            from PIL import ImageTk
        except ImportError as e:
            self.on_error(f"[face] can't open the face window ({e}). On Windows, tkinter comes "
                          "with the python.org installer ('tcl/tk and IDLE' option).")
            return
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp on high-DPI screens
        except Exception:
            pass

        root = tk.Tk()
        root.title(self.name)
        root.overrideredirect(True)            # no title bar: just the face
        root.attributes("-topmost", self.on_top)
        key_hex = "#%02x%02x%02x" % KEY
        try:  # Windows: the key color becomes see-through, which is what makes the frame round
            root.attributes("-transparentcolor", key_hex)
            key = KEY
        except tk.TclError:  # no see-through support here: corners just stay black
            key = BG
        bg_hex = "#%02x%02x%02x" % key
        root.configure(bg=bg_hex)
        dpi = root.winfo_fpixels("1i") / 96.0
        dpi_k = max(1.0, dpi)
        state = {"scale": self.scale * dpi_k, "photo": None, "drag": (0, 0), "pos": (0, 0)}
        on_top = tk.BooleanVar(value=self.on_top)
        round_var = tk.BooleanVar(value=self.round_frame)
        sounds_var = tk.BooleanVar(value=self.sounds_on)
        antics_var = tk.BooleanVar(value=self.model.antics)
        label = tk.Label(root, bg=bg_hex, bd=0, highlightthickness=0, cursor="fleur")
        label.pack()

        def remember():
            """Save size, frame, keep-on-top, position, sounds and antics for next time."""
            x, y = state["pos"]
            data = {"scale": round(state["scale"] / dpi_k, 3), "round_frame": round_var.get(),
                    "on_top": on_top.get(), "x": x, "y": y, "sounds": sounds_var.get(),
                    "antics": antics_var.get(), "visible": self.visible}
            if "volume" in self.saved:
                data["volume"] = self.saved["volume"]
            self._save_settings(data)

        def screen_area():
            """(left, top, width, height) of all monitors together."""
            try:
                import ctypes
                m = ctypes.windll.user32.GetSystemMetrics
                area = m(76), m(77), m(78), m(79)  # the virtual screen
                if area[2] > 0 and area[3] > 0:
                    return area
            except Exception:
                pass
            return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()

        def place(first=False):
            w, h = FaceModel.frame_size(state["scale"], round_var.get())
            if first:
                x = root.winfo_screenwidth() - w - 24
                y = root.winfo_screenheight() - h - int(72 * dpi)
                px, py = self.saved.get("x"), self.saved.get("y")
                sx, sy, sw, sh = screen_area()
                if isinstance(px, int) and isinstance(py, int) and \
                        sx - w // 2 <= px <= sx + sw - w // 2 and sy <= py <= sy + sh - h // 2:
                    x, y = px, py  # where you left it, as long as that's still on a screen
                state["pos"] = (x, y)
                root.geometry(f"{w}x{h}+{x}+{y}")
            else:
                root.geometry(f"{w}x{h}")
            state["photo"] = ImageTk.PhotoImage("RGB", (w, h))
            label.configure(image=state["photo"])

        def resize(factor):
            state["scale"] = min(3.0, max(0.5, state["scale"] * factor))
            place()
            remember()

        def toggle_round():
            place()
            remember()

        def toggle_top():
            root.attributes("-topmost", on_top.get())
            remember()

        def toggle_sounds():
            if not sounds_var.get():
                self.sounds.stop()
            remember()

        def toggle_antics():
            self.model.antics = antics_var.get()
            remember()

        def start_drag(e):
            state["drag"] = (e.x, e.y)
            state["press"], state["moved"] = (e.x_root, e.y_root), False
            state["held"], state["trail"] = True, []

        def drag(e):
            px, py = state["press"]
            if abs(e.x_root - px) + abs(e.y_root - py) > 4:
                state["moved"] = True
            dx, dy = state["drag"]
            x, y = root.winfo_x() + e.x - dx, root.winfo_y() + e.y - dy
            state["pos"] = (x, y)
            root.geometry(f"+{x}+{y}")
            # shaking it back and forth makes it dizzy
            now = time.monotonic()
            trail = state["trail"]
            trail.append((now, x, y))
            trail[:] = [p for p in trail if now - p[0] < 0.9]
            if len(trail) > 4 and max(_reversals(trail, 1), _reversals(trail, 2)) >= 3:
                self.model.shake()
                trail.clear()

        camera = None  # the webcam the quick bar can use
        if self.on_ask is not None:
            try:
                from quickbar import Camera
                camera = Camera(self.camera_index)
            except Exception as e:
                self.on_error(f"[face] camera unavailable: {e}")

        bar = None
        if self.on_ask is not None:
            try:
                from quickbar import QuickBar
                # the bar's size (if you resize it) is kept next to face.json
                size_file = os.path.join(os.path.dirname(self.settings_path), "quickbar.json") \
                    if self.settings_path else None
                bar = QuickBar(root, root, on_submit=self.on_ask, on_cancel=self.on_bar_cancel,
                               on_quiet=self.on_bar_quiet, open_flag=self.bar_open,
                               on_reads=self.on_bar_reads, reads=self.bar_reads,
                               on_mic=self.on_bar_mic, on_open=self.on_bar_open, camera=camera, name=self.name,
                               on_new=self.on_bar_new, on_talk=self.on_bar_talk,
                               on_room=self.on_bar_room, on_voice=self.on_bar_voice, on_email=self.on_bar_email, skills=self.on_bar_skills,
                               settings_path=size_file, mic_level=lambda: self.mic_rms)
            except Exception as e:
                self.on_error(f"[face] quick bar unavailable: {e}")
            else:
                self.bar_ready.set()

        def release(_e):
            state["held"] = False
            if not state.get("moved"):
                if bar is not None:
                    bar.toggle()    # a click, not a drag: open or close the quick bar
            else:
                remember()          # the face moved: keep the new spot for next time
                if bar is not None and bar.shown:
                    bar.place()     # and the bar follows
                if bubble is not None:
                    bubble.refresh()  # and the speech bubble

        menu = tk.Menu(root, tearoff=0)
        if bar is not None:
            hotkey = f" ({self.ask_key_label})" if self.ask_key_label else ""
            menu.add_command(label=f"Ask {self.name}\u2026{hotkey}", command=lambda: bar.open())
            menu.add_separator()
        silly = tk.Menu(menu, tearoff=0)
        for text, name in (("Yawn", "yawn"), ("Sneeze", "sneeze"), ("Hiccups", "hiccups"),
                           ("Get dizzy (or shake the face)", "dizzy"), ("Snort", "snort")):
            silly.add_command(label=text, command=lambda n=name: self.model.trigger(n))
        menu.add_cascade(label="Do something silly", menu=silly)
        menu.add_checkbutton(label="Sounds", variable=sounds_var, command=toggle_sounds)
        menu.add_checkbutton(label="Random antics", variable=antics_var, command=toggle_antics)
        menu.add_separator()
        menu.add_command(label="Bigger", command=lambda: resize(1.2))
        menu.add_command(label="Smaller", command=lambda: resize(1 / 1.2))
        menu.add_checkbutton(label="Round frame", variable=round_var, command=toggle_round)
        menu.add_checkbutton(label="Keep on top", variable=on_top, command=toggle_top)
        menu.add_separator()
        menu.add_command(label="Hide face (show it again from the tray)", command=self.hide)

        label.bind("<ButtonPress-1>", start_drag)
        label.bind("<B1-Motion>", drag)
        label.bind("<ButtonRelease-1>", release)
        label.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        place(first=True)

        def face_box():
            """(x, y, width, height) of the face on screen, for placing the speech bubble (None:
            it's hidden)."""
            if not self.visible:
                return None
            return root.winfo_rootx(), root.winfo_rooty(), *FaceModel.frame_size(state["scale"], round_var.get())

        bubble = None
        try:
            bubble = SpeechBubble(root, face_box, screen_area, dpi, name=self.name, on_error=self.on_error)
        except Exception as e:
            self.on_error(f"[face] speech bubble unavailable: {e}")

        def hide_from_capture(on):
            """Ask Windows to leave the face out of screen captures (WDA_EXCLUDEFROMCAPTURE,
            Windows 10 2004+), or to capture it again. Sets capture_hidden to what really happened."""
            self.hide_from_capture = on
            ok = False
            if os.name == "nt" and self.hwnd:
                try:
                    import ctypes
                    flag = 0x11 if on else 0x0  # WDA_EXCLUDEFROMCAPTURE / WDA_NONE
                    ok = bool(ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(self.hwnd), flag))
                except Exception:
                    ok = False
                if on and not ok:
                    self.on_error("[face] Windows can't leave the face out of screenshots here, so it's "
                                  "blacked out of them instead")
            self.capture_hidden = on and ok
            if bubble is not None:
                bubble.exclude_from_capture(on)
            if bar is not None:
                bar.exclude_from_capture(on)

        if not self.visible:  # mapped once, off-screen, to get its window handle
            root.geometry("+-32000+-32000")
        root.update_idletasks()
        try:
            self.hwnd = int(root.wm_frame(), 16)
        except (ValueError, tk.TclError):
            self.hwnd = None
        if self.hide_from_capture:
            hide_from_capture(True)
        if not self.visible:
            root.withdraw()
            root.geometry("+%d+%d" % state["pos"])

        def track_pointer():
            """Tell the face where the mouse is (it follows it, and you can pet it)."""
            try:
                px, py = root.winfo_pointerxy()
                rnd = round_var.get()
                ax, ay, k = FaceModel.eye_anchor(state["scale"], rnd)
                w, h = FaceModel.frame_size(state["scale"], rnd)
                rx, ry = px - root.winfo_rootx(), py - root.winfo_rooty()
                inside = 0 <= rx < w and 0 <= ry < h and not state.get("held")
                if inside and rnd:
                    inside = (rx - w / 2) ** 2 + (ry - h / 2) ** 2 <= (w / 2) ** 2
                self.model.pointer((rx - ax) / k, (ry - ay) / k, inside)
            except Exception:
                pass

        def choose_folder(title, start, done):
            from desktop import folder_dialog
            try:
                done(folder_dialog(root, title, start))
            except Exception as e:
                self.on_error(f"[folder] {e}")

        def update():
            """Carries out what was asked of the window, and draws the next picture. False once it's closed."""
            while True:
                try:
                    cmd = self.cmds.get_nowait()
                except queue.Empty:
                    break
                if isinstance(cmd, tuple) and cmd[0] == "capture":
                    hide_from_capture(cmd[1])
                    continue
                if isinstance(cmd, tuple) and cmd[0] == "folder":
                    root.after(1, choose_folder, *cmd[1:])  # (not from here: the face goes on moving behind the dialog)
                    continue
                if isinstance(cmd, tuple) and cmd[0] == "clip":
                    try:
                        root.clipboard_clear()
                        root.clipboard_append(cmd[1])
                    except tk.TclError as e:
                        self.on_error(f"[face] couldn't copy to the clipboard: {e}")
                    continue
                if isinstance(cmd, tuple):  # ("bar" or "bubble", method, args)
                    target = {"bar": bar, "bubble": bubble}.get(cmd[0])
                    if target is not None:
                        try:
                            getattr(target, cmd[1])(*cmd[2])
                        except Exception as e:
                            self.on_error(f"[{cmd[0]}] {e}")
                    continue
                if cmd == "close":
                    remember()
                    self.sounds.stop()
                    root.destroy()
                    return False
                if cmd == "toggle":
                    cmd = "hide" if self.visible else "show"
                if cmd == "hide":
                    self.visible = False
                    root.withdraw()
                    self.sounds.stop()
                elif cmd == "show":
                    self.visible = True
                    root.deiconify()
                    root.attributes("-topmost", on_top.get())
                remember()
                if bubble is not None:
                    bubble.refresh()  # it sits by the face, or by the taskbar without it
                if self.on_visible:
                    self.on_visible()
                if bar is not None and bar.shown:
                    bar.place()  # the face appeared or disappeared: move the bar to match
            self.bar_capture_hidden = bool(bar is not None and bar.capture_hidden)
            if bubble is not None and bubble.visible and bar is not None and bar.shown:
                bubble.close()  # the quick bar shows the conversation itself
            # where the face is, for blacking it out of screenshots when Windows can't leave it out
            self.box = (root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height(),
                        root.winfo_screenwidth(), root.winfo_screenheight()) if self.visible else None
            if self.visible:
                track_pointer()
                try:
                    state["photo"].paste(self.model.render(scale=state["scale"],
                                                          round_frame=round_var.get(), key=key))
                except Exception as e:  # never let a drawing glitch kill the window
                    self.on_error(f"[face] {e}")
            # sounds only while idle: never over your voice, the assistant's, or do not disturb
            quiet = self.model.state in ("listening", "speaking", "dnd")
            for name in self.model.pop_events():
                if sounds_var.get() and self.visible and not quiet:
                    self.sounds.play(name)
            if quiet:
                self.sounds.stop()
            return True

        def tick():
            try:
                goes_on = update()
            except Exception as e:  # one thing that goes wrong must not freeze the face and the sidebar
                if str(e) != state.get("trouble"):  # (30 times a second is a bit much)
                    state["trouble"] = str(e)
                    self.on_error(f"[face] {type(e).__name__}: {e}")
                goes_on = True
            if goes_on:
                root.after(33, tick)

        tick()
        root.mainloop()


# ---------------------------------------------------------------- demo
def _demo():
    """Cycle through every mood. Bored/asleep come quickly here so you don't have to wait."""
    face = Face(settings_path=None)
    face.show()
    face.model.bored_after, face.model.asleep_after = 6, 14
    rate = 22050

    def fake_voice(seconds):
        t = np.arange(int(rate * seconds)) / rate
        syll = np.clip(np.sin(2 * np.pi * 3.2 * t) + 0.3 * np.sin(2 * np.pi * 1.1 * t), 0, None)
        return (syll * 9000 * np.sin(2 * np.pi * 180 * t)).astype(np.int16)

    steps = [
        ("idle", None, 24, "idle: glancing, then bored and yawning, then dozing off and snoring"),
        ("idle", "sneeze", 4, "achoo!"),
        ("idle", "hiccups", 8, "hiccups"),
        ("idle", "dizzy", 4, "dizzy (try shaking the face around too)"),
        ("listening", None, 4, "listening (eyes pulse with your voice)"),
        ("thinking", None, 4, "thinking"),
        ("speaking", None, 5, "speaking (mouth follows the audio)"),
        ("idle", "happy", 3, "done: happy"),
        ("idle", "confused", 3, "didn't catch that: confused"),
        ("dnd", None, 5, "do not disturb"),
    ]
    time.sleep(0.5)
    print("tip: rub the mouse back and forth over the face to pet it")
    while True:
        for state, reaction, secs, text in steps:
            print(text)
            face.set_state(state)
            if reaction in ("sneeze", "hiccups", "dizzy"):
                face.model.trigger(reaction)
            elif reaction:
                face.react(reaction)
            end = time.time() + secs
            if state == "speaking":
                face.feed_audio(fake_voice(secs), rate)
            while time.time() < end:
                if state == "listening":
                    face.mic_level(2500 * abs(math.sin(time.time() * 5)))
                time.sleep(0.03)


if __name__ == "__main__":
    _demo()
