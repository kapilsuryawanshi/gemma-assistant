"""What the overview shows, and what you can do in it (tracked.py), with the real features and made-up entries."""

import json
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from behaviour import Behaviour
from emails import Emails
from evidence import Evidence
from goals import Goals
from memory import Memory
from reminders import Reminders
from routines import Routines, STAMP, next_run
from tasks import Tasks
from toolbox import Toolbox
from tracked import TABS, ShowOverview, Tracked, short_day

NOW = datetime.combine(date.today(), datetime.min.time()).replace(hour=9)
WEEKDAYS = {"kind": "days", "days": [0, 1, 2, 3, 4], "times": ["10:00"]}


def day(n):
    return (NOW.date() + timedelta(days=n)).isoformat()


@pytest.fixture
def app(home):
    goals = Goals(home.goals_path)
    goals.path.write_text("goals", encoding="utf-8")
    fields = {"weight": None, "final_weight": None, "due": None, "due_text": None, "measures": [], "details": [], "added": day(-9), "gone": None}
    goals.store_path.write_text(json.dumps({"goals": [{**fields, "id": id, "parent": parent, "title": title, "text": title} for id, parent, title in
                                                      (("G1", None, "Deliver the migration"), ("G1.1", "G1", "Write the plan"), ("G2", None, "Get certified"))]}), encoding="utf-8")
    goals.suggest = lambda *_: None  # (the model does that)
    tasks = Tasks(home.tasks_path, goals=goals)
    notes, started = [], []
    presence = SimpleNamespace(note=notes.append, face=None)
    routines = Routines(home.routines_path, run=started.append)
    a = SimpleNamespace(home=home, name="Jarvis", tasks=tasks, goals=goals, evidence=Evidence(home.evidence_path, goals, tasks), reminders=Reminders(home, "m"), routines=routines,
                        memory=Memory(home, "m", presence, "Jarvis"), behaviour=Behaviour(home), emails=Emails(home.emails_path, tasks, reads=False), sorter=None, meetings=None,
                        debriefs=None, filing=None, checkins=object(), next_checkin=time.time() + 60, dnd=False, presence=presence, notes=notes, started=started, project_pages=None)
    a.tracked = Tracked(a, now=lambda: NOW)
    return a


def page(app, tab):
    """{section: {title: Item}}"""
    return {s.title: {i.title: i for i in s.items} for s in app.tracked.page(tab)}


def do(item, label):
    """What an action says, and how to take it back."""
    said = next(a for a in item.actions if a.label == label).run()
    return said if isinstance(said, tuple) else (said, None)


def add_tasks(app, *tasks):
    app.tasks.store.file.save([{"title": t, "due": due, **more} for t, due, more in tasks])


def add_routine(app, **values):
    r = {"id": 1, "name": "morning plan", "activity": "Go through my tasks", "schedule": WEEKDAYS, "next": next_run(WEEKDAYS, NOW).strftime(STAMP), **values}
    app.routines.store.save([*app.routines.store.load(), r])


def test_every_tab_works_with_nothing_in_it(home, app):
    app.goals.store_path.unlink()
    for tab, _ in TABS:
        assert all(s.items for s in app.tracked.page(tab))
    assert app.notes == []


def test_a_part_that_cant_be_read_says_so_and_the_rest_is_there(app, monkeypatch):
    app.emails.add_follow_up("Tom", "the diagram", day(1))
    monkeypatch.setattr(app.tasks.store, "load", lambda: 1 / 0)
    items = [i.title for s in app.tracked.page("tasks") for i in s.items]
    assert "This can't be read right now." in items and "the diagram" in items and "ZeroDivisionError" in app.notes[0]


def test_tasks_are_grouped_by_when_they_are_due(app):
    add_tasks(app, ("late", day(-2), {"goal": "G1", "priority": "high"}), ("now", day(0), {}), ("soon", day(3), {}), ("later", day(30), {}), ("some day", None, {}),
              ("old", None, {"status": "done", "done_on": day(-20)}), ("fresh", None, {"status": "done", "done_on": day(-1)}))
    found = page(app, "tasks")
    assert {name: list(items) for name, items in found.items()} == {
        "Overdue": ["late"], "Today": ["now"], "Next 7 days": ["soon"], "Later": ["later"], "No due date": ["some day"], "Finished in the last 7 days": ["fresh"]}
    assert found["Overdue"]["late"].late and found["Overdue"]["late"].detail == "High priority \u00b7 G1 Deliver the migration"


def test_ticking_a_task_finishes_it_and_undo_opens_it_again(app):
    add_tasks(app, ("Send it", day(0), {"goal": "G1"}))
    said, back = page(app, "tasks")["Today"]["Send it"].tick.run()
    assert "is done" in said and app.tasks.store.load()[0]["status"] == "done" and len(app.evidence.all()) == 1
    assert "Send it" in page(app, "tasks")["Finished in the last 7 days"]
    back()
    assert app.tasks.store.load()[0]["status"] == "todo" and app.evidence.all() == []


def test_removing_a_task_can_be_undone_also_after_another_change(app):
    add_tasks(app, ("one", None, {}), ("two", None, {}))
    said, back = do(page(app, "tasks")["No due date"]["one"], "Remove")
    app.tasks.add_task(["three"])
    back()
    assert said == "Removed: one" and {t["title"] for t in app.tasks.store.load()} == {"one", "two", "three"}


def test_an_entry_that_changed_meanwhile_is_left_alone(app):
    add_tasks(app, ("one", None, {}))
    old = page(app, "tasks")["No due date"]["one"]
    add_tasks(app, ("one", None, {"goal": "none"}))
    assert do(old, "Remove") == ("That task isn't on your list any more.", None) and len(app.tasks.store.load()) == 1
    assert page(app, "tasks")["No due date"]["one"] != old  # so it's drawn again, although it looks the same


def test_what_others_owe_you(app):
    app.emails.add_follow_up("Tom", "the diagram", day(-1), "the review")
    item = page(app, "tasks")["Waiting for others"]["the diagram"]
    assert item.late and "Tom" in item.detail
    before = app.emails.follow_ups()
    _, back = do(item, "I have it")
    assert app.emails.follow_ups() == []
    back()
    assert app.emails.follow_ups() == before


def an_email(app, key, *points, box="in", at="2026-12-30 09:15"):
    """An email that the assistant knows, and what it asks for."""
    mail = {"id": key, "store": "s", "mid": key, "box": box, "at": at, "subject": "RE: Kick-off", "conversation": key, "from": {"name": "Shah, Priya", "address": "p@example.org"},
            "to": [{"name": "Tom Berg", "address": "t@example.org", "copy": False}], "who": "Priya Shah"}
    key = app.emails._record(mail)
    app.emails._suggest([{"title": p, "due": day(1)} for p in points], mail, key)
    return key


def test_suggested_tasks_are_accepted_or_dismissed(app):
    opened = []
    app.emails.show = lambda mail: opened.append(mail["id"])
    an_email(app, "a", "send the price list", "book the room")
    found = page(app, "tasks")
    title, = found["Suggested from your emails"]
    item = found["Suggested from your emails"][title]
    assert list(found) == ["Suggested from your emails", "Tasks"] and item.detail == "\u2022 send the price list\n\u2022 book the room" and item.right == "Tomorrow"
    assert item.link.label == "Email from Priya Shah: Kick-off" and "is open" in item.link.run() and opened == ["a"]
    assert page(app, "overview")["What I keep track of"]["Tasks"].right == "0 open \u00b7 1 suggested"
    accept, dismiss = item.buttons
    _, back = accept.run()
    found = page(app, "tasks")
    assert "Suggested from your emails" not in found and found["Next 7 days"][title].link.label == "Email from Priya Shah: Kick-off"
    back()
    assert app.tasks.store.load() == [] and title in page(app, "tasks")["Suggested from your emails"]
    _, back = dismiss.run()
    assert list(page(app, "tasks")) == ["Tasks"]
    back()
    assert title in page(app, "tasks")["Suggested from your emails"]


def test_a_task_links_to_its_email(app):
    key = an_email(app, "s", box="sent")
    add_tasks(app, ("one", None, {"email": key}), ("two", None, {}), ("three", None, {"email": "gone"}), ("four", None, {"email": key, "status": "done", "done_on": day(0)}))
    found = page(app, "tasks")
    assert [i.link and i.link.label for i in found["No due date"].values()] == ["Email to Tom Berg: Kick-off", None, None]
    assert found["Finished in the last 7 days"]["four"].link


def test_reminders(app):
    app.reminders.add(NOW + timedelta(hours=2), "call Tom")
    add_routine(app, name="take a break", activity="Remind me to take a break")
    found = page(app, "reminders")
    assert found["Once"]["call Tom"].right == "11 AM" and "Take a break" in found["Repeating"]
    assert "Take a break" not in page(app, "jobs")["Scheduled"]
    _, back = do(found["Once"]["call Tom"], "Remove")
    assert app.reminders.pending() == []
    back()
    assert app.reminders.pending()[0]["what"] == "call Tom"


def test_scheduled_jobs_can_be_paused_run_and_removed(app):
    add_routine(app, said=["Two things matter today."])
    job = page(app, "jobs")["Scheduled"]["Morning plan"]
    assert "Every weekday at 10 AM" in job.detail and "Last said: Two things" in job.detail
    do(job, "Run now")
    assert app.started == [1]
    assert do(job, "Pause")[0] == "Morning plan is paused."
    job = page(app, "jobs")["Scheduled"]["Morning plan"]
    assert job.off and job.right == "Paused" and not app.routines.store.load()[0]["active"]
    do(job, "Resume")
    assert app.routines.store.load()[0]["active"]
    _, back = do(page(app, "jobs")["Scheduled"]["Morning plan"], "Remove")
    assert app.routines.store.load() == []
    back()
    assert app.routines.store.load()[0]["name"] == "morning plan"


def test_a_job_resumed_after_a_while_goes_on_from_now(app):
    add_routine(app, active=False, next=f"{NOW - timedelta(days=9):{STAMP}}")
    do(page(app, "jobs")["Scheduled"]["Morning plan"], "Resume")
    assert app.routines.store.load()[0]["next"] == next_run(WEEKDAYS, NOW).strftime(STAMP)


def test_goals_with_their_tasks_and_evidence(app):
    add_tasks(app, ("Draft it", None, {"goal": "G1.1"}), ("Done one", None, {"goal": "G1", "status": "done", "done_on": day(0)}))
    app.evidence._add(what="Rehearsal", goals=["G1"])
    goal = next(s for s in app.tracked.page("goals") if s.key == "G1")
    assert goal.folded and "1 of 2 tasks done" in goal.detail and "1 piece of evidence" in goal.detail
    assert [i.title for i in goal.items] == ["Write the plan", "Draft it", "Rehearsal"]


def test_a_note_can_be_forgotten_and_brought_back(app):
    app.home.write_index(["[2026-01-02 10:00] Likes tea."], {"travel.md": "Trips"})
    app.home.write_topic("travel.md", ["[2026-01-03 10:00] Likes trains.", "Likes trains a lot."])
    found = page(app, "memory")
    assert "Likes tea." in found["Always in mind"] and list(found["Travel"]) == ["Likes trains a lot.", "Likes trains."]
    said, back = do(found["Travel"]["Likes trains."], "Forget")
    assert said == "Forgotten: Likes trains." and app.home.topic_facts("travel.md") == ["Likes trains a lot."]  # only that one
    back()
    assert app.home.topic_facts("travel.md") == ["[2026-01-03 10:00] Likes trains.", "Likes trains a lot."]
    _, back = do(page(app, "memory")["Always in mind"]["Likes tea."], "Forget")
    assert app.home.read_index()[0] == []
    back()
    assert app.home.read_index()[0] == ["[2026-01-02 10:00] Likes tea."]


def test_the_last_note_of_a_topic_takes_the_topic_along(app):
    app.home.write_index([], {"travel.md": "Trips"})
    app.home.write_topic("travel.md", ["Likes trains."])
    _, back = do(page(app, "memory")["Travel"]["Likes trains."], "Forget")
    assert app.home.read_index()[1] == {} and "Travel" not in page(app, "memory")
    back()
    assert app.home.read_index()[1] == {"travel.md": "Trips"} and app.home.topic_facts("travel.md") == ["Likes trains."]


def test_the_soul_and_your_rules(app):
    app.home.save_rules(["Be brief.", "Call me Sam."])
    found = page(app, "soul")
    assert list(found["Rules you gave me"]) == ["Be brief.", "Call me Sam."]
    assert "You are Jarvis, my personal assistant." in found["Soul"] and "Your mission" in found and "How I've asked you to behave" not in found
    _, back = do(found["Rules you gave me"]["Be brief."], "Drop this rule")
    assert app.home.rules() == ["Call me Sam."]
    back()
    assert app.home.rules() == ["Be brief.", "Call me Sam."]


def test_the_first_tab_counts_everything_and_says_what_comes(app):
    add_tasks(app, ("late", day(-2), {}), ("now", day(0), {}))
    app.reminders.add(NOW + timedelta(hours=2), "call Tom")
    app.reminders.add(NOW + timedelta(days=9), "far away")
    add_routine(app, active=False)
    found = page(app, "overview")
    assert list(found["Coming up"]) == ["call Tom"] and found["Coming up"]["call Tom"].right == "Reminder \u00b7 11 AM"
    counts = {title: item.right for title, item in found["What I keep track of"].items()}
    assert counts["Tasks"] == "2 open \u00b7 1 overdue" and counts["Reminders"] == "2 set" and counts["Jobs"] == "1 scheduled \u00b7 1 paused"
    assert [i.tab for i in found["What I keep track of"].values()] == [id for id, _ in TABS[1:]]


def test_days_are_short():
    today = date(2026, 12, 30)
    assert [short_day(date(*d), today) for d in ((2026, 12, 29), (2027, 1, 2), (2026, 12, 21), (2028, 1, 3))] == ["Yesterday", "Saturday", "Mon, Dec 21", "Mon, Jan 3, 2028"]


def test_it_opens_when_you_ask_for_it():
    opened = []
    box = Toolbox(lambda messages, tools: [("show_overview", {"tab": "jobs"})])
    box.register(ShowOverview(lambda tab: opened.append(tab) or True))
    assert box.use_tools("show me the overview of the jobs") == "Here it is." and opened == ["jobs"]
    assert box.use_tools("what's the weather?") is None
    show = ShowOverview(lambda tab: opened.append(tab))
    assert "without the sidebar" in show.open("nonsense") and opened[-1] == "overview"


def test_the_pages_of_projects_can_be_opened(app, tmp_path):
    page_ = SimpleNamespace(stands="Moved to May.")
    app.project_pages = SimpleNamespace(all=lambda: [("Northwind", page_, tmp_path / "Northwind.md", NOW.date())])
    item = page(app, "memory")["Projects"]["Northwind"]
    assert (item.detail, item.right, item.link.label) == ("Moved to May.", "Today", "Open the page")
    app.project_pages = SimpleNamespace(all=lambda: [])
    assert "Projects" not in page(app, "memory")
