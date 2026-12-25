"""Thinking before an answer: for one answer, or turned on and off."""

import json
from types import SimpleNamespace

import pytest

import ollama_client
from thinking import Thinking
from toolbox import Toolbox


def switch(on=False, able=True):
    saved = []
    t = Thinking(on, saved.append, lambda: able)
    t.saved = saved
    return t


@pytest.mark.parametrize("text", [
    "Think carefully: should I take on this project?", "Should I take this on? Think it through.",
    "Take your time, what's the best order for these?", "I want you to think hard about this one",
    "Think step by step, how many days is that?", "Can you think about it carefully and tell me?",
    "Think about this before you answer, is it worth it?", "Think before you answer: which one is cheaper?"])
def test_thinking_for_one_answer(text):
    t = switch()
    assert t.wanted(text) and not t.on
    assert not switch(able=False).wanted(text)


@pytest.mark.parametrize("text", [
    "What do you think about this?", "I need to think carefully about this", "I think it over every night",
    "My manager told me to think twice", "I don't think so", "What's the weather like?", "I'm thinking of moving"])
def test_no_thinking_when_it_was_not_asked_for(text):
    assert not switch().wanted(text)


@pytest.mark.parametrize("text", ["Quick answer: what's 15 percent of 80?", "Don't think too hard, which one?",
                                  "Without thinking, name a color", "Just answer quickly, is it Tuesday?"])
def test_a_quick_answer_while_it_is_on(text):
    assert switch(on=True).wanted("I don't think that's right, is it?")
    assert not switch(on=True).wanted(text)


@pytest.mark.parametrize("text, on", [
    ("Turn thinking on", True), ("Please turn on your thinking mode.", True), ("enable reasoning", True),
    ("Turn off thinking", False), ("switch the thinking off again", False), ("Thinking off.", False),
    ("Stop thinking so long before you answer", False), ("No more thinking please, just answer.", False)])
def test_turning_it_on_and_off_without_the_model(text, on):
    t = switch(on=not on)
    assert t.command(text) and t.on is on and t.saved == [on]


def test_a_model_that_cannot_think_is_not_turned_on():
    t = switch(able=False)
    assert "can't think first" in t.command("Turn thinking on") and not t.on and not t.saved


@pytest.mark.parametrize("text", ["Always think before you answer", "I want you to stop thinking so much before you reply",
                                  "I'd like you to always think first", "From now on, no more thinking"])
def test_any_other_wording_goes_to_the_model(text):
    t = switch(on="top" in text or "no more" in text)
    box = Toolbox(lambda _m, tools: [("set_thinking", {"on": not t.on})])
    box.register(t)
    before = t.on
    assert box.command(text) is None and box.use_tools(text) and t.on is not before


@pytest.mark.parametrize("text", ["What do you think I should start with?", "I always think first and act later",
                                  "Add stop by the bank to my tasks", "Turn on the lights, I think"])
def test_other_talk_does_not_ask_the_model(text):
    assert not switch().about(text)


@pytest.fixture
def stream(monkeypatch):
    sent = []

    def post(_url, json=None, **_):
        sent.append(json["think"])
        lines = replies[json["think"]]
        return SimpleNamespace(status_code=200, iter_lines=lambda: iter(lines))

    class Reply:
        def __init__(self, r):
            self.r = r

        def __enter__(self):
            return self.r

        def __exit__(self, *_):
            return False

    replies = {}
    monkeypatch.setattr(ollama_client.requests, "post", lambda *a, **k: Reply(post(*a, **k)))
    return replies, sent


def line(done=False, **message):
    return json.dumps({"message": message, "done": done}).encode()


def test_the_thoughts_are_not_part_of_the_answer(stream):
    replies, sent = stream
    replies[True] = [line(thinking="Hmm", content=""), line(content="Yes."), line(done=True, content="")]
    assert "".join(ollama_client.stream_chat("m", [], think=True)) == "Yes." and sent == [True]


def test_it_answers_without_thinking_when_the_thoughts_took_all_the_room(stream):
    replies, sent = stream
    replies[True] = [line(thinking="Hmm", content=""), line(done=True, content="")]
    replies[False] = [line(done=True, content="Yes.")]
    assert "".join(ollama_client.stream_chat("m", [], think=True)) == "Yes." and sent == [True, False]
