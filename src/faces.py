"""
faces.py - what the assistant's face can look like. You choose one in the tray menu, under "Face".

face.py has the window and the first face (two eyes and a mouth, with its moods and antics). The others are here:
abstract shapes that only show what it's doing.

To add a face: subclass Abstract, give it a name and a title, write paint(), and add it to FACES. The tray menu,
the settings file and the demo (python src/face.py <name>) take it from there.
"""

import math
from collections import namedtuple

import numpy as np
from PIL import Image, ImageColor, ImageDraw

Moment = namedtuple("Moment", "t phase idle listening thinking speaking dnd voice mic")
Moment.__doc__ = """What to draw now. idle to dnd: how much of each state shows (0..1, they fade into each other).
voice, mic: how loud it and you are (0..1). phase: goes up all the time, faster when there's more going on."""

STATES = ("idle", "listening", "thinking", "speaking", "dnd")
PURPLE = (165, 125, 245)  # do not disturb, in every face


def hsl(hue, saturation=85, lightness=60):
    return ImageColor.getrgb(f"hsl({hue},{saturation}%,{lightness}%)")


def mix(a, b, share):
    """The color between a and b."""
    return tuple(round(x + (y - x) * share) for x, y in zip(a, b))


class Eyes:
    """Two eyes and a mouth. FaceModel in face.py draws it."""
    name, title = "eyes", "Eyes and mouth"
    alive = True     # it yawns, sneezes, makes sounds, follows the mouse and can be petted


class Abstract:
    """A face without eyes. paint() draws it around (0, 0), on a field that's FIELD wide, and see-through around it.
    small: it's the tray icon, some 16 pixels wide on the screen, so its lines have to be thick and its moves large."""
    name = title = ""
    alive = False
    FIELD = 180
    GROUND = (0, 0, 0)   # what it's on where a window can't be see-through
    SPEED = {"idle": 0.5, "listening": 2.0, "thinking": 4.0, "speaking": 2.5, "dnd": 0.25}  # of the phase, per second

    def __init__(self, small=False):
        self.small = small
        self.shares = {state: float(state == "idle") for state in STATES}
        self.phase = self.voice = 0.0
        self.last_t = None

    def render(self, t, state, voice, mic, width, height):
        """The picture at time t (in seconds), as RGBA."""
        dt = 0.0 if self.last_t is None else min(0.1, max(0.0, t - self.last_t))
        self.last_t = t
        for name in self.shares:
            self.shares[name] += ((name == state) - self.shares[name]) * (1 - math.exp(-5 * dt))
        self.phase += dt * sum(self.SPEED[name] * share for name, share in self.shares.items())
        self.voice += (voice - self.voice) * (1 - math.exp(-25 * dt))
        image = Image.new("RGBA", (width, height))
        self.paint(image, min(image.size) / self.FIELD, Moment(t, self.phase, **self.shares, voice=self.voice, mic=mic))
        return image

    def paint(self, image, scale, now):
        raise NotImplementedError

    @staticmethod
    def loop(image, scale, radius, color, opacity, width, points=120):
        """Draws a closed line around the middle. radius(angle): how far out it is there."""
        scale *= 2  # drawn at twice the size, then shrunk: smooth edges
        cx, cy = image.width, image.height
        line = []
        for i in range(points):
            a = i / points * math.tau
            r = radius(a) * scale
            line.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        # one shape between its two edges: Pillow's own thick lines have notches where the pieces meet
        outer, inner, half = [], [], max(1.0, width * scale / 2)
        for i, (x, y) in enumerate(line):
            (x0, y0), (x1, y1) = line[i - 1], line[(i + 1) % points]
            size = math.hypot(x1 - x0, y1 - y0) or 1.0
            dx, dy = (y1 - y0) / size * half, (x0 - x1) / size * half
            outer.append((x + dx, y + dy))
            inner.append((x - dx, y - dy))
        mask = Image.new("L", (image.width * 2, image.height * 2))
        draw, fill = ImageDraw.Draw(mask), round(255 * opacity)
        draw.polygon([*outer, outer[0], inner[0], *reversed(inner)], fill=fill)
        draw.line([outer[0], inner[0]], fill=fill, width=3)  # (where it closes there's a hairline left)
        layer = Image.new("RGBA", image.size, color)
        layer.putalpha(mask.reduce(2))
        image.alpha_composite(layer)


class WaveRing(Abstract):
    """Three soft lines that overlap in a ring, and ripple like a voice."""
    name, title = "wave", "Wave ring"
    COLORS = [hsl(200), hsl(235), hsl(275)]

    def paint(self, image, scale, now):
        sin, phase = math.sin, now.phase
        swing, width = (1.6, 13) if self.small else (1, 3.5)
        loud = 0.25 + 0.75 * now.voice    # it ripples a little between words too
        for k, color in enumerate(self.COLORS):
            turn = phase * (-1 if k % 2 else 1)  # the middle line goes the other way round

            def radius(a):
                return 55 + swing * ((now.idle + now.dnd) * 2 * sin(3 * a + turn + k)
                        + now.listening * (4 + 5 * now.mic) * sin(5 * a + turn + k * 2)
                        + now.thinking * 8 * sin(3 * a + turn + k * 2.1)
                        + now.speaking * loud * (9 * sin(6 * a + turn + k * 2) + 5 * sin(9 * a - phase * 2 + k)))

            self.loop(image, scale, radius, mix(color, PURPLE, now.dnd), 0.8 - 0.45 * now.dnd, width)


class ParticleSphere(Abstract):
    """A turning globe of golden points of light, which scatter as it talks."""
    name, title = "sphere", "Particle sphere"
    FIELD = 100
    SPEED = {"idle": 0.4, "listening": 1.0, "thinking": 3.2, "speaking": 1.6, "dnd": 0.2}
    GROUND = (7, 11, 20)
    HUE = 38
    POINTS, FEW = 130, 28  # (in the tray)
    HALO = 40        # how far the glow behind it reaches
    TILT = 0.35

    def __init__(self, small=False):
        super().__init__(small)
        self.points = []       # (x, y, z, number), spread evenly over a globe with a radius of 1
        count = self.FEW if small else self.POINTS
        for i in range(count):
            y = 1 - 2 * (i + 0.5) / count
            r, a = math.sqrt(1 - y * y), i * math.pi * (3 - math.sqrt(5))
            self.points.append((r * math.cos(a), y, r * math.sin(a), i))
        self.shades = [hsl(self.HUE, 90, 55 + 20 * i / 20) for i in range(21)]  # from the back to the front
        self.glow = self.disc = None

    def paint(self, image, scale, now):
        sin, t = math.sin, now.t
        dim = 1 - 0.5 * now.dnd
        strength = 0.6 * dim * ((now.idle + now.dnd) * (0.3 + 0.08 * sin(t * 1.6)) + now.listening * 0.5
                                + now.thinking * 0.45 + now.speaking * (0.35 + 0.45 * now.voice))
        glow = mix(hsl(self.HUE, 90, 70), PURPLE, now.dnd)
        edge = mix(hsl(self.HUE, 90, 25), mix(PURPLE, self.GROUND, 0.6), now.dnd)
        scale *= 2  # drawn at twice the size, then shrunk: smooth edges
        canvas = Image.new("RGBA", (image.width * 2, image.height * 2), (*glow, 0))
        cx, cy = canvas.width / 2, canvas.height / 2
        size = 1.12 if self.small else 1
        self.paint_glow(canvas, round(self.HALO * scale), strength)
        draw = ImageDraw.Draw(canvas)

        turn, up = now.phase * 0.5, self.TILT
        placed = []
        for x, y, z, i in self.points:
            x, z = x * math.cos(turn) + z * math.sin(turn), z * math.cos(turn) - x * math.sin(turn)
            height, depth = y * math.cos(up) - z * math.sin(up), y * math.sin(up) + z * math.cos(up)
            out = size * (
                35 + (now.idle + now.dnd) * sin(t * 1.6) + now.listening * (-4 + 2 * sin(t * 4) + 6 * now.mic)
                + now.thinking * 4 * sin(y * 6 + t * 5)
                + now.speaking * (-3 + 13 * now.voice * abs(sin(i * 2.3 + t * 3))))
            placed.append(((depth + 1) / 2, x * out, height * out))
        for near, x, y in sorted(placed):  # the ones at the back first
            behind = strength * max(0.0, 1 - math.hypot(x, y) / self.HALO)  # how much glow there is
            color = mix(self.shades[round(near * 20)], PURPLE, now.dnd)
            r = ((4.2 if self.small else 0.6 + 1.1 * near) + now.listening * 0.3) * scale
            x, y = cx + x * scale, cy + y * scale
            opacity = dim * (0.2 + 0.8 * near)
            both = opacity + behind * (1 - opacity)
            rim = r + 0.3 * scale  # a thin dark edge: you don't see it on something dark, but on white the gold needs it
            draw.ellipse((x - rim, y - rim, x + rim, y + rim), fill=(*mix(glow, edge, 0.75), round(255 * 0.6 * both)))
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(*mix(glow, color, opacity / both), round(255 * both)))
        if self.small:  # on a dark disc: the few points alone can't be made out on a light taskbar
            image.paste(self.GROUND, (0, 0), self.plate(image.size))
        image.alpha_composite(canvas.reduce(2))

    def paint_glow(self, canvas, radius, strength):
        """Light that fades from the middle to `radius`."""
        if self.glow is None or self.glow.width != radius * 2:
            y, x = np.mgrid[:radius * 2, :radius * 2] - radius + 0.5
            self.glow = Image.fromarray((255 * np.clip(1 - np.hypot(x, y) / radius, 0, 1)).astype(np.uint8))
        light = self.glow.point([round(v * strength) for v in range(256)])
        opacity = Image.new("L", canvas.size)
        opacity.paste(light, (canvas.width // 2 - radius, canvas.height // 2 - radius))
        canvas.putalpha(opacity)

    def plate(self, size):
        if self.disc is None or self.disc.size != size:
            self.disc = Image.new("L", (size[0] * 4, size[1] * 4))
            ImageDraw.Draw(self.disc).ellipse((0, 0, size[0] * 4 - 1, size[1] * 4 - 1), fill=255)
            self.disc = self.disc.reduce(4)
        return self.disc


FACES = {face.name: face for face in (Eyes, WaveRing, ParticleSphere)}  # in the order of the menu; the first is the default


def known(name):
    """The name of a face there is: this one, or else the default."""
    return name if isinstance(name, str) and name in FACES else Eyes.name
