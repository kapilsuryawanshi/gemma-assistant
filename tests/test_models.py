"""The tray menu's list of models, and switching to another one."""

import queue
import threading
from types import SimpleNamespace

import pytest

import assistant
import models

TAGS = {"models": [
    {"name": "full:2b", "capabilities": ["completion", "vision", "audio", "tools", "thinking"]},
    {"name": "all-minilm:latest", "capabilities": ["embedding"]},
    {"name": "Gemma3:4b", "capabilities": ["completion", "vision"]},
    {"name": "big:cloud", "capabilities": ["completion", "tools"], "remote_host": "https://ollama.com:443"},
    {"name": "old-ollama:1b"},
]}


def answer(data):
    return SimpleNamespace(raise_for_status=lambda: None, json=lambda: data, status_code=200, text="")


@pytest.fixture
def ollama(monkeypatch):
    monkeypatch.setattr(models.requests, "get", lambda *_, **__: answer(TAGS))
    monkeypatch.setattr(models.requests, "post", lambda *_, **__: answer({"capabilities": ["completion"]}))


def test_the_list_has_the_models_you_can_talk_to(ollama, monkeypatch):
    monkeypatch.setattr(models.os, "name", "posix")
    assert [models.label(m) for m in models.installed_models()] == [
        "big:cloud  -  tools | no vision, no thinking | runs in the cloud",
        "full:2b  -  vision, tools, thinking, audio",
        "Gemma3:4b  -  vision | no tools, no thinking", "old-ollama:1b  -  no vision, no tools, no thinking"]


def test_the_menu_is_only_refreshed_when_the_list_changed(ollama, monkeypatch):
    changes = []
    m = models.Models(on_change=lambda: changes.append(1))
    m.look()
    m.look()
    assert changes == [1]

    def down(*_, **__):
        raise models.requests.ConnectionError
    monkeypatch.setattr(models.requests, "get", down)
    m.look()
    assert changes == [1] and m.able("full:2b", "thinking") and m.able("gemma3:4b", "tools") is False  # Ollama is restarting: the list stays


@pytest.mark.parametrize("asked, saved, starts", [
    ("", None, "gemma4:e2b"), ("", "full:2b", "full:2b"), ("", "removed:7b", "gemma4:e2b"),
    ("mistral", "full:2b", "mistral")])
def test_which_model_it_starts_with(ollama, asked, saved, starts):
    assert models.starting_model(asked, saved) == starts


def test_the_saved_model_is_kept_when_ollama_is_not_up_yet(monkeypatch):
    def down(*_, **__):
        raise models.requests.ConnectionError
    monkeypatch.setattr(models.requests, "get", down)
    assert models.starting_model("", "full:2b") == "full:2b"


@pytest.fixture
def jarvis(home, monkeypatch):
    a = object.__new__(assistant.Assistant)
    a.home, a.args = home, SimpleNamespace(model="gemma4:e2b", tool_model="")
    a.presence = SimpleNamespace(note=lambda *_: None, set=lambda *_: None, refresh_menu=lambda: None)
    a.memory, a.convo, a.reminders = (SimpleNamespace(model="gemma4:e2b") for _ in range(3))
    a.models = models.Models(on_change=lambda: None)
    a.models.found = [{"name": "gemma3:4b", "can": ["completion", "vision"], "cloud": False}]
    a.jobs, a.talking, a.wake_listening = queue.Queue(), threading.Event(), threading.Event()
    a._vision = True
    a.said, a.calls = [], []
    a.say_fixed = a.said.append
    monkeypatch.setattr(assistant, "unload", lambda m: a.calls.append(("unload", m)))
    monkeypatch.setattr(assistant, "load", lambda m: a.calls.append(("load", m)) or 1.5)
    return a


def switch(a):
    while not a.jobs.empty():
        kind, name = a.jobs.get()
        assert kind == "model"
        a.switch_model(name)


def test_switching_changes_the_model_everywhere_and_is_remembered(jarvis):
    jarvis.pick_model("gemma3:4b")
    assert jarvis.args.model == "gemma4:e2b"  # not in the middle of an answer
    switch(jarvis)
    assert jarvis.calls == [("unload", "gemma4:e2b"), ("load", "gemma3:4b")]
    assert {jarvis.args.model, jarvis.memory.model, jarvis.convo.model, jarvis.reminders.model} == {"gemma3:4b"}
    assert jarvis._vision is None and jarvis.home.load_settings()["model"] == "gemma3:4b"
    assert jarvis.said == ["I'm on gemma3 4b now. It can't set reminders or think before it answers, though."]


def test_only_the_last_of_several_picks_is_loaded(jarvis):
    for name in ("a:1b", "b:1b", "gemma3:4b"):
        jarvis.pick_model(name)
    switch(jarvis)
    assert jarvis.calls == [("unload", "gemma4:e2b"), ("load", "gemma3:4b")]


def test_picking_the_model_in_use_does_nothing(jarvis):
    jarvis.pick_model("gemma4:e2b")
    switch(jarvis)
    assert not jarvis.calls and not jarvis.said


def test_a_model_that_does_not_load_changes_nothing(jarvis, monkeypatch):
    def fail(_):
        raise RuntimeError("not enough memory")
    monkeypatch.setattr(assistant, "load", fail)
    jarvis.pick_model("gemma3:4b")
    switch(jarvis)
    assert jarvis.args.model == jarvis.memory.model == "gemma4:e2b" and jarvis._vision is True
    assert "model" not in jarvis.home.load_settings()
    assert jarvis.said == ["I couldn't load gemma3 4b, so I'm staying with gemma4 e2b."]


def test_it_does_not_talk_over_you_when_the_model_is_ready(jarvis):
    jarvis.pick_model("gemma3:4b")
    jarvis.talking.set()
    switch(jarvis)
    assert jarvis.args.model == "gemma3:4b" and not jarvis.said


def test_the_model_that_picks_functions_stays_loaded(jarvis):
    jarvis.args.tool_model = "gemma4:e2b"
    jarvis.pick_model("gemma3:4b")
    switch(jarvis)
    assert jarvis.calls == [("load", "gemma3:4b")]
