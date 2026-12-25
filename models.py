"""The tray menu's "Model" list: which Ollama models there are, which one is in use, and switching.

A switch waits its turn behind what the assistant is doing (Assistant.jobs), so no answer starts with one
model and ends with another. The old model is taken out of memory first: models are kept loaded for good
(keep_alive -1), and two of them often don't fit on one graphics card.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import os
import threading
import time

import requests

from ollama_client import OLLAMA, context_sizes, failure, full_name, options

DEFAULT_MODEL = "gemma4:e2b"
NEEDED = ("vision", "tools", "thinking")  # what the assistant can make use of
CONTEXT_CHOICES = (4096, 8192, 16384, 32768)  # tokens
LOOK_EVERY = 30  # seconds between looks for models you've added to or removed from Ollama


def same_model(a, b):
    return full_name(a).lower() == full_name(b).lower()


def spoken_name(name):
    """'gemma4:e2b' -> 'gemma4 e2b', 'someone/llama3.2:latest' -> 'llama3.2'."""
    return name.rsplit("/", 1)[-1].removesuffix(":latest").replace(":", " ")


def installed_models():
    """[{name, can, cloud, most}] of the models that can hold a conversation, by name. can: what Ollama says it
    can do ("vision", "tools", "thinking", "audio"), or None if it doesn't say. most: the largest
    context window it can have, or None. Raises if Ollama can't be reached."""
    r = requests.get(f"{OLLAMA}/api/tags", timeout=10)
    r.raise_for_status()
    found = []
    for m in r.json().get("models") or []:
        can = m.get("capabilities")
        if not isinstance(can, list):  # an older Ollama only tells per model
            try:
                r = requests.post(f"{OLLAMA}/api/show", json={"model": m["name"]}, timeout=10)
                r.raise_for_status()
                can = r.json().get("capabilities")
            except (requests.RequestException, ValueError):
                can = None
        if not isinstance(can, list):
            can = None
        elif "completion" not in can:
            continue  # it only makes embeddings or pictures
        found.append({"name": m["name"], "can": can, "cloud": bool(m.get("remote_host")),
                      "most": (m.get("details") or {}).get("context_length")})
    return sorted(found, key=lambda m: m["name"].lower())


def load(model):
    """Gets a model ready, and keeps it loaded. Returns how many seconds that took."""
    started = time.time()
    r = requests.post(f"{OLLAMA}/api/generate", json={"model": model, "keep_alive": -1, "options": options(model)},
                      timeout=300)
    if r.status_code >= 400:
        raise failure(r.text, r.status_code)
    return time.time() - started


def unload(model):
    """Takes a model out of memory. If it's still answering, Ollama does it right after that."""
    try:
        requests.post(f"{OLLAMA}/api/generate", json={"model": model, "keep_alive": 0}, timeout=30)
    except requests.RequestException:
        pass  # then it just stays loaded


class Models:
    def __init__(self, on_change):
        """on_change() is called when the list is different from before."""
        self.on_change = on_change
        self.found = None   # see installed_models; None until Ollama has answered
        self.wanted = None  # the model picked last: with several quick picks, only that one is loaded

    def watch(self):
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while True:
            self.look()
            time.sleep(LOOK_EVERY)

    def look(self):
        try:
            found = installed_models()
        except Exception:
            return  # Ollama isn't running: keep what was there
        if found != self.found:
            self.found = found
            self.on_change()

    def get(self, name):
        """What's known about an installed model, or None."""
        return next((m for m in self.found or [] if same_model(m["name"], name)), None)


    def able(self, name, ability):
        """Can this model do that ("thinking", ...)? None if that isn't known."""
        if self.found is None:
            self.look()
        model = self.get(name)
        return None if model is None or model["can"] is None else ability in model["can"]


# ---- the context window: how much a model can read at once (your words, notes, the conversation, a picture)
def context_size(name):
    """The size picked for this model, or None for Ollama's own setting."""
    return context_sizes.get(full_name(name).lower())


def set_context_size(name, size):
    if size:
        context_sizes[full_name(name).lower()] = size
    else:
        context_sizes.pop(full_name(name).lower(), None)


def load_context_sizes(saved):
    """The sizes from settings.json, without anything in there that isn't one."""
    context_sizes.clear()
    for name, size in (saved.items() if isinstance(saved, dict) else ()):
        if isinstance(size, int) and not isinstance(size, bool) and size >= 1024:
            set_context_size(name, size)


def context_label(size):
    return f"{size // 1024}k" if size else "Ollama's default"


def room_for(tokens, most=None):
    """The smallest choice that has room for this many tokens and an answer, or None."""
    return next((c for c in CONTEXT_CHOICES if c >= tokens + 500 and (not most or c <= most)), None)


def missing(model):
    """What the assistant needs and this model can't do."""
    return [] if model["can"] is None else [a for a in NEEDED if a not in model["can"]]


def label(model):
    """A model's line in the menu: its name, then what it can do, and what it lacks."""
    can = [a for a in (*NEEDED, "audio") if a in (model["can"] or ())]
    notes = [", ".join(can)] if can else []
    if lacks := missing(model):
        notes.append("no " + ", no ".join(lacks))
    if model["cloud"]:
        notes.append("runs in the cloud")
    # Windows puts what comes after a tab in a column of its own
    return model["name"] + (("\t" if os.name == "nt" else "  -  ") + " | ".join(notes) if notes else "")


def starting_model(asked, saved):
    """The model to start with: --model, else the one picked in the tray last time (if it's still in
    Ollama), else the default."""
    if asked:
        return asked
    if not saved or same_model(saved, DEFAULT_MODEL):
        return DEFAULT_MODEL
    try:
        there = any(same_model(m["name"], saved) for m in installed_models())
    except Exception:
        return saved  # Ollama isn't up yet, so this can't be told
    if not there:
        print(f"{saved} isn't in Ollama any more, so this starts with {DEFAULT_MODEL}.")
    return saved if there else DEFAULT_MODEL
