"""
gemma_face.py - a little animated face for Gemma: two eyes and a dot of a mouth.

A small always-on-top window that shows what Gemma is doing, like the screen on a desk robot:

  idle ........ blinks and glances around; after a while she gets bored and yawns,
                and if nobody talks to her for a few minutes she dozes off (floating z's)
  listening ... wide, attentive eyes that pulse with your voice
  thinking .... eyes roll up and wander, amber tint, three little "thinking" dots
  speaking .... the mouth moves with her actual voice (it follows the audio being played)
  dnd ......... asleep, purple

Plus short reactions:
  happy ....... squinty smiling eyes when she's done answering
  confused .... one eye squints and she looks around when she didn't catch you
  wake ........ startled wide eyes when you talk to her while she's dozing

Frames are drawn with Pillow (smooth, anti-aliased) and shown with tkinter, which comes with
Python on Windows. Drag the face to move it; right-click it for options. Click it (without
dragging) to open the quick bar for typed requests (gemma_quickbar.py); double-click it to open
the chat window for a working session (gemma_chat.py).

The face remembers its size, round/rectangle frame, keep-on-top and position across restarts,
in face.json in Gemma's folder (delete that file to go back to the defaults).

Run this file on its own for a demo that cycles through every mood:
    python gemma_face.py
"""

import json
import math
import os
import queue
import random
import threading
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H = 320, 200          # logical size of the face; the window is this times `scale`
BORED_AFTER = 45         # seconds of idle before she starts looking bored
ASLEEP_AFTER = 180       # seconds of idle before she dozes off
BG = (0, 0, 0)

PALETTE = {
    "idle": (110, 225, 255),       # soft cyan
    "listening": (120, 255, 200),  # mint
    "thinking": (255, 200, 100),   # amber
    "speaking": (110, 225, 255),
    "dnd": (165, 125, 245),        # purple
}

REACTION_SECONDS = {"happy": 1.6, "confused": 2.2, "wake": 0.8}

ROUND_D = 300            # diameter of the round frame (logical size)
ROUND_FIT = 0.9          # how much the face shrinks to sit nicely inside the circle
ROUND_CY = 110           # the face's visual middle (in face coordinates) goes to the circle's middle
KEY = (255, 0, 255)      # "see-through" color painted outside the circle

# where the face's size, frame, keep-on-top and position are kept between runs: Gemma's folder
# (the assistant passes its own --home folder; this default matches the assistant's default)
SETTINGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Gemma", "face.json")

EYE_Y = 86
EYE_GAP = 64             # distance from the center line to each eye's center
MOUTH_Y = 156


def _smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


class FaceModel:
    """All the face's behavior and drawing, with no window. render() returns a Pillow image."""

    NEUTRAL = dict(look_x=0.0, look_y=0.0, eye_w=58.0, eye_h=74.0, lid_l=0.0, lid_r=0.0,
                   tilt=0.0, smile=0.0, scale_l=1.0, scale_r=1.0, mouth_w=12.0, mouth_h=12.0,
                   mouth_dx=0.0, mouth_dy=0.0, mouth_curve=0.0, bob=0.0, dots=0.0, glow=1.0,
                   r=110.0, g=225.0, b=255.0)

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
        self._fonts = {}

    # ------------------------------------------------------------ inputs (any thread)
    def set_state(self, state, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            if state == self.state:
                return
            dozing = self.state == "dnd" or self._idle_mood(now) == "asleep"
            if dozing and state in ("listening", "thinking", "speaking"):
                self._react("wake", now)
                self.zs = []
            self.state, self.state_since = state, now
            self.next_yawn = None
            if state != "speaking":
                self.audio = None

    def react(self, name, now=None):
        with self.lock:
            self._react(name, time.monotonic() if now is None else now)

    def _react(self, name, now):
        self.reaction, self.reaction_since = name, now
        self.reaction_until = now + REACTION_SECONDS.get(name, 1.5)

    def feed_audio(self, audio, rate=22050, now=None):
        """Call right before a chunk of Gemma's voice starts playing (None = playback stopped)."""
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
        """Loudness of the microphone (int16 RMS) while she's listening."""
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

    def _targets(self, t):
        T = dict(self.NEUTRAL)
        breathe = math.sin(t * 1.6)
        T["bob"] = 1.2 * breathe
        flags = {"zs": False, "blink": True, "mouth_speed": 12.0}
        mood = self._idle_mood(t)
        state = self.state

        if mood == "awake":
            self._glance(t, "awake")
            T["look_x"], T["look_y"] = self.look

        elif mood == "bored":
            self._glance(t, "bored")
            T["look_x"], T["look_y"] = self.look
            T.update(lid_l=0.42, lid_r=0.42, tilt=0.15, mouth_w=14, mouth_h=6, glow=0.92)
            if self.next_yawn is None:
                self.next_yawn = t + self.rng.uniform(3, 8)
            if t >= self.next_yawn and self.yawn_start < self.next_yawn:
                self.yawn_start = t
                self.next_yawn = t + self.rng.uniform(14, 28)
            p = (t - self.yawn_start) / 2.6
            if 0 <= p <= 1:
                amt = _smooth(min(1.0, math.sin(math.pi * p) * 1.6))
                T.update(lid_l=0.42 + 0.48 * amt, lid_r=0.42 + 0.48 * amt, look_y=-0.35 * amt,
                         mouth_w=16 + 18 * amt, mouth_h=6 + 36 * amt, bob=-5 * amt)
                flags["blink"] = False

        elif mood == "asleep" or state == "dnd":
            T.update(lid_l=0.86, lid_r=0.86, tilt=0.0, look_y=0.35, glow=0.72,
                     mouth_w=10, mouth_h=7 + 2.5 * breathe, bob=3.5 * math.sin(t * 1.1))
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

        col = PALETTE.get(state, PALETTE["idle"])
        T["r"], T["g"], T["b"] = col

        # short reactions on top of the current mood
        if self.reaction and t < self.reaction_until:
            k = t - self.reaction_since
            if self.reaction == "happy":
                T.update(smile=0.62, lid_l=0, lid_r=0, look_x=0, look_y=-0.1, bob=-3, glow=1.0)
                if state != "speaking":
                    T.update(mouth_curve=1.0, mouth_w=34, mouth_h=14, mouth_dx=0)
                flags["blink"] = False
            elif self.reaction == "confused":
                T.update(scale_l=1.04, scale_r=0.74, lid_l=0.0, lid_r=0.38, tilt=-0.6,
                         look_x=0.55 * math.sin(k * 5.0) if k < 1.2 else 0.25, look_y=-0.25,
                         mouth_w=16, mouth_h=6, mouth_dx=-12, mouth_dy=2, glow=1.0)
                flags.update(zs=False, blink=False)
            elif self.reaction == "wake":
                T.update(eye_w=66, eye_h=92, lid_l=0, lid_r=0, tilt=0, look_x=0, look_y=-0.1,
                         mouth_w=16, mouth_h=18, mouth_curve=0, bob=-6, glow=1.0)
                flags.update(zs=False, blink=False)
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

    def render(self, t=None, scale=1.0, round_frame=False, key=KEY):
        """One frame. With round_frame, a circle on a `key`-colored square (the key gets made
        see-through by the window, so only the circle shows on screen)."""
        if not round_frame:
            return self._render_face(t, scale)
        face = self._render_face(t, scale * ROUND_FIT)
        D = round(ROUND_D * scale)
        layer = Image.new("RGB", (D, D), BG)
        layer.paste(face, ((D - face.width) // 2, round(D / 2 - face.height * ROUND_CY / H)))
        # a faint ring tinted with her current mood color, like the bezel of a little screen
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
                         4.0 if k in ("r", "g", "b", "glow") else
                         7.0 if k.startswith("look") else 10.0)
                self.cur[k] += (v - self.cur[k]) * (1 - math.exp(-speed * dt))
            blink = self._blink(t, flags["blink"])
            p = dict(self.cur)
            zs = self._update_zs(t, flags["zs"])

        S = scale * 2  # draw at twice the size, then shrink: smooth edges
        img = Image.new("RGB", (round(W * S), round(H * S)), BG)
        d = ImageDraw.Draw(img)
        g = p["glow"]
        col = tuple(int(max(0, min(255, c * g))) for c in (p["r"], p["g"], p["b"]))

        ox, oy = p["look_x"] * 22, p["look_y"] * 14 + p["bob"]
        for side, lid, sc in ((-1, p["lid_l"], p["scale_l"]), (1, p["lid_r"], p["scale_r"])):
            # eyes nearer the direction she looks get a touch bigger, like turning her head
            persp = 1 + 0.06 * side * p["look_x"]
            self._eye(d, S, col, W / 2 + side * EYE_GAP + ox, EYE_Y + oy,
                      p["eye_w"] * sc * persp, p["eye_h"] * sc * persp * (1 - 0.9 * blink),
                      lid, p["tilt"], p["smile"], side)

        mx, my = (W / 2 + p["mouth_dx"] + ox * 0.5) * S, (MOUTH_Y + p["mouth_dy"] + oy * 0.6) * S
        mw, mh = max(4, p["mouth_w"]) * S, max(4, p["mouth_h"]) * S
        if p["mouth_curve"] > 0.5:
            d.arc((mx - mw / 2, my - mh, mx + mw / 2, my + mh * 0.6), start=25, end=155,
                  fill=col, width=max(2, int(5 * S)))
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


class Face:
    """The window. Every method is safe to call from any thread."""

    def __init__(self, scale=1.0, on_error=print, round_frame=True,
                 on_ask=None, on_bar_speak=None, on_bar_cancel=None, chat=None,
                 settings_path=SETTINGS_FILE, on_bar_mic=None):
        self.model = FaceModel()
        self.on_error = on_error
        # size, frame, keep-on-top and position from last time win over the arguments
        # (settings_path=None: remember nothing)
        self.settings_path = str(settings_path) if settings_path else None
        self.saved = self._load_settings()
        self.scale = self._number(self.saved.get("scale"), scale, 0.3, 3.0)
        self.round_frame = bool(self.saved.get("round_frame", round_frame))
        self.on_top = bool(self.saved.get("on_top", True))
        self.cmds = queue.Queue()
        self.visible = True
        # the quick bar (only when the assistant passes on_ask): see gemma_quickbar.py
        self.on_ask, self.on_bar_speak, self.on_bar_cancel = on_ask, on_bar_speak, on_bar_cancel
        self.on_bar_mic = on_bar_mic        # the bar's Mic button: on_bar_mic(True/False)
        self.bar_open = threading.Event()   # set while the quick bar is showing
        # the chat window: a dict of callbacks (send, cancel, end, speak, open) plus settings
        # (camera, keep), or None for no chat window. See gemma_chat.py
        self.chat = chat
        self.chat_open = threading.Event()  # set while the chat window is showing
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

    def show(self):
        self.cmds.put("show")

    def hide(self):
        self.cmds.put("hide")

    def toggle(self):
        self.cmds.put("toggle")

    def close(self):
        self.cmds.put("close")

    # the quick bar: all of these are safe from any thread
    def open_bar(self, text=None, source=None):
        """Open the bar; with text (a selection), start over with that text to work on."""
        self.cmds.put(("bar", "open", (text, source)))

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
        """Something you said with the bar open: it becomes the instruction and is sent."""
        self.cmds.put(("bar", "spoken", (text,)))

    def bar_listening(self, on=True):
        """Right Ctrl is held with the bar open (on), or that recording was dropped (off)."""
        self.cmds.put(("bar", "listening", (on,)))

    def bar_partial(self, text):
        """What you've said so far, shown in the bar's box while you're still talking."""
        self.cmds.put(("bar", "partial", (text,)))

    def bar_speaking(self, on):
        """Gemma started or stopped reading aloud (the bar's Speak it / Stop speaking button)."""
        self.cmds.put(("bar", "speaking", (on,)))

    # the chat window: all of these are safe from any thread
    def open_chat(self, info):
        """info: {'entries': the session so far, 'started': '10:14', 'continued': bool}"""
        self.cmds.put(("chat", "open", (info,)))

    def chat_stream(self, fragment):
        self.cmds.put(("chat", "stream", (fragment,)))

    def chat_done(self, stopped=False):
        self.cmds.put(("chat", "done", (stopped,)))

    def chat_error(self, message):
        self.cmds.put(("chat", "error", (message,)))

    def chat_status(self, text):
        self.cmds.put(("chat", "status", (text,)))

    def chat_warn(self, message):
        """A short note under the chat window's message box (it goes away after a few seconds)."""
        self.cmds.put(("chat", "warn", (message,)))

    def chat_spoken(self, text):
        """Something you said with the chat window open: it joins the session."""
        self.cmds.put(("chat", "spoken", (text,)))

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
        root.title("Gemma")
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
        label = tk.Label(root, bg=bg_hex, bd=0, highlightthickness=0, cursor="fleur")
        label.pack()

        def remember():
            """Save size, frame, keep-on-top and position for next time."""
            x, y = state["pos"]
            self._save_settings({"scale": round(state["scale"] / dpi_k, 3),
                                 "round_frame": round_var.get(), "on_top": on_top.get(),
                                 "x": x, "y": y})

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
                    x, y = px, py  # where you left her, as long as that's still on a screen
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

        def start_drag(e):
            state["drag"] = (e.x, e.y)
            state["press"], state["moved"] = (e.x_root, e.y_root), False

        def drag(e):
            px, py = state["press"]
            if abs(e.x_root - px) + abs(e.y_root - py) > 4:
                state["moved"] = True
            dx, dy = state["drag"]
            x, y = root.winfo_x() + e.x - dx, root.winfo_y() + e.y - dy
            state["pos"] = (x, y)
            root.geometry(f"+{x}+{y}")

        camera = None  # one webcam, shared by the quick bar and the chat window
        if self.on_ask is not None or self.chat is not None:
            try:
                from gemma_quickbar import Camera
                camera = Camera((self.chat or {}).get("camera", 0))
            except Exception as e:
                self.on_error(f"[face] camera unavailable: {e}")

        chat_win = None
        if self.chat is not None:
            try:
                from gemma_chat import ChatWindow
                cb = self.chat
                chat_win = ChatWindow(root, max(1.0, dpi), on_send=cb["send"], on_cancel=cb["cancel"],
                                      on_end=cb["end"], on_speak=cb["speak"], open_flag=self.chat_open,
                                      camera_index=cb.get("camera", 0), keep_exchanges=cb.get("keep", 10),
                                      camera=camera)
            except Exception as e:
                self.on_error(f"[face] chat window unavailable: {e}")

        def open_chat_request(carry=False):
            if chat_win is not None:
                self.chat["open"](carry)  # the assistant decides: new session or continue

        bar = None
        if self.on_ask is not None:
            try:
                from gemma_quickbar import QuickBar
                bar = QuickBar(root, root, on_submit=self.on_ask, on_cancel=self.on_bar_cancel,
                               on_speak=self.on_bar_speak, open_flag=self.bar_open,
                               on_mic=self.on_bar_mic, camera=camera,
                               on_expand=(lambda: open_chat_request(True)) if chat_win is not None else None)
            except Exception as e:
                self.on_error(f"[face] quick bar unavailable: {e}")

        def single_click():
            state["pending"] = None
            if bar is not None:
                bar.toggle()        # a click, not a drag: open or close the quick bar

        def release(_e):
            if state.pop("double", False):
                return              # the second click of a double-click
            if not state.get("moved"):
                # wait a moment: if a second click follows, it's a double-click (the chat window)
                state["pending"] = root.after(280 if chat_win is not None else 1, single_click)
            else:
                remember()          # the face moved: keep the new spot for next time
                if bar is not None and bar.shown:
                    bar.place()     # and the bar follows

        def double_click(_e):
            if state.get("pending"):
                root.after_cancel(state["pending"])
                state["pending"] = None
            state["double"] = True
            open_chat_request()

        menu = tk.Menu(root, tearoff=0)
        if bar is not None:
            menu.add_command(label="Ask Gemma\u2026 (Ctrl+Alt+Space)", command=lambda: bar.open())
        if chat_win is not None:
            menu.add_command(label="Open chat (double-click)", command=open_chat_request)
        if bar is not None or chat_win is not None:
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
        label.bind("<Double-Button-1>", double_click)
        label.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        place(first=True)

        def tick():
            while True:
                try:
                    cmd = self.cmds.get_nowait()
                except queue.Empty:
                    break
                if isinstance(cmd, tuple):  # ("bar" or "chat", method, args)
                    target = bar if cmd[0] == "bar" else chat_win
                    if target is not None:
                        try:
                            getattr(target, cmd[1])(*cmd[2])
                        except Exception as e:
                            self.on_error(f"[{cmd[0]}] {e}")
                    continue
                if cmd == "close":
                    remember()
                    root.destroy()
                    return
                if cmd == "toggle":
                    cmd = "hide" if self.visible else "show"
                if cmd == "hide":
                    self.visible = False
                    root.withdraw()
                elif cmd == "show":
                    self.visible = True
                    root.deiconify()
                    root.attributes("-topmost", on_top.get())
                if bar is not None and bar.shown:
                    bar.place()  # the face appeared or disappeared: move the bar to match
            if self.visible:
                try:
                    state["photo"].paste(self.model.render(scale=state["scale"],
                                                          round_frame=round_var.get(), key=key))
                except Exception as e:  # never let a drawing glitch kill the window
                    self.on_error(f"[face] {e}")
            root.after(33, tick)

        tick()
        root.mainloop()


# ---------------------------------------------------------------- demo
def _demo():
    """Cycle through every mood. Bored/asleep come quickly here so you don't have to wait."""
    face = Face()
    face.model.bored_after, face.model.asleep_after = 6, 14
    rate = 22050

    def fake_voice(seconds):
        t = np.arange(int(rate * seconds)) / rate
        syll = np.clip(np.sin(2 * np.pi * 3.2 * t) + 0.3 * np.sin(2 * np.pi * 1.1 * t), 0, None)
        return (syll * 9000 * np.sin(2 * np.pi * 180 * t)).astype(np.int16)

    steps = [
        ("idle", None, 20, "idle: glancing, then bored and yawning, then dozing off"),
        ("listening", None, 4, "listening (eyes pulse with your voice)"),
        ("thinking", None, 4, "thinking"),
        ("speaking", None, 5, "speaking (mouth follows the audio)"),
        ("idle", "happy", 3, "done: happy"),
        ("idle", "confused", 3, "didn't catch that: confused"),
        ("dnd", None, 5, "do not disturb"),
    ]
    time.sleep(0.5)
    while True:
        for state, reaction, secs, text in steps:
            print(text)
            face.set_state(state)
            if reaction:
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
