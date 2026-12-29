"""Speech of any length for speech-to-text that takes about 30 seconds at a time.

Whisper and Ollama's audio input both hear at most 30 seconds in one go. So a longer recording is split,
in the quietest moment around there, which is nearly always between two words. A piece that's complete
is written out once, while you're still talking, and remembered: the live words only need the last piece
again, and when you're done only that one is left to do, however long you talked.
"""

import collections
import hashlib

import numpy as np

RATE = 16000                 # samples per second, as in audio.py
LONGEST = 28 * RATE          # one piece at most; the engines stop at 30 s
SPLIT_FROM, SPLIT_TO = 14 * RATE, 26 * RATE  # where a piece may end, so what's left is never just a scrap
PAUSE = int(0.3 * RATE)      # the quietest stretch this long is where it's split
STEP = int(0.02 * RATE)
SILENT = 0.03                # a piece that never gets louder than this part of the loudest one has no words in it
REMEMBERED = 400             # finished pieces kept: more than two hours of talking


def loudness(samples):
    """How loud it is in each STEP."""
    n = len(samples) // STEP
    steps = samples[:n * STEP].reshape(n, STEP).astype(np.float32)
    return np.sqrt(np.mean(steps ** 2, axis=1))


def split_at(samples):
    """Where the first piece of a too long recording ends: the middle of its quietest moment. It only depends on
    the first SPLIT_TO samples, so it stays the same while the recording grows."""
    size = PAUSE // STEP
    energy = np.convolve(loudness(samples[SPLIT_FROM:SPLIT_TO]) ** 2, np.ones(size), "valid")
    return SPLIT_FROM + (int(np.argmin(energy)) + size // 2) * STEP


def pieces(samples):
    """The recording in pieces an engine can take. All but the last are final, also if it's still growing."""
    found = []
    while len(samples) > LONGEST:
        end = split_at(samples)
        found.append(samples[:end])
        samples = samples[end:]
    return found + [samples]


class LongSpeech:
    """Speech-to-text for recordings of any length, made from one that takes a piece at a time.
    transcribe(samples, model) gives the text; its .live, if it has one, is a quicker way for the live words."""

    def __init__(self, transcribe):
        self.transcribe = transcribe
        self.quick = getattr(transcribe, "live", transcribe)
        self.known = collections.OrderedDict()  # (model, a finished piece's fingerprint): its text

    def __call__(self, samples, model=None):
        return self._text(samples, model, self.transcribe)

    def live(self, samples, model=None):
        """The words so far, while you're still talking."""
        return self._text(samples, model, self.quick)

    def prepare(self, samples, model=None):
        """Write out the finished pieces only: for when the live words aren't shown."""
        for piece in pieces(samples)[:-1]:
            self._finished(piece, model)

    def _text(self, samples, model, last_way):
        parts = pieces(samples)
        peaks = [loudness(p).max(initial=0) for p in parts]
        texts = []
        for i, (piece, peak) in enumerate(zip(parts, peaks)):
            if len(parts) > 1 and peak <= SILENT * max(peaks):
                continue  # Whisper makes up words for a silent piece, such as "Thank you."
            texts.append(last_way(piece, model) if i == len(parts) - 1 else self._finished(piece, model))
        return " ".join(t.strip() for t in texts if t and t.strip())

    def _finished(self, piece, model):
        key = model, hashlib.blake2b(piece.tobytes(), digest_size=16).digest()
        if key not in self.known:
            self.known[key] = self.transcribe(piece, model)
            while len(self.known) > REMEMBERED:
                self.known.popitem(last=False)
        return self.known[key]
