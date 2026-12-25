"""What goes in the daily journal: only new things, once, at the time they were said."""
import queue
import types
from datetime import datetime

import pytest

import assistant
import conversation
from conversation import Conversation
from journal import is_repeat, write_entries
from ollama_client import Interrupted

DAY = datetime(2026, 12, 21)


def found(entry, time="09:00", kind="finished"):
    return {"time": time, "entry": entry, "kind": kind}


def write(*entries, already=(), user="Kapil"):
    said = [("09:00", user, "words"), ("09:05", "Jarvis", "more words")]
    return write_entries(lambda *_: {"entries": list(entries)}, said, list(already), user, "Jarvis")


@pytest.mark.parametrize("new, old", [
    ("Kapil fixed the double alerts.", "Kapil fixed the double alerts."),
    ("Kapil tested the wake word of his AI assistant.", "Kapil was testing the wake word, and tested it with Jarvis."),
    ("Kapil plans to replace the sensor cable.", "Kapil will replace the sensor's cable tomorrow."),
    ("The conversation covered Kapil's ongoing work with Jarvis.", "Kapil booked a flight."),
])
def test_the_same_thing_in_other_words_is_a_repeat(new, old):
    assert is_repeat(new, [old], ("Kapil", "Jarvis"))


@pytest.mark.parametrize("new, old", [
    ("Kapil booked his brother's flight.", "Kapil needs to book his brother's flight."),
    ("Kapil stored the readings in SQLite.", "Kapil decided to store the readings in SQLite."),
    ("Kapil sent the report.", "Kapil didn't send the report."),
    ("Kapil cancelled the trip to Goa.", "Kapil booked the trip to Goa."),
    ("Kapil moved the review to January 14.", "Kapil moved the review to January 12."),
    ("Kapil fixed the double alerts.", "Kapil fixed the login page."),
])
def test_a_change_is_not_a_repeat(new, old):
    assert not is_repeat(new, [old], ("Kapil", "Jarvis"))


def test_only_things_worth_keeping_are_kept():
    assert write(found("Kapil went for lunch.", kind="break or meal"),
                 found("Kapil is working on the greenhouse monitor.", kind="plan"),
                 found("Kapil decided to work on the report.", kind="decision"),
                 found("The tomatoes were thrilled.", kind="result"),
                 found(" Kapil fixed\nthe alerts. ")) == [("09:00", "Kapil fixed the alerts.")]


def test_repeats_are_dropped_within_one_answer_and_against_the_day():
    assert write(found("Kapil fixed the alerts."), found("Kapil fixed the alerts!"), found("Kapil booked a flight."),
                 already=["(quick bar) Kapil booked a flight."]) == [("09:00", "Kapil fixed the alerts.")]


def test_no_name_yet_and_a_time_that_was_never_said():
    assert write(found("The user fixed the alerts.", time="23:00"), user="the user") == [("09:05", "The user fixed the alerts.")]


# ---- the journal file

def test_entries_are_in_order_of_time_and_your_own_lines_stay(home):
    home.add_journal("later", DAY.replace(hour=15))
    path = home.journal / "2026-12-21.md"
    path.write_text(path.read_text(encoding="utf-8") + "my own note", encoding="utf-8")  # no line end
    home.add_journal("latest", DAY.replace(hour=16))
    home.add_journal("earlier", DAY.replace(hour=9, minute=5))
    assert path.read_text(encoding="utf-8") == (
        "# Monday, December 21, 2026\n\n- 09:05 earlier\n- 15:00 later\nmy own note\n- 16:00 latest\n")


# ---- the spoken conversation

@pytest.fixture
def convo(home, monkeypatch):
    home.user_name = lambda: "Kapil"
    c = Conversation(home, "m", types.SimpleNamespace(note=lambda *_: None), "Jarvis")
    c.summary, c.prompts, c.entries = "An old topic.", [], []

    def model(_model, prompt, schema, _cancel=None):
        c.prompts.append(prompt)
        if "summary" in schema["properties"]:
            return {"summary": "New summary."}
        if isinstance(c.entries, Exception):
            raise c.entries
        return {"entries": c.entries}
    monkeypatch.setattr(conversation, "ollama_json", model)
    return c


def talk(c, *said):
    """said: (date, time, words). Followed by enough later messages for these to be folded in."""
    for date, at, words in [*said, *[("2026-12-23", "10:00", "later")] * 7]:
        c.turns += [{"role": "user", "content": words, "time": f"Mon {at}", "date": date},
                    {"role": "assistant", "content": "Right.", "time": f"Mon {at}", "date": date}]


def test_the_journal_never_sees_the_summary_and_uses_the_time_it_was_said(convo):
    convo.entries = [found("Kapil fixed the alerts.", "11:10")]
    talk(convo, ("2026-12-21", "09:00", "a"), ("2026-12-21", "11:10", "b"), ("2026-12-21", "12:00", "c"))
    convo.compact()
    assert "An old topic." in convo.prompts[0] and "An old topic." not in convo.prompts[1]
    assert convo.home.read_journal(DAY) == ["11:10 Kapil fixed the alerts."]
    assert convo.summary == "New summary." and len(convo.turns) == 14


def test_messages_from_two_days_go_in_two_journals(convo):
    talk(convo, ("2026-12-21", "23:50", "a"), ("2026-12-22", "08:00", "b"), ("2026-12-22", "08:10", "c"))
    convo.compact()
    assert len(convo.prompts) == 3
    assert "[23:50]" in convo.prompts[1] and "[08:00]" not in convo.prompts[1]


def test_nothing_is_written_about_the_assistant_talking_to_itself(convo):
    talk(convo, *[("2026-12-21", "09:00", "(Jarvis spoke up on its own: checkin)")] * 3)
    convo.compact()
    assert len(convo.prompts) == 1 and not convo.home.read_journal(DAY)


def test_an_interruption_changes_nothing_and_a_failure_only_skips_the_entry(convo):
    talk(convo, *[("2026-12-21", "09:00", "a")] * 3)
    convo.entries = Interrupted()
    with pytest.raises(Interrupted):
        convo.compact()
    assert convo.summary == "An old topic." and len(convo.turns) == 20
    convo.entries = ValueError("not JSON")
    convo.compact()
    assert convo.summary == "New summary." and len(convo.turns) == 14


# ---- the quick bar

def test_a_quick_bar_conversation_leaves_out_what_was_said_out_loud(home, monkeypatch):
    a = object.__new__(assistant.Assistant)
    home.user_name = lambda: "Kapil"
    a.home, a.name, a.args, a.background = home, "Jarvis", types.SimpleNamespace(model="m"), queue.Queue()
    a.presence = types.SimpleNamespace(note=lambda *_: None)
    a.ask_last = DAY.replace(hour=14).timestamp()
    spoken = [{"role": "user", "content": "Why?", "spoken": True}, {"role": "assistant", "content": "Because.", "spoken": True}]
    a.ask_history = list(spoken)
    a._end_ask_conversation()
    assert a.background.empty()
    a.ask_history = spoken + [{"role": "user", "content": "[note]\n\nDraft it"}, {"role": "assistant", "content": "Done."}]
    a._end_ask_conversation()
    job, said, when = a.background.get_nowait()
    assert job == "journal" and said == [("Kapil", "Draft it"), ("Jarvis", "Done.")]
    monkeypatch.setattr(assistant, "ollama_json", lambda *_: {"entries": [found("Kapil drafted the mail.", "14:00")]})
    a.write_conversation_journal(said, when)
    a.write_conversation_journal(said, when)  # the same again
    assert home.read_journal(DAY) == ["14:00 (quick bar) Kapil drafted the mail."]
