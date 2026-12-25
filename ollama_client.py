"""Talking to the language model: every call to Ollama goes through here, apart from speech-to-text
(audio.py) and the calls that load the model (assistant.py).

This file imports nothing from the other parts, so they can all import it freely.
"""

import json

import requests

# Not "localhost": Windows tries its IPv6 address first, where Ollama doesn't listen, and that can cost
# two seconds per call.
OLLAMA = "http://127.0.0.1:11434"


class Interrupted(Exception):
    """A background model call was stopped because you started talking to the assistant."""


def ollama_chat(model, messages, schema=None, temperature=None, cancel=None):
    """One chat call. Returns parsed JSON when a schema is given.

    With a cancel event (background memory work only), the reply is streamed and the call
    stops as soon as the event is set. Closing the connection makes Ollama drop the request,
    so the GPU is free for you at once instead of finishing a memory update first.
    """
    body = {"model": model, "messages": messages, "stream": cancel is not None, "think": False,
            "keep_alive": -1, "options": {}}
    # No num_ctx here on purpose: every call (including transcription, which can't set it)
    # must use the same context size, or Ollama reloads the whole model between calls.
    if schema is not None:
        body["format"] = schema
        body["options"]["temperature"] = 0
    if temperature is not None:
        body["options"]["temperature"] = temperature
    if cancel is None:
        r = requests.post(f"{OLLAMA}/api/chat", json=body, timeout=180)
        r.raise_for_status()
        content = r.json()["message"]["content"]
    else:
        if cancel.is_set():
            raise Interrupted()
        content = ""
        with requests.post(f"{OLLAMA}/api/chat", json=body, stream=True, timeout=180) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if cancel.is_set():
                    raise Interrupted()  # leaving the 'with' closes the connection
                if not line:
                    continue
                data = json.loads(line)
                if "error" in data:
                    raise RuntimeError(f"Ollama error: {data['error']}")
                content += data.get("message", {}).get("content", "")
                if data.get("done"):
                    break
    content = content.strip()
    return json.loads(content) if schema is not None else content


def ollama_json(model, prompt, schema, cancel=None):
    return ollama_chat(model, [{"role": "user", "content": prompt}], schema=schema, cancel=cancel)


def ollama_tools(model, messages, tools, think=False):
    """One chat call in which the model may call functions. Returns [(name, arguments), ...], empty
    when it called none.

    It's streamed, because a model that calls nothing writes an answer instead. That one isn't used
    (the real answer comes from the conversation), so the call is stopped at its first words."""
    body = {"model": model, "messages": messages, "tools": tools, "stream": True, "think": think,
            # a call is short; without a limit, a confused model can go on for minutes
            "keep_alive": -1, "options": {"temperature": 0, "num_predict": 1000 if think else 300}}
    calls = []
    with requests.post(f"{OLLAMA}/api/chat", json=body, stream=True, timeout=180) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama error {r.status_code}: {r.text.strip()[:300]}")
        for line in r.iter_lines():
            if not line:
                continue
            data = json.loads(line)
            if "error" in data:
                raise RuntimeError(f"Ollama error: {data['error']}")
            message = data.get("message", {})
            calls += [c.get("function", {}) for c in message.get("tool_calls") or []]
            if data.get("done") or message.get("content", "").strip():
                break  # leaving the 'with' closes the connection, and Ollama stops writing
    return [(c.get("name"), c.get("arguments") or {}) for c in calls]


def stream_chat(model, messages, cancel=None, think=False):
    """Yield text fragments of the model's reply as they are generated.

    With a cancel event, generation stops as soon as it's set (closing the connection makes
    Ollama drop the request).
    think: let the model think first (only for one that can; Ollama refuses it for others). The
    thoughts aren't passed on. If they use up all the room and no answer comes, it's asked again
    without thinking."""
    body = {"model": model, "messages": messages, "stream": True, "think": think,
            "keep_alive": -1}
    answered = False
    with requests.post(f"{OLLAMA}/api/chat", json=body, stream=True, timeout=300) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama error {r.status_code}: {r.text.strip()[:300]}")
        for line in r.iter_lines():
            if cancel is not None and cancel.is_set():
                return
            if not line:
                continue
            data = json.loads(line)
            if "error" in data:
                raise RuntimeError(f"Ollama error: {data['error']}")
            content = data.get("message", {}).get("content", "")
            answered = answered or bool(content.strip())
            yield content
            if data.get("done"):
                break
    if think and not answered:
        yield from stream_chat(model, messages, cancel)


def ollama_embed(model, texts, timeout):
    """One vector (of length 1) per text. On the processor, so it takes no graphics memory from the
    chat model."""
    r = requests.post(f"{OLLAMA}/api/embed", timeout=timeout, json={
        "model": model, "input": texts, "keep_alive": -1, "options": {"num_gpu": 0}})
    if r.status_code >= 400:
        raise RuntimeError(f"Ollama error {r.status_code}: {r.text.strip()[:300]}")
    return r.json()["embeddings"]


def is_loaded(model):
    """Does Ollama have this model in memory now?"""
    r = requests.get(f"{OLLAMA}/api/ps", timeout=10)
    r.raise_for_status()
    names = [m["name"].lower() for m in r.json().get("models") or []]
    return model.lower() in names or f"{model}:latest".lower() in names
