"""
faces.py - what the assistant's face can look like. You choose one in the tray menu, under "Face".

face.py has the window and the first face (two eyes and a mouth, with its moods and antics). The others are here:
abstract shapes that only show what it's doing.

To add a face: subclass Abstract, give it a name and a title, write paint(), and add it to FACES. The tray menu,
the settings file and the demo (python src/face.py <name>) take it from there.
"""

import math
from collections import namedtuple

from PIL import Image, ImageColor, ImageDraw

Moment = namedtuple("Moment", "t phase idle listening thinking speaking dnd voice mic")
Moment.__doc__ = """What to draw now. idle to dnd: how much of each state shows (0..1, they fade into each other).
voice, mic: how loud it and you are (0..1). phase: goes up all the time, faster when there's more going on."""

SPEED = {"idle": 0.5, "listening": 2.0, "thinking": 4.0, "speaking": 2.5, "dnd": 0.25}  # of the phase, per second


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
    """A face without eyes. paint() draws it around (0, 0), on a field from -90 to 90.
    small: it's the tray icon, some 16 pixels wide on the screen, so its lines have to be thick and its moves large."""
    name = title = ""
    alive = False
    FIELD = 180

    def __init__(self, small=False):
        self.small = small
        self.shares = {state: float(state == "idle") for state in SPEED}
        self.phase = self.voice = 0.0
        self.last_t = None

    def render(self, t, state, voice, mic, width, height):
        """The picture at time t (in seconds)."""
        dt = 0.0 if self.last_t is None else min(0.1, max(0.0, t - self.last_t))
        self.last_t = t
        for name in self.shares:
            self.shares[name] += ((name == state) - self.shares[name]) * (1 - math.exp(-5 * dt))
        self.phase += dt * sum(SPEED[name] * share for name, share in self.shares.items())
        self.voice += (voice - self.voice) * (1 - math.exp(-25 * dt))
        image = Image.new("RGBA" if self.small else "RGB", (width, height))  # (the tray icon is see-through around it)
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
        mask = mask.reduce(2)
        if image.mode == "RGBA":
            layer = Image.new("RGBA", image.size, color)
            layer.putalpha(mask)
            image.alpha_composite(layer)
        else:
            image.paste(color, (0, 0), mask)


class WaveRing(Abstract):
    """Three soft lines that overlap in a ring, and ripple like a voice."""
    name, title = "wave", "Wave ring"
    COLORS = [hsl(200), hsl(235), hsl(275)]
    PURPLE = (165, 125, 245)  # do not disturb, like the eyes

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

            self.loop(image, scale, radius, mix(color, self.PURPLE, now.dnd), 0.8 - 0.45 * now.dnd, width)


FACES = {face.name: face for face in (Eyes, WaveRing)}  # in the order of the menu; the first is the default


def known(name):
    """The name of a face there is: this one, or else the default."""
    return name if isinstance(name, str) and name in FACES else Eyes.name
