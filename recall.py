"""Finds the memory topics a question needs, by meaning, without asking the chat model.

A small embedding model turns every note, and what you say, into a list of numbers (a vector) that are
close together when the meaning is. Comparing them takes a few hundredths of a second, where the chat
model needs seconds to read the list of topics and write down its choice. It runs on the processor, so
the graphics memory stays free for the chat model.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import re
import threading
from contextlib import contextmanager

import numpy as np

from ollama_client import is_loaded, ollama_embed

EMBED_MODEL = "embeddinggemma"
# How this model wants a question and a note to be written (from its model card)
QUESTION, NOTE = "task: search result | query: ", "title: none | text: "
MIN_SCORE = 0.2      # below this, a note has nothing to do with what was said
MARGIN = 0.12        # a second or third topic must come this close to the best one
BATCH = 32           # notes embedded per call
# "And what about hers?", "how long until it?": only clear together with what was said before
LEANS_BACK = re.compile(r"^\W*(?:and|but|so|also|what about|how about)\b|"
                        r"\b(?:it|its|that|those|these|they|them|their|he|him|his|she|her|hers|one|ones|there|then)\b", re.I)


class TopicSearch:
    def __init__(self, notes, chat_model, presence, model=EMBED_MODEL):
        """notes(): {topic file: [its description, *its notes]}. chat_model(): the one in use now."""
        self.notes, self.chat_model, self.presence, self.model = notes, chat_model, presence, model
        self.lock = threading.Lock()  # held while notes are being embedded
        self.vectors = {}             # note text -> its vector
        self.ready = False            # until then, and when the model can't be used, find() returns None
        self.fits_with = None         # the chat model that's known to stay loaded next to this one

    def prepare(self):
        """Embeds all notes, so the first question doesn't wait for it. Runs in the background."""
        try:
            with self.lock, self._keeping_chat_model():
                self.ready = True  # (taken back when the chat model was pushed out)
                self._embed_notes(self._texts(), timeout=300)
        except Exception as e:
            self._turn_off(f"to make this faster, run this once and start me again: ollama pull {self.model}"
                           if "not found" in str(e) else str(e))

    def _turn_off(self, why):
        self.ready = False
        self.presence.note(f"[memory] the chat model picks the topics, which is slower ({why})")

    @contextmanager
    def _keeping_chat_model(self):
        """Stops using this model if Ollama throws the chat model out for it (OLLAMA_MAX_LOADED_MODELS=1,
        say): loading that again for every answer would be far slower than what this saves."""
        chat = self.chat_model()
        if self.fits_with == chat:
            yield
            return
        before = is_loaded(chat)
        yield
        if before and is_loaded(chat):
            self.fits_with = chat
        elif before:
            self._turn_off(f"Ollama doesn't keep {self.model} loaded next to {chat}")

    def _texts(self):
        """[(topic file, text to embed)]"""
        return [(t, f"{NOTE}{t[:-3].replace('-', ' ')}: {text}")
                for t, texts in self.notes().items() for text in texts]

    def _embed(self, texts, timeout):
        return np.array(ollama_embed(self.model, texts, timeout), dtype=np.float32)

    def _embed_notes(self, texts, timeout):
        """Embeds the notes that are new since last time, and drops the ones that are gone."""
        wanted = {text for _, text in texts}
        self.vectors = {t: v for t, v in self.vectors.items() if t in wanted}
        new = sorted(wanted - self.vectors.keys())
        for i in range(0, len(new), BATCH):
            self.vectors.update(zip(new[i:i + BATCH], self._embed(new[i:i + BATCH], timeout)))

    def find(self, said, before="", most=3):
        """The topic files that fit what was said, best first, or None if this can't tell right now (then
        the chat model has to pick). before: what you said just before it, for follow-up questions."""
        if not self.ready or not self.lock.acquire(blocking=False):
            return None  # not there, or still reading the notes
        try:
            texts = self._texts()
            if not texts:
                return []
            questions = [QUESTION + said[:1500]]
            if before and LEANS_BACK.search(said):
                questions.append(QUESTION + before[-500:] + " " + said[:1500])
            with self._keeping_chat_model():
                self._embed_notes(texts, timeout=15)
                asked = self._embed(questions, timeout=15)
            scores = (np.stack([self.vectors[text] for _, text in texts]) @ asked.T).max(axis=1)
        finally:
            self.lock.release()
        best = {}
        for (topic, _), score in zip(texts, scores):
            best[topic] = max(best.get(topic, -1.0), float(score))
        ranked = sorted(best.items(), key=lambda x: -x[1])
        floor = max(MIN_SCORE, ranked[0][1] - MARGIN)
        return [t for t, score in ranked if score >= floor][:most]
