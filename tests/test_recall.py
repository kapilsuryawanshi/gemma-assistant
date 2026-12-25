"""Finding memory notes by meaning and by exact words, with a stand-in for the embedding model: each text becomes a vector
of which subjects it mentions."""
import math
from unittest import mock

import pytest

import memory
import recall

SUBJECTS = [("priya", "sister", "birthday"), ("kafka", "work"), ("rent", "money")]


def vector(text):
    v = [float(any(w in text.lower() for w in words)) for words in SUBJECTS] + [0.1]
    size = math.sqrt(sum(x * x for x in v))
    return [x / size for x in v]


@pytest.fixture
def ollama(monkeypatch):
    """The stand-in: .texts is what was embedded, .loaded the models in memory."""
    fake = mock.Mock(texts=[], loaded={"chat", recall.EMBED_MODEL}, pushes_out=set(), error=None)

    def embed(model, texts, timeout):
        if fake.error:
            raise RuntimeError(fake.error)
        fake.texts += texts
        fake.loaded -= fake.pushes_out
        return [vector(t.split(recall.QUESTION)[-1]) for t in texts]
    monkeypatch.setattr(recall, "ollama_embed", embed)
    monkeypatch.setattr(recall, "is_loaded", lambda model: model in fake.loaded)
    fake.chat = mock.Mock(return_value={"files": ["money.md"]})
    monkeypatch.setattr(memory, "ollama_chat", fake.chat)
    monkeypatch.setattr(memory, "ollama_json", fake.chat)
    return fake


@pytest.fixture
def mem(home, ollama):
    home.write_topic("family.md", ["[2026-12-01 10:00] Has a sister named Priya."])
    home.write_topic("work.md", ["[2026-12-01 10:00] Uses Kafka."])
    home.write_topic("money.md", ["[2026-12-01 10:00] Pays rent on the 5th."])
    home.write_index([], {"family.md": "Relatives.", "work.md": "Job.", "money.md": "Bills."})
    return memory.Memory(home, "chat", mock.Mock(), "Jarvis")


def test_finds_the_topic_without_asking_the_chat_model(mem, ollama):
    mem.search.prepare()
    assert list(mem.select_topics("When is Priya's birthday?")) == ["family.md"]
    assert mem.recent_topics == {"family.md": ["Has a sister named Priya."]}
    assert not ollama.chat.called


def test_opens_every_topic_that_comes_close(mem):
    mem.search.prepare()
    assert set(mem.select_topics("Kafka or the rent?")) == {"work.md", "money.md"}


def test_opens_nothing_when_no_note_fits(mem, monkeypatch):
    mem.search.prepare()
    monkeypatch.setattr(recall, "ollama_embed", lambda model, texts, timeout: [[0.0] * 4 for _ in texts])
    assert mem.select_topics("Who wrote Hamlet?") == {}


def test_a_follow_up_is_read_with_what_came_before_it(mem, ollama):
    mem.search.prepare()
    assert list(mem.select_topics("And when is it?", "Priya has a party.")) == ["family.md"]
    ollama.texts.clear()
    mem.select_topics("How does Kafka store messages?", "Priya has a party.")  # a new subject
    assert not any("Priya" in t for t in ollama.texts)


def test_only_new_notes_are_embedded_again(mem, ollama, home):
    mem.search.prepare()
    ollama.texts.clear()
    home.write_topic("work.md", ["[2026-12-01 10:00] Uses Kafka.", "[2026-12-02 10:00] Has a money review."])
    mem.select_topics("What about the rent?")
    assert [t for t in ollama.texts if t.startswith(recall.NOTE)] == [recall.NOTE + "work: Has a money review."]


def test_a_forgotten_note_is_no_longer_found(mem, home):
    mem.search.prepare()
    home.write_topic("family.md", ["[2026-12-01 10:00] Has a garden."])
    assert "family.md" not in mem.select_topics("Where is Kafka used at work?")
    assert not any("Priya" in text for text in mem.search.vectors)


def test_the_chat_model_picks_until_the_notes_are_read(mem, ollama):
    assert list(mem.select_topics("When is Priya's birthday?")) == ["money.md"]
    assert ollama.chat.called


def test_without_the_embedding_model_the_chat_model_picks(mem, ollama):
    ollama.error = 'Ollama error 404: {"error":"model \\"embeddinggemma\\" not found, try pulling it first"}'
    mem.search.prepare()
    assert "ollama pull embeddinggemma" in mem.presence.note.call_args[0][0]
    assert list(mem.select_topics("When is Priya's birthday?")) == ["money.md"]


def test_a_failure_later_on_falls_back_to_the_chat_model(mem, ollama):
    mem.search.prepare()
    ollama.error = "timed out"
    assert list(mem.select_topics("When is Priya's birthday?")) == ["money.md"]
    ollama.error = None
    assert list(mem.select_topics("When is Priya's birthday?")) == ["family.md"]


def test_it_steps_aside_if_the_chat_model_gets_pushed_out(mem, ollama):
    ollama.loaded.discard("chat")  # not loaded yet at the start, so this can't be seen then
    mem.search.prepare()
    assert mem.search.ready
    ollama.loaded.add("chat")
    ollama.pushes_out = {"chat"}
    mem.select_topics("When is Priya's birthday?")
    assert not mem.search.ready
    assert list(mem.select_topics("When is Priya's birthday?")) == ["money.md"]  # the chat model again


def test_only_the_notes_that_fit_go_along(mem, home):
    home.write_topic("family.md", ["[2026-12-01 10:00] Has a sister named Priya.", "[2026-12-02 10:00] An uncle likes golf."])
    mem.search.prepare()
    assert mem.notes_block(mem.select_topics("What is Priya up to?")) == (
        "Notes on family: (noted 2026-12-01) Has a sister named Priya.")


def test_an_exact_word_finds_a_note_that_its_meaning_does_not(mem, home, monkeypatch):
    home.write_topic("work.md", [f"[2026-12-01 10:00] The review of PAY-{n} is planned." for n in range(400, 420)])
    monkeypatch.setattr(recall, "ollama_embed", lambda model, texts, timeout: [[0.5] for _ in texts])  # all alike
    mem.search.prepare()
    picked = mem.select_topics("What's the status of pay-417?")
    assert "The review of PAY-417 is planned." in picked["work.md"]
    assert next(iter(picked)) == "work.md"


def test_naming_a_topic_brings_its_newest_notes(mem, home):
    home.write_topic("money.md", [f"[2026-12-01 10:00] Bought item {n}." for n in range(20)])
    mem.search.prepare()
    picked = mem.select_topics("How is my money?")["money.md"]
    assert len(picked) >= recall.MOST_NAMED and picked[-1] == "Bought item 19."


CORE = [f"[2026-12-01 10:00] Fact {n}." for n in range(memory.CORE_KEPT)] + ["[2026-12-01 10:00] Sister Priya calls daily."]


def test_only_the_first_core_facts_always_go_along(mem, home):
    home.write_index(CORE, home.read_index()[1])
    assert "Priya" in mem.core_block()  # nothing can be searched yet, so all of them do
    mem.search.prepare()
    assert "Fact 7." in mem.core_block() and "Priya" not in mem.core_block()
    assert "More about them: (noted 2026-12-01) Sister Priya calls daily." in mem.notes_block(
        mem.select_topics("How is Priya?"))


def test_a_note_forgotten_since_it_was_picked_is_not_used(mem, home):
    mem.search.prepare()
    mem.select_topics("How is Priya?")
    home.write_topic("family.md", ["[2026-12-01 10:00] Has a garden."])
    assert mem.notes_block(mem.recent_topics) == ""


def test_the_console_says_what_is_used(mem):
    assert mem.describe({"work.md": ["a", "b"], "money.md": ["c"]}) == "3 notes (work 2, money 1)"


def test_words():
    assert recall.words("What are my plans for Priya's bikes?") == {"plan", "priya", "bik"}
    assert "pay-417" in recall.words("PAY-417, please")
