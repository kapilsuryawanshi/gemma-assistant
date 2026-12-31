"""Reading a text aloud from any app: select it, press the reading key (right Shift) twice, and Piper reads it. Twice again stops it.

The words are read as they're there. No model has a part in it, and the text isn't remembered, answered or logged. The selected
text comes from pasting.selected(). It's read by the assistant's main loop, as everything that's spoken, so two voices never mix.
"""

import queue
import re
import threading
import time
from collections import deque
from types import SimpleNamespace
from urllib.parse import urlsplit

from pynput import keyboard

import pasting
from audio import DOUBLE_TAP, MIN_HOLD
from wording import ReadAloud, key_name

AHEAD = 2            # sentences that are ready before they're needed: no gaps, and a long text isn't all worked out for nothing
LONGEST = 300        # characters spoken at a time: the voice only starts when it has worked out all of them
FULL_LINE = 45       # characters: a shorter line without a full stop is a heading or an item of a list, not a line that was wrapped

_URL = re.compile(r"\b(?:https?://|www\.)[^\s<>\"')\]]+", re.I)
_NOTE = re.compile(r"(?<=[\w.,;:!?\"')\u201d])(?:\[(?:\d{1,3}|[a-z]|citation needed)\])+")   # Wikipedia's [12]
_LIST_ITEM = re.compile(r"\s*(?:[-*\u2022\u25cf\u25aa\u2013]|\d+[.)])\s")


def _site(m):
    """An address as you'd say it: only the site."""
    url = m[0].rstrip(".,;:!?")
    host = urlsplit(url if "//" in url else "//" + url).netloc.rsplit("@", 1)[-1].split(":")[0]
    return re.sub(r"^www\.", "", host, flags=re.I) + m[0][len(url):]


def _unwrapped(text):
    """Lines that were only broken to fit on the page, such as in a PDF or an email, as one line."""
    out = []
    last = ""       # the line before this one, as it was
    for line in text.splitlines():
        line = line.strip()
        goes_on = (last and line and not _LIST_ITEM.match(line)
                   and (len(last) >= FULL_LINE or line[0].islower() and not re.search(r"[.!?:]$", last)))
        if goes_on and re.search(r"[a-z]-$", last) and line[0].islower():
            out[-1] = out[-1][:-1] + line       # "inter-" "national"
        elif goes_on:
            out[-1] += " " + line
        elif line:
            out.append(line)
        last = line
    return out


def _short(sentence):
    """A very long one in pieces, at a comma or else between words."""
    while len(sentence) > LONGEST:
        cut = max(sentence.rfind(mark, LONGEST // 3, LONGEST) for mark in (", ", "; ", ": ")) + 1 or sentence.rfind(" ", 1, LONGEST)
        if cut < 1:
            cut = LONGEST
        yield sentence[:cut].strip()
        sentence = sentence[cut:].strip()
    if sentence:
        yield sentence


def sentences(text):
    """What to say, one after the other."""
    text = _NOTE.sub("", _URL.sub(_site, text.replace("\u00ad", "").replace("\u00a0", " ")))
    out = []
    for line in _unwrapped(text):
        reader = ReadAloud()
        for sentence in reader.feed(line) + reader.finish():
            out += [p for p in _short(sentence) if re.search(r"\w", p)]
    return out


class DoublePress:
    """Calls then() when this key is pressed twice quickly, without another key in between: typing capitals doesn't count."""

    def __init__(self, key, then, on=lambda: True):
        self.key, self.then, self.on = getattr(keyboard.Key, key), then, on
        self.down = self.alone = False
        self.t_down = self.last = 0.0
        listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        listener.daemon = True
        listener.start()

    # The keyboard hook must return fast, and so must then().
    def _on_press(self, key):
        if key != self.key:
            self.alone, self.last = False, 0.0
        elif not self.down:             # (it repeats while it's held)
            self.down, self.alone, self.t_down = True, True, time.time()

    def _on_release(self, key):
        if key != self.key or not self.down:
            return
        self.down, now = False, time.time()
        if not self.alone or now - self.t_down >= MIN_HOLD:
            self.last = 0.0
        elif now - self.last < DOUBLE_TAP:
            self.last = 0.0
            if self.on():
                self.then()
        else:
            self.last = now


class SelectionReader:
    def __init__(self, app, key="shift_r", on=True):
        self.app, self.on, self.key = app, on, key_name(key)
        self.now = None               # what's being read, or is about to be
        self.presses = queue.Queue()  # one at a time: copying the selection takes a moment
        DoublePress(key, lambda: self.presses.put(1), on=lambda: self.on)
        threading.Thread(target=self._work, daemon=True).start()

    def _wanted(self, job):
        """Not when you've stopped the voice since, in any way, or asked for something else."""
        return job is not None and job is self.now and job.round == self.app.speaker.round and self.app.running

    def _show(self, what, text=""):
        if self.app.presence.face:
            self.app.presence.face.pill(what, text)

    def _work(self):
        while True:
            self.presses.get()
            try:
                self.pressed()
            except Exception as e:
                self.app.presence.note(f"[reading] {type(e).__name__}: {e}")
                self._show("told", "I couldn't get the selected text. Please try again.")

    def pressed(self):
        a = self.app
        if self._wanted(self.now):
            self.stop()
            return
        if a.talking.is_set() or a._dictating():
            return
        text = pasting.selected()
        if not text:
            self._show("told", f"Select some text first, then press {self.key} twice.")
            return
        if not (todo := sentences(text)):
            self._show("told", "There are no words in what you selected.")
            return
        a.stop_speaking()             # something else that it was saying
        a.bg_cancel.set()             # the voice needs the processor now
        self.now = job = SimpleNamespace(todo=deque(todo), round=a.speaker.round)
        # (never the text: that could be anything)
        a.presence.note(f"[reading] {len(text.split())} selected words")
        self._show("reading", f"Reading\u2026 {self.key} twice to stop")
        a.jobs.put(("read", job))

    def stop(self):
        self.now = None
        self.app.speaker.interrupt()
        self._show("")

    def read(self, job):
        """In the main loop. Something else that has to be said, such as a reminder, comes in between two sentences."""
        a = self.app
        later = False
        try:
            if not self._wanted(job):
                return
            a.speaker.reset()
            a.presence.set("speaking", "Reading the selected text")
            a.reading_out = True      # the model is free meanwhile
            self._show("reading", f"Reading\u2026 {self.key} twice to stop")
            while job.todo and self._wanted(job) and a.jobs.empty():
                if a.speaker.q.qsize() >= AHEAD:
                    time.sleep(0.05)
                else:
                    a.speaker.say(job.todo.popleft())
            a.speaker.wait()
            later = bool(job.todo) and self._wanted(job)
        finally:
            a.reading_out = False
            if job is self.now:       # (or it's already about the next text)
                self._show("")
                if not later:
                    self.now = None
            if not a.talking.is_set():
                a.presence.set("idle")
        if later:
            a.jobs.put(("read", job))
