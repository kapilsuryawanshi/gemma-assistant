"""Forgetting memories by voice: what is matched, what is left alone, and getting notes back.

Runs without a microphone, speakers or a model: the audio and hotkey libraries that assistant.py
imports are replaced by stand-ins when they can't be loaded here."""
import importlib
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for _name in ("sounddevice", "piper", "pynput"):
    try:
        importlib.import_module(_name)
    except Exception:  # not installed, no PortAudio, or no display
        sys.modules[_name] = mock.MagicMock()

import assistant  # noqa: E402
from memory import fact_text, forget_words, note_matches, surely_same_word  # noqa: E402

CORE = ["Name is Kapil.", "[2026-12-01 10:00] Lives in the city of Pune."]
WORK = ["[2026-12-01 10:00] Works with Kafka.", "[2026-12-02 10:00] Has a security review on March 13.",
        "[2026-12-03 10:00] Has a planning day on March 3."]
FAMILY = ["[2026-12-01 10:00] Has a sister named Priya.", "[2026-12-04 10:00] Priya's birthday is in June."]


@pytest.fixture
def bot(tmp_path):
    """Just enough of the assistant to handle a sentence, with everything it says kept in .said"""
    home = assistant.Home(tmp_path / "home", tmp_path)
    home.write_topic("work.md", WORK)
    home.write_topic("family.md", FAMILY)
    home.write_index(CORE, {"work.md": "Job and projects.", "family.md": "Relatives."})
    b = assistant.Assistant.__new__(assistant.Assistant)
    b.home, b.presence, b.said = home, mock.MagicMock(face=None), []
    b.memory = assistant.Memory(home, "no-model", b.presence, "Gemma")
    b.toolbox = assistant.Toolbox(None)
    b.convo, b.background = assistant.Talks(home, "no-model", b.presence, "Gemma"), mock.MagicMock()
    b._checkin_gap = lambda: 60
    b.say_fixed = lambda text, copy=False: b.said.append(text)
    return b


def notes(b):
    core, topics = b.home.read_index()
    return core, {t: b.home.topic_facts(t) for t in topics}


EVERYTHING = (CORE, {"work.md": WORK, "family.md": FAMILY})


def left_out(b):
    """The notes that are gone, without their dates."""
    core, topics = notes(b)
    now = core + [f for facts in topics.values() for f in facts]
    return [fact_text(n) for n in CORE + WORK + FAMILY if n not in now]


@pytest.mark.parametrize("said", [
    "Forget it.", "forget it", "Please forget it!", "Forget about it.", "Forget that.", "Forget this",
    "Forget about that, please.", "Forget her.", "Forget everything.", "Forget everything about me.",
    "Forget what I said.", "Forget what I just told you", "Forget the last thing I said.",
])
def test_vague_phrases_remove_nothing(bot, said):
    assert bot.handle_text(said)
    assert notes(bot) == EVERYTHING
    assert "haven't removed" in bot.said[-1]


@pytest.mark.parametrize("said, gone", [
    ("Forget that I work with Kafka.", ["Works with Kafka."]),
    ("Forget about Kafka, please.", ["Works with Kafka."]),
    ("Please forget the security review", ["Has a security review on March 13."]),
    ("Forget about March 3.", ["Has a planning day on March 3."]),  # not March 13
    ("Forget about Pune", ["Lives in the city of Pune."]),
    ("Forget that my sister's name is Priya.", ["Has a sister named Priya."]),
    ("Forget about Priya", ["Has a sister named Priya.", "Priya's birthday is in June."]),
    ("Forget everything you know about Priya.", ["Has a sister named Priya.", "Priya's birthday is in June."]),
    ("Forget Priya\u2019s birthday.", ["Priya's birthday is in June."]),
])
def test_specific_request_removes_only_what_it_names(bot, said, gone):
    assert bot.handle_text(said)
    assert left_out(bot) == gone
    assert f"forgotten {len(gone)} thing" in bot.said[-1]


@pytest.mark.parametrize("said", [
    "Forget about Kaf.",                  # part of a word
    "Forget about the car.",              # inside no whole word
    "Forget that Priya works in Delhi.",  # only some of the words are in a note
])
def test_no_match_removes_nothing(bot, said):
    assert bot.handle_text(said)
    assert notes(bot) == EVERYTHING
    assert "couldn't find" in bot.said[-1]
    assert not bot.home.forgotten_path.exists()


@pytest.mark.parametrize("a, b, same", [
    ("work", "works", True), ("name", "named", True), ("city", "cities", True), ("plant", "planted", True),
    ("it", "its", False), ("see", "seed", False), ("3", "13", False), ("car", "care", False),
])
def test_same_word(a, b, same):
    assert surely_same_word(a, b) is same
    assert surely_same_word(b, a) is same


def test_names_in_other_scripts_match_as_whole_words():
    assert note_matches(forget_words("प्रिया"), "Has a sister named प्रिया.")
    assert not note_matches(forget_words("प्रि"), "Has a sister named प्रिया.")
    assert note_matches(forget_words("José"), "José is a friend.")


def test_forget_it_followed_by_a_question_is_answered(bot):
    class Answered(Exception):
        pass
    bot.system_prompt = mock.Mock(side_effect=Answered)  # the start of a normal turn
    with pytest.raises(Answered):
        bot.handle_text("Forget it. Tell me about Kafka and Priya.")
    assert notes(bot) == EVERYTHING


def test_undo_restores_notes_dates_order_and_topics(bot):
    bot.handle_text("Forget about Kafka")
    bot.handle_text("Forget about Priya")  # empties the family topic
    assert "family.md" not in notes(bot)[1]
    bot.handle_text("Undo that.")
    assert left_out(bot) == ["Works with Kafka."]
    bot.handle_text("Undo that.")
    assert notes(bot) == EVERYTHING
    assert bot.home.read_index()[1]["family.md"] == "Relatives."


def test_undo_restores_core_facts_and_keeps_newer_notes(bot):
    bot.handle_text("Forget about Pune")
    bot.memory.save([{"fact": "Plays the tabla.", "topic": "hobbies", "core": False}])
    bot.handle_text("Restore that memory")
    core, topics = notes(bot)
    assert core == CORE
    assert fact_text(topics["hobbies.md"][0]) == "Plays the tabla."


def test_bare_undo_only_counts_right_after_forgetting(bot):
    bot.handle_text("Forget about Kafka")
    batches = bot.memory._load_forgotten()
    batches[0]["when"] = f"{datetime.now() - timedelta(hours=1):%Y-%m-%d %H:%M}"
    bot.memory._store_forgotten(batches)
    assert not bot.memory.forgot_just_now()
    bot.handle_text("Bring back the last memory")  # the explicit form still works
    assert notes(bot) == EVERYTHING


def test_restore_with_nothing_forgotten(bot):
    bot.handle_text("Restore that memory")
    assert "nothing" in bot.said[-1]
    assert notes(bot) == EVERYTHING


def test_nothing_is_removed_when_the_backup_cannot_be_written(bot):
    with mock.patch.object(bot.memory, "_store_forgotten", side_effect=OSError("disk full")):
        bot.handle_text("Forget about Kafka")
    assert notes(bot) == EVERYTHING
    assert "couldn't change" in bot.said[-1]


def test_forgotten_notes_expire_in_the_weekly_tidy(bot):
    bot.handle_text("Forget about Kafka")
    batches = bot.memory._load_forgotten()
    batches[0]["when"] = f"{datetime.now() - timedelta(days=31):%Y-%m-%d %H:%M}"
    bot.memory._store_forgotten(batches)
    with mock.patch.object(bot.memory, "tidy", return_value=False):
        bot.memory.housekeeping()
    assert not bot.home.forgotten_path.exists()
