"""Forgetting in your own words, and questions about what it remembers."""
import queue
import threading
import types
from datetime import datetime
from unittest.mock import MagicMock

import pytest

import assistant
from conversation import Conversation
from memory import Memory
from routines import Routines
from toolbox import Toolbox

NAP = "[2026-12-28 22:00] Sam's uncle sleeps at 2 p.m. every day."
SWIM = "[2026-12-20 10:00] Sam's uncle goes swimming on Saturdays."
NUTS = "[2026-12-01 10:00] Is allergic to peanuts."


@pytest.fixture
def app(home):
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.args = home, "Jarvis", types.SimpleNamespace(model="m", ask_tokens=9999, checkin=30, timings=False, no_learn=True)
    a.presence, a.said = MagicMock(face=None), []
    a.speaker = types.SimpleNamespace(cancelled=threading.Event(), reset=lambda: None, wait=lambda: None, say=a.said.append)
    a.memory, a.convo = Memory(home, "m", a.presence, "Jarvis"), Conversation(home, "m", a.presence, "Jarvis")
    home.write_topic("family.md", [NAP, SWIM])
    home.write_topic("health.md", [NUTS])
    home.write_index(["[2026-12-01 10:00] Name is Sam."], {"family.md": "Relatives.", "health.md": "Health."})
    a.background, a.ask_history, a.asked = queue.Queue(), [], []
    a._checkin_gap, a.copy_on, a.reminders = lambda: 60, False, MagicMock(pending=lambda: [])
    a.toolbox = Toolbox(lambda messages, tools: a.asked.append(messages) or [])
    a.toolbox.register(Routines(home.routines_path))
    a.say_fixed = lambda text, copy=False: a.said.append(text)
    return a


def say(app, text):
    app.said.clear()
    app.handle_text(text)
    return " ".join(app.said)


def notes(app):
    return [n for t in app.home.read_index()[1] for n in app.home.topic_facts(t)]


@pytest.mark.parametrize("text", [
    "forget about sleeping time of my uncle.", "Can you forget my uncle's sleep schedule?",
    "Please delete the note about when my uncle sleeps", "Remove my uncle's sleeping time from your memory"])
def test_the_note_is_found_in_other_words(app, text):
    assert say(app, text).startswith("Okay, I've forgotten 1 thing: Sam's uncle sleeps at 2 p.m. every day.")
    assert notes(app) == [SWIM, NUTS]
    assert "again" in say(app, "Undo that") and notes(app) == [NAP, SWIM, NUTS]


def by_meaning(app, monkeypatch, score):
    app.memory.search.ready = True
    monkeypatch.setattr(app.memory.care.likeness, "scores",
                        lambda texts, others: [[score if "peanut" in t else 0.1 for _ in others] for t in texts])


def test_a_note_that_means_the_same(app, monkeypatch):
    by_meaning(app, monkeypatch, 0.76)
    assert "Is allergic to peanuts" in say(app, "Forget about my nut trouble") and NUTS not in notes(app)


@pytest.mark.parametrize("answer, kept", [("Yes, please", False), ("No", True), ("What's for lunch?", True)])
def test_it_asks_when_it_is_not_sure(app, monkeypatch, answer, kept):
    by_meaning(app, monkeypatch, 0.65)
    monkeypatch.setattr(assistant, "stream_chat", lambda *_a, **_k: iter(["Soup."]))
    monkeypatch.setattr(app.memory, "select_topics", lambda *_a, **_k: {})
    assert "closest I have is: Is allergic to peanuts. Should I forget that?" in say(app, "Forget about my nut trouble")
    assert NUTS in notes(app)
    say(app, answer)
    assert (NUTS in notes(app)) == kept
    app.handle_text = None
    assert app._forget_answer("yes") is None  # it only waits for one answer


def test_nothing_like_it(app):
    assert say(app, "Forget about my trip to Japan") == assistant.NOT_FOUND and len(notes(app)) == 3


def test_what_is_forgotten_leaves_the_conversations(app):
    app.convo.summary = "Sam likes tea. Sam's uncle sleeps at 2 PM."
    app.convo.add("My uncle sleeps at 2 pm", "Sweet dreams to him.")
    app.convo.add("What's for lunch?", "Soup.")
    app.ask_history = [{"role": "user", "content": "[Time: 1 | my uncle sleeps at 2 p.m.]\n\nShorter"}, {"role": "assistant", "content": "Ok."},
                       {"role": "user", "content": "When does my uncle sleep?"}, {"role": "assistant", "content": "At 2."}]
    say(app, "Forget about my uncle's sleeping time")
    assert [t["content"] for t in app.convo.turns] == ["What's for lunch?", "Soup."] and app.convo.summary == "Sam likes tea."
    assert [m["content"] for m in app.ask_history] == ["Shorter", "Ok."]
    job, about = app.background.get_nowait()
    assert job == "forget" and about("Sam: my uncle sleeps at 2") and not about("My uncle swims well")


def test_forgetting_in_the_bar(app):
    app.presence.face, shown = MagicMock(), []
    app.presence.face.bar_stream, app.ask_cancel, app.bar_reads = shown.append, threading.Event(), False
    app.handle_ask({"instruction": "forget about sleeping time of my uncle."})
    assert shown[0].startswith("Okay, I've forgotten 1 thing") and NAP not in notes(app)
    assert not app.ask_history  # or the journal would write it down
    app.handle_ask({"instruction": "forget about my trip to Japan"})
    assert shown[1] == assistant.NOT_FOUND


@pytest.mark.parametrize("text", ["Do you remember my uncle's sleeping schedule?", "Do you remember my schedule for swimming?"])
def test_a_question_about_memories_goes_to_the_notes(app, monkeypatch, text):
    sent = []
    monkeypatch.setattr(assistant, "stream_chat", lambda _m, messages, **_k: sent.extend(messages) or iter(["At 2 PM."]))
    monkeypatch.setattr(app.memory, "select_topics", lambda *_a, **_k: {"family.md": ["Sam's uncle sleeps at 2 p.m. every day."]})
    for name in ("system_prompt", "_screen_result"):
        monkeypatch.setattr(app, name, lambda *_: "" if name == "system_prompt" else None)
    assert say(app, text) == "At 2 PM." and not app.asked
    assert "sleeps at 2 p.m." in sent[-1]["content"] and "nothing noted" in sent[-1]["content"]


@pytest.mark.parametrize("text, answer", [
    ("What are your memories about my uncle?", "I have this noted: Your uncle sleeps at 2 p.m. every day. Your uncle goes swimming on Saturdays."),
    ("What do you remember about my uncle's sleep schedule?", "I have this noted: Your uncle sleeps at 2 p.m. every day."),
    ("What do you remember about my mum?", "I have this noted: Mother Anita lives in Pune. Anita likes jazz."),
    ("What do you remember about my aunt?", "I have nothing noted about your aunt.")])
def test_notes_are_read_out_as_they_are(app, text, answer):
    app.home.write_topic("general.md", ["[2026-12-01 10:00] Mother Anita lives in Pune.", "[2026-12-01 10:00] Anita likes jazz."])
    app.home.write_index(app.home.read_index()[0], {**app.home.read_index()[1], "general.md": "Other."})
    assert say(app, text) == answer and not app.asked


def test_a_note_about_somebody_else_is_no_answer(app, monkeypatch):
    by_meaning(app, monkeypatch, 0.65)  # "you sleep badly", when you ask about your aunt's sleep
    assert say(app, "What do you remember about my aunt's sleep?") == "I have nothing noted about your aunt's sleep."


def test_a_relative_who_may_be_in_a_note_by_another_word(app):
    assert app.memory.notes_about("my son") == []
    app.home.write_topic("family.md", ["[2026-12-01 10:00] Has two kids, Leo and Ada."])
    assert app.memory.notes_about("my son") is None  # the model works it out


def test_a_note_in_your_own_words_is_read_back(app):
    say(app, "Remember that my aunt is a pilot")
    assert say(app, "What do you remember about my aunt?") == "I have this noted: Your aunt is a pilot."


@pytest.mark.parametrize("text, memory", [
    ("What are your memories about my uncle?", True), ("What do you know about my sister?", True), ("Do you remember my wife's birthday?", True),
    ("Do you remember my tasks?", False), ("What do you know about Kafka?", False), ("What's my uncle's sleep schedule?", False)])
def test_which_questions_are_about_memory(text, memory):
    assert assistant.asks_memory(text) == memory


@pytest.mark.parametrize("text, routine", [("What's my uncle's sleep schedule?", False), ("What's on my schedule?", True),
                                           ("Schedule a weekly review", True), ("What are my routines?", True)])
def test_a_schedule_of_somebody_else_is_no_routine(home, text, routine):
    assert Routines(home.routines_path).about(text) == routine


def test_the_summary_starts_over_when_something_was_forgotten_meanwhile(app, monkeypatch):
    for i in range(8):
        app.convo.add(f"q{i}", f"a{i}")

    def model(*_):
        app.convo.forget(lambda text: text == "q0")
        return {"summary": "with q0", "entries": []}
    monkeypatch.setattr("conversation.ollama_json", model)
    app.convo.compact()
    assert app.convo.summary == "" and app.convo.turns[0]["content"] == "q1"
