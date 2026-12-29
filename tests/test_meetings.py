"""The Outlook calendar: reading it (with a stand-in for Outlook), the answers, and the briefings. All meetings are made up."""

import json
import queue
import threading
import time
import types
from datetime import date, datetime, timedelta

import pytest

import assistant
import outlook
from checkins import Checkins
from meetings import READ_ONLY, Meetings, free_slots, hours_said, make_event, period, related_to
from routines import Routines
from tasks import Tasks

NOW = datetime(2027, 1, 6, 9, 20)  # a Wednesday
TODAY = NOW.date()


def raw(start, end, title, place="", all_day=False, busy=2, meeting=1, answer=3, calendar=""):
    return {"start": start, "end": end, "title": title, "place": place, "all_day": all_day, "busy": busy, "meeting": meeting,
            "answer": answer, "calendar": calendar}


WEEK = [
    raw("2027-01-06 09:00", "2027-01-06 09:15", "Stand-up"),
    raw("2027-01-06 10:00", "2027-01-06 11:00", "Northwind design review", "Microsoft Teams Meeting"),
    raw("2027-01-06 14:00", "2027-01-06 14:30", "Budget sync", "Room 4", answer=5),
    raw("2027-01-07 00:00", "2027-01-08 00:00", "Alex is out", all_day=True, busy=0, meeting=0, answer=0),
    raw("2027-01-07 09:00", "2027-01-07 12:00", "Workshop"),
    raw("2027-01-07 11:00", "2027-01-07 13:00", "Lunch with Sam", meeting=0, answer=0),
    raw("2027-01-08 00:00", "2027-01-09 00:00", "Me - OOO", all_day=True, busy=3, meeting=0, answer=0),
    raw("2027-01-11 10:00", "2027-01-11 11:00", "Northwind design review", "Microsoft Teams Meeting"),
    raw("2027-01-12 10:00", "2027-01-12 11:00", "Old thing", meeting=5),
    raw("2027-01-12 10:00", "2027-01-12 11:00", "Declined thing", answer=4),
]
OTHERS = [{"name": "Personal", "store": "s2", "id": "p"}, {"name": "Projects", "store": "s1", "id": "q"}]


class FakeOutlook:
    def __init__(self, events=WEEK):
        self.events, self.trouble, self.asked = events, None, []

    def __call__(self, first, last, also=(), names=False):
        self.asked.append((first, last, [c["name"] for c in also]))
        if self.trouble:
            raise outlook.OutlookError(self.trouble)
        return {"events": [e for e in self.events if first.isoformat() <= e["start"][:10] <= last.isoformat()],
                "calendars": OTHERS if names else [], "gone": []}


@pytest.fixture
def m():
    saved = []
    m = Meetings(read=FakeOutlook(), save=saved.append, note=lambda text: m.notes.append(text))
    m.notes, m.saved = [], saved
    return m


def ask(m, text, tool="show_meetings", now=NOW, **arguments):
    m.context(text, now)
    return next(t for t in m.tools if t.name == tool).run(arguments)


# ---------------------------------------------------------------- the days and times that are meant

@pytest.mark.parametrize("text, first, last", [
    ("today", "2027-01-06", "2027-01-06"), ("what's on tomorrow", "2027-01-07", "2027-01-07"), ("on Friday", "2027-01-08", "2027-01-08"),
    ("this Friday", "2027-01-08", "2027-01-08"), ("last Friday", "2027-01-01", "2027-01-01"), ("next Monday", "2027-01-11", "2027-01-11"),
    ("this week", "2027-01-06", "2027-01-10"), ("next week", "2027-01-11", "2027-01-17"), ("last week", "2026-12-28", "2027-01-03"),
    ("this weekend", "2027-01-09", "2027-01-10"), ("in the next three days", "2027-01-06", "2027-01-09"),
    ("in February", "2027-02-01", "2027-02-28"), ("next month", "2027-02-01", "2027-02-28"), ("in December", "2027-12-01", "2027-12-31"),
    ("on the 15th", "2027-01-15", "2027-01-15"), ("on January 20", "2027-01-20", "2027-01-20"), ("yesterday", "2027-01-05", "2027-01-05")])
def test_days(text, first, last):
    p = period(text, TODAY)
    assert (p.first.isoformat(), p.last.isoformat()) == (first, last)


def test_no_day():
    assert period("when is the design review", TODAY) is None


@pytest.mark.parametrize("text, start, end", [
    ("am I free at 3", "15:00", None), ("at 9 tomorrow", "09:00", None), ("at 9:30 pm", "21:30", None), ("between 2 and 4", "14:00", "16:00"),
    ("from 11 to 1", "11:00", "13:00"), ("between 9 and 11 am", "09:00", "11:00"), ("at noon", "12:00", None), ("3 p.m. on Friday", "15:00", None),
    ("from 9 to 5", "09:00", "17:00")])
def test_hours(text, start, end):
    a, b = hours_said(text)
    assert (f"{a:%H:%M}", b and f"{b:%H:%M}") == (start, end)


@pytest.mark.parametrize("text", ["what's on in 3 days", "am I free tomorrow", "for 30 minutes", "January 20"])
def test_no_hours(text):
    assert hours_said(text) is None


def test_free_slots_with_overlapping_and_all_day_entries():
    events = [e for e in map(make_event, WEEK) if e and e.start.day == 7]
    at = lambda h: datetime(2027, 1, 7, h)  # noqa: E731
    assert free_slots(events, at(8), at(17)) == [(at(8), at(9)), (at(13), at(17))]
    assert free_slots(events, at(9), at(13)) == []


@pytest.mark.parametrize("title, shown", [
    ("Updated invitation: Design talk @ Mon Jan 4, 2027 9am - 10am (CST) (me@example.org)", "Design talk"),
    ("FW: Re: Budget", "Budget"), ("  ", "something without a title"), ("Lunch @ Mario's", "Lunch @ Mario's")])
def test_titles(title, shown):
    assert make_event(raw("2027-01-06 09:00", "2027-01-06 10:00", title)).title == shown


@pytest.mark.parametrize("place, said", [
    ("Microsoft Teams Meeting", "on Teams"), ("https://example.zoom.us/j/123", "on Zoom"), ("Room 4; Microsoft Teams Meeting", "on Teams"),
    ("Room 4", "in Room 4"), ("Main Street Clinic, 12 Main Street, Springfield", "at Main Street Clinic"), ("https://example.org/x", ""), ("", "")])
def test_places(place, said):
    assert make_event(raw("2027-01-06 09:00", "2027-01-06 10:00", "x", place)).place == said


# ---------------------------------------------------------------- the answers

def test_today_leaves_out_what_is_over(m):
    assert ask(m, "What's on my calendar today?") == (
        "You still have 2 things on your calendar today: Northwind design review from 10 to 11 AM on Teams; "
        "Budget sync from 2 to 2:30 PM in Room 4, which you haven't answered.")


def test_a_day_with_all_day_entries(m):
    assert ask(m, "What do I have tomorrow?") == ("You have 2 things on your calendar tomorrow: Workshop from 9 AM to noon and "
                                                  "Lunch with Sam from 11 AM to 1 PM. All day: Alex is out.")


def test_your_own_words_beat_the_models_day(m):
    assert "tomorrow" in ask(m, "What's on tomorrow?", day="Friday")
    assert "on Friday" in ask(m, "And after that?", day="Friday")


def test_part_of_a_day(m):
    assert ask(m, "What do I have this afternoon?") == ("You have 1 thing on your calendar this afternoon: Budget sync from 2 to 2:30 PM in Room 4, "
                                                       "which you haven't answered.")
    assert ask(m, "Anything on my calendar tomorrow evening?").startswith("There's nothing with a time on your calendar tomorrow evening.")


def test_an_empty_day_and_one_that_is_over(m):
    assert ask(m, "What's on my calendar on January 19?") == "There's nothing on your calendar on Tuesday, January 19."
    assert ask(m, "What's left on my calendar today?", now=NOW.replace(hour=18)) == "There's nothing left on your calendar today. 3 entries are over."


def test_a_week(m):
    assert ask(m, "What does next week look like?") == "On Monday: Northwind design review at 10 AM."
    assert ask(m, "What meetings do I have this week?") == (
        "Today: Northwind design review at 10 AM and Budget sync at 2 PM. Tomorrow: Workshop at 9 AM and Lunch with Sam at 11 AM. "
        "All day, on one or more days: Alex is out and Me - OOO.")


def test_a_certain_meeting(m):
    assert ask(m, "When is the Northwind review?", about="Northwind review") == (
        "Northwind design review is today, from 10 to 11 AM, on Teams. There's also Northwind design review on Monday at 10 AM.")
    assert ask(m, "When is the budget review?", about="budget review") == "Budget sync is today, from 2 to 2:30 PM, in Room 4."
    assert ask(m, "When is the training session?", about="training session") == (
        "I can't find training session on your calendar in the next two weeks.")
    assert ask(m, "What time is the workshop tomorrow?", about="workshop") == "Workshop is tomorrow, from 9 AM to noon."
    assert ask(m, "Which meetings do I have tomorrow?", about="meetings").startswith("You have 2 things")
    assert ask(m, "When is the budget sync?").startswith("Budget sync is today")  # the model left out what it's about
    assert ask(m, "When is the Contoso call?", about="Contoso call") == "I can't find Contoso on your calendar in the next two weeks."


def test_what_you_have_at_a_time(m):
    assert ask(m, "What do I have at 2 today?") == "At 2 PM today you have Budget sync from 2 to 2:30 PM. You're free again from 2:30 PM."


def test_cancelled_and_declined_meetings_are_left_out(m):
    assert ask(m, "What's on January 12?") == "There's nothing on your calendar on Tuesday."


def test_the_next_one(m):
    assert ask(m, "What's my next meeting?", "next_meeting") == "Northwind design review is today from 10 to 11 AM, in 40 minutes, on Teams."
    assert ask(m, "What's next?", "next_meeting", now=NOW.replace(hour=10, minute=30)) == (
        "You're in Northwind design review until 11 AM. After that, Budget sync is today from 2 to 2:30 PM, in 3 and a half hours, in Room 4. "
        "You haven't answered the invitation.")


@pytest.mark.parametrize("text, answer", [
    ("When am I free today?", "You're free today from 9:20 to 10 AM, from 11 AM to 2 PM and from 2:30 to 5 PM. The longest stretch is 3 hours, from 11 AM."),
    ("Am I free at 3?", "Yes, you're free at 3 PM today."),
    ("Am I free at 10:30?", "No, at 10:30 AM today you have Northwind design review from 10 to 11 AM. You're free again from 11 AM."),
    ("Am I free at 9 tomorrow?", "No, at 9 AM tomorrow you have Workshop from 9 AM to noon. You're free again from 1 PM."),
    ("Do I have 4 hours free tomorrow?", "You're free tomorrow from 1 to 5 PM."),
    ("Do I have 5 hours free tomorrow?", "You don't have 5 hours free tomorrow between 8 AM and 5 PM."),
    ("Am I free between 1 and 3 tomorrow?", "You're free tomorrow from 1 to 3 PM."),
    ("Am I free this evening?", "You're free this evening from 5 to 10 PM."),
    ("Am I free tomorrow morning?", "You're free tomorrow morning from 8 to 9 AM."),
    ("Am I free on Friday?", "You're free on Friday from 8 AM to 5 PM. You're marked as out of office that day: Me - OOO."),
    ("When do I have time this week?", "Your longest free stretches this week: today from 11 AM to 2 PM and tomorrow from 1 to 5 PM. "
                                       "You're marked as out of office on Friday."),
    ("Which days am I free next week?", "You're free all day on Tuesday, on Wednesday, on Thursday and on Friday next week. "
                                        "Otherwise, your longest free stretch: on Monday from 11 AM to 5 PM.")])
def test_free_time(m, text, answer):
    assert ask(m, text, "find_free_time") == answer


def test_free_time_for_goals_names_a_task(m):
    m.next_task = lambda: "What I'd do first is write the report, due Friday."
    assert ask(m, "When can I work on my goals today?", "find_free_time").endswith("What I'd do first is write the report, due Friday.")
    assert "report" not in ask(m, "Am I free today?", "find_free_time")


def test_it_changes_nothing(m):
    assert ask(m, "Move the budget sync to 4", "change_calendar") == READ_ONLY
    code = open(outlook.__file__, encoding="utf-8").read()
    assert not [w for w in (".Save(", ".Send(", ".Delete(", ".Move(", ".Respond(", "CreateItem", ".Body", ".Organizer", "Attendees") if w in code]


# ---------------------------------------------------------------- when Outlook can't be read

def test_outlook_closed(m):
    m.read.trouble = "closed"
    assert ask(m, "What's on today?").startswith("Outlook isn't open")
    assert len(m.notes) == 1
    ask(m, "What's on today?")
    assert len(m.notes) == 1  # said once


def test_what_was_read_before_still_helps(m):
    ask(m, "What's on today?")
    m.read.trouble = "closed"
    assert ask(m, "What's on tomorrow?", now=NOW + timedelta(hours=2)).startswith("I can't read Outlook right now, so this is from 9:20 AM. You have 2 things")
    assert ask(m, "What's on tomorrow?", now=NOW + timedelta(days=1)).startswith("Outlook isn't open")


def test_a_question_right_after_another_does_not_read_again(m):
    ask(m, "What's on today?")
    ask(m, "What's on tomorrow?", now=NOW + timedelta(seconds=30))
    assert len(m.read.asked) == 1
    ask(m, "What's on in February?", now=NOW + timedelta(seconds=30))  # further than it reads ahead
    assert len(m.read.asked) == 2


def test_reading_by_itself(m):
    done = threading.Event()
    m.read, real = (lambda *a: (real(*a), done.set())[0]), m.read
    assert m.keep_fresh(NOW) and done.wait(5)
    assert not m.keep_fresh(NOW + timedelta(minutes=4))
    assert m.keep_fresh(NOW + timedelta(minutes=6))


def test_reading_by_itself_gives_up_for_a_while_when_it_cannot_work(m):
    m.read.trouble = "pywin32"
    m.keep_fresh(datetime.now())
    until = time.time() + 5
    while not m.trouble and time.time() < until:
        time.sleep(0.01)
    time.sleep(0.05)
    assert m.next_read > datetime.now() + timedelta(minutes=50)


# ---------------------------------------------------------------- choosing calendars

def test_other_calendars(m):
    assert ask(m, "Which other calendars do I have?", "use_calendar") == (
        "The other calendars in your Outlook are Personal and Projects. I read your main calendar only now.")
    assert ask(m, "Use my personal calendar too", "use_calendar") == "Okay, from now on I look at the calendar Personal too."
    assert m.saved[-1]["calendars"] == [OTHERS[0]]
    ask(m, "What's on today?")
    assert m.read.asked[-1][2] == ["Personal"]
    assert Meetings(settings=json.loads(json.dumps(m.saved[-1]))).also == [OTHERS[0]]
    assert ask(m, "Stop reading my personal calendar", "use_calendar") == "Okay, I no longer look at the calendar Personal."
    assert m.also == []


@pytest.mark.parametrize("saved", [None, "x", {"calendars": "x"}, {"calendars": [{"name": "a"}, 3]}])
def test_broken_settings(saved):
    assert Meetings(settings=saved).also == []


# ---------------------------------------------------------------- briefings, and keeping quiet

def test_when_to_brief(m):
    ask(m, "What's on today?")
    assert not m.to_brief(NOW.replace(minute=45))
    events = m.to_brief(NOW.replace(minute=51))
    assert [e.title for e in events] == ["Northwind design review"]
    m.calling(events)
    assert m.to_brief(NOW.replace(minute=54))
    m.calling(events)
    assert not m.to_brief(NOW.replace(minute=57))  # it called twice
    assert not m.to_brief(NOW.replace(hour=10, minute=2))
    m.context("no more briefings before meetings", NOW)
    ask(m, "No more briefings before meetings", "meeting_briefings", on=False)
    m.called = {}
    assert not m.to_brief(NOW.replace(minute=51))
    assert m.saved[-1]["briefings"] is False


def test_no_briefing_for_a_block_of_your_own_or_during_a_meeting(m):
    ask(m, "What's on today?")
    assert not m.to_brief(datetime(2027, 1, 7, 10, 55))
    m.known = (datetime(2027, 1, 7, 8), *m.known[1:])
    assert not m.to_brief(datetime(2027, 1, 7, 10, 55))


def test_what_a_briefing_says(m):
    ask(m, "What's on today?")
    m.related = lambda title: ["Still open on your task list: send the diagram, due today."]
    now = NOW.replace(minute=50)
    assert m.briefing(m.to_brief(now), now) == (
        "Northwind design review starts in 10 minutes, at 10 AM, on Teams. Still open on your task list: send the diagram, due today.")
    later = datetime(2027, 1, 6, 13, 55)
    m.related = lambda title: []
    assert m.briefing(m.to_brief(later), later) == "Budget sync starts in 5 minutes, at 2 PM, in Room 4. You haven't answered the invitation."


def test_a_meeting_that_was_moved_is_not_announced(m):
    ask(m, "What's on today?")
    events = m.to_brief(NOW.replace(minute=51))
    m.read.events = [e for e in WEEK if "Northwind" not in e["title"]]
    ask(m, "What's on today?", now=NOW.replace(minute=52))
    assert m.still_on(events, NOW.replace(minute=52)) == []


def test_in_a_meeting(m):
    assert not m.in_meeting(NOW.replace(hour=10, minute=5))  # nothing was read yet
    ask(m, "What's on today?")
    assert m.in_meeting(NOW.replace(hour=10, minute=5))
    assert not m.in_meeting(NOW.replace(hour=11))
    assert not m.in_meeting(NOW.replace(hour=14, minute=5))  # not answered


def test_related_tasks_and_notes(tmp_path):
    t = Tasks(tmp_path / "tasks.json", today=lambda: TODAY)
    t.add_task("send Northwind the network diagram", due="tomorrow")
    t.add_task("review the design guide")
    notes = [("2027-01-04 10:00", "Northwind wants two data centers."), ("2027-01-05 10:00", "Likes design books.")]
    assert related_to("Northwind design review", t.store.load(), notes, TODAY) == [
        "Still open on your task list: send Northwind the network diagram, due tomorrow.", "From my notes: Northwind wants two data centers."]
    assert related_to("Design review", t.store.load(), notes, TODAY) == []


def test_the_first_check_in_of_the_day(m, tmp_path):
    t = Tasks(tmp_path / "tasks.json", today=lambda: TODAY)
    c = Checkins(tmp_path / "checkins.json", t, meetings=m)
    assert c.pick(NOW).text == "What's the main thing you want to get done today?"  # never waits for Outlook
    ask(m, "What's on today?")
    assert c.pick(NOW).text == ("On your calendar today: Northwind design review at 10 AM and Budget sync at 2 PM. Your longest free stretch is "
                                "from 11 AM to 2 PM. What will you start with?")


def test_what_goes_along_in_conversation(m):
    assert m.block("What should I focus on this afternoon?", NOW) == ""
    ask(m, "What's on today?")
    assert "today: Northwind design review from 10 to 11 AM; Budget sync" in m.block("What should I focus on this afternoon?", NOW)
    assert m.block("Who wrote Dracula?", NOW) == ""


# ---------------------------------------------------------------- which sentences are for it

@pytest.mark.parametrize("text", [
    "What's on my calendar today?", "Do I have any meetings tomorrow?", "What's my next meeting?", "Am I free at 3?", "When am I free tomorrow?",
    "Do I have anything on Friday?", "What do I have this afternoon?", "How does my day look?", "What time is the design review?",
    "Book a meeting with Sam", "Is there a free slot this afternoon?", "How long until my next call?", "Cancel my workshop tomorrow", "Find me two hours to work on my goals", "What's happening tomorrow?",
    "Anything I should attend this afternoon?", "What's the plan for tomorrow?", "I had lunch with Sam, when is my next meeting?"])
def test_for_the_calendar(m, text):
    assert m.about(text)


@pytest.mark.parametrize("text", ["Who wrote Dracula?", "Add buy milk to my tasks", "What's the weather in Pune?", "Thank you", "What does the free plan cost?",
                                  "Write a function that sorts a list", "I finished the login page", "I spent the whole day in meetings", "I had a good meeting with Sam today",
                                  "Put set up a meeting with Priya on my to-do list", "Remind me to prepare for my meeting at 1"])
def test_not_for_the_calendar(m, text):
    assert not m.about(text)


def test_plain_questions_need_no_model(m):
    assert m.command("What's on my calendar tomorrow?", NOW).startswith("You have 2 things on your calendar tomorrow")
    assert m.command("And on Friday?", NOW).startswith("There's nothing with a time on your calendar on Friday")
    assert m.command("What's my next meeting?", NOW).startswith("Northwind")
    assert m.command("What meetings do I have today?", NOW).startswith("You still have 2")
    m.last = None
    assert m.command("And on Friday?", NOW) is None
    assert m.command("My calendar is a mess", NOW) is None


def test_every_tool_offers_only_what_its_handler_takes(m):
    import inspect
    m.context("stop the briefings before meetings in my calendar", NOW)
    assert len(m.tools) == 6
    for tool in m.tools:
        json.dumps(tool.schema())
        if tool.name != "change_calendar":
            assert set(tool.parameters) <= set(inspect.signature(getattr(m, tool.name)).parameters)


def test_routines_can_read_it(tmp_path):
    without, with_it = (Routines(tmp_path / f"{c}.json", calendar=c) for c in (False, True))
    for r, works in ((without, False), (with_it, True)):
        r.context("Every weekday at 8 read me my calendar", NOW)
        said = r.create_routine("calendar", "Read the calendar", "every weekday at 8", needs=["calendar"])
        assert said.startswith("Okay") == works, said
    assert with_it.store.load()[0]["uses"] == ["calendar"]


# ---------------------------------------------------------------- in the assistant

@pytest.fixture
def a(home, monkeypatch, m):
    a = object.__new__(assistant.Assistant)
    a.home, a.meetings, a.name, a.said = home, m, "Jarvis", []
    a.args = types.SimpleNamespace(no_proactive=False, quiet="", checkin=45)
    a.presence, a.jobs = types.SimpleNamespace(note=lambda *_: None, set=lambda *_: None), queue.Queue()
    a.speaker = types.SimpleNamespace(cancelled=threading.Event())
    a.dnd, a.checkins, a.reminder_hold, a.hold_until, a.yes_until = False, None, 0.0, 0.0, 0.0
    a.checkin_waiting, a.called, a.next_checkin = False, None, 0.0
    a.say_fixed = lambda text, copy=False: a.said.append(text)
    a._add_own = lambda kind, text: None
    a._related_to_meeting = lambda title: []
    start = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=8)
    if start.date() != (start + timedelta(minutes=30)).date() or start.date() != date.today():
        pytest.skip("too close to midnight")
    m.read.events = [raw(f"{start:%Y-%m-%d %H:%M}", f"{start + timedelta(minutes=30):%Y-%m-%d %H:%M}", "Northwind")]
    ask(m, "What's on today?", now=datetime.now())
    return a


def test_no_briefing_during_a_call(a):
    a.on_a_call = lambda: "Teams"
    assert not a._queue_briefing()
    a.on_a_call = lambda: None
    assert a._queue_briefing()  # and that one didn't count as a try


def test_a_briefing_asks_first(a):
    a.has_a_moment = lambda: False
    assert a._queue_briefing()
    _, kind, events = a.jobs.get_nowait()
    assert a.proactive(kind, events) is False and a.said == []
    assert a.called[1] == "meeting" and a.reminder_hold < time.time() + 200
    assert not a._queue_briefing()  # not before two minutes have passed
    a.reminder_hold, a.has_a_moment = 0.0, lambda: True
    assert a._queue_briefing()
    a.proactive(*a.jobs.get_nowait()[1:])
    assert len(a.said) == 1 and a.said[0].startswith("Northwind starts in ")
    a.reminder_hold = 0.0
    assert not a._queue_briefing()


@pytest.mark.parametrize("change", [{"dnd": True}, {"args": types.SimpleNamespace(no_proactive=True, quiet="")}])
def test_no_briefing_when_you_do_not_want_to_be_disturbed(a, change):
    vars(a).update(change)
    assert not a._queue_briefing()


@pytest.mark.parametrize("text, hours", [("9-18", (9, 18)), ("8 - 17", (8, 17)), ("18-9", (8, 17)), ("x", (8, 17)), ("9-99", (8, 17))])
def test_work_hours(text, hours):
    assert assistant.work_hours(text) == hours


# ---------------------------------------------------------------- outlook.py, with a stand-in for Outlook

class ComError(Exception):
    def __init__(self, code, inner=None):
        super().__init__("com")
        self.hresult, self.excepinfo = code, (0, "", "", None, 0, inner) if inner else None


def com_item(start, end, subject="x", **more):
    return types.SimpleNamespace(**{"Start": start, "End": end, "Subject": subject, "Location": None, "AllDayEvent": False, "BusyStatus": 2,
                                    "MeetingStatus": 1, "ResponseStatus": 3, **more})


class Items:
    def __init__(self, items):
        self.items, self.done, self.IncludeRecurrences = items, [], False

    def Sort(self, by):
        assert not self.IncludeRecurrences  # the order matters to Outlook
        self.done.append(by)

    def Restrict(self, text):
        assert self.IncludeRecurrences and self.done == ["[Start]"]
        self.asked, self.at = text, iter(self.items)
        return self

    def GetFirst(self):
        return next(self.at, None)
    GetNext = GetFirst


def folder(id, name, items=(), subs=(), kind=1):
    return types.SimpleNamespace(EntryID=id, Name=name, Items=Items(list(items)), Folders=list(subs), DefaultItemType=kind)


def fake_outlook():
    main = folder("main", "Calendar", [
        com_item(datetime(2027, 1, 5, 23), datetime(2027, 1, 6), "ends at midnight"),
        com_item(datetime(2027, 1, 6, 9), datetime(2027, 1, 6, 10), "in"), com_item(None, None, "broken"),
        com_item(datetime(2027, 1, 5), datetime(2027, 1, 8), "long", AllDayEvent=True),
        com_item(datetime(2027, 1, 7), datetime(2027, 1, 7, 1), "after")], [folder("team", "Team")])
    personal = folder("personal", "Calendar", [com_item(datetime(2027, 1, 6, 17), datetime(2027, 1, 6, 18), "gym")])
    stores = [types.SimpleNamespace(DisplayName="me@example.org", StoreID="s1", ExchangeStoreType=0,
                                    GetRootFolder=lambda: folder("r1", "", subs=[folder("in", "Inbox", kind=0), main])),
              types.SimpleNamespace(DisplayName="Personal", StoreID="s2", ExchangeStoreType=3, GetRootFolder=lambda: folder("r2", "", subs=[personal])),
              types.SimpleNamespace(DisplayName="Public", StoreID="s3", ExchangeStoreType=2, GetRootFolder=lambda: 1 / 0)]

    def from_id(id, store):
        if (id, store) == ("personal", "s2"):
            return personal
        raise ComError(-2147221233)
    session = types.SimpleNamespace(GetDefaultFolder=lambda n: main, GetFolderFromID=from_id, Stores=stores)
    return types.SimpleNamespace(GetNamespace=lambda name: session, main=main)


def test_reading_outlook():
    app = fake_outlook()
    got = outlook.answer({"first": "2027-01-06", "last": "2027-01-06", "names": True,
                          "also": [{"name": "Personal", "store": "s2", "id": "personal"}, {"name": "Old", "store": "s9", "id": "x"}]},
                         app, written=lambda day: f"{day:%m/%d/%Y} 12:00 AM")
    assert [(e["title"], e["calendar"]) for e in got["events"]] == [("in", ""), ("long", ""), ("gym", "Personal")]
    assert app.main.Items.asked == "[Start] < '01/07/2027 12:00 AM' AND [End] > '01/06/2027 12:00 AM'"
    assert got["gone"] == ["Old"]
    assert got["calendars"] == [{"name": "Team", "store": "s1", "id": "team"}, {"name": "Personal", "store": "s2", "id": "personal"}]
    assert outlook._result(json.dumps(got).encode()) == got
    assert make_event(got["events"][0]).title == "in"


def test_a_calendar_that_cannot_be_read_is_not_empty():
    with pytest.raises(AttributeError):
        outlook.read_folder(folder("f", "Calendar", [com_item(None, None)]), TODAY, TODAY, written=str)


@pytest.mark.parametrize("error, why", [
    (ComError(-2147221005), "missing"), (ComError(-2146959355), "blocked"), (ComError(-2147418111), "busy"), (ComError(-2147352567, -2147467260), "denied"),
    (ComError(-2147352567), "failed"), (ValueError(), "failed")])
def test_what_an_error_means(error, why):
    assert outlook._why(error) == why


def test_an_outlook_that_is_busy_is_asked_again(monkeypatch):
    tries = []
    monkeypatch.setattr(outlook.time, "sleep", lambda s: None)
    monkeypatch.setattr(outlook, "answer", lambda request: tries.append(1) or (_ for _ in ()).throw(ComError(-2147418111)) if len(tries) < 2 else {"events": []})
    assert outlook._try({}) == {"events": []} and len(tries) == 2


@pytest.mark.parametrize("out", [b"", b"Traceback", b"[]", b"{}"])
def test_an_answer_that_makes_no_sense(out):
    with pytest.raises(outlook.OutlookError) as e:
        outlook._result(out, b"what happened")
    assert e.value.why == "failed"


def test_errors_cross_over_from_the_other_process():
    with pytest.raises(outlook.OutlookError) as e:
        outlook._result(json.dumps({"error": "closed"}).encode())
    assert "isn't open" in str(e.value)


def test_not_on_windows(monkeypatch):
    monkeypatch.setattr(outlook.sys, "platform", "linux")
    with pytest.raises(outlook.OutlookError):
        outlook.read(TODAY, TODAY)


def test_the_other_process(monkeypatch):
    """The real small program. Here it can only say that something is missing, but it has to say it properly."""
    monkeypatch.setattr(outlook.sys, "platform", "win32")
    with pytest.raises(outlook.OutlookError) as e:
        outlook.read(TODAY, TODAY)
    assert e.value.why in ("pywin32", "missing", "closed", "blocked", "failed")


@pytest.mark.parametrize("window, listed, why", [(1, False, None), (0, True, None), (0, False, "closed")])
def test_connecting(monkeypatch, window, listed, why):
    """The stand-ins have only the names that pywin32 really has, so a made-up one fails here."""
    com = types.SimpleNamespace(CoInitialize=lambda: None, com_error=ComError)

    def active(clsid):
        assert clsid == "id of Outlook.Application"
        if not listed:
            raise ComError(-2147221021)
    com.GetActiveObject = active
    dynamic = types.SimpleNamespace(Dispatch=lambda name: f"open {name}")
    for name, module in {"pythoncom": com, "pywintypes": types.SimpleNamespace(IID=lambda name: f"id of {name}"),
                         "win32gui": types.SimpleNamespace(FindWindow=lambda kind, title: window), "win32com": types.SimpleNamespace(),
                         "win32com.client": types.SimpleNamespace(dynamic=dynamic)}.items():
        monkeypatch.setitem(outlook.sys.modules, name, module)
    if why:
        with pytest.raises(outlook.OutlookError) as e:
            outlook._connect()
        assert e.value.why == why
    else:
        assert outlook._connect() == "open Outlook.Application"
