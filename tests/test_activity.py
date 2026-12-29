"""What came up on which day: written by the code when a page is updated, and read for questions about the past."""
import json
import types
from datetime import date, datetime, timedelta

import pytest

import assistant
import conversation
import talks
from activity import Activity, told
from conversation import Conversation
from document import Document, news
from talks import Talks

DAY = datetime(2026, 12, 21, 9)
NOTE = types.SimpleNamespace(note=lambda *_: None)


def page(*lines, heading="Trip", lists=()):
    return Document("T", [(heading, list(lines))], lists)


# ---- what's new on a page

def test_only_what_changed_is_new():
    new, gone = news(page("**Back:** May 16.", "**Budget:** 1800."), page("**Back:** May 18.", "**Budget:** 1800.", "Ask Meera."))
    assert new == ["Back: May 18.", "Ask Meera."] and gone == ["Back: May 16."]


def test_a_point_that_only_moved_under_its_label_is_not_new():
    new, gone = news(page("**Stick:** 16 GB costs 35 euros."), page("**Stick:**", "  16 GB costs 35 euros.", "  32 GB costs 60 euros."))
    assert new == ["Stick: 32 GB costs 60 euros."] and not gone


def test_a_list_is_one_point_and_later_only_what_changed_in_it():
    slides = ["**Slide 1:** Why", "  \u00b6 Two examples", "**Slide 2:** How"]
    first = page(*slides, heading="Talk", lists=["Talk"])
    assert news(Document(), first)[0] == ["Talk: Slide 1: Why; Slide 2: How"]
    later = page(*slides[:2], "**Slide 2:** How", "  With Kafka", "  With files", heading="Talk", lists=["Talk"])
    assert news(first, later)[0] == ["Slide 2: How: With Kafka; With files"]


def test_the_introduction_is_not_news():
    assert news(Document(), Document("T", [("", ["\u00b6 A trip."]), ("S", ["a"])]))[0] == ["a"]


# ---- the files

@pytest.fixture
def log(tmp_path):
    return Activity(tmp_path / "activity")


def test_a_day_has_what_came_of_each_conversation(log):
    log.add(DAY, DAY, "a", "Trip", ["Back: May 16.", "Budget: 1800"])
    log.add(DAY.replace(hour=8), DAY.replace(hour=8), "b", "Laptop", ["32 GB"])
    log.add(DAY.replace(hour=11), DAY.replace(hour=12), "a", "Trip", ["Back: May 18."], gone=["Back: May 16."])
    log.add(DAY + timedelta(days=1), DAY + timedelta(days=1), "a", "Trip", [], gone=["Back: May 18."])
    assert [told(e) for e in log.day(DAY.date())] == ["08:00 Laptop: 32 GB.", "09:00 to 12:00 Trip: Budget: 1800. Back: May 18."]
    assert told(log.day(DAY.date())[1], most=1) == "09:00 to 12:00 Trip: Back: May 18."
    assert "nothing new" in told(log.day(date(2026, 12, 22))[0])
    assert log.day(date(2025, 1, 1)) == []


def test_a_damaged_file_is_kept_and_does_not_stop_it(log):
    log.add(DAY, DAY, "a", "Trip", ["x"])
    (log.folder / "2026-12.json").write_text("{half", encoding="utf-8")
    log.add(DAY, DAY, "a", "Trip", ["y"])
    assert log.day(DAY.date())[0]["lines"] == ["y"] and (log.folder / "2026-12.damaged").read_text(encoding="utf-8") == "{half"


def test_forgetting_and_merging(log):
    log.add(DAY, DAY, "a", "Trip", ["Priya comes along", "Budget: 1800"])
    log.forget(lambda text: "Priya" in text)
    log.merged("a", "b")
    assert log.day(DAY.date())[0]["lines"] == ["Budget: 1800"] and log.day(DAY.date())[0]["id"] == "b"
    log.add(DAY.replace(hour=8), DAY.replace(hour=8), "c", "Hotels", ["100 euros"])
    log.merged("c", "b")
    assert [told(e) for e in log.day(DAY.date())] == ["08:00 to 09:00 Trip: Budget: 1800. 100 euros."]


def test_a_file_that_cannot_be_written_stops_nothing(convo, monkeypatch):
    def locked(*_):
        raise PermissionError("in use")
    monkeypatch.setattr("activity.write_safely", locked)
    convo.add("a", "b")
    quiet(convo)
    convo.forget(lambda text: False)
    assert "fact 1" in convo.so_far()


# ---- the conversations write it

@pytest.fixture
def convo(home, monkeypatch):
    home.user_name = lambda: "Kapil"
    calls = []

    def model(_model, prompt, schema, _cancel=None):
        if list(schema["properties"]) == ["about"]:
            return {}
        calls.append(prompt)
        return {"title": "Trip", "new": [{"section": "Notes", "text": f"fact {len(calls)}"}]}
    monkeypatch.setattr(talks, "ollama_json", model)
    monkeypatch.setattr(talks, "context_room", lambda _model: None)

    def make():
        c = Talks(home, "m", NOTE, "Jarvis")
        c.calls = calls
        return c
    c = make()
    c.make = make
    return c


def quiet(c, seconds=61):
    for t in c.all:
        t.last -= seconds
    for _ in range(20):
        if not c.needs_compaction():
            return
        c.compact()
    pytest.fail("it never finishes")


def test_updating_the_page_writes_the_log_without_another_call(convo):
    convo.add("a", "b")
    today = date.today()
    assert len(convo.not_logged(today.isoformat())) == 2 and convo.day(today) == []
    quiet(convo)
    assert len(convo.calls) == 1 and not convo.not_logged(today.isoformat())
    convo.rename(None, "Portugal")
    assert [(e["name"], e["lines"]) for e in convo.day(today)] == [("Portugal", ["fact 1"])]


def test_what_was_said_on_two_days_is_logged_on_both(convo):
    convo.add("a", "b")
    convo.add("c", "d")
    for t in convo.turns[:2]:
        t["date"] = "2026-12-21"
    quiet(convo)
    assert convo.day(DAY.date())[0]["lines"] == ["fact 1"] and convo.day(date.today())[0]["lines"] == ["fact 2"]


def test_a_question_that_is_moved_moves_in_the_log_too(convo):
    convo.add("a", "b")
    quiet(convo)
    convo.add("tomatoes?", "Water them.")
    quiet(convo)
    assert [e["lines"] for e in convo.day(date.today())] == [["fact 1", "fact 2"]]
    convo.move_last()
    assert [e["lines"] for e in convo.day(date.today())] == [["fact 1"]]
    quiet(convo)
    assert [e["lines"] for e in convo.day(date.today())] == [["fact 1"], ["fact 3"]]


def test_what_you_forget_leaves_the_log(convo):
    convo.add("a", "b")
    quiet(convo)
    convo.forget(lambda text: "fact" in text)
    assert not convo.day(date.today())[0]["lines"]


def test_speaking_up_without_an_answer_is_not_logged_and_needs_no_model(convo):
    convo.add_own("checkin", "How is it going?")
    quiet(convo, talks.LEFT_AFTER + 1)
    assert not convo.calls and not convo.day(date.today()) and not convo.checkins().waiting()


def test_what_the_journal_missed_is_there_after_the_update(convo):
    convo.add("What about Lisbon?", "Nice.")
    convo.add("Remind me at 4", "Okay.", aside=True)
    for t in convo.turns:
        t["noted"] = True
    convo._save(convo.talk)
    convo.activity.folder.rmdir()
    again = convo.make()
    assert [e["lines"] for e in again.day(date.today())] == [['Kapil said: "What about Lisbon?"']]
    assert [e["lines"] for e in convo.make().day(date.today())] == [['Kapil said: "What about Lisbon?"']]


def test_the_old_way_logs_what_you_asked(home, monkeypatch):
    home.user_name = lambda: "Kapil"
    monkeypatch.setattr(conversation, "ollama_json", lambda *_: {"summary": "New summary."})
    c = Conversation(home, "m", NOTE, "Jarvis")
    for word in "abcdefg":
        c.add(word, f"re {word}")
    c.compact()
    assert c.summary == "New summary." and c.day(date.today())[0]["lines"] == [f'Kapil said: "{w}"' for w in "abc"]


def test_a_quick_bar_conversation_leaves_out_what_was_said_out_loud(home):
    a = object.__new__(assistant.Assistant)
    home.user_name = lambda: "Kapil"
    a.home, a.presence, a.ask_last = home, NOTE, DAY.timestamp()
    a.convo = Conversation(home, "m", NOTE, "Jarvis")
    a.ask_history = [{"role": "user", "content": "Why?", "spoken": True}, {"role": "assistant", "content": "Because.", "spoken": True},
                     {"role": "user", "content": "[note]\n\nDraft it"}, {"role": "assistant", "content": "Done."}]
    a._end_ask_conversation()
    assert [e["lines"] for e in a.convo.day(DAY.date())] == [['Kapil said: "Draft it"']] and not a.ask_history


# ---- and the assistant reads it

@pytest.fixture
def app(home, convo):
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.presence, a.convo = home, "Jarvis", NOTE, convo
    a.memory = types.SimpleNamespace(care=types.SimpleNamespace(not_closed=lambda texts: [t for t in texts if "fever" not in t]))
    a.yesterday = datetime.now().replace(hour=9, minute=0) - timedelta(days=1)
    return a


def test_a_question_about_yesterday_gets_the_log_and_the_old_journal(app):
    home, day = app.home, app.yesterday
    home.journal.mkdir()
    (home.journal / f"{day:%Y-%m-%d}.md").write_text("# x\n\n- 08:00 Kapil fixed the alerts.\n", encoding="utf-8")
    app.convo.activity.add(day, day, "a", "Trip", ["Back: May 18."])
    block = app.past_block("What did we talk about yesterday?")
    assert "- 08:00 Kapil fixed the alerts.\n- 09:00 Trip: Back: May 18." in block
    assert app.past_block("What's the weather?") == ""
    assert app.past_block("What did we do on Dec 3?").endswith("nothing written down.")


def test_a_busy_week_keeps_something_of_every_day(app):
    for back in range(1, 8):
        day = app.yesterday - timedelta(days=back - 1)
        app.convo.activity.add(day, day, "a", f"Talk {back}", [f"point {n} " + "x" * 60 for n in range(20)])
    block = app.past_block("What was I working on lately?")
    assert all(f"Talk {n}:" in block for n in range(1, 8)) and len(block) <= assistant.PAST_CHARS_PER_TURN


def test_a_greeting_gets_nothing_that_is_closed_or_not_new(app):
    app.convo.activity.add(app.yesterday, app.yesterday, "a", "Trip", ["The son has a fever", "Back: May 18."])
    app.convo.activity.add(app.yesterday, app.yesterday, "b", "Laptop", [])
    assert app.last_day_notes()[1] == ["09:00 Trip: Back: May 18."]


def test_check_ins_only_get_what_names_a_day(app):
    day = app.yesterday
    app.convo.activity.add(day, day, "a", "Trip", ["Hotels: about 100 euros", "**Demo:** tomorrow at 3"])
    assert app._notes_for_checkins()[1:] == [(f"{day:%Y-%m-%d} 09:00", "Trip: **Demo:** tomorrow at 3")]


def test_the_file_is_plain_json(convo):
    convo.add("a", "b")
    quiet(convo)
    path, = convo.activity.folder.glob("*.json")
    assert list(json.loads(path.read_text(encoding="utf-8"))) == [date.today().isoformat()]
