"""Deciding what to do with what others want: suggestions, decisions, drafts and reminders. All names and requests are made up."""

import types
from datetime import date, datetime, timedelta

import pytest

import assistant
import triage
from checkins import Checkins
from emails import Emails
from goals import Goals
from tasks import Tasks
from toolbox import Toolbox
from triage import DELEGATE, DO, IGNORE, LATER, QUICK, Sorter, suggest

WED = date(2027, 1, 6)
FORM = """# Goals

## Goal 1: Move the Northwind platform to the cloud (60%)

## Goal 2: Grow the architecture community (40%)
"""
PRIYA = {"name": "Shah, Priya", "address": "priya@example.org", "copy": False}
ME = {"name": "Kapil Example", "address": "kapil@example.org", "copy": False}


class Model:
    """Judges as told: kind and size by a word in the title, and the goal likewise."""
    def __init__(self):
        self.judges, self.goal, self.text, self.asked, self.broken = {}, {}, "", 0, False

    def __call__(self, prompt, schema):
        self.asked += 1
        if self.broken:
            raise RuntimeError("no model")
        fields = schema["properties"]
        if "text" in fields:
            return {"text": self.text}
        if "goal" in fields:
            return {"goal": next((g for w, g in self.goal.items() if w in prompt.split("A new task on their to-do list:")[1]), "none")}
        if "same" in fields:
            return {"about": "", "same": "yes"}
        if "fits" in fields:
            return {"about": "", "fits": "no"}
        kind, size, thing = next((v for w, v in self.judges.items() if w in prompt.split("\n")[0]), ("expert", "hours", ""))
        return {"what": "", "thing": thing, "kind": kind, "size": size}


@pytest.fixture
def s(tmp_path):
    model = Model()
    goals = Goals(tmp_path / "goals.md", model, today=lambda: WED)
    goals.path.write_text(FORM, encoding="utf-8")
    goals.confirm_goals()
    tasks = Tasks(tmp_path / "tasks.json", goals=goals, today=lambda: WED)
    emails = Emails(tmp_path / "emails.json", tasks, lambda: "Kapil", read=lambda since, known: {"mails": [], "more": False}, show=lambda m: None, note=lambda t: None)
    s = Sorter(tmp_path / "triage.json", tasks, emails, goals, lambda: "Kapil", model, room=lambda minutes: f"Room for {minutes}.", copy=lambda text: s.copied.append(text) or True)
    s.model, s.copied, s.calls = model, [], []
    s.box = Toolbox(lambda messages, schemas: s.calls)
    s.checkins = Checkins(tmp_path / "checkins.json", tasks, goals=goals, emails=emails, sorter=s)
    for module in (s, emails, s.checkins, goals, tasks):
        s.box.register(module)
    return s


def say(s, text, *calls):
    s.calls = list(calls)
    return s.box.command(text) or (s.box.use_tools(text) if s.box.about(text) else None)


def asks(s, title, who="Priya Shah", due=None, subject="", box="in"):
    """An action from an email."""
    other = {"name": who, "address": "x@example.org", "copy": False}
    mail = {"id": title, "store": "s", "mid": title, "box": box, "at": "2027-01-05 09:00", "subject": subject or title, "conversation": title, "from": other if box == "in" else ME,
            "to": [ME] if box == "in" else [other], "text": "x"}
    s.tasks.add_from_email(title, due, s.emails._record(mail))


def task(s, title):
    return next((t for t in s.tasks.store.load() if t["title"] == title), None)


# ---------------------------------------------------------------- the suggestion

@pytest.mark.parametrize("kind, size, role, goal, due, wanted", [
    ("fun", "hours", True, None, None, IGNORE), ("fun", "minutes", True, "G1", None, QUICK), ("duty", "minutes", True, None, None, QUICK),
    ("chore", "hours", True, None, None, DELEGATE), ("chore", "hours", True, "G1", None, DELEGATE), ("expert", "hours", False, None, None, DELEGATE),
    ("expert", "hours", True, "G1", WED + timedelta(days=1), DO), ("expert", "hours", True, "G1", WED + timedelta(days=20), LATER), ("expert", "days", True, None, None, LATER)])
def test_what_it_suggests(kind, size, role, goal, due, wanted):
    assert suggest({"kind": kind, "size": size, "role": role}, goal, due, WED) == wanted


def test_what_you_promised_is_never_ignored_or_handed_over():
    assert suggest({"kind": "fun", "size": "hours", "role": True}, None, None, WED, promised=True) == LATER
    assert suggest({"kind": "chore", "size": "hours", "role": True}, None, None, WED, promised=True) == LATER


def test_a_survey_is_never_work(s):
    s.model.goal = {"survey": "G2"}
    asks(s, "fill in the canteen survey", "Facilities")
    assert "nobody's work depends on it. I suggest ignoring it." in say(s, "sort my actions")


def test_a_goal_for_what_others_owe_you_has_to_share_a_word(s):
    s.model.goal = {"numbers": "G1", "Northwind": "G1"}
    owed(s, what="the budget numbers")
    owed(s, what="the Northwind test results")
    said = say(s, "sort my actions")
    assert "budget numbers" in said and "support" not in said and "support G1" in say(s, "drop it")


def test_the_subject_of_a_reply_comes_from_the_request(s):
    asks(s, "update the integration diagram")
    s.model.judges = {"diagram": ("expert", "hours", "update the integration diagram")}
    assert s._facts(s.actions()[0])["thing"] == "the integration diagram"
    s.model.judges = {"diagram": ("expert", "hours", "the payroll system")}  # made up
    assert s._judge(s.actions()[0], s.model)["thing"] == ""


# ---------------------------------------------------------------- going through them

def test_one_by_one(s):
    s.model.judges = {"architecture": ("expert", "hours", "the architecture"), "survey": ("fun", "minutes", ""), "rooms": ("chore", "hours", "")}
    s.model.goal = {"architecture": "G1"}
    asks(s, "update the architecture", due="2027-01-07")
    asks(s, "fill in the canteen survey", "Facilities")
    asks(s, "count the rooms", "Tom Berg", due="2027-01-20")
    first = say(s, "Sort my actions")
    assert first.startswith("You have 3 actions to decide on. Priya Shah asks: update the architecture, due tomorrow. It seems to support G1, Move the Northwind platform to the cloud. "
                            "I suggest doing it yourself.")
    second = say(s, "Yes")
    assert "update the architecture stays on your list, due tomorrow, and it counts towards G1" in second and "I've drafted a reply to Priya Shah." in second
    assert "Tom Berg asks: count the rooms" in second and "somebody else could do it. I suggest delegating it." in second
    assert say(s, "yes please") == "Who should do it?"
    third = say(s, "Marta")
    assert "count the rooms is with Marta" in third and "a request to Marta and a reply to Tom Berg" in third and "nobody's work depends on it. I suggest ignoring it." in third
    end = say(s, "ok")
    assert "took fill in the canteen survey off your list" in end and "1 to do yourself, 1 delegated and 1 ignored" in end and "3 drafts are ready" in end
    assert task(s, "update the architecture")["goal"] == "G1" and task(s, "count the rooms")["status"] == "blocked" and not task(s, "fill in the canteen survey")
    assert "Nothing is waiting" in say(s, "sort my actions")


def test_nothing_changes_before_you_decide(s):
    asks(s, "count the rooms")
    before = s.tasks.store.load()
    say(s, "go through my actions")
    say(s, "why?")
    say(s, "skip")
    assert s.tasks.store.load() == before and not s.drafts()


@pytest.mark.parametrize("said, choice, day, who", [
    ("Do it", DO, None, None), ("I'll do it myself", DO, None, None), ("Do it quickly", QUICK, "2027-01-06", None), ("Schedule it for Friday", LATER, "2027-01-08", None), ("Thursday", LATER, "2027-01-07", None),
    ("I'll do it on Monday", LATER, "2027-01-11", None), ("Delegate it to Tom Berg please", DELEGATE, None, "Tom Berg"), ("Let Marta do it", DELEGATE, None, "Marta"), ("Marta can do that", DELEGATE, None, "Marta"),
    ("Give it to my team", DELEGATE, None, "my team"), ("Later, on January 15", LATER, "2027-01-15", None)])
def test_your_own_decision(s, said, choice, day, who):
    asks(s, "count the rooms")
    say(s, "sort my actions")
    say(s, said)
    t = task(s, "count the rooms")
    assert t["sorted"]["choice"] == choice and t["sorted"].get("who") == who and (day is None or t["due"] == day)


@pytest.mark.parametrize("said", ["Ignore it", "Drop it.", "Say no to this one", "I'm not doing that"])
def test_ignoring(s, said):
    asks(s, "count the rooms")
    say(s, "sort my actions")
    assert "off your list" in say(s, said) and not task(s, "count the rooms")


@pytest.mark.parametrize("said", ["Don't ignore it", "What's the weather like?", "Should I do it?", "Remind me to call Lena at 4", "Don't do it quickly", "Tell me something about Rome"])
def test_what_is_no_decision_changes_nothing(s, said):
    asks(s, "count the rooms")
    say(s, "sort my actions")
    before = s.tasks.store.load()
    say(s, said)
    assert s.tasks.store.load() == before


def test_scheduling_asks_for_a_day_and_suggests_one(s):
    asks(s, "count the rooms", due="2027-01-12")
    s.tasks.store.add_quietly({**task(s, "count the rooms"), "title": "other", "due": "2027-01-07", "email": None, "sorted": {"choice": DO, "on": "2027-01-06"}})
    say(s, "sort my actions")
    assert say(s, "schedule it") == "For which day? On Friday looks good."  # Thursday has a task already
    assert "scheduled for Friday" in say(s, "yes") and task(s, "count the rooms")["due"] == "2027-01-08"


def test_later_than_needed_is_said_in_the_reply(s):
    asks(s, "count the rooms", due="2027-01-07")
    say(s, "sort my actions")
    assert "later than tomorrow, when it's needed" in say(s, "schedule it for January 15")
    assert "I won't be able to do this by Thursday, January 7, but I can do it by Friday, January 15." in s.drafts()[0]["text"]


def test_the_reply_promises_the_day_it_is_needed_and_not_the_planned_one(s):
    asks(s, "count the rooms", due="2027-01-20")
    say(s, "sort my actions")
    say(s, "schedule it for Friday")
    assert task(s, "count the rooms")["due"] == "2027-01-08" and "by Wednesday, January 20" in s.drafts()[0]["text"]


def test_taking_a_decision_back(s):
    asks(s, "count the rooms", due="2027-01-07")
    asks(s, "send the slides", due="2027-01-08")
    say(s, "sort my actions")
    say(s, "ignore it")
    assert "Okay, I took that back. Priya Shah asks: count the rooms" in say(s, "undo that")
    assert task(s, "count the rooms") and not s.drafts()
    assert "send the slides" in say(s, "do it") and "2 to do yourself" in say(s, "do it")


def test_stopping_and_going_on(s):
    asks(s, "count the rooms", due="2027-01-07")
    asks(s, "send the slides", due="2027-01-08")
    say(s, "sort my actions")
    say(s, "do it")
    assert say(s, "that's enough for now").startswith("Okay. 1 action is left for later. Decided: 1 to do yourself.")
    assert say(s, "do it") is None and "sorted" not in task(s, "send the slides")
    s.box.drop_questions()
    assert "send the slides" in say(s, "sort my actions")


def test_another_feature_can_come_in_between(s):
    asks(s, "count the rooms")
    say(s, "sort my actions")
    say(s, "what are my tasks")
    assert say(s, "yes") is None and "sorted" not in task(s, "count the rooms")
    assert "count the rooms" in say(s, "continue")


def test_a_decision_in_other_words_goes_to_the_model(s):
    asks(s, "count the rooms")
    say(s, "sort my actions")
    assert "is with Tom" in say(s, "Tom is better placed for this one", ("decide_action", {"choice": "delegate", "who": "Tom"}))
    asks(s, "send the slides")
    say(s, "sort my actions")
    assert say(s, "somebody better placed should have it", ("decide_action", {"choice": "delegate", "who": "Lena"})) == "Who should do it?"  # Lena is made up


def test_deciding_about_one_task_by_name(s):
    asks(s, "count the rooms")
    asks(s, "send the slides")
    assert "count the rooms off your list" in say(s, "ignore the rooms", ("decide_action", {"choice": "ignore", "task": "count the rooms"}))
    assert "couldn't find" in say(s, "ignore the rooms and the slides", ("decide_action", {"choice": "ignore", "task": "buy milk"}))
    assert task(s, "send the slides")


def test_without_goals_or_a_model(s):
    s.goals = None
    s.model.broken = True
    asks(s, "count the rooms")
    said = say(s, "sort my actions")
    assert "I don't have your goals yet" in said and said.endswith("What would you like to do with it?")
    assert "stays on your list" in say(s, "do it")


def test_your_own_goal_link_wins(s):
    asks(s, "count the rooms")
    items = s.tasks.store.load()
    items[0]["goal"] = "G2"
    s.tasks.store.save(items, "x")
    assert "support G2" in say(s, "sort my actions")


def test_quick_ones_are_done_in_one_go(s):
    s.model.judges = {"rooms": ("expert", "minutes", ""), "slides": ("expert", "minutes", "")}
    asks(s, "count the rooms")
    asks(s, "send the slides")
    say(s, "sort my actions")
    say(s, "yes")
    assert "The quick ones take about 20 minutes together: count the rooms; send the slides. Room for 20." in say(s, "yes")
    assert "20 minutes" in say(s, "what are my quick ones", ("decided", {"choice": "quickly"}))


# ---------------------------------------------------------------- the background

def test_judged_ahead_and_again_when_the_goals_change(s):
    asks(s, "count the rooms")
    assert s.due()
    s.work(s.model)
    n = s.model.asked
    s.next_look = datetime.min
    assert not s.due()
    say(s, "sort my actions")
    assert s.model.asked == n  # it was ready
    s.goals.path.write_text(FORM + "\n", encoding="utf-8")
    s.next_look = datetime.min
    assert s.due()


def test_an_interruption_gets_through_and_nothing_is_kept(s):
    asks(s, "count the rooms")

    def stopped(prompt, schema):
        raise assistant.Interrupted
    with pytest.raises(assistant.Interrupted):
        s.work(stopped)
    assert not s._load()["judged"]


# ---------------------------------------------------------------- what others owe you

def owed(s, who="Tom Berg", what="the vendor quote", by="2027-01-05", source=""):
    return s.emails.add_follow_up(who, what, by, source)


def test_reminding_waiting_and_dropping(s):
    for what in ("the vendor quote", "the test results", "the site plan"):
        owed(s, what=what)
    assert "3 late answers from others" in (said := say(s, "sort my actions")) and "Tom Berg still owes you the vendor quote" in said
    said = say(s, "yes")
    assert "I've drafted a reminder to Tom Berg." in said and "the vendor quote" in s.drafts()[0]["text"] and "[" not in s.drafts()[0]["text"]
    assert "come back to it after Friday" in say(s, "wait longer")
    assert "no longer wait for the site plan" in say(s, "I already have it")
    assert [w["by"] for w in s.emails.follow_ups()] == ["2027-01-08", "2027-01-08"]


def test_a_reminder_when_you_ask_for_one(s):
    owed(s, by="2027-01-20", source="the design review")
    said = say(s, "Send Tom a reminder about the quote", ("remind_person", {"who": "Tom"}))
    assert "I've drafted a reminder to Tom Berg about the vendor quote" in said and "we agreed that I would get the vendor quote from you" in s.shown(said)
    assert not s.about("remind me to call Tom")


def test_opening_your_email_comes_with_a_reminder(s):
    id = owed(s)
    s.emails._change(lambda data: data["waiting"][0].update(key="k"))
    s.emails.question = ("k", id, datetime.now() + timedelta(minutes=1))
    assert "I've drafted a reminder to Tom Berg." in s.emails.command("yes")
    assert s.copied


# ---------------------------------------------------------------- the drafts

def test_a_draft_is_shown_and_copied_and_not_read_aloud(s):
    s.model.judges = {"rooms": ("expert", "hours", "the rooms")}
    asks(s, "count the rooms", due="2027-01-07", subject="Rooms")
    say(s, "sort my actions")
    said = say(s, "do it")
    draft = "Hi Priya,\n\nThank you for your email about the rooms. I'm working on it, and you will have it by Thursday, January 7.\n\nBest regards,\nKapil"
    assert draft not in said and draft in s.shown(said) and "[Open email: Rooms (Priya Shah)](email:" in s.shown(said) and s.copied == [draft]
    assert not s.shown("Something else.")
    assert "Hi Priya, Thank you" in say(s, "read me the draft")
    assert "clipboard" in say(s, "copy the draft") and len(s.copied) == 2


def test_nobody_asked_so_nobody_gets_a_reply(s):
    s.tasks.store.add_quietly({"title": "book the room", "project": None, "priority": "normal", "status": "todo", "due": None, "created": None, "done_on": None, "goal": None, "asked_by": "", "meeting": "Review"})
    assert "Book the room." in say(s, "sort my actions")
    say(s, "do it")
    assert not s.drafts()


def test_changing_a_draft(s):
    asks(s, "count the rooms", due="2027-01-07")
    say(s, "sort my actions")
    say(s, "do it")
    s.model.text = "Hi Priya,\n\nI'm on it.\n\nBest regards,\nKapil"
    assert "changed the draft" in say(s, "make it shorter", ("change_draft", {"change": "shorter"})) and s.drafts()[0]["text"] == s.model.text
    s.model.text = "Hi Priya,\n\nYou'll have it on Tuesday at 9.\n\nBest regards,\nKapil"
    assert "as it was" in say(s, "make it friendlier", ("change_draft", {"change": "friendlier"})) and "Tuesday" not in s.drafts()[0]["text"]


def test_drafts_go_when_they_are_no_longer_needed(s):
    asks(s, "count the rooms")
    asks(s, "send the slides")
    say(s, "sort my actions")
    say(s, "do it")
    say(s, "ignore it")
    assert len(s.drafts()) == 2
    key = task(s, "count the rooms")["email"]
    s.emails._record({"id": "9", "store": "s", "mid": "9", "box": "sent", "at": f"{datetime.now() + timedelta(minutes=5):%Y-%m-%d %H:%M}", "subject": "x", "conversation": s.emails.mail(key)["conversation"],
                      "from": ME, "to": [PRIYA], "text": "x"})
    assert [d["title"] for d in s.drafts()] == ["send the slides"]  # you've written to Priya
    s.tasks.store.undo()  # the task that was ignored is back
    assert not s.drafts()


def test_nothing_here_can_send(s):
    code = open(triage.__file__, encoding="utf-8").read()
    assert "import outlook" not in code and "win32com" not in code and "smtplib" not in code


# ---------------------------------------------------------------- check-ins

NOON = datetime(2027, 1, 6, 12)


def test_a_check_in_offers_to_go_through_them(s):
    asks(s, "count the rooms")
    s.checkins._change(lambda data: data.update(briefed="2027-01-06"))
    s.emails._change(lambda data: data.update(untold=[]))
    topic = s.checkins.pick(NOON)
    assert topic.kind == "sort" and topic.text == "1 action from others is waiting for your decision. Shall we go through them now?"
    s.checkins.raised(topic, topic.text, NOON)
    assert "Priya Shah asks: count the rooms" in say(s, "yes")
    s.checkins.raised(topic, topic.text, NOON)
    assert say(s, "not now").startswith("Okay. Say, sort my actions")


def test_what_you_delegated_is_asked_about_after_two_working_days(s):
    asks(s, "count the rooms")
    say(s, "sort my actions")
    say(s, "delegate it to Marta")
    assert not s.topics(NOON) and not [t for t in s.checkins._candidates(s.checkins._load(), NOON) if t.kind == "task"]
    topic, = s.topics(NOON + timedelta(days=2))
    assert topic.text == "On Wednesday, January 6 you gave this to Marta: count the rooms. Is it done?"
    s.raised(topic, NOON + timedelta(days=2))
    assert not s.topics(NOON + timedelta(days=5)) and s.topics(NOON + timedelta(days=6))
    assert "with Marta since today" in say(s, "what did I delegate", ("decided", {"choice": "delegate"}))


# ---------------------------------------------------------------- in the assistant

def test_drafts_go_under_the_answer_in_the_quick_bar():
    a = object.__new__(assistant.Assistant)
    a.sorter = types.SimpleNamespace(shown=lambda said: "the draft" if said == "x" else "")
    a.emails = types.SimpleNamespace(links=lambda said: "a link")
    assert a._email_links("x") == "the draft" and a._email_links("y") == "a link"
