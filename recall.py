"""Finds the memory notes a question needs, by meaning and by exact words, without asking the chat model.

A small embedding model turns every note, and what you say, into a list of numbers (a vector) that are
close together when the meaning is. Comparing them takes a few hundredths of a second, where the chat
model needs seconds to read the list of topics and write down its choice. It runs on the processor, so
the graphics memory stays free for the chat model.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import re
import threading
from collections import Counter
from contextlib import contextmanager

import numpy as np

from ollama_client import is_loaded, ollama_embed

EMBED_MODEL = "embeddinggemma"
# How this model wants a question and a note to be written (from its model card)
QUESTION, NOTE = "task: search result | query: ", "title: none | text: "
MIN_SCORE = 0.2      # below this, a note has nothing to do with what was said
MARGIN = 0.2         # the other notes must come this close to the best one
WORD_BONUS = 0.2     # for a note with the same words, most for words that few notes have ("PAY-417")
MOST_NOTES = 10      # notes per question
MOST_NAMED = 15      # more of them when a topic itself is named: "how is my health?"
BATCH = 32           # notes embedded per call
# "And what about hers?", "how long until it?": only clear together with what was said before
LEANS_BACK = re.compile(r"^\W*(?:and|but|so|also|what about|how about)\b|"
                        r"\b(?:it|its|that|those|these|they|them|their|he|him|his|she|her|hers|one|ones|there|then)\b", re.I)


# Words that say nothing about the subject
COMMON = set("a an and are about am any as at be been but by can could did do does for from had has have he her his how "
             "i if in into is it its just know like me mine my need of on or our she should so tell that the their them "
             "they this to us was we were what what's when where which who who's whose why will with would you your".split())


def words(text):
    """The words that matter in a text, without endings like 's' (so 'plan' and 'plans' are the same)."""
    out = set()
    for w in re.findall(r"\w+(?:[-'\u2019]\w+)*", text.lower()):
        w = re.sub(r"['\u2019]s$", "", w)
        if w not in COMMON:
            out.add(w if len(w) < 4 or w[0].isdigit() else re.sub(r"(?:es|s)$", "", w))
    return out


def _name(topic):
    return topic[:-3].replace("-", " ")


class NoteSearch:
    def __init__(self, notes, chat_model, presence, model=EMBED_MODEL):
        """notes(): {topic file: its notes, without their dates}. chat_model(): the one in use now."""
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
        self.presence.note(f"[memory] the chat model picks whole topics, which is slower ({why})")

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
        """[(topic file, note, the text to embed)]"""
        return [(t, note, f"{NOTE}{_name(t)}: {note}") for t, notes in self.notes().items() for note in notes]

    def _embed(self, texts, timeout):
        return np.array(ollama_embed(self.model, texts, timeout), dtype=np.float32)

    def _embed_notes(self, texts, timeout):
        """Embeds the notes that are new since last time, and drops the ones that are gone."""
        wanted = {text for *_, text in texts}
        self.vectors = {t: v for t, v in self.vectors.items() if t in wanted}
        new = sorted(wanted - self.vectors.keys())
        for i in range(0, len(new), BATCH):
            self.vectors.update(zip(new[i:i + BATCH], self._embed(new[i:i + BATCH], timeout)))

    def find(self, said, before=""):
        """{topic file: [notes]} for the notes that fit what was said, the best topic first, or None if this
        can't tell right now (then the chat model has to pick). before: what you said just before it, for
        follow-up questions."""
        if not self.ready or not self.lock.acquire(blocking=False):
            return None  # not there, or still reading the notes
        try:
            texts = self._texts()
            if not texts:
                return {}
            questions = [said[:1500]]
            if before and LEANS_BACK.search(said):
                questions.append(before[-500:] + " " + said[:1500])
            with self._keeping_chat_model():
                self._embed_notes(texts, timeout=15)
                asked = self._embed([QUESTION + q for q in questions], timeout=15)
            meaning = (np.stack([self.vectors[text] for *_, text in texts]) @ asked.T).max(axis=1)
        finally:
            self.lock.release()
        scores = meaning + WORD_BONUS * self._same_words(texts, words(" ".join(questions)))
        # measured from the best meaning: one shared word must not shut out what fits better
        floor = max(MIN_SCORE, float(meaning.max()) - MARGIN)
        picked = [i for i in np.argsort(-scores) if scores[i] >= floor][:MOST_NOTES]
        spoken = words(said)
        for topic in dict.fromkeys(t for t, *_ in texts):
            if words(_name(topic)) & spoken:  # its newest notes come last
                more = [i for i, (t, *_) in enumerate(texts) if t == topic and i not in picked]
                picked += more[-MOST_NAMED:]
        found = {}
        for i in picked:
            found.setdefault(texts[i][0], []).append(int(i))
        return {t: [texts[i][1] for i in sorted(which)] for t, which in found.items()}

    @staticmethod
    def _same_words(texts, asked):
        """0 to 1 for each note: how many of the words asked for it has, where a rare one counts most."""
        has = [words(note) for _, note, _ in texts]
        count = Counter(w for ws in has for w in ws)
        return np.array([min(1.0, sum(1 / count[w] for w in asked & ws)) for ws in has])


# ---- are two short descriptions about the same thing?
ALIKE = "task: sentence similarity | query: "
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|march|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept(?:ember)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE = re.compile(rf"\b({_MONTH}) (\d{{1,2}})(?:st|nd|rd|th)?\b|\b(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?({_MONTH})\b", re.I)
# When something is, or how long it has lasted. Left out, because it says little about what it is: with it,
# "Exam next week" is as close to "Presentation next week" as to "AWS exam".
_WHEN = re.compile(
    r"^\d\d:\d\d |\b(?:(?:scheduled |due |coming up )?(?:on|for|in|at|by|since) )?(?:the |this |next |last )?(?:"
    rf"{_DATE.pattern}|(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|{_MONTH}(?= *[.,]|$)|"
    r"(?:\d+|a|one|two|three|four|five|six|a few) (?:minutes?|hours?|days?|weeks?|months?)\b|"
    r"\d{1,2}(?::\d\d)? ?[ap]\.?m\b\.?|\d{1,2}(?:st|nd|rd|th)\b|(?:today|tomorrow|tonight|yesterday)\b|"
    r"(?<=this |next |last )(?:week|month|year)\b)", re.I)
KIN = {"son": "son", "boy": "son", "daughter": "daughter", "girl": "daughter", "wife": "wife", "husband": "husband",
        "mother": "mother", "mum": "mother", "mom": "mother", "father": "father", "dad": "father",
        "brother": "brother", "sister": "sister", "grandmother": "grandmother", "grandma": "grandmother",
        "grandfather": "grandfather", "grandpa": "grandfather", "uncle": "uncle", "aunt": "aunt"}
_SOMEONE = {*KIN, "kid", "child", "children", "parent", "partner", "friend", "family", "cousin", "name", "named", "called"}


def relatives(text):
    """Which relatives it names: your son, your mother."""
    return {KIN[w] for w in words(text) & KIN.keys()}


def _core(text):
    """The text without its dates and times."""
    short = re.sub(r"\s+", " ", _WHEN.sub(" ", text)).strip(" .,")
    return short if len(short) > 2 else text


def _days(text):
    return {((m[1] or m[4])[:3].lower(), int(m[2] or m[3])) for m in _DATE.finditer(text)}


def about_someone(text):
    """Does it only say who, and not what's going on ("Wife", "Wife Meera", "Son's name is Arun")?"""
    names = {w.lower() for w in re.findall(r"(?<=\s)[A-Z]\w+", re.sub(r"['\u2019]s\b", "", text.strip()))}
    return bool(words(text) & _SOMEONE) and not words(text) - _SOMEONE - {next(iter(words(n)), n) for n in names}


class Likeness:
    """How alike short descriptions are, 0 to 1: by meaning with the embedding model, or by their words
    while that isn't there."""

    def __init__(self, search=None):
        """search: the NoteSearch, which knows whether the embedding model can be used."""
        self.search, self.vectors, self.lock = search, {}, threading.Lock()

    def scores(self, texts, others):
        """For each of the texts, a list with its likeness to each of the others."""
        meaning = self._by_meaning([_core(t) for t in texts], [_core(o) for o in others])
        out = []
        for i, text in enumerate(texts):
            out.append([self._score(text, other, None if meaning is None else float(meaning[i][j]))
                        for j, other in enumerate(others)])
        return out

    @staticmethod
    def _score(a, b, meaning):
        if relatives(a) and relatives(b) and not relatives(a) & relatives(b):
            return 0.0  # your son and your daughter are both sick: two things
        if len(a) < 80 and len(b) < 80 and _days(a) and _days(b) and not _days(a) & _days(b):
            return 0.0  # the dentist on the 18th and the doctor on the 20th
        x, y = words(_core(a)), words(_core(b))
        few = min(x, y, key=len)
        if few - _SOMEONE and few <= x and few <= y:
            return max(0.85, meaning or 0)  # "Dentist appointment" and "Dentist appointment at the new clinic"
        return len(x & y) / max(len(x | y), 1) if meaning is None else meaning

    def _by_meaning(self, texts, others):
        if not (self.search and self.search.ready):
            return None
        wanted = {*texts, *others}
        try:
            with self.lock:
                if len(self.vectors) > 1000:
                    self.vectors = {}
                if new := sorted(wanted - self.vectors.keys()):
                    for i in range(0, len(new), BATCH):
                        part = new[i:i + BATCH]
                        self.vectors.update(zip(part, self.search._embed([ALIKE + t[:1000] for t in part], timeout=15)))
                return np.stack([self.vectors[t] for t in texts]) @ np.stack([self.vectors[o] for o in others]).T
        except Exception:
            return None  # Ollama can't be reached: by their words
