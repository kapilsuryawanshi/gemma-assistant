"""Check-ins: what's raised and when, and that an answer is recorded for the thing that was asked about."""

import json
import threading
import types
from datetime import date, datetime, timedelta

import pytest

import assistant
from fakes import FakeTalks
import tasks
from checkins import Checkins, note_day
from care import Care
from toolbox import Toolbox

NOW = datetime(2026, 12, 23, 10, 0)  # a Wednesday
TODAY = NOW.date()


class FakeReminders:
    def __init__(self, *items):
        self.items = [{"when": w, "what": t} for w, t in items]

    def pending(self):
        return self.items


@pytest.fixture
def c(tmp_path):
    """Check-ins without any tasks or notes, with today's first one behind it."""
    c = Checkins(tmp_path / "checkins.json", tasks.Tasks(tmp_path / "tasks.json", today=lambda: TODAY),
                 personalize=lambda text: assistant.personalize(text, "Kapil"))
    c._change(lambda data: data.update(briefed=f"{TODAY}"))
    return c


def with_notes(c, *notes):
    c.notes = lambda: list(notes)


def model_says(*kinds):
    """A model that sorts the notes like this: (kind, question) for note 1, 2, ..."""
    return lambda prompt, schema: {"notes": [{"note": i, "kind": k, "ask": a} for i, (k, a) in enumerate(kinds, 1)]}


def raise_it(c, now=NOW):
    topic = c.pick(now)
    c.raised(topic, topic.text, now)
    return topic


# ---------------------------------------------------------------- the day a note is about

@pytest.mark.parametrize("text, noted, day", [
    ("The review is tomorrow", "2026-12-22", "2026-12-23"),
    ("Has a dentist appointment on December 28 at 3 PM", "2026-12-20", "2026-12-28"),
    ("The demo is on Friday", "2026-12-22", "2026-12-25"),
    ("Priya's birthday is December 23, 1990", "2025-03-01", "2026-12-23"),
    ("Priya's birthday is January 4", "2025-03-01", "2027-01-04"),
    ("Stand-up every Thursday", "2025-03-01", "2026-12-24"),
    ("Plays football on Wednesdays", "2025-03-01", "2026-12-23"),
    ("The trip starts in 3 days", "2026-12-21", "2026-12-24"),
    ("Works with Kafka 3 and Postgres", "2026-12-22", None),
    ("In May 5 people joined the team", None, "2027-05-05"),  # a wrong day only means it isn't raised
    ("The review is tomorrow", None, None),  # tomorrow from when?
])
def test_note_day(text, noted, day):
    found = note_day(text, date.fromisoformat(noted) if noted else None, TODAY)
    assert found == (date.fromisoformat(day) if day else None)


# ---------------------------------------------------------------- looking through the notes

def test_scan_keeps_what_the_model_calls_to_do(c):
    with_notes(c, ("2026-12-22 10:00", "Has to send Rahul the API review."), ("2026-12-22 10:00", "Likes tea."))
    found = c.scan(model_says(("to_do", "How is the API review going?"), ("fact", "")), "Kapil", NOW)
    assert [(i["note"], i["ask"]) for i in found] == [("Has to send Rahul the API review.", "How is the API review going?")]


def test_old_facts_and_far_days_are_never_sent(c):
    with_notes(c, ("2025-01-01 10:00", "Works with Kafka."), ("2026-12-01 10:00", "Has a talk on February 3."),
               ("", "Has a sister."), ("2026-12-10 10:00", "The interview is tomorrow."))
    assert c.scan(lambda *_: pytest.fail("nothing to ask the model about"), "Kapil", NOW) == []


def test_a_note_about_today_counts_even_if_the_model_misses_it(c):
    with_notes(c, ("2026-12-22 10:00", "Kapil's dentist appointment is tomorrow."))
    [item] = c.scan(model_says(("fact", "")), "Kapil", NOW)
    assert item["ask"] == "I have this in my notes: Your dentist appointment is tomorrow. How is that going?"


def test_a_weekly_habit_needs_the_model(c):
    with_notes(c, ("2025-01-01 10:00", "Plays football on Wednesdays."))
    assert c.scan(model_says(("fact", "")), "Kapil", NOW) == []


@pytest.mark.parametrize("ask", [
    "How is the review for Friday going?",    # a day that isn't in the note
    "Are the 3 reviews ready?",               # a number that isn't
    "How is your holiday?",                   # something else
    "Good luck with the review.",             # not a question
])
def test_a_question_that_does_not_fit_the_note_is_replaced(c, ask):
    with_notes(c, ("2026-12-22 10:00", "Has to send Rahul the review."))
    [item] = c.scan(model_says(("to_do", ask)), "Kapil", NOW)
    assert item["ask"].startswith("I have this in my notes: Has to send Rahul the review.")


def test_what_is_a_task_already_is_not_raised_twice(c):
    c.tasks.add_task("send the API review")
    with_notes(c, ("2026-12-22 10:00", "Has to send Rahul the API review."))
    assert c.scan(model_says(("to_do", "How is the API review?")), "Kapil", NOW) == []


def test_when_to_scan(c):
    with_notes(c, ("2026-12-22 10:00", "Likes tea."))
    assert c.scan_due(NOW)
    c.scan(model_says(("fact", "")), "Kapil", NOW)
    assert not c.scan_due(NOW + timedelta(hours=4))  # nothing new
    with_notes(c, ("2026-12-22 10:00", "Likes tea."), ("2026-12-23 10:30", "Has to pay the rent."))
    assert not c.scan_due(NOW + timedelta(hours=1))
    assert c.scan_due(NOW + timedelta(hours=4))
    assert not c.scan_due(datetime(2026, 12, 24, 2, 0))  # still the night
    assert c.scan_due(datetime(2026, 12, 24, 8, 0))


# ---------------------------------------------------------------- what's raised

def test_the_first_one_says_what_matters_today(c):
    c._change(lambda data: data.pop("briefed"))
    c.reminders = FakeReminders(("2026-12-23 15:00", "call the vendor"), ("2026-12-24 09:00", "stretch"))
    c.tasks.add_task("fix the login page", due="today", priority="high")
    c.tasks.add_task("call the bank", due="yesterday")
    c.tasks.add_task("buy milk", due="Friday")
    assert c.brief_due(NOW)
    assert raise_it(c).text == (
        "Here's what matters today: fix the login page, which is due today; call the bank, which was due yesterday. "
        "I'll remind you at 3:00 PM to call the vendor. What will you start with?")
    assert not c.brief_due(NOW)


def test_the_first_one_on_an_empty_day(c):
    c._change(lambda data: data.pop("briefed"))
    assert raise_it(c).text == "What's the main thing you want to get done today?"


def test_a_long_day_is_cut_short(c):
    c._change(lambda data: data.pop("briefed"))
    for name in ("one", "two", "three", "four", "five"):
        c.tasks.add_task(f"task {name}", due="today")
    assert "; and 2 more that are due." in c.pick(NOW).text


def test_the_most_pressing_comes_first_and_is_not_repeated(c):
    c.tasks.add_task("call the bank", due="yesterday", priority="high")
    c.tasks.add_task("write the tests")
    c.tasks.update_task("write the tests", status="in progress")
    raised = [raise_it(c, NOW + timedelta(minutes=45 * i)) for i in range(3)]
    assert [t.key for t in raised] == ["task:call the bank", "doing", "task:write the tests"]
    assert c.pick(NOW + timedelta(minutes=135)) is None
    later = c.pick(NOW + timedelta(hours=3, minutes=5))
    assert later.key == "task:call the bank"


def test_nothing_left_to_ask(c):
    raise_it(c)
    assert c.pick(NOW + timedelta(minutes=45)) is None


def test_done_tasks_are_not_raised(c):
    c.tasks.add_task("call the bank", due="yesterday")
    c.tasks.complete_task("call the bank")
    assert c.pick(NOW).kind == "doing"


def test_a_note_for_today_is_raised_only_on_that_day(c):
    with_notes(c, ("2026-12-22 10:00", "Has the board meeting tomorrow."))
    c.scan(model_says(("to_do", "Are you ready for the board meeting?")), "Kapil", NOW)
    assert c.pick(NOW).text == "Are you ready for the board meeting?"
    assert c.pick(NOW + timedelta(days=1, hours=-9)).kind != "note"


def test_a_scheduled_job_already_said_it(c):
    c.tasks.add_task("call the bank", due="yesterday")
    c.spoken_today = lambda: [("09:00", "tasks", "Don't forget to call the bank.")]
    assert c.pick(NOW).kind == "doing"


def test_a_broken_file_starts_over(c):
    c.path.write_text('{"asked": 3, "log"', encoding="utf-8")
    assert c.pick(NOW)
    c.path.write_text('{"asked": 3, "log": "x"}', encoding="utf-8")
    assert c.pick(NOW)


# ---------------------------------------------------------------- a whole conversation

@pytest.fixture
def heard(home):
    """An assistant without a voice. hear(text, call) is an answer, with what the model would call."""
    a, said = assistant.Assistant.__new__(assistant.Assistant), []
    a.name, a.args = "Jarvis", types.SimpleNamespace(checkin=45, model="test-model")
    a.home, a.next_checkin = home, 0
    a.presence = types.SimpleNamespace(note=lambda *_, **__: None, set=lambda *_: None, face=None)
    a.speaker = types.SimpleNamespace(cancelled=threading.Event())
    a.convo = FakeTalks()
    a.convo.add = lambda _user, answer, **_: said.append(answer)
    a.convo.add_own = lambda _kind, text, _sources: said.append(text)
    a.memory = types.SimpleNamespace(forgot_just_now=lambda: False, care=Care(home), recent_topics=[],
                                     select_topics=lambda *_, **__: [])
    a.reminders, a.tasks = assistant.Reminders(home, "test-model"), tasks.Tasks(home.tasks_path)
    a.checkins = Checkins(home.checkins_path, a.tasks, a.reminders, a.memory.care)
    a.sent = []
    a.toolbox = Toolbox(lambda messages, schemas: a.sent.append((messages, schemas)) or a.calls)
    for module in (a.checkins, a.reminders, a.tasks):
        a.toolbox.register(module)
    a.say_fixed = lambda text, copy=False, call=False: None
    a.messages_for = lambda text, *_, **__: text
    a.system_prompt = lambda **_: ""
    a._screen_result = lambda _: None
    a.speak_reply = lambda *_, **__: "(conversation)"
    a.args.no_learn = True

    def hear(text, *calls):
        a.calls = list(calls)
        a.handle_text(text)
        return said[-1]

    def check_in():
        assert a.proactive("checkin", 45) is True
        return said[-1]
    a.hear, a.check_in, a.said = hear, check_in, said
    a.has_a_moment, a.presence.react = lambda: True, lambda *_: None
    a.checkins._change(lambda data: data.update(briefed=f"{date.today()}"))
    return a


def offered(a):
    return {s["function"]["name"] for s in a.sent[-1][1]}


def test_yes_is_about_the_task_that_was_asked_about(heard):
    heard.tasks.add_task("call the bank", due="yesterday")
    heard.tasks.add_task("call the plumber")
    question = heard.check_in()
    assert "call the bank" in question.lower()
    assert heard.hear("Yes", ("complete_task", {"task": "call the bank"})) == "Nice, call the bank is done. 1 task left."
    messages, _ = heard.sent[-1]
    assert messages[1] == {"role": "assistant", "content": question}
    assert "log_activity" not in offered(heard) and "not_yet" in offered(heard)


def test_not_yet_changes_nothing_and_is_noted(heard):
    heard.tasks.add_task("call the bank", due="yesterday")
    before = heard.tasks.store.load()
    heard.check_in()
    assert heard.hear("Not yet", ("not_yet", {})) == "(conversation)"
    assert heard.tasks.store.load() == before
    assert heard.checkins._load()["answers"]["task:call the bank"]["state"] == "not_started"


def test_what_you_are_doing_is_followed_up(heard):
    assert heard.check_in().endswith("?")
    assert heard.hear("The budget slides", ("log_activity", {"activity": "the budget slides"})) == (
        "Got it, working on the budget slides. I'll ask you later how it went.")
    began = datetime.combine(date.today(), NOW.time())   # (whenever the test runs: after midnight it is not followed up)
    heard.checkins._change(lambda data: data["log"][-1].update(at=f"{began:%Y-%m-%d %H:%M}"))
    topic = heard.checkins.pick(began + timedelta(minutes=41))
    assert topic.kind == "follow" and "the budget slides" in topic.text
    assert "the budget slides" in heard.checkins.what_i_did("today")


def test_doing_a_task_marks_it_in_progress(heard):
    heard.tasks.add_task("write the tests")
    heard.checkins.heard = "I'm writing the tests"
    heard.checkins.log_activity("writing the tests")
    assert heard.tasks.store.load()[0]["status"] == "in_progress"


def test_a_task_that_comes_later_is_not_started(heard):
    heard.tasks.add_task("prepare the board deck")
    heard.checkins.command("Probably emails, then the deck")
    assert heard.checkins.log_activity("writing emails", "prepare the board deck") == (
        "Got it, writing emails. I'll ask you later how it went.")
    assert heard.tasks.store.load()[0]["status"] == "todo"


@pytest.mark.parametrize("activity", ["", "feeling tired", "nothing", "the quarterly tax report"])
def test_a_made_up_activity_is_not_noted(heard, activity):
    heard.checkins.asked = None
    heard.checkins.command("I'm working on emails")
    assert heard.checkins.log_activity(activity) is None
    assert heard.checkins._load()["log"] == []


def test_not_today_and_never_again(heard):
    heard.tasks.add_task("call the bank", due="yesterday", priority="high")
    now = datetime.now()
    heard.check_in()
    assert heard.hear("Not today", ("not_now", {"how_long": "always"})) == "Okay, I'll leave that for today."
    key = "task:call the bank"
    assert heard.checkins._quiet(heard.checkins._load(), key, now)
    assert not heard.checkins._quiet(heard.checkins._load(), key, now + timedelta(days=1))
    heard.checkins.raised(next(t for t in heard.checkins._candidates(heard.checkins._load(), now) if t.key == key), "?")
    assert heard.hear("Stop asking me about that", ("not_now", {"how_long": "always"})) == "Okay, I won't bring that up again."
    assert heard.checkins._quiet(heard.checkins._load(), key, now + timedelta(days=30))


def test_stop_reminding_me_is_about_the_check_in(heard):
    heard.tasks.add_task("call the bank", due="yesterday")
    heard.check_in()
    assert heard.hear("Please don't remind me about it again.") == "Okay, I won't bring that up again."
    assert "reminder" in heard.hear("Don't remind me about it again")  # with no check-in open, it's about reminders


@pytest.mark.parametrize("text", ["Not today.", "No, not now", "Not today, leave it", "Maybe later, thanks."])
def test_not_today_needs_no_model(heard, text):
    heard.check_in()
    assert heard.hear(text) == "Okay, I'll leave that for today."
    assert heard.sent == []


def test_a_new_subject_is_not_an_answer(heard):
    heard.tasks.add_task("call the bank", due="yesterday")
    heard.check_in()
    assert heard.hear("What's the capital of France?") == "(conversation)"
    assert heard.sent == []  # the model wasn't asked to record anything
    assert "done" in heard.hear("Yes, it's done", ("complete_task", {"task": "call the bank"}))  # it still can be


def test_a_question_is_only_open_for_a_few_minutes(heard):
    heard.check_in()
    topic, said, _ = heard.checkins.asked
    heard.checkins.asked = (topic, said, datetime.now() - timedelta(minutes=4))
    heard.checkins.command("yes")
    assert heard.checkins.question() == []


def test_a_care_item_is_worded_by_the_model_and_can_be_over(heard, monkeypatch):
    heard.memory.care.add([{"about": "Son is sick with a fever.", "ask": "How is your son?", "importance": 3}])
    heard.speak_reply = lambda *_, **__: "How is your son today?"
    assert heard.check_in() == "How is your son today?"
    heard.speak_reply = lambda *_, **__: "(conversation)"
    assert heard.hear("He's fine now", ("note_answer", {"state": "finished"})) == "(conversation)"
    assert heard.memory.care.open_items() == []


def test_the_first_check_in_comes_soon(heard):
    heard.checkins._change(lambda data: data.pop("briefed"))
    if heard.checkins.brief_due():  # not between midnight and five
        assert heard._checkin_gap() <= 11 * 60
        heard.check_in()
    assert heard._checkin_gap() >= 36 * 60


def test_the_notes_for_check_ins(heard):
    heard.home.write_index(["[2026-12-01 10:00] Name is Kapil."], {"work.md": "Work"})
    heard.home.write_topic("work.md", ["[2026-12-02 10:00] Works with Kafka."])
    yesterday = date.today() - timedelta(days=1)
    heard.home.journal.mkdir()
    (heard.home.journal / f"{yesterday}.md").write_text("# x\n\n- 09:30 Talked about the demo.\n", encoding="utf-8")
    assert heard._notes_for_checkins() == sorted([("2026-12-01 10:00", "Name is Kapil."),
        ("2026-12-02 10:00", "Works with Kafka."), (f"{yesterday} 09:30", "Talked about the demo.")])


def test_facts_are_plain_lines(c):
    c.tasks.add_task("call the bank", due="yesterday")
    c.reminders = FakeReminders(("2026-12-23 15:00", "stretch"))
    c.note_doing("the budget slides", NOW)
    assert c.facts(NOW) == ["Task overdue: call the bank (was due yesterday)", "Reminder at 15:00: stretch",
                            "Said at 10:00 they were doing: the budget slides"]


def test_every_tool_offers_only_what_its_handler_takes(c):
    import inspect
    c.tasks.add_task("call the bank", due="yesterday")
    for kind in ("task", "doing", "note"):
        c.answering = (types.SimpleNamespace(kind=kind), "?", NOW)
        for tool in c.tools:
            assert set(tool.parameters) <= set(inspect.signature(tool.handler).parameters)
            json.dumps(tool.schema())


# ---------------------------------------------------------------- calling your name first

@pytest.mark.parametrize("text, yes", [
    ("Yes.", True), ("Yes?", True), ("Yeah, go ahead.", True), ("What's up?", True), ("I'm here, tell me", True),
    ("Yes, Jarvis", True), ("Okay", True), ("Mm-hmm.", True), ("Yes, I'm free now", True), ("Yes please", True),
    ("No", False), ("Not now", False), ("Yes, but not now", False), ("Right, exactly", False), ("Hello", False),
    ("Yes, I think we should move the deadline", False), ("Okay, next slide please", False), ("", False),
    ("So are we okay to go ahead with the vendor?", False), ("I'm in a meeting", False),
])
def test_what_counts_as_a_yes(text, yes):
    assert assistant.answers_call(text, ["Jarvis"]) is yes


@pytest.fixture
def called(heard, monkeypatch):
    """call(answer): a check-in that calls the name first, and what's heard then (None: silence)."""
    del heard.has_a_moment
    heard.spoken, heard.wake, heard.offered = [], None, None
    heard.say_fixed = lambda text, copy=False, call=False: heard.spoken.append(text)
    heard.home.user_name = lambda: "Kapil"
    heard.abort_followup, heard.talking = threading.Event(), threading.Event()
    heard.stt_lock, heard.args.mic = threading.Lock(), None
    heard.presence.mic_level = None
    heard.transcribe = lambda audio, model: audio
    heard.last_interaction = 0

    def call(answer):
        monkeypatch.setattr(assistant, "listen_for_followup", lambda *_, **__: answer)
        heard.spoken.clear()
        heard.yes_until = 0
        return heard.proactive("checkin", 45)
    heard.call = call
    return heard


def test_a_yes_starts_the_check_in(called):
    called.tasks.add_task("call the bank", due="yesterday")
    assert called.call("Yes?") is True
    assert called.spoken[0] == "Hey Kapil?" and "call the bank" in called.spoken[1].lower()


@pytest.mark.parametrize("answer", [None, "No, not now", "Let's look at the next slide"])
def test_without_a_yes_it_waits_ten_to_fifteen_minutes(called, answer):
    called.tasks.add_task("call the bank", due="yesterday")
    assert called.call(answer) is False
    assert called.spoken == ["Hey Kapil?"] and called.said == []  # nothing said, nothing kept
    assert 9.9 * 60 < called.next_checkin - assistant.time.time() <= 15 * 60
    assert called.checkins._load()["asked"] == {}  # it's still to be asked
    assert called.call("Yes") is True and "call the bank" in called.spoken[1].lower()


def test_a_yes_by_right_ctrl_a_moment_later(called):
    called.call(None)
    assert called.handle_text("Yes") is True
    assert called.spoken[-1].endswith("?") and called.checkins.asked
    called.checkins.drop_question()
    called.call(None)
    called.called = (called.called[0] - 200, *called.called[1:])  # too late: it's an ordinary yes
    called.handle_text("Yes")
    assert called.checkins.asked is None


def test_a_greeting_does_not_ask_first(called, monkeypatch):
    monkeypatch.setattr(called, "has_a_moment", lambda: pytest.fail("asked first"))
    called.proactive("welcome", 20)


# ---------------------------------------------------------------- reminders ask first too

@pytest.fixture
def due(called, monkeypatch):
    """remind(answer): queues what's due and handles it, with what's heard after the call."""
    import queue
    called.jobs, called.reminders_queued, called.reminders_called = queue.Queue(), set(), set()
    called.reminders.add(datetime.now() - timedelta(minutes=1), "stretch")
    called.events = []
    called.messages_for = lambda text, *_, **__: called.events.append(text)
    called.speak_reply = lambda *_, **__: "Time to stretch!"

    def remind(answer, away=False):
        monkeypatch.setattr(assistant, "listen_for_followup", lambda *_, **__: answer)
        called.spoken.clear()
        called._queue_reminders(away)
        return [called.proactive(*called.jobs.get()[1:]) for _ in range(called.jobs.qsize())]
    called.remind = remind
    return called


def test_a_reminder_comes_after_a_yes(due):
    assert due.remind("Yes") == [True]
    assert due.spoken == ["Hey Kapil?"] and due.said == ["Time to stretch!"]
    assert due.reminders.pending() == [] and "meant for" not in due.events[0]


def test_without_a_yes_a_reminder_tries_again_in_two_minutes(due):
    assert due.remind(None) == [False]
    assert due.said == [] and len(due.reminders.pending()) == 1
    assert 110 < due.reminder_hold - assistant.time.time() <= 120
    assert due.remind("Yes") == []  # not yet
    due.reminder_hold = 0
    assert due.remind("Yes") == [True] and due.reminders.pending() == []


def test_a_late_reminder_says_when_it_was_for(due):
    [r] = due.reminders.pending()
    due.reminders.update(r, when=datetime.now() - timedelta(minutes=20))
    due.remind("Yes")
    assert "It was meant for" in due.events[0]


def test_one_call_for_several_reminders(due):
    due.reminders.add(datetime.now() - timedelta(minutes=1), "call the vendor")
    assert due.remind(None) == [False, False] and due.spoken == ["Hey Kapil?"]
    due.reminder_hold = 0
    assert due.remind("Yes") == [True, True] and due.spoken == ["Hey Kapil?"]


def test_while_away_it_calls_once_and_again_when_you_are_back(due):
    assert due.remind(None, away=True) == [False]
    due.reminder_hold = 0
    assert due.remind(None, away=True) == []
    assert due.remind("Yes", away=False) == [True]


def test_a_reminder_does_not_wait_for_the_check_ins(due):
    due.call(None)
    assert due.hold_until > assistant.time.time() + 500
    assert due.remind("Yes") == [True]


def test_a_reminder_is_queued_once_and_not_given_after_it_was_cancelled(due):
    due._queue_reminders(False)
    due._queue_reminders(False)
    assert due.jobs.qsize() == 1
    due.reminders.remove(due.reminders.pending())
    assert due.remind("Yes") == [False] and due.spoken == []


def test_a_late_yes_gives_the_reminder(due):
    due.remind(None)
    assert due.handle_text("Yes") is True
    assert due.said == ["Time to stretch!"] and due.reminders.pending() == []
