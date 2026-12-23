"""Setting, cancelling and changing reminders by voice."""

import json
import types
from datetime import datetime, timedelta

import pytest

import assistant
from assistant import Reminders, parse_duration

NOW = datetime(2026, 12, 23, 12, 0)  # a Wednesday


def at(hour, minute=0, day=23, month=12, year=2026):
    return datetime(year, month, day, hour, minute)


@pytest.fixture
def reminders(home):
    return Reminders(home, "test-model")


@pytest.fixture
def three(reminders):
    """Three reminders, the last one set being the one for the vendor."""
    reminders.add(at(9, day=24), "go to the dentist")
    reminders.add(at(13), "stretch")
    reminders.add(at(15), "call the vendor")
    return reminders


def pending(r):
    return [(datetime.strptime(x["when"], "%Y-%m-%d %H:%M"), x["what"]) for x in r.pending()]


STRETCH, VENDOR, DENTIST = (at(13), "stretch"), (at(15), "call the vendor"), (at(9, day=24), "go to the dentist")


# ---------------------------------------------------------------- lengths of time

@pytest.mark.parametrize("text, minutes", [
    ("20 minutes", 20), ("a minute", 1), ("an hour", 60), ("2 hrs", 120), ("90 mins", 90),
    ("1 hour and 30 minutes", 90), ("1 hour 30 minutes", 90), ("1 hour, 30 minutes", 90),
    ("one hour and thirty minutes", 90), ("2 hours, and 5 minutes", 125), ("1hr 30min", 90),
    ("an hour and a half", 90), ("one and a half hours", 90), ("1.5 hours", 90),
    ("two hours and a quarter", 135), ("half an hour", 30), ("a half hour", 30), ("half hour", 30),
    ("three quarters of an hour", 45), ("a quarter of an hour", 15), ("a couple of hours", 120),
    ("twenty-five minutes", 25), ("forty five minutes", 45), ("sixteen minutes", 16), ("six minutes", 6),
    ("1 day and 2 hours", 26 * 60), ("1 day, 2 hours and 15 minutes", 26 * 60 + 15),
    ("1 minute and 30 seconds", 2), ("30 seconds", 1),
])
def test_durations(reminders, text, minutes):
    assert parse_duration(text) == timedelta(minutes=minutes)
    # the model must not be needed, before or after the text of the reminder
    due = NOW + timedelta(minutes=minutes)
    assert reminders.parse(f"Remind me in {text} to stretch.", NOW) == (due, "stretch")
    assert reminders.parse(f"Remind me to call Bob in {text}.", NOW) == (due, "call Bob")


@pytest.mark.parametrize("text, expected", [
    ("Set a reminder in 20 minutes to stretch", (at(12, 20), "stretch")),
    ("Remind me 1 hour and 30 minutes from now to stretch", (at(13, 30), "stretch")),
    ("Remind me in 1 hour and 30 minutes to buy milk and eggs", (at(13, 30), "buy milk and eggs")),
    ("Remind me in an hour to walk for 20 minutes", (at(13), "walk for 20 minutes")),
])
def test_relative_reminders(reminders, text, expected):
    assert reminders.parse(text, NOW) == expected


def test_days_and_a_time_go_to_the_model(reminders, monkeypatch):
    monkeypatch.setattr(assistant, "ollama_json",
                        lambda *a, **k: {"when": "2026-12-25 09:00", "what": "call mom"})
    assert reminders.parse("Remind me in 2 days at 9 to call mom", NOW) == (at(9, day=25), "call mom")


# ---------------------------------------------------------------- cancelling

@pytest.mark.parametrize("text, left", [
    ("Cancel my reminder to stretch.", [VENDOR, DENTIST]),
    ("Please delete the stretching reminder", [VENDOR, DENTIST]),
    ("Can you remove the reminder about the vendor?", [STRETCH, DENTIST]),
    ("Don't remind me to call the vendor", [STRETCH, DENTIST]),
    ("Stop reminding me about the dentist", [STRETCH, VENDOR]),
    ("Forget about the reminder to stretch", [VENDOR, DENTIST]),
    ("Cancel the 3 p.m. reminder", [STRETCH, DENTIST]),
    ("Cancel my reminder for three o'clock", [STRETCH, DENTIST]),
    ("Cancel tomorrow's reminder", [STRETCH, VENDOR]),
    ("Cancel the reminder for tomorrow morning at 9", [STRETCH, VENDOR]),
    ("Cancel my Thursday reminder", [STRETCH, VENDOR]),
    ("Cancel my next reminder", [VENDOR, DENTIST]),
    ("Cancel that reminder", [STRETCH, DENTIST]),
    ("Cancel the reminder I just set", [STRETCH, DENTIST]),
    ("Cancel the last reminder", [STRETCH, DENTIST]),
    ("Cancel all my reminders", []),
    ("Clear my reminders", []),
    ("Cancel all my reminders for today", [DENTIST]),
])
def test_cancel(three, text, left):
    assert three.cancel(text, NOW).startswith("Okay, I've cancelled")
    assert pending(three) == left


@pytest.mark.parametrize("text", [
    "Cancel my reminder",                              # which one?
    "Cancel reminders",
    "Cancel one of my reminders",
    "Cancel both reminders",                           # there are three
    "Cancel the reminder to call mom",                 # only 'call' fits
    "Cancel the reminder to water the plants",
    "Cancel the 5 pm reminder",
    "Cancel the 4 pm reminder about the vendor",       # it's at 3
    "Cancel all my reminders except the vendor one",
    "Cancel the 3 pm and 1 pm reminders",
])
def test_unclear_cancel_changes_nothing(three, text):
    answer = three.cancel(text, NOW)
    assert answer and not answer.startswith("Okay")
    assert pending(three) == [STRETCH, VENDOR, DENTIST]


@pytest.mark.parametrize("text", [
    "Remind me to cancel my gym reminder", "Forget that I like getting reminders", "Ugh, don't remind me!",
    "Don't remind me", "How do I cancel a reminder in Outlook?", "Cancel my subscription",
])
def test_not_a_cancel(three, text):
    assert three.cancel(text, NOW) is None
    assert len(three.pending()) == 3


def test_same_words_are_told_apart_by_time(reminders):
    reminders.add(at(14), "take the pill")
    reminders.add(at(20), "take the pill")
    assert "Which one" in reminders.cancel("Cancel the pill reminder", NOW)
    reminders.cancel("Cancel the 8 pm pill reminder", NOW)
    assert pending(reminders) == [(at(14), "take the pill")]


def test_a_time_inside_the_reminder(reminders):
    reminders.add(at(14, 45), "join the 3 pm call")
    reminders.add(at(16), "stretch")
    reminders.cancel("Cancel the reminder to join the 3 pm call", NOW)
    assert pending(reminders) == [(at(16), "stretch")]


def test_nothing_to_cancel_or_change(reminders):
    assert "don't have any" in reminders.cancel("Cancel my reminder to stretch", NOW)
    assert "don't have any" in reminders.change("Move my reminder to 4 pm", NOW)


# ---------------------------------------------------------------- changing

@pytest.mark.parametrize("text, when", [
    ("Move the vendor reminder to 4 pm", at(16)),
    ("Change the vendor reminder time to 4", at(16)),
    ("Change my 3 pm reminder to 4:30", at(16, 30)),
    ("Change the reminder to call the vendor to 5 p.m.", at(17)),
    ("Change my reminder to call the vendor from 3 pm to 4 pm", at(16)),
    ("Can you reschedule my vendor reminder for tomorrow at 10 am?", at(10, day=24)),
    ("Move the vendor reminder to tomorrow", at(15, day=24)),
    ("Move the vendor reminder to Friday", at(15, day=25)),
    ("Move the vendor reminder to Wednesday", at(15, day=30)),
    ("Move the vendor reminder to tonight at 8", at(20)),
    ("Move the vendor reminder to noon tomorrow", at(12, day=24)),
    ("Change the vendor reminder to 2 hours from now", at(14)),
    ("Change the vendor reminder to in 2 days", at(15, day=25)),
    ("Postpone the vendor reminder by 1 hour and 30 minutes", at(16, 30)),
    ("Postpone the vendor reminder an hour", at(16)),
    ("Push back my vendor reminder for half an hour", at(15, 30)),
    ("Move that reminder an hour and a half earlier", at(13, 30)),
    ("Bring the vendor reminder forward by an hour", at(14)),
    ("Move up my vendor reminder by an hour", at(14)),
    ("Delay the vendor reminder by 2 days", at(15, day=25)),
])
def test_change_time(three, text, when):
    assert three.change(text, NOW).startswith("Okay, I moved it")
    assert sorted(pending(three)) == sorted([STRETCH, (when, "call the vendor"), DENTIST])


def test_a_new_time_keeps_the_day(three):
    three.change("Move the dentist reminder to 10", NOW)
    assert (at(10, day=24), "go to the dentist") in pending(three)


@pytest.mark.parametrize("text, what", [
    ("Change the vendor reminder to call the client", "call the client"),
    ("Change the reminder to call the vendor to call Bob instead of Ann", "call Bob instead of Ann"),
    ("Change the vendor reminder to go to the shop", "go to the shop"),
    ("Change my 3 pm reminder to say email the vendor.", "email the vendor"),
    ("Change that reminder to call Bob", "call Bob"),
])
def test_change_text(three, text, what):
    assert three.change(text, NOW).startswith("Okay")
    assert pending(three) == [STRETCH, (at(15), what), DENTIST]


def test_change_the_only_reminder(reminders):
    reminders.add(at(15), "stretch")
    reminders.latest = None  # as after a restart
    reminders.change("Change my reminder to take a walk", NOW)
    assert pending(reminders) == [(at(15), "take a walk")]


@pytest.mark.parametrize("text", [
    "Change a reminder to 4 pm",                       # which one?
    "Move the reminder to call mom to 4 pm",
    "Change the reminder to call the vendor",          # to what?
    "Postpone the vendor reminder",
    "Move the vendor reminder to 10 am",               # already passed
    "Bring the stretch reminder forward by 2 hours",
    "Move the vendor reminder forward by an hour",     # earlier or later?
    "Move the vendor reminder to 45",
])
def test_unclear_change_changes_nothing(three, text):
    answer = three.change(text, NOW)
    assert answer and not answer.startswith("Okay")
    assert pending(three) == [STRETCH, VENDOR, DENTIST]


@pytest.mark.parametrize("text", [
    "Remind me to change the tires", "Move the meeting to 4 pm", "Change your voice",
])
def test_not_a_change(three, text):
    assert three.change(text, NOW) is None


def test_other_dates_go_to_the_model(three, monkeypatch):
    prompts = []

    def model(_model, prompt, _schema):
        prompts.append(prompt)
        return {"when": "2027-01-05 15:00"}

    monkeypatch.setattr(assistant, "ollama_json", model)
    answer = three.change("Move the vendor reminder to January 5th", NOW)
    assert "January 5th" in prompts[0] and "2026-12-23 15:00" in prompts[0]
    assert "Tuesday, January 5 at 3:00 PM" in answer
    assert pending(three)[-1] == (at(15, day=5, month=1, year=2027), "call the vendor")


def test_model_failure_changes_nothing(three, monkeypatch):
    def model(*_args):
        raise RuntimeError("Ollama is not running")

    monkeypatch.setattr(assistant, "ollama_json", model)
    assert "didn't catch the new time" in three.change("Move the vendor reminder to January 5th", NOW)
    assert pending(three) == [STRETCH, VENDOR, DENTIST]


def test_a_reminder_that_just_fired_stays_gone(three):
    old = three.pending()[0]
    three.pop_due(at(13))
    assert three.update(old, when=at(18)) is None
    assert three.remove([old]) == []
    assert pending(three) == [VENDOR, DENTIST]


def test_a_moved_reminder_fires_at_its_new_time(three):
    three.change("Move the stretch reminder to 2 pm", NOW)
    assert three.pop_due(at(13)) == []
    assert [r["what"] for r in three.pop_due(at(14))] == ["stretch"]


# ---------------------------------------------------------------- what you say reaches the right command

@pytest.fixture
def heard(home):
    """An assistant without a voice or a model: returns what it says in reply to a sentence."""
    a = assistant.Assistant.__new__(assistant.Assistant)
    said = []
    a.name, a.args = "Jarvis", types.SimpleNamespace(checkin=60)
    a.presence = types.SimpleNamespace(note=lambda *_: None, set=lambda *_: None, face=None)
    a.convo = types.SimpleNamespace(add=lambda *_: None)
    a.memory = types.SimpleNamespace(forget=lambda what: [what])
    a.reminders = Reminders(home, "test-model")
    a.say_fixed = lambda text, copy=False: said.append(text)

    def hear(text):
        assert a.handle_text(text) is True
        return said[-1]

    hear.reminders = a.reminders
    return hear


def test_a_whole_conversation(heard, home):
    assert heard("Remind me in 1 hour and 30 minutes to stretch").endswith("to stretch.")
    set_for = pending(heard.reminders)[0][0]
    assert timedelta(minutes=88) < set_for - datetime.now() <= timedelta(minutes=90)
    assert "I moved it" in heard("Postpone my stretch reminder by an hour")
    assert pending(heard.reminders) == [(set_for + timedelta(hours=1), "stretch")]
    assert heard("What are my reminders?").startswith("Here's what's coming up")
    assert "cancelled" in heard("Cancel all my reminders")
    assert json.loads(home.reminders_path.read_text(encoding="utf-8")) == []


def test_dont_remind_me_does_not_set_a_reminder(heard):
    heard("Remind me in 2 hours to stretch")
    assert "cancelled" in heard("Don't remind me to stretch")
    assert heard.reminders.pending() == []


def test_forget_still_reaches_memory(heard):
    assert heard("Forget that I like getting reminders").startswith("Okay, I've forgotten 1 thing")
