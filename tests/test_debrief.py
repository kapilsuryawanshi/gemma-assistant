"""What came out of a meeting: asking for it, sorting it, saving it, correcting it and finding it again. All meetings are made up."""

import json
import queue
import types
from datetime import datetime, timedelta

import pytest

import assistant
from debrief import Debriefs, asked_by, checked, sentences, split
from emails import Emails
from meetings import Meetings
from tasks import Tasks
from test_meetings import FakeOutlook, raw

NOW = datetime(2027, 1, 6, 11, 5)  # a Wednesday, just after the design review
TODAY = NOW.date()
REVIEW = {"title": "Northwind design review", "start": "2027-01-06 10:00"}
TOLD = ("It went well. We decided to go with Postgres. I need to update the design document by Friday. Priya will send the load test results on Monday. "
        "The customer approved the integration design.")


def item(number, kind, what, who="", result="", due=""):
    return {"number": number, "kind": kind, "who": who, "what": what, "result": result, "due": due}


SORTED = [item(1, "other", "it went well"), item(2, "decision", "go with Postgres", "we"), item(3, "to_do", "update the design document", "Kapil", due="by Friday"),
          item(4, "to_do", "send the load test results", "Priya", "the load test results", "on Monday"),
          item(5, "done", "approved the integration design", "the customer")]


class FakeEvidence:
    open = None

    def __init__(self):
        self.offered = []

    def offer(self, what):
        self.offered.append(what)
        return f"Shall I log this as evidence for G1: {what}?"


@pytest.fixture
def d(tmp_path):
    tasks = Tasks(tmp_path / "tasks.json", today=lambda: TODAY)
    emails = Emails(tmp_path / "emails.json", tasks, lambda: "Kapil", settings={"on": False})
    outlook = FakeOutlook()
    meetings = Meetings(read=outlook, note=lambda text: None)
    meetings._fetch(TODAY, TODAY + timedelta(days=14), NOW)
    d = Debriefs(tmp_path / "debriefs.json", tasks, emails, lambda: "Kapil", meetings=meetings, save=lambda s: d.saved.append(s), note=lambda text: d.notes.append(text))
    d.saved, d.notes, d.answers, d.outlook = [], [], [SORTED], outlook

    def model(prompt, schema):
        d.prompt, answer = prompt, d.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return {"items": answer}
    d.ask_model = model
    return d


def open_tasks(d):
    return {t["title"]: t for t in d.tasks.store.load() if t["status"] != "done"}


def owed(d):
    return [(f["who"], f["what"], f["by"], f["source"]) for f in d.emails.follow_ups()]


def tell(d):
    d.question(REVIEW)
    return d.command(TOLD, NOW)


# ---------------------------------------------------------------- when it asks

def test_it_asks_after_a_meeting_with_others(d):
    assert d.to_ask(NOW) == REVIEW
    assert d.to_ask(datetime(2027, 1, 6, 10, 30)) is None  # still going on
    assert d.to_ask(datetime(2027, 1, 6, 9, 20)) is None   # the stand-up is too short
    assert d.to_ask(datetime(2027, 1, 6, 13, 30)) is None  # too long ago


def test_not_right_before_the_next_meeting(d):
    d.outlook.events = [*d.outlook.events, raw("2027-01-06 11:00", "2027-01-06 11:45", "Vendor call")]
    d.meetings._fetch(TODAY, TODAY + timedelta(days=14), NOW)
    assert d.to_ask(NOW) is None
    assert d.to_ask(datetime(2027, 1, 6, 11, 46))["title"] == "Vendor call"  # the last one first


def test_it_calls_twice_at_most_and_asks_once(d):
    d.calling(REVIEW)
    assert d.to_ask(NOW) == REVIEW
    d.calling(REVIEW)
    assert d.to_ask(NOW) is None


def test_once_told_it_does_not_ask(d):
    d.command("Let's debrief the design review", NOW)
    d.command(TOLD, NOW)
    d.open = None
    assert d.to_ask(NOW) is None


@pytest.mark.parametrize("said, answer", [
    ("No, nothing", "Okay, nothing noted."), ("I wasn't there", "Okay, nothing noted."), ("It was cancelled", "Okay, nothing noted."),
    ("Not now", "Okay, I'll ask again in half an hour."), ("Yes", "Go ahead.")])
def test_short_answers(d, said, answer):
    d.question(REVIEW)
    assert d.command(said, NOW) == answer


def test_later_asks_again(d):
    d.question(REVIEW)
    d.command("later", NOW)
    assert d.to_ask(NOW + timedelta(minutes=20)) is None
    assert d.to_ask(NOW + timedelta(minutes=31)) == REVIEW


@pytest.mark.parametrize("said", ["What's my next meeting?", "Remind me to call Tom at 4", "Open the quick bar", "Add buy milk to my tasks", "Hm okay"])
def test_something_else_is_not_the_debrief(d, said):
    d.question(REVIEW)
    assert d.command(said, NOW) is None


def test_no_more_questions(d):
    d.question(REVIEW)
    assert d.command("Don't ask me about this meeting again", NOW) == "Okay, I won't ask after Northwind design review any more."
    assert d.saved == [{"ask": True, "never": ["Northwind design review"]}]
    assert d.to_ask(NOW) is None
    d.question(REVIEW)
    assert "after meetings any more" in d.command("Stop asking me after meetings", NOW)
    assert d.saved[-1]["ask"] is False
    d.context("Ask me after meetings again", NOW)
    assert next(t for t in d.tools if t.name == "ask_after_meetings").run({"on": True}).startswith("Okay, I'll ask")
    assert d.saved[-1] == {"ask": True, "never": []}


# ---------------------------------------------------------------- what's saved

def test_everything_goes_where_it_belongs(d):
    assert tell(d) == ("Noted for Northwind design review. Decided: go with Postgres. Achieved: the customer approved the integration design. On your task list: "
                       "update the design document, due Friday. Others owe you: Priya, the load test results, due Monday. If something is wrong, tell me.")
    task = open_tasks(d)["update the design document"]
    assert (task["due"], task["meeting"], task["asked_by"], task["goal"], task["debrief"]) == ("2027-01-08", "Northwind design review", "", None, 1)
    assert owed(d) == [("Priya", "the load test results", "2027-01-11", "the meeting Northwind design review")]
    assert "it went well" not in d.path.read_text(encoding="utf-8").lower()  # what you said isn't kept


def test_an_achievement_is_offered_as_evidence(d):
    d.evidence = FakeEvidence()
    assert tell(d).endswith("Shall I log this as evidence for G1: the customer approved the integration design?")


def test_undoing_your_own_change_leaves_the_debrief_alone(d):
    d.tasks.add_task(["buy milk"])
    tell(d)
    d.tasks.undo_task_change()
    assert list(open_tasks(d)) == ["update the design document"]


def test_a_task_that_is_there_already(d):
    d.tasks.add_task(["update the design document"])
    assert "Already on your list: update the design document." in tell(d)
    assert len(open_tasks(d)) == 1


def test_nothing_in_it(d):
    d.answers = [[item(1, "other", "the usual status round")]]
    d.question(REVIEW)
    assert "haven't noted anything" in d.command("Nothing much happened, it was the usual status round.", NOW)
    assert not d.path.exists() or not d._load()["debriefs"]


def test_when_the_model_does_not_work_nothing_is_lost(d):
    d.answers = [RuntimeError("no Ollama"), SORTED]
    d.question(REVIEW)
    assert "I still have what you said" in d.command(TOLD, NOW)
    assert d.command("Try again", NOW).startswith("Noted for Northwind design review.")


@pytest.mark.parametrize("raw_item, sentence, expected", [
    (item(1, "to_do", "buy a new laptop", "Kapil"), "I have to update the plan.", None),                      # made up
    (item(1, "to_do", "send the plan", "Zoe"), "Someone has to send the plan.", ("mine", "", True)),          # a name nobody said
    (item(1, "to_do", "tell the purchasing team", "we"), "We need to tell the purchasing team.", ("mine", "", True)),
    (item(1, "to_do", "leads it", "Ravi"), "Ravi leads it.", None),
    (item(1, "decision", "cut the training part"), "Sam thinks we have to cut the training part.", None),     # an opinion
    (item(1, "done", "the review went well"), "The review went well.", None),
    (item(1, "decision", "accepted the architecture"), "The architecture was accepted by the board.", ("done", None, None))])
def test_what_the_model_says_is_checked(raw_item, sentence, expected):
    got = checked(raw_item, sentence, "Kapil", TODAY, sentence)
    assert (got and (got["kind"], got.get("who"), got.get("unsure"))) == expected


def test_what_someone_wants_from_you_is_yours(d):
    d.answers = [[item(1, "to_do", "get the cost estimate", "Omar", "the cost estimate", "by Thursday")]]
    d.question(REVIEW)
    d.command("Omar wants the cost estimate from me by Thursday.", NOW)
    task = open_tasks(d)["get the cost estimate"]
    assert (task["asked_by"], task["due"]) == ("Omar", "2027-01-07") and not owed(d)


def test_a_day_from_another_sentence_does_not_count(d):
    d.answers = [[item(1, "to_do", "write the user stories", "Alex", "the user stories", "by January 20"), item(2, "to_do", "prepare the test plan", "Nina", "the test plan", "by January 20")]]
    d.question(REVIEW)
    d.command("Alex has to write the user stories, Nina prepares the test plan by January 20.", NOW)
    assert [i["due"] for i in d.open["items"]] == [None, "2027-01-20"]


def test_sentences_are_split_where_someone_else_comes_in():
    assert sentences("Alex writes the user stories, Nina prepares the test plan by January 20, and I'll draw the diagram.") == [
        "Alex writes the user stories", "Nina prepares the test plan by January 20", "I'll draw the diagram."]
    assert sentences("On Monday, Priya will send the results.") == ["On Monday, Priya will send the results."]
    assert sentences("Priya and Tom will send the results to me.") == ["Priya and Tom will send the results to me."]


def test_two_tasks_in_one():
    assert [i["what"] for i in split({"kind": "mine", "what": "call the vendor and book a room"})] == ["call the vendor", "book a room"]
    assert len(split({"kind": "mine", "what": "update the document and send it to Maria"})) == 1


@pytest.mark.parametrize("what, told, who", [
    ("send Sam the cloud costs", "I promised to give Sam the costs", "Sam"), ("provide the estimate to Omar", "It was with Omar and Beth", "Omar"),
    ("update the Postgres plan", "I update the Postgres plan", ""), ("draw the diagram", "I draw it", "")])
def test_who_waits_for_it(what, told, who):
    assert asked_by(what, told, "Kapil") == who


# ---------------------------------------------------------------- corrections

def change(change, number, kind, what, who="", result="", due=""):
    return {"change": change, "number": number, "kind": kind, "who": who, "what": what, "result": result, "due": due}


def test_someone_else_does_it(d):
    tell(d)
    d.answers = [[change("replace", 2, "to_do", "update the design document", "Tom", "the design document")]]
    assert d.command("No, Tom updates the design document", NOW).startswith("Corrected. ")
    assert not open_tasks(d) and sorted(o[:2] for o in owed(d)) == [("Priya", "the load test results"), ("Tom", "the design document")]
    assert next(o for o in owed(d) if o[0] == "Tom")[2] == "2027-01-08"  # the day stays
    assert len(d._load()["debriefs"]) == 1


def test_you_do_it_whatever_the_model_says(d):
    tell(d)
    d.answers = [[change("replace", 3, "to_do", "send the load test results", "Priya", "the load test results", "Monday")]]
    d.command("Actually I'm sending the load test results myself", NOW)
    assert "send the load test results" in open_tasks(d) and not owed(d)


def test_the_name_you_say_counts(d):
    tell(d)
    d.answers = [[change("replace", 3, "to_do", "send the load test results", "Priya")]]
    d.command("No, Omar sends the load test results", NOW)
    assert [o[:2] for o in owed(d)] == [("Omar", "the load test results")]


def test_another_day(d):
    tell(d)
    d.answers = [[change("replace", 2, "to_do", "update the design document", "Kapil", due="by Friday")]]
    d.command("No, the design document is due on January 14", NOW)
    assert open_tasks(d)["update the design document"]["due"] == "2027-01-14"


def test_a_change_that_the_model_calls_new(d):
    tell(d)
    d.answers = [[change("add", 0, "to_do", "update the design document", "Kapil", due="by January 14")]]
    d.command("No, the design document is due on January 14", NOW)
    assert [t["due"] for t in d.tasks.store.load()] == ["2027-01-14"]


def test_no_change_is_not_called_corrected(d):
    tell(d)
    d.answers = [[change("replace", 1, "decision", "go with Postgres", "we")]]
    assert d.command("No, we go with Postgres", NOW).startswith("I'm not sure what to change")


def test_leaving_something_out(d):
    tell(d)
    assert d.command("Leave out the load test results", NOW) == "Okay, I took out this: send the load test results."
    assert not owed(d) and open_tasks(d)


def test_undo_takes_all_of_it_back(d):
    d.emails.add_follow_up("Priya", "the load test results", "2027-01-12", "a call")  # was there before
    d.tasks.add_task(["buy milk"])
    tell(d)
    assert d.command("Undo that", NOW) == "Okay, I removed everything I noted from that meeting."
    assert list(open_tasks(d)) == ["buy milk"] and len(owed(d)) == 1 and not d._load()["debriefs"]


@pytest.mark.parametrize("said", ["Yes", "No", "What's next?", "Remove the bank task", "Set a timer", "Thanks"])
def test_what_is_not_a_correction(d, said):
    tell(d)
    assert d.command(said, NOW) is None


# ---------------------------------------------------------------- starting yourself, and looking back

@pytest.mark.parametrize("said, title", [
    ("Debrief", "Northwind design review"), ("Let's debrief the stand-up", "Stand-up"), ("I want to debrief the call with Priya", "call with Priya")])
def test_you_start(d, said, title):
    assert d.command(said, NOW).endswith("What was decided, what will you do, and what do others owe you?")
    assert d.open["event"]["title"] == title


def test_without_a_calendar(d):
    d.meetings = None
    assert d.command("debrief", NOW) == "What was decided, what will you do, and what do others owe you?"
    assert d.command(TOLD, NOW).startswith("Noted. ")
    assert d.to_ask(NOW) is None


def test_all_in_one_go(d):
    assert d.command("Debrief of the design review: " + TOLD, NOW).startswith("Noted for Northwind design review.")


@pytest.mark.parametrize("said, has", [
    ("What did we decide in the design review?", "today. Decided: go with Postgres."), ("What did we decide about Postgres?", "go with Postgres"),
    ("What came out of my last meeting?", "Still on your list: update the design document. Priya owes you the load test results."),
    ("What did we decide about the holiday party?", "nothing noted about that"), ("What did we decide in the meeting yesterday?", "no notes from a meeting yesterday")])
def test_looking_back(d, said, has):
    tell(d)
    d.context(said, NOW)
    assert has in next(t for t in d.tools if t.name == "meeting_outcomes").run({})


@pytest.mark.parametrize("told", [False, True])
def test_a_past_day_without_a_meeting_is_for_the_conversation(d, told):
    if told:
        tell(d)
    d.context("Remind me what we decided yesterday", NOW)
    assert d.meeting_outcomes() is None


def test_before_the_next_meeting_of_the_same_name(d):
    tell(d)
    later = datetime(2027, 1, 11, 9, 50)
    assert d.last_time("Northwind design review", later) == (
        "Decided last time, on Wednesday, January 6: go with Postgres. Still open from then: update the design document; Priya owes you the load test results."
    )
    assert d.last_time("Budget sync", later) == ""


@pytest.mark.parametrize("text", ["", "[]", '{"debriefs": [3, {"id": 1}], "asked": 4}'])
def test_a_broken_file(d, text):
    d.path.write_text(text, encoding="utf-8")
    assert d._load()["debriefs"] == []
    assert tell(d).startswith("Noted")


@pytest.mark.parametrize("text", ["What did we decide in the design review?", "I had a call and we agreed on the price", "Let's debrief"])
def test_about_meetings(d, text):
    assert d.about(text)


@pytest.mark.parametrize("text", ["What's on my calendar?", "Remind me to call Tom", "I decided to go home", "Tell me a story"])
def test_not_about_meetings(d, text):
    assert not d.about(text)


# ---------------------------------------------------------------- in the assistant

@pytest.fixture
def a(d, monkeypatch):
    app = assistant.Assistant.__new__(assistant.Assistant)
    app.args, app.jobs, app.debriefs, app.dnd = types.SimpleNamespace(no_proactive=False, quiet="", checkin=45), queue.Queue(), d, False
    app.hold_until = app.reminder_hold = 0.0
    app.presence, app.said, app.dropped = types.SimpleNamespace(note=lambda text: None), [], []
    app.toolbox = types.SimpleNamespace(drop_questions=lambda: app.dropped.append(True))
    app.speaker = types.SimpleNamespace(cancelled=types.SimpleNamespace(is_set=lambda: False))
    app.say_fixed, app._checkin_gap = app.said.append, lambda: 60
    app._add_own = lambda kind, text: None
    app.yes = True
    app.may_start = lambda kind, detail: app.yes
    monkeypatch.setattr(d, "to_ask", lambda: REVIEW)
    return app


def test_it_asks_only_after_a_yes(a, d):
    assert a._queue_debrief()
    kind, detail = a.jobs.get()[1:]
    a.yes = False
    assert not a.proactive(kind, detail) and not a.said and d.open is None
    a.yes = True
    assert a.proactive(kind, detail)
    assert a.said == ["Northwind design review is over. What was decided, what will you do, and what do others owe you?"]
    assert d.open["stage"] == "tell" and a.dropped


@pytest.mark.parametrize("change", [{"dnd": True}, {"hold_until": 9e12}, {"reminder_hold": 9e12}])
def test_it_does_not_ask_when_you_do_not_want_to_be_disturbed(a, change):
    for name, value in change.items():
        setattr(a, name, value)
    assert not a._queue_debrief()


def test_the_settings_file_is_plain(d):
    tell(d)
    assert json.loads(d.path.read_text(encoding="utf-8"))["debriefs"][0]["decisions"] == ["go with Postgres"]
