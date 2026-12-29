"""What it asks you about (care.json): one entry for each thing, and what you close stays closed.

The embedding model is replaced by a list of what's alike; tests/eval_care.py tries the real one."""

import json
import types
from datetime import datetime, timedelta

import pytest

import assistant
from care import Care, was_said
from checkins import Checkins, Topic
from memory import Memory
from recall import Likeness, about_someone
from tasks import Tasks

SICK, FEVER, DENTIST = "Son is sick for three days.", "My son had a fever.", "Dentist appointment on January 18th at 1 p.m."


class Alike(Likeness):
    """Everything about the son's illness is alike; the rest goes by its words."""

    def scores(self, texts, others):
        def ill(t):
            return any(w in t.lower() for w in ("sick", "fever", "unwell", "son is better"))
        by_words = super().scores(texts, others)
        return [[0.9 if ill(t) and ill(o) else s for o, s in zip(others, row)] for t, row in zip(texts, by_words)]


@pytest.fixture
def care(home):
    return Care(home, Alike())


def item(about, **more):
    return {"about": about, "ask": "How is it going?", "offer": "", "importance": 2, "noted": "2026-12-24 10:00",
            "asks": 0, "last_asked": "", **more}


def write(home, *items):
    home.care_path.write_text(json.dumps({"seeded": True, "items": list(items)}), encoding="utf-8")


def abouts(items):
    return [i["about"] for i in items]


NOW = datetime(2026, 12, 25, 9)


# ---------------------------------------------------------------- one entry for each thing

def test_the_duplicates_in_a_file_are_merged_and_stay_closed(home, care):
    write(home, item(DENTIST, asks=2, done="2026-12-24 19:57"), item(SICK, asks=3, done="2026-12-24 19:24"),
          item("Wife"), item("Wife Meera."), item(SICK, noted="2026-12-24 20:25", asks=1, last_asked="2026-12-24 19:51"),
          item("Dentist appointment"), item(DENTIST))
    before = home.care_path.read_text(encoding="utf-8")
    assert care.tidy(NOW) == 5
    assert care.open_items(NOW) == [] and len(care.closed_items()) == 2
    assert next(i for i in care.closed_items() if "Son" in i["about"])["asks"] == 3
    assert (home.root / "care.before-merge.json").read_text(encoding="utf-8") == before
    assert care.tidy(NOW) == 0 and care.seeded


def test_open_duplicates_leave_one_open(home, care):
    write(home, item("Exam", asks=1), item("Exam on Tuesday", asks=2, noted="2026-12-24 12:00"), item("Trip to Lisbon"))
    care.tidy(NOW)
    assert [(i["about"], i["asks"]) for i in care.open_items(NOW)] == [("Exam on Tuesday", 2), ("Trip to Lisbon", 0)]


def test_the_same_thing_in_other_words_is_refreshed(care):
    assert care.add([item(SICK)]) == [SICK]
    assert care.add([item(FEVER)]) == []
    assert abouts(care.open_items(NOW)) == [FEVER]


def test_a_person_is_not_something_to_ask_about(care):
    assert care.add([item("Wife"), item("Wife Meera."), item("Wife is sick")]) == ["Wife is sick"]


@pytest.mark.parametrize("text, someone", [
    ("Wife", True), ("Wife Meera.", True), ("Has a son named Arun.", True), ("Son is sick", False), ("Exam", False),
    ("Dentist appointment", False), ("Wife's birthday", False)])
def test_about_someone(text, someone):
    assert about_someone(text) is someone


@pytest.mark.parametrize("a, b", [
    (SICK, "Daughter is sick"), (SICK, "Wife is sick"), ("Dentist appointment on January 18", "Dentist appointment on March 3"),
    ("Exam next week", "Presentation next week"), ("Trip to Lisbon", "Trip to Tokyo")])
def test_different_things(a, b):
    assert Likeness().scores([a], [b])[0][0] < 0.5


def test_old_entries_go_but_not_what_it_must_not_ask_about(home, care):
    long_ago = f"{NOW - timedelta(days=40):%Y-%m-%d %H:%M}"
    write(home, item("Exam", noted=long_ago, done=long_ago), item("Trip to Lisbon", noted=long_ago),
          item("The divorce", noted=long_ago, done=long_ago, why="asked"), item(DENTIST, done="2026-12-20 10:00"))
    care.tidy(NOW)
    with care.lock:
        assert abouts(care._load()["items"]) == ["The divorce", DENTIST]


# ---------------------------------------------------------------- closed is closed

def test_closing_takes_all_the_entries_about_it(home, care):
    write(home, item(SICK), item(FEVER), item("Exam"))
    assert care.close("my son's fever") == [SICK, FEVER]
    assert abouts(care.open_items(NOW)) == ["Exam"]


def test_it_only_comes_back_when_it_happens_again(care):
    care.add([item(SICK)])
    care.close(SICK, "asked")
    assert care.add([item(FEVER)]) == []
    assert care.add([item(FEVER)], again=lambda old, now: False) == []
    assert care.open_items() == []
    assert care.add([item(FEVER)], again=lambda old, now: (old, now) == (SICK, FEVER)) == [FEVER]
    assert [(i["about"], i["asks"], i.get("why")) for i in care.open_items(NOW)] == [(FEVER, 0, None)]


def test_what_is_left_to_talk_about(care):
    lines = ["18:00 Tested the wake word.", "19:00 Planned a trip, and the son has a fever."]
    assert care.not_closed(lines) == lines
    care.close(SICK, create=True)
    assert care.not_closed(lines) == lines[:1]


def test_only_your_own_words_are_news(care):
    said = ["My son has a fever since Monday", "What helps against a cold?"]
    assert was_said("son has a fever", said)
    assert not was_said("How is your dentist appointment", said)
    assert not was_said("What helps against a cold?", said)
    assert care.comes_from({"about": SICK, "said": ""}, said)
    assert not care.comes_from({"about": DENTIST, "said": ""}, said)


@pytest.fixture
def memory(home, monkeypatch):
    """learn(what you said, what the model finds, what it says is over, whether to ask again)"""
    m = Memory(home, "m", types.SimpleNamespace(note=lambda *_, **__: None), "Jarvis")
    m.care.likeness = Alike()

    def learn(said, *found, over=(), answer="nothing"):
        def model(_model, _prompt, schema, _cancel=None):
            wanted = schema["properties"]
            if "things" in wanted:
                return {"things": [{"number": n, "state": "over"} for n in over]}
            return {"answer": answer} if "answer" in wanted else {"facts": [], "care": list(found)}
        monkeypatch.setattr("memory.ollama_json", model)
        m.learn_from([(said, "How is your son? Is the fever coming down?")])
        return abouts(m.care.open_items())
    m.learn = learn
    return m


def test_the_assistants_own_question_is_not_learned(memory):
    assert memory.learn("What's the weather like?", {"about": SICK, "said": "How is your son?"}) == []
    assert memory.learn("My son is sick", {"about": SICK, "said": "My son is sick"}) == [SICK]


def test_better_closes_it_in_the_same_breath(memory):
    memory.learn("My son is sick", {"about": SICK, "said": "My son is sick"})
    assert memory.learn("My son was sick but he's fine now", {"about": SICK, "said": "My son was sick"}, over=[1, 7]) == []
    assert memory.learn("My son is sick again", {"about": SICK, "said": "My son is sick again"}, answer="happening_again") == [SICK]


# ---------------------------------------------------------------- "forget about ..."

def test_forgetting_also_stops_the_questions_and_undo_brings_both_back(home, memory):
    home.write_topic("family.md", ["Has a son named Arun.", "Had to stay home, the boy was unwell."])
    home.write_index(["Name is Kapil."], {"family.md": "Relatives."})
    memory.care.add([item(SICK), item("Exam")])
    assert memory.forget("my son's fever, he's fine now") == ["Had to stay home, the boy was unwell."]
    assert memory.stopped_asking == [SICK] and abouts(memory.care.open_items()) == ["Exam"]
    assert home.topic_facts("family.md") == ["Has a son named Arun."]
    memory.unforget()
    assert abouts(memory.care.open_items()) == [SICK, "Exam"] and len(home.topic_facts("family.md")) == 2


def test_forget_about_my_son_does_not_forget_that_you_have_one(home, memory):
    home.write_topic("family.md", ["Has a son named Arun.", "Son is sick."])
    home.write_index(["Name is Kapil."], {"family.md": "Relatives."})
    memory.care.add([item(SICK)])
    assert memory.forget("my son") == ["Son is sick."]
    assert memory.care.open_items() == []


def test_a_note_that_was_forgotten_is_not_picked_up_from_a_past_day(home, memory):
    home.write_topic("work.md", ["Has a security review on March 13."])
    home.write_index(["Name is Kapil."], {"work.md": "Work."})
    memory.forget("the security review")
    assert memory.care.not_closed(["10:00 Prepared the security review.", "11:00 Lunch."]) == ["11:00 Lunch."]
    memory.unforget()
    assert memory.care.closed_items() == []


# ---------------------------------------------------------------- what you say

@pytest.fixture
def checkins(home, care):
    care.add([item(SICK, importance=3), item(DENTIST)])
    c = Checkins(home.checkins_path, Tasks(home.tasks_path), care=care, recent=lambda: c.talk)
    c.talk = []

    def ask():
        care.mark_asked(SICK)
        c.raised(Topic("care", "care:son", 72, "", about=SICK, care=item(SICK)), "How is your son?")
        c.talk = [{"role": "assistant", "content": "How is your son?"}]
    c.ask = ask
    return c


@pytest.mark.parametrize("said", ["Forget about this.", "Forget it", "You can forget about this now", "Don't ask me again", "Okay, forget that please"])
def test_a_plain_no_after_the_question(checkins, care, said):
    checkins.ask()
    assert "won't bring that up" in checkins.command(said)
    assert abouts(care.open_items()) == [DENTIST]


def test_also_when_the_question_was_answered_first(checkins, care):
    checkins.ask()
    checkins.command("He slept well")
    assert SICK in checkins.command("Forget about it")
    assert abouts(care.open_items()) == [DENTIST]


def test_forget_it_about_nothing_closes_nothing(checkins, care):
    checkins.talk = [{"role": "assistant", "content": "Paris is the capital of France."}]
    assert checkins.command("Forget it") is None and len(care.open_items()) == 2


@pytest.mark.parametrize("said, tool, arguments", [
    ("He is better now and you forget about this now", "note_answer", {"state": "finished"}),
    ("He's fine, stop asking me about it", "not_now", {"how_long": "today"}),  # what's said counts, not 'today'
    ("He's fine now", "note_answer", {"state": "finished"}),
])
def test_an_answer_that_closes_it(checkins, care, said, tool, arguments):
    checkins.ask()
    checkins.command(said)
    next(t for t in checkins.tools if t.name == tool).run(arguments)
    assert abouts(care.open_items()) == [DENTIST]


def test_not_today_keeps_it_open(checkins, care):
    checkins.ask()
    assert "today" in checkins.command("Not today")
    assert len(care.open_items()) == 2


@pytest.mark.parametrize("said, about, left", [
    ("Please stop asking me about my son's fever", "son's fever", [DENTIST]),
    ("My son is better, so forget about it", "it", [DENTIST]),
    ("I don't want to hear about the dentist any more", "dentist appointment", [SICK]),
    ("No need to keep asking about the divorce", "the divorce", [SICK, DENTIST]),
    ("Stop asking about that", "the football match", [SICK, DENTIST]),  # made up by the model
])
def test_stop_asking_at_any_time(checkins, care, said, about, left):
    assert checkins.command(said) is None and checkins.about(said)
    next(t for t in checkins.tools if t.name == "stop_asking").run({"about": about})
    assert abouts(care.open_items()) == left
    assert ("the divorce" in abouts(care.closed_items())) == (about == "the divorce")


@pytest.mark.parametrize("said", [
    "I always forget the milk", "Don't forget about the dentist", "Don't let me forget it", "I don't ask him about work",
    "Don't ask me about it today", "Stop reminding me about the vendor", "My son is sick"])
def test_other_talk_does_not_look_like_it(checkins, said):
    checkins.command(said)
    assert "stop_asking" not in [t.name for t in checkins.tools]


# ---------------------------------------------------------------- it doesn't come back from somewhere else

def test_notes_about_it_are_not_raised(checkins, care):
    today = f"{NOW:%Y-%m-%d}"
    checkins._change(lambda d: d.update(scanned=today + " 08:00", briefed=today, important=[
        {"note": "Son has a fever.", "day": today, "ask": "How is he?"}, {"note": "The contract is due.", "day": today, "ask": "Ready?"}]))

    def raised():
        return [t.about for t in checkins._candidates(checkins._load(), NOW) if t.kind == "note"]
    assert raised() == ["Son has a fever.", "The contract is due."]
    care.close(SICK)
    assert raised() == ["The contract is due."] and not any("fever" in f for f in checkins.facts(NOW))


def test_the_greeting_gets_nothing_about_it(home):
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.sent, a.goals = home, "Jarvis", [], None
    a.args, a.screen_on = types.SimpleNamespace(model="m"), False
    a.presence = types.SimpleNamespace(note=lambda *_, **__: None)
    a.speaker = types.SimpleNamespace(cancelled=types.SimpleNamespace(is_set=lambda: False))
    a.reminders = types.SimpleNamespace(pending=lambda: [])
    a.memory, a._checkin_gap = Memory(home, "m", a.presence, "Jarvis"), lambda: 60
    a.memory.care.likeness = Alike()
    a.memory.care.mark_seeded()
    a.convo = assistant.Conversation(home, "m", a.presence, "Jarvis")
    a.convo.summary = "The son had a fever. The wake word works."
    a.convo.add("My son has a fever", "Poor him.")
    a.convo.add("The deck is finished", "Well done.")
    a.memory.recent_topics = {"family.md": ["Son is sick.", "Plays chess."]}
    home.write_topic("family.md", ["Son is sick.", "Plays chess."])
    home.write_index(["Name is Kapil.", "Son is sick."], {"family.md": "Relatives."})
    yesterday = datetime.now().date() - timedelta(days=1)
    home.journal.mkdir()
    (home.journal / f"{yesterday}.md").write_text("- 18:00 The son was unwell.\n- 19:00 Tested the microphone.\n", encoding="utf-8")
    a.speak_reply = lambda messages, **_: a.sent.append("\n".join(m["content"] for m in messages)) or "Hi"

    a.proactive("morning", 0)
    assert "fever" in a.sent[0] and "unwell" in a.sent[0]
    a.memory.care.close(SICK, create=True)
    a.proactive("morning", 0)
    assert not any(w in a.sent[1] for w in ("fever", "Son is sick", "was unwell"))
    assert [w for w in ("wake word", "deck", "chess", "microphone") if w not in a.sent[1]] == []
