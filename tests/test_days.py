"""One conversation for each day, and learning from all that was said and typed in it."""

import types
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock

import pytest

import background
import knowledge
import talks
from home import Home
from memory import Memory
from ollama_client import Interrupted
from talks import DAY, Talk, Talks

THURSDAY = date(2026, 12, 31)


@pytest.fixture
def days(home, monkeypatch):
    """The conversations, on days.day. days.again() starts it again."""
    class On(Talks):
        def again(self):
            new = On(home, "m", self.presence, "Gemma")
            new.now = self.now
            return new
    now = {"day": THURSDAY}
    monkeypatch.setattr(talks, "today", lambda: now["day"])
    convo = On(home, "m", MagicMock(), "Gemma")
    convo.now = now
    return convo


def quick(convo, *said):
    """An exchange in a new bubble, which is closed after it."""
    convo.start_quick()
    for text in said:
        convo.add(text, f"re {text}")
    convo.go_back()


def test_each_day_has_a_conversation(days):
    days.add("When is the appraisal?", "In March.")
    main = days.talk
    quick(days, "a")
    days.add_own("checkin", "How is the report going?")
    quick(days, "b")
    thursday = days.of_today()
    assert days.talk is main and thursday.name == "Thursday, December 31" and len(thursday.turns) == 6
    days.now["day"] += timedelta(days=1)
    assert thursday.name == "Thursday, December 31, 2026"
    quick(days, "c")
    assert days.of_today().name == "Friday, January 1" and len(days.of_today().turns) == 2 and len(thursday.turns) == 6
    assert {t.name for t in days.again().all if t.kind} == {"Thursday, December 31, 2026", "Friday, January 1"}


def test_after_midnight_it_is_still_the_same_day(monkeypatch):
    at = datetime(2027, 1, 1, 1, 30)
    monkeypatch.setattr(talks, "datetime", types.SimpleNamespace(now=lambda: at))
    assert talks.today() == THURSDAY
    at = datetime(2027, 1, 1, 4, 0)
    assert talks.today() == date(2027, 1, 1)


def test_a_day_you_were_in_does_not_go_on_the_next_day(days):
    quick(days, "a")
    thursday = days.of_today()
    days.select(thursday.id)
    days.new_day()
    assert days.talk is thursday
    days.now["day"] += timedelta(days=1)
    days.new_day()
    assert days.talk is thursday  # you're still talking
    thursday.last -= 3600
    days.new_day()
    assert days.talk is days.of_today() and not days.talk.turns
    days.select(thursday.id)  # you look at it again, and go on with it
    days.new_day()
    assert days.talk is thursday
    assert days.again().talk.day == "2027-01-01"


def test_an_answer_goes_where_it_was_asked_also_after_the_day_has_changed(days):
    days.add_own("checkin", "How is the report going?")
    thursday = days.of_today()
    days.now["day"] += timedelta(days=1)
    assert days.answer_checkins() and days.talk is thursday
    days.add("Done.", "Good.")
    days.go_back()
    assert not days.answer_checkins()  # there's nothing yet today


def test_the_page_of_a_day_has_what_came_up_in_the_bubble(days, monkeypatch):
    monkeypatch.setattr(talks, "ollama_json", lambda _model, _prompt, _schema, *_: {"title": "T", "new": [{"section": "Demo", "text": "**Moved:** to Friday"}]})
    monkeypatch.setattr(talks, "context_room", lambda _: 0)
    quick(days, "The demo moved to Friday")
    days.now["day"] += timedelta(days=1)  # it was switched off before that was done
    again = days.again()
    for _ in range(9):
        if again.needs_compaction():
            again.compact()
    thursday, = [t for t in again.all if t.kind]
    assert "To Friday" in thursday.doc.markdown() and thursday.file == "2026-12-31 Thursday, December 31, 2026.md"


def test_the_conversations_of_older_versions_are_like_the_others_now(days):
    days.add("When is the appraisal?", "In March.")
    main = days.talk
    old = Talk(kind="quick", last=1.0)
    days._keep(old)
    days.add("I moved to Pune", "Noted.", talk=old)
    days.add("Remind me at 5", "Okay.", talk=old, aside=True)
    asked = Talk(kind="checkins", last=1.0)
    days._keep(asked)
    days.add("Done.", "Good.", talk=asked)
    days.select(asked.id)
    days.back_to = main.id
    days.save()
    again = days.again()
    assert {t.name for t in again.all} == {"When is the appraisal?", "Quick chats", "Check-ins"} and not any(t.kind for t in again.all)
    assert again.talk.id == main.id and [i["said"] for i in again.to_learn.load()] == ["I moved to Pune"]
    assert len(again.again().to_learn.load()) == 1


# ---- learning from it

@pytest.fixture
def worker(days):
    app = types.SimpleNamespace(convo=days, memory=MagicMock(), wrapup=None, running=True, presence=MagicMock(), home=days.home, bg_cancel=None,
                                args=types.SimpleNamespace(model="m", no_learn=False), _quiet_for_background=lambda: True)
    app.memory.learn_from.return_value = []
    return background.Background(app)


def said(convo, text, when, talk=None):
    convo.learn_later(text, "Noted.", talk or convo.of_today(), datetime.combine(when, datetime.min.time()))


def test_what_is_left_of_a_day_is_learned_when_it_is_over(worker, days):
    for text in "abcdefgh":
        said(days, text, THURSDAY)
    assert not worker.words_left()
    days.now["day"] += timedelta(days=1)
    said(days, "today", days.now["day"])
    worker.app.convo = days.again()
    assert worker.words_left()
    worker.learn_the_rest(None)
    calls = worker.app.memory.learn_from.call_args_list
    assert ["".join(u for u, _ in c[0][0]) for c in calls] == ["abcdef", "gh"] and calls[0][0][3].date() == THURSDAY
    assert [i["said"] for i in days.to_learn.load()] == ["today"] and not worker.words_left()


def test_a_command_is_learned_from_apart_and_its_task_is_no_note(worker, days, home, monkeypatch):
    days.learn_later("Move the demo to Friday, the client is travelling", "Moved.", days.of_today(), datetime(2026, 12, 30, 9), command=True)
    said(days, "a", THURSDAY - timedelta(days=1))
    worker.learn_the_rest(None)
    assert sorted(c[0][4] for c in worker.app.memory.learn_from.call_args_list) == [False, True]
    memory = Memory(home, "m", MagicMock(), "Gemma")
    monkeypatch.setattr("memory.ollama_json", lambda *_: {"care": [], "facts": [
        {"fact": "The demo is on Friday.", "topic": "work", "kind": "plan"}, {"fact": "The client is travelling.", "topic": "work", "kind": "fact"}]})
    assert memory.learn_from([("a", "b")], commands=True) == ["The client is travelling."]


def test_a_wrapped_up_day_is_over(worker, days):
    said(days, "a", THURSDAY)
    worker.app.wrapup = types.SimpleNamespace(over=lambda: True)
    assert worker.words_left()


def test_nothing_is_lost_when_the_model_does_not_answer(worker, days):
    said(days, "a", THURSDAY - timedelta(days=1))
    worker.app.memory.learn_from.side_effect = Interrupted
    with pytest.raises(Interrupted):
        worker.learn_the_rest(None)
    worker.app.memory.learn_from.side_effect = None
    worker.app.memory.learn_from.return_value = None
    for _ in range(talks.LEARN_TRIES):
        assert worker.words_left()
        worker.learn_the_rest(None)
    assert not worker.words_left()  # but it isn't tried for ever


def test_what_was_learned_soon_is_not_learned_again(worker, days):
    said(days, "a", THURSDAY)
    worker.pending = [("a", "Noted.", None)]
    worker.app.memory.learn_from.return_value = None
    worker.app.running = False
    worker.learn()
    assert days.to_learn.load()
    worker.pending, worker.app.memory.learn_from.return_value = [("a", "Noted.", None)], []
    worker.learn()
    assert not days.to_learn.load()


def test_what_you_want_forgotten_or_deleted_is_not_learned(days):
    quick(days, "a")
    talk = days.of_today()
    said(days, "My son has a fever", THURSDAY)
    said(days, "b", THURSDAY)
    talk.doc = talks.Document("T", [("Home", ["Son has a fever", "x"])])
    days.new("Other")
    days.forget(lambda text: "fever" in text)
    assert [i["said"] for i in days.to_learn.load()] == ["b"] and talk.doc.lines() == ["x"]
    days.delete(talk.id)
    assert not days.to_learn.load()


def test_a_note_has_the_date_on_which_it_was_said(home: Home, monkeypatch):
    memory = Memory(home, "m", MagicMock(), "Gemma")
    monkeypatch.setattr("memory.ollama_json", lambda *_: {"facts": [{"fact": "Flies to Lisbon tomorrow.", "topic": "travel", "kind": "plan", "core": False}], "care": []})
    memory.learn_from([("I fly to Lisbon tomorrow", "Safe trip.")], when=datetime(2026, 12, 31, 9, 5))
    assert "2026-12-31 09:05" in home.topic_facts("travel.md")[0]


def test_the_kind_of_a_day():
    assert Talk(kind=DAY, day="2026-12-31").kind and not Talk(kind=DAY, day="2026-12-31")


def test_a_day_has_many_subjects(days):
    quick(days, "a")
    talk = days.of_today()
    talk.doc = talks.Document("T", [("Kafka", ["Chosen for replay"]), ("Garden", ["Sow beans"])])
    when = datetime(2026, 12, 31, 9)
    days.activity.add(when, when, talk.id, talk.name, ["Sow beans", "Was RabbitMQ"])
    assert days.subjects(THURSDAY) == ["Kafka", "Garden"]
    pieces = knowledge.from_talks(days)
    assert len({p.group for p in pieces}) == len(pieces) == 3 and all(knowledge.in_talk(p, talk.id) for p in pieces)
    assert not knowledge.in_talk(pieces[0], None) and not knowledge.in_talk(pieces[0], f"{talk.id}-2")
