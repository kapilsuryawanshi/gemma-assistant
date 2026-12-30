"""Talking to the language model: every call to Ollama goes through here, apart from speech-to-text
(audio.py) and the calls that load the model (assistant.py).

This file imports nothing from the other parts, so they can all import it freely.
"""

import http.client
import json
import re
import select
import socket
import time
from contextlib import closing
from types import SimpleNamespace

import requests

# Not "localhost": Windows tries its IPv6 address first, where Ollama doesn't listen, and that can cost
# two seconds per call.
OLLAMA = "http://127.0.0.1:11434"
last_answer = {}     # what Ollama said about the last streamed answer: how much it read and wrote, and how fast
chars_per_token = {}  # {model: measured on that answer}. A token is a word or a piece of one
context_sizes = {}  # {model: tokens}, picked in the tray menu. A model that isn't here gets Ollama's own setting

_TOO_LONG = re.compile(r"\((\d+) tokens\) exceeds the available context size \((\d+) tokens\)")


class Interrupted(Exception):
    """A model call was stopped: by you, or because you started talking to the assistant."""


class TooLong(RuntimeError):
    """The request doesn't fit in the model's context window."""

    def __init__(self, needed, room):
        super().__init__(f"This needs {needed:,} tokens, and the context window has room for {room:,}.")
        self.needed, self.room = needed, room


class CutOff(RuntimeError):
    """The reply stopped before it was finished, because the context window was full."""


def full_name(name):
    """Ollama lists 'llama3.2' as 'llama3.2:latest'."""
    return name if ":" in name.rsplit("/", 1)[-1] else name + ":latest"


def what_went_wrong(error, model):
    """What to say when a call to the model failed."""
    if isinstance(error, requests.Timeout) and not isinstance(error, requests.ConnectionError):
        return "Ollama is taking too long to answer. Please try again."
    if isinstance(error, requests.ConnectionError):
        return "I can't reach Ollama, so I can't answer. Please check that it's running."
    if isinstance(error, requests.RequestException):  # it stopped halfway
        return "I lost the connection to Ollama. Please try again."
    if "not found" in str(error) and "model" in str(error):
        return f"Ollama doesn't have the model {model}. You can pick another one in the tray menu."
    return "Sorry, something went wrong. The details are in the console window."


def options(model, **more):
    """The options for a call. Every call has to go through this: when two of them ask for a different
    context size, Ollama loads the whole model again in between."""
    size = context_sizes.get(full_name(model).lower())
    return {**({"num_ctx": size} if size else {}), **more}


def failure(text, status=""):
    """The error for what Ollama answered."""
    if m := _TOO_LONG.search(text):
        return TooLong(int(m[1]), int(m[2]))
    return RuntimeError(f"Ollama error{f' {status}' if status else ''}: {text.strip()[:300]}")


def _check(r):
    if r.status_code >= 400:
        raise failure(r.text, r.status_code)


class _Stoppable(socket.socket):
    """A connection that stops waiting for an answer as soon as cancel is set. It looks every 0.05 seconds, because
    on Windows nothing that another thread does to a connection wakes up the one that waits for it."""

    def __init__(self, sock, cancel):
        """Takes over the connection of sock."""
        timeout = sock.gettimeout()
        super().__init__(sock.family, sock.type, sock.proto, fileno=sock.detach())
        self.settimeout(timeout)
        self.cancel = cancel

    def recv_into(self, *args):
        until = time.monotonic() + self.gettimeout()
        while not select.select([self], [], [], 0.05)[0]:
            if self.cancel.is_set():
                raise Interrupted()
            if time.monotonic() > until:
                raise TimeoutError("timed out")
        return super().recv_into(*args)


def answers(body, cancel=None, timeout=180):
    """What Ollama answers to one chat call, piece by piece: one if it isn't streamed.

    Raises Interrupted as soon as cancel is set, also while it's still reading the question, when nothing has come
    back yet. Closing the connection makes Ollama drop the request, so the model is free at once. (Not with
    requests: that can't be stopped while it waits for an answer.) timeout: seconds without a word from it.
    cancel: a threading.Event, or anything else with is_set()."""
    if cancel is not None and cancel.is_set():
        raise Interrupted()
    connection = http.client.HTTPConnection(OLLAMA.split("//")[1], timeout=timeout)
    try:
        connection.request("POST", "/api/chat", json.dumps(body), {"Content-Type": "application/json"})
        if cancel is not None:
            connection.sock = _Stoppable(connection.sock, cancel)
        with connection.getresponse() as r:
            if r.status >= 400:
                raise failure(r.read().decode("utf-8", "replace"), r.status)
            for line in r:
                if cancel is not None and cancel.is_set():
                    raise Interrupted()
                if not line.strip():
                    continue
                data = json.loads(line)
                if "error" in data:
                    raise failure(str(data["error"]))
                yield data
                if data.get("done"):
                    return
    except (OSError, http.client.HTTPException, ValueError) as e:
        if cancel is not None and cancel.is_set():
            raise Interrupted() from None
        # the same errors as from the calls that go through requests
        kind = (requests.Timeout if isinstance(e, TimeoutError) else requests.exceptions.ChunkedEncodingError
                if isinstance(e, (http.client.IncompleteRead, ValueError)) else requests.ConnectionError)
        raise kind(str(e)) from e
    finally:
        connection.close()


def ollama_chat(model, messages, schema=None, temperature=None, cancel=None, most=None):
    """One chat call. Returns parsed JSON when a schema is given. most: the longest reply, in tokens. cancel: see answers()."""
    body = {"model": model, "messages": messages, "stream": True, "think": False,
            "keep_alive": -1, "options": options(model)}
    if schema is not None:
        body["format"] = schema
        body["options"]["temperature"] = 0
    if temperature is not None:
        body["options"]["temperature"] = temperature
    if most is not None:
        body["options"]["num_predict"] = most
    content = "".join(data.get("message", {}).get("content", "") for data in answers(body, cancel)).strip()
    return json.loads(content) if schema is not None else content


def ollama_json(model, prompt, schema, cancel=None):
    return ollama_chat(model, [{"role": "user", "content": prompt}], schema=schema, cancel=cancel)


def ollama_tools(model, messages, tools, think=False, cancel=None):
    """One chat call in which the model may call functions. Returns [(name, arguments), ...], empty
    when it called none. cancel: see answers().

    It's streamed, because a model that calls nothing writes an answer instead. That one isn't used
    (the real answer comes from the conversation), so the call is stopped at its first words."""
    body = {"model": model, "messages": messages, "tools": tools, "stream": True, "think": think,
            # a call is short; without a limit, a confused model can go on for minutes
            "keep_alive": -1, "options": options(model, temperature=0, num_predict=1000 if think else 300)}
    calls = []
    with closing(answers(body, cancel)) as pieces:
        for data in pieces:
            message = data.get("message", {})
            calls += [c.get("function", {}) for c in message.get("tool_calls") or []]
            if message.get("content", "").strip():
                break
    return [(c.get("name"), c.get("arguments") or {}) for c in calls]


def stream_chat(model, messages, cancel=None, think=False):
    """Yield text fragments from Ollama as they're generated.
    When cancel is set, there are no more of them (see answers()).
    think: let the model think first (only for one that can; Ollama refuses it for others). The
    thoughts aren't passed on. If they use up all the room and no answer comes, it's asked again
    without thinking.

    Raises CutOff after the last fragment if the context window was full before the answer was done."""
    body = {"model": model, "messages": messages, "stream": True, "think": think,
            "keep_alive": -1, "options": options(model)}
    answered, end = False, {}
    try:
        with closing(answers(body, cancel, timeout=300)) as pieces:
            for data in pieces:
                content = data.get("message", {}).get("content", "")
                answered = answered or bool(content.strip())
                yield content
                if data.get("done"):
                    end = data
    except Interrupted:
        return
    if think and not answered:
        yield from stream_chat(model, messages, cancel)
        return
    last_answer.clear()
    last_answer.update({k: v for k, v in end.items() if k != "message"})
    if end.get("prompt_eval_count") and not any(m.get("images") for m in messages):
        chars_per_token[model] = sum(len(m["content"]) for m in messages) / end["prompt_eval_count"]
    if end.get("done_reason") == "length":
        raise CutOff("the context window is full")


def read_ahead(model, messages, stop=None):
    """Lets the model read these messages now. Ollama remembers that, so an answer to messages that start
    the same way comes sooner. True when it has read all of it.

    When stop() says so, it's stopped. What it has read by then isn't lost: the next call goes on from there."""
    body = {"model": model, "messages": messages, "stream": False, "think": False, "keep_alive": -1,
            "options": options(model, num_predict=1)}
    try:
        for _ in answers(body, SimpleNamespace(is_set=stop) if stop else None):
            pass
    except Interrupted:
        return False
    return True


def all_on_graphics_card(model):
    """Is the whole model on the graphics card? If not, it uses the processor too, and slows down what else
    runs there, such as Whisper. False when Ollama doesn't say."""
    try:
        r = requests.get(f"{OLLAMA}/api/ps", timeout=5)
        r.raise_for_status()
        loaded = r.json().get("models") or []
    except (requests.RequestException, ValueError):
        return False
    m = next((m for m in loaded if m["name"].lower() == full_name(model).lower()), {})
    return bool(m.get("size")) and m.get("size_vram", 0) >= m["size"]


def tokens(model, messages):
    """About how many tokens the words in these messages are."""
    return int(sum(len(m["content"]) for m in messages) / chars_per_token.get(model, 3.8))


def context_room(model):
    """The context window this model is loaded with, in tokens, or None if it isn't loaded or Ollama
    doesn't say."""
    try:
        r = requests.get(f"{OLLAMA}/api/ps", timeout=5)
        r.raise_for_status()
        loaded = r.json().get("models") or []
    except (requests.RequestException, ValueError):
        return None
    return next((m.get("context_length") for m in loaded if m["name"].lower() == full_name(model).lower()), None)


def ollama_embed(model, texts, timeout):
    """One vector (of length 1) per text. On the processor, so it takes no graphics memory from the
    chat model."""
    r = requests.post(f"{OLLAMA}/api/embed", timeout=timeout, json={
        "model": model, "input": texts, "keep_alive": -1, "options": {"num_gpu": 0}})
    _check(r)
    return r.json()["embeddings"]


def is_loaded(model):
    """Does Ollama have this model in memory now?"""
    r = requests.get(f"{OLLAMA}/api/ps", timeout=10)
    r.raise_for_status()
    return full_name(model).lower() in [m["name"].lower() for m in r.json().get("models") or []]
