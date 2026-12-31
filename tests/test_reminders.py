"""Setting, cancelling and changing reminders by voice."""

import json
import types
from datetime import datetime, timedelta

import pytest

import assistant
import commands
import ollama_client
from fakes import FakeTalks
from memory import REMINDER_NOTE
from reminders import Reminders, parse_duration, similar_word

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
    monkeypatch.setattr("reminders.ollama_json",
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

    monkeypatch.setattr("reminders.ollama_json", model)
    answer = three.change("Move the vendor reminder to January 5th", NOW)
    assert "January 5th" in prompts[0] and "2026-12-23 15:00" in prompts[0]
    assert "Tuesday, January 5 at 3:00 PM" in answer
    assert pending(three)[-1] == (at(15, day=5, month=1, year=2027), "call the vendor")


def test_model_failure_changes_nothing(three, monkeypatch):
    def model(*_args):
        raise RuntimeError("Ollama is not running")

    monkeypatch.setattr("reminders.ollama_json", model)
    assert "didn't catch the new time" in three.change("Move the vendor reminder to January 5th", NOW)
    assert pending(three) == [STRETCH, VENDOR, DENTIST]


def test_a_reminder_that_just_fired_stays_gone(three):
    old = three.pending()[0]
    three.remove(three.due(at(13)))
    assert three.update(old, when=at(18)) is None
    assert three.remove([old]) == []
    assert pending(three) == [VENDOR, DENTIST]


def test_a_moved_reminder_fires_at_its_new_time(three):
    three.change("Move the stretch reminder to 2 pm", NOW)
    assert three.due(at(13)) == []
    assert [r["what"] for r in three.due(at(14))] == ["stretch"]


# ---------------------------------------------------------------- what you say reaches the right command

@pytest.fixture
def heard(home):
    """An assistant without a voice or a model: returns what it says in reply to a sentence."""
    a = assistant.Assistant.__new__(assistant.Assistant)
    said = []
    a.name, a.args = "Jarvis", types.SimpleNamespace(checkin=60)
    a.presence = types.SimpleNamespace(note=lambda *_: None, set=lambda *_: None, face=None)
    a.convo = FakeTalks()
    a.background = types.SimpleNamespace(put=lambda _job: None)
    a.memory = types.SimpleNamespace(forget_source=lambda about: None, 
        forget=lambda what, notes=None: [what], stopped_asking=[], maybe=[], mentions=lambda *_: lambda _text: False)
    a.reminders = Reminders(home, "test-model")
    a.toolbox = assistant.Toolbox(lambda messages, tools: hear.calls(messages, tools))
    a.toolbox.register(a.reminders)
    a.say_fixed = lambda text, copy=False: said.append(text)

    def hear(text):
        assert a.handle_text(text) is True
        return said[-1]

    hear.reminders, hear.assistant = a.reminders, a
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


# ---------------------------------------------------------------- Kapil's own words, on December 23rd

@pytest.fixture
def fruits(reminders):
    reminders.add(at(10, day=24), "eat fruits")
    return reminders


EVENING = at(21)


def test_modify_related_reminder(fruits):
    fruits.command("Can you modify the eat fruits related reminder to today at 10 p.m.?", EVENING)
    assert pending(fruits) == [(at(22), "eat fruits")]


@pytest.mark.parametrize("text", [
    "Can you remove the reminder for eating fruits?", "Yeah, remove that remainder.", "Delete the fruit reminder",
    "I'd like you to cancel the eat fruits remainder",
])
def test_remove_in_other_words(fruits, text):
    assert "cancelled" in fruits.command(text, EVENING)
    assert pending(fruits) == []


@pytest.mark.parametrize("a, b", [("eat", "eating"), ("fruit", "fruits"), ("take", "taking"), ("run", "running"),
                                  ("city", "cities"), ("call", "calls"), ("movie", "movies")])
def test_word_endings(a, b):
    assert similar_word(a, b) and similar_word(b, a)


# ---------------------------------------------------------------- answering a question about a reminder

CLOSEST = "Cancel the reminder to call mom"  # only 'call the vendor' comes close


@pytest.mark.parametrize("reply", ["Yes", "Yeah, please go ahead and do that.", "Yes, I would like to do that.",
                                   "Yeah, remove that remainder.", "Sure, thanks", "Yes, delete it"])
def test_yes(three, reply):
    assert three.command(CLOSEST, NOW).endswith("Should I cancel that one?")
    assert "cancelled" in three.command(reply, NOW)
    assert pending(three) == [STRETCH, DENTIST]


@pytest.mark.parametrize("reply", ["No", "No, thanks.", "Never mind", "Okay, thanks", "Don't cancel it.", "What's the weather like?",
                                   "Yes, but what's the weather like?"])
def test_anything_else_is_not_a_yes(three, reply):
    three.command(CLOSEST, NOW)
    three.command(reply, NOW)
    assert three.command("Yes", NOW) is None  # the question is closed
    assert pending(three) == [STRETCH, VENDOR, DENTIST]


def test_a_late_yes_does_nothing(three):
    three.command(CLOSEST, NOW)
    assert three.command("Yes", NOW + timedelta(minutes=4)) is None
    assert len(three.pending()) == 3


@pytest.mark.parametrize("reply, gone", [
    ("The second one", VENDOR), ("The last one, please", DENTIST), ("The vendor one", VENDOR),
    ("The 3 pm one", VENDOR), ("The one for tomorrow", DENTIST), ("No, stretching", STRETCH),
])
def test_which_one(three, reply, gone):
    assert "Which one" in three.command("Cancel a reminder", NOW)
    three.command(reply, NOW)
    assert pending(three) == [r for r in (STRETCH, VENDOR, DENTIST) if r != gone]


def test_yes_does_not_say_which(three):
    three.command("Cancel a reminder", NOW)
    assert "Which one" in three.command("Yes", NOW)
    three.command("The first one", NOW)
    assert pending(three) == [VENDOR, DENTIST]


def test_all_but_one_never_turns_into_that_one(three):
    three.command("Cancel all my reminders except the vendor one", NOW)
    assert three.command("Yes", NOW) is None
    assert len(three.pending()) == 3


@pytest.mark.parametrize("first", ["Postpone the vendor reminder", "Move the vendor reminder to 10 am"])
def test_a_new_time_as_the_answer(three, first):
    assert three.command(first, NOW).endswith(("4 PM.", "What time do you want?"))
    three.command("Make it 5 pm", NOW)
    assert pending(three)[1] == (at(17), "call the vendor")


# ---------------------------------------------------------------- function calling

def tools(r, *calls):
    """A toolbox whose model calls these functions."""
    box = assistant.Toolbox(lambda messages, schemas: list(calls))
    box.register(r)
    return box


def test_change_through_a_function(three):
    box = tools(three, ("change_reminder", {"number": 2, "new_time": "today at 10 pm"}))
    assert "I moved it" in box.use_tools("Calling the vendor, let's have that at ten tonight", NOW)
    assert pending(three)[1] == (at(22), "call the vendor")


def test_cancel_through_a_function_asks_first(three):
    box = tools(three, ("cancel_reminder", {"number": 1}))
    assert box.use_tools("I don't need the stretch reminder any more", NOW).startswith("Do you want me to cancel")
    assert len(three.pending()) == 3
    assert "cancelled" in box.command("Yes please", NOW)
    assert pending(three) == [VENDOR, DENTIST]


def test_a_guess_is_checked(three):
    """The sentence doesn't name the reminder the model picked, so it asks."""
    box = tools(three, ("change_reminder", {"number": 3, "new_time": "10 am"}))
    assert box.use_tools("Push that reminder thing to ten", NOW).startswith("Do you want me to change")
    assert pending(three) == [STRETCH, VENDOR, DENTIST]
    box.command("Yes", NOW)
    assert (at(10, day=24), "go to the dentist") in pending(three)


@pytest.mark.parametrize("call", [
    ("change_reminder", {"number": 9, "new_time": "4 pm"}), ("change_reminder", {"number": "two"}),
    ("cancel_reminder", {}), ("cancel_reminder", {"number": 0, "reason": "made up"}),
    ("change_reminder", {"number": 2, "new_time": "9 am"}), ("format_disk", {}), ("set_reminder", {"what": ""}),
    ("set_reminder", {"what": "eat"}), ("cancel_reminder", "2"),
])
def test_wrong_arguments_change_nothing(three, call):
    tools(three, call).use_tools("Do something with the vendor reminder", NOW)
    assert pending(three) == [STRETCH, VENDOR, DENTIST]


@pytest.mark.parametrize("when, expected", [
    ("today at 10 pm", at(22)), ("in 2 hours", at(14)), ("at 5", at(17)), ("9 am", at(9, day=24)),
    ("tomorrow at 9 am", at(9, day=24)),
])
def test_set_through_a_function(reminders, when, expected):
    tools(reminders, ("set_reminder", {"what": "eat fruits", "when": when})).use_tools("Nudge me to eat fruits", NOW)
    assert pending(reminders) == [(expected, "eat fruits")]


def test_set_without_a_time_asks_for_it(reminders):
    box = tools(reminders, ("set_reminder", {"what": "eat fruits", "when": ""}))
    assert box.use_tools("Nudge me to eat fruits", NOW) == "When should I remind you to eat fruits?"
    box.command("Tonight at 8", NOW)
    assert pending(reminders) == [(at(20), "eat fruits")]


@pytest.mark.parametrize("text, about", [
    ("Eating fruits at ten instead", True), ("Give me a nudge at five", True), ("Delete that remainder", True),
    ("What's the capital of France?", False), ("What's the remainder of 17 divided by 5?", False),
])
def test_which_sentences_go_to_function_calling(fruits, text, about):
    assert fruits.about(text) is about


def test_a_second_one_like_it_is_a_question(three):
    box = tools(three, ("set_reminder", {"what": "stretching", "when": "in 2 hours"}))
    assert box.use_tools("I'll do the stretching in two hours", NOW).endswith("Should I move it to today at 2:00 PM?")
    assert pending(three) == [STRETCH, VENDOR, DENTIST]
    box.command("Yes", NOW)
    assert (at(14), "stretch") in pending(three) and len(three.pending()) == 3


def test_tonight_is_never_the_morning(three):
    tools(three, ("change_reminder", {"number": 2, "new_time": "tonight at 10:00 AM"})).use_tools(
        "The vendor reminder, at 10 tonight", NOW)
    assert pending(three)[1] == (at(22), "call the vendor")


def reply_lines(monkeypatch, *messages):
    """Makes Ollama stream these messages. Returns the lines that were read."""
    read = []

    def answers(*_, **__):
        for m in messages:
            read.append(m)
            yield {"message": m, "done": m is messages[-1]}
    monkeypatch.setattr(ollama_client, "answers", answers)
    return read


def test_function_calls_are_read_from_the_stream(monkeypatch):
    call = {"function": {"name": "cancel_reminder", "arguments": {"number": 1}}}
    reply_lines(monkeypatch, {"content": "", "tool_calls": [call]}, {"content": ""})
    assert assistant.ollama_tools("m", [], []) == [("cancel_reminder", {"number": 1})]


def test_an_answer_instead_of_a_call_is_stopped_at_once(monkeypatch):
    read = reply_lines(monkeypatch, {"content": ""}, {"content": "A good"}, {"content": " page"}, {"content": ""})
    assert assistant.ollama_tools("m", [], []) == []
    assert len(read) == 2


def test_yes_to_an_offer(heard):
    a = heard.assistant
    a.offered = ("I keep forgetting to eat fruit", "I can set a reminder for 10 PM if you'd like.", assistant.time.time())
    seen = []

    def calls(messages, schemas):
        seen.extend(messages)
        return [("set_reminder", {"what": "eat fruit", "when": "tomorrow at 10 pm"})]

    heard.calls = calls
    assert heard("Yeah, please go ahead and do that.").endswith("at 10:00 PM to eat fruit.")
    assert [m["role"] for m in seen] == ["system", "user", "assistant", "user"]
    assert len(heard.reminders.pending()) == 1


@pytest.mark.parametrize("fact, kept", [
    ("The reminder for eating fruit is set for today, but the time is past.", False),
    ("Has a reminder to call the vendor at 3 PM.", False), ("Likes eating fruit in the evening.", True),
])
def test_the_state_of_a_reminder_is_not_a_memory(fact, kept):
    assert bool(REMINDER_NOTE.search(fact)) is not kept


@pytest.mark.parametrize("text, listed", [
    ("What are my reminders?", True), ("Do I have any reminders today?", True), ("Read out my reminders.", True),
    ("Can you list my reminders?", True), ("I don't want the fruits one any more, so take that reminder away", False),
    ("Any idea why my reminder didn't go off?", False), ("I love my reminders", False),
])
def test_asking_for_the_list(text, listed):
    assert bool(commands.LIST_REMINDERS.search(text)) is listed


# ---------------------------------------------------------------- a clock time is worked out without the model
@pytest.mark.parametrize("text, due, what", [
    ("Remind me at 4 pm to call Mum", (16, 0, 0), "call Mum"), ("Remind me at 4 p.m. to call Mum.", (16, 0, 0), "call Mum"),
    ("Can you remind me tomorrow at 9 to send the report?", (9, 0, 1), "send the report"),
    ("Remind me to send the report tomorrow at nine", (9, 0, 1), "send the report"),
    ("Remind me to call Bob on Friday at 3:30 PM, please", (15, 30, 4), "call Bob"),
    ("Set a reminder for 5 o'clock to leave", (17, 0, 0), "leave"), ("Remind me at 9 to take pills", (21, 0, 0), "take pills"),
    ("Remind me at 2 to eat", (14, 0, 1), "eat"), ("Remind me tomorrow morning at 8 to stretch", (8, 0, 1), "stretch"),
    ("At 6 pm, remind me to lock the door", (18, 0, 0), "lock the door"),
    ("Remind me tonight at 8 to call Ada", (20, 0, 0), "call Ada"), ("Remind me at 9 am to eat", (9, 0, 1), "eat")])
def test_clock_times(reminders, text, due, what):
    hour, minute, days = due
    now = datetime(2026, 12, 28, 14, 30)  # a Monday
    assert reminders.parse(text, now) == (datetime(2026, 12, 28, hour, minute) + timedelta(days=days), what)


@pytest.mark.parametrize("text", [
    "Remind me next Friday at 9 to call", "Remind me to call before 4 pm", "Remind me to buy cake for eight",
    "Remind me to leave at half past 4 pm", "Remind me to call Bob at 4 and Ada at 5", "Remind me on January 5 at 9 to call",
    "Remind me to call mum", "Remind me to join the 3 pm call at 2:45 pm", "Remind me tonight at 1 to sleep"])
def test_the_model_does_the_rest(reminders, monkeypatch, text):
    asked = []
    monkeypatch.setattr("reminders.ollama_json", lambda _m, prompt, _s: asked.append(prompt) or {"when": "2027-01-05 09:00", "what": "x"})
    assert reminders.parse(text, datetime(2026, 12, 28, 14, 30)) == (datetime(2027, 1, 5, 9), "x") and asked


@pytest.mark.parametrize("said", ["next Friday at 9 am", "at 9 am next Friday"])
def test_next_friday_is_in_the_week_after(reminders, said):
    reminders.context("", NOW)
    assert "January 1" in reminders._tool_set("call the vendor", said)  # NOW is Wednesday, December 23


@pytest.mark.parametrize("said, when", [("tomorrow at 9", "9:00 AM"), ("next Friday at 9", "9:00 AM"), ("tomorrow at 4", "4:00 PM"), ("on Friday", "Friday at 9:00 AM"), ("at 9", "today at 9:00 PM")])
def test_a_new_reminder_is_in_the_daytime(reminders, said, when):
    now = NOW.replace(hour=20)
    reminders.context("", now)
    assert when in reminders._tool_set("call the vendor", said)
