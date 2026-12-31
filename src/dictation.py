"""Dictating into any app: hold the dictation key (right Alt), talk, let go. What you said is written down, cleaned up by the
model, and pasted where your cursor is.

It has nothing to do with the conversation: it isn't answered, remembered or logged. Only the last one is kept, until you quit,
for the tray menu's "Copy my last dictation". How a text is cleaned up is in skills/dictation/clean.md. The model may take out
fillers and correct mistakes, but not write things of its own: faithful() checks that, and otherwise you get what was heard.

Needs the assistant for the microphone, the speech-to-text and the windows; TextCleaner needs only the model.
"""

import queue
import re
import threading
import time
from difflib import SequenceMatcher

import pasting
from audio import MIC_RATE, SENTENCE_END, PushToTalk, beep, missed_tone
from ollama_client import ollama_chat, read_ahead
from phrases import same_word
from skillbook import BOOK

SKILL = "dictation"
SHORT = 3                # words: a "Yes, sounds good." has nothing to clean up, so it comes at once
PART = 1200              # characters that are cleaned up at a time: a small model starts to skip things in a long text
MOST_NEW = 0.25          # of the words may be ones that you didn't say
LEAST_KEPT = 0.3         # of the words has to be left
FEW_NEW = 3              # new words are always fine: "the", "a", a misheard name
KEYS = {"alt_r": ("alt_r", "alt_gr")}   # the same key, which has the other name on keyboards with an AltGr

_WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)*")
_FENCE = re.compile(r"\A```\w*\n(.*?)\n?```\Z", re.S)
# what's written as something else than it was said: "twenty five percent" is 25%
_NUMBERS = re.compile(r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|"
                      r"seventy|eighty|ninety|hundred|thousand|million|half|quarter|first|second|third|\w+th|noon|midnight|\d+)\b", re.I)


def words(text):
    return [w.lower().replace("\u2019", "'") for w in _WORD.findall(text)]


def faithful(heard, clean):
    """Is it still what you said? Not when much of it is new, or most of it is gone: then the model answered it, or summed it up."""
    said, kept = words(heard), words(clean)
    if not kept:
        return False
    if any(any(c.isdigit() for c in w) for w in kept) and not _NUMBERS.search(heard):
        return False  # a figure that came from nowhere
    together, known = "".join(said), set(said)
    new = [w for w in kept if w not in known and not any(c.isdigit() for c in w) and not (len(w) > 3 and w in together)  # "log in" -> "login"
           and not any(same_word(w, s) or SequenceMatcher(None, w, s).ratio() > 0.7 for s in known)]
    return len(new) <= max(FEW_NEW, MOST_NEW * len(kept)) and len(kept) >= LEAST_KEPT * len(said)


def parts(text):
    """The text in pieces of whole sentences."""
    out = []
    for sentence in SENTENCE_END.split(text.strip()):
        if out and len(out[-1]) + len(sentence) < PART:
            out[-1] += " " + sentence
        else:
            out.append(sentence)
    return out


class TextCleaner:
    def __init__(self, model, note=print):
        """model(): the one that's in use."""
        self.model, self.note = model, note

    @staticmethod
    def _rules():
        return {"role": "system", "content": BOOK.fill(SKILL, "clean.md")}

    def prepare(self, stop=None):
        """The model reads its instructions, so that it can start at once when you let go."""
        read_ahead(self.model(), [self._rules(), {"role": "user", "content": "The dictated text:\n"}], stop)

    def clean(self, heard):
        """The text as it should be pasted. What was heard, when the model can't be used or goes its own way."""
        heard = heard.strip()
        if len(heard.split()) <= SHORT:
            return heard
        return "\n\n".join(self._part(p) for p in parts(heard))

    def _part(self, heard):
        asked = f"The dictated text:\n<dictated>\n{heard}\n</dictated>\n\nWrite it cleaned up. Don't answer it."
        try:
            clean = ollama_chat(self.model(), [self._rules(), {"role": "user", "content": asked}], temperature=0, most=150 + len(heard) // 2)
        except Exception as e:  # you still get your text
            self.note(f"[dictation] not cleaned up: {e}")
            return heard
        clean = re.sub(r"</?dictated>", "", clean).strip()
        if m := _FENCE.match(clean):
            clean = m[1].strip()
        clean = clean.replace("**", "") if "**" not in heard else clean
        if len(clean) > 1 and clean[0] + clean[-1] in ('""', "\u201c\u201d") and heard[0] not in '"\u201c':
            clean = clean[1:-1].strip()
        if not faithful(heard, clean):
            self.note("[dictation] the model changed too much, so it's pasted as it was heard")
            return heard
        return clean


class Dictation:
    """The dictation key. PushToTalk calls the on_... methods, as it does those of the assistant for Right Ctrl."""

    def __init__(self, app, key="alt_r", mic=None, on=True):
        self.app, self.presence, self.on, self.alt = app, app.presence, on, key.startswith("alt")
        self.cleaner = TextCleaner(lambda: app.args.model, app.presence.note)
        self.recording = False
        self.todo = queue.Queue()     # (recording, the window it's for)
        self.last = ""
        self.key = PushToTalk(self, mic, keys=KEYS.get(key, (key,)), on=lambda: self.on)
        threading.Thread(target=self._work, daemon=True).start()

    @property
    def frames(self):
        return self.key.frames

    @property
    def busy(self):
        """Is a dictation being recorded or written? Then the model and the voice have to wait with what can wait."""
        return self.recording or self.todo.unfinished_tasks > 0

    def show(self, what, text=""):
        """In the small window at the bottom of the screen: "listening", "writing", "told" (goes away by itself) or "" (gone)."""
        if self.presence.face:
            self.presence.face.pill(what, text)

    def _idle(self):
        """What the tray icon shows, unless something else is going on."""
        if not self.app._in_use():
            self.presence.set("idle")

    # ---- the key
    def on_talk_start(self):
        a, self.recording = self.app, True
        if self.alt:
            pasting.no_menu()     # or letting go of Alt would open the app's menu, and the text would go there
        a.bg_cancel.set()         # the model and the microphone are for you now
        if a.wake is not None:
            a.wake.abort.set()
        a.last_activity = time.time()
        a.talking.set()
        a.abort_followup.set()
        a.speaker.interrupt()
        beep(880, 60)
        self.presence.set("listening", "Dictating (release the key when done)")
        self.show("listening")
        a.show_words(self.frames, at_once=False)
        threading.Thread(target=self._prepare, daemon=True).start()

    def _prepare(self):
        if self.app.args.stt != "ollama" and not self.app.busy.is_set():  # (that would have to wait for this)
            try:
                self.cleaner.prepare(lambda: not self.busy)
            except Exception:
                pass  # then it's read when you're done talking

    def _stopped(self):
        a, self.recording = self.app, False
        a.talking.clear()
        if a.hearing is self.frames:
            a.hearing = None
        a.last_activity = time.time()

    def on_talk_cancel(self):
        """The key was part of a shortcut, such as Alt+F or a sign on a keyboard with AltGr."""
        if self.recording:
            self._stopped()
            if not self.todo.unfinished_tasks:
                self.show("")
            self._idle()

    def on_mic_failed(self, error):
        self._stopped()
        self.show("")
        self.app.on_mic_failed(error)

    def on_talk_end(self, audio):
        window = pasting.front()
        if audio is None or len(audio) < MIC_RATE * 0.3:
            self.on_talk_cancel()
            return
        self.todo.put((audio, window))   # (first, so that it's never not busy in between)
        self._stopped()
        self.show("writing")
        self.presence.set("thinking", "Writing down your dictation")

    def stop_speaking(self):
        """A tap: that's for the app you're in."""

    toggle_dnd = stop_speaking

    # ---- the text
    def _work(self):
        while True:
            audio, window = self.todo.get()
            told = None
            try:
                told = self.write(audio, window)
            except Exception as e:
                self.presence.note(f"[dictation] {type(e).__name__}: {e}")
                told = "That didn't work. Please try again."
            finally:
                self.todo.task_done()
                self.app.read_due = True       # its instructions pushed out what was read ahead
                self.app.last_activity = time.time()
                if not self.busy:  # (or it shows what you're saying now)
                    self.show("told" if told else "", told or "")
                    self._idle()

    def write(self, audio, window):
        """From speech to the text in your app. Returns what you should know when it isn't there, or None."""
        a, began = self.app, time.time()
        with a.stt_lock:
            heard = a.transcribe(audio, a.args.model).strip()
        if not re.search(r"\w", heard):
            missed_tone()
            return "I didn't hear any words."
        transcribed = time.time()
        text = self.last = self.cleaner.clean(heard)
        done = time.time()
        # (how long it took, but never the text: that could be anything)
        self.presence.note(f"[dictation] {len(text.split())} words: heard in {transcribed - began:.1f} s, cleaned up in {done - transcribed:.1f} s")
        self.presence.refresh_menu()
        # the space is for what you dictate or type next
        if pasting.paste(text if text.endswith("\n") else text + " ", window):
            return None
        return "Your text is on the clipboard. Press Ctrl+V where you want it."

    def copy_last(self):
        if self.last:
            pasting.copy(self.last)
