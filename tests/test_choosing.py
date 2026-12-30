"""Choosing features by meaning (choosing.py): what it finds, and the notes about it."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

import assistant
import choosing
from choosing import CHAT, Choosing, added, report
from recall import ALIKE
from toolbox import Tool, Toolbox


class Module:
    def __init__(self, tool, word):
        self.word, self.tools = word, [Tool(tool, "", lambda: "Okay.", {})]

    def about(self, text):
        return self.word in text

    def context(self, text="", now=None):
        return ""

    def command(self, text, now=None):
        return None


class Tasks(Module):
    sounds_like = ("to-do list",)


class Mail(Module):
    sounds_like = ("new mail", "answer my email")


class Quiet(Module):  # has no examples, so it's never chosen by meaning
    pass


DIRECTION = {"to-do list": (1, 0, 0), "new mail": (0, 1, 0), "answer my email": (0, .8, .6), "owe Priya": (.9, .43, 0), "hm": (.3, .3, .9), "haha": (.6, 0, .8)}


class Search:
    """The embedding model, for the few texts here."""
    ready, asked = True, 0

    def _embed(self, texts, timeout):
        self.asked += 1
        return np.array([DIRECTION.get(t.removeprefix(ALIKE), (0, 0, 1)) for t in texts], dtype=np.float32)


@pytest.fixture
def c(tmp_path):
    box = Toolbox(lambda messages, tools: [(tools[0]["function"]["name"], {})])
    for m in (Tasks("add_task", "task"), Mail("find_emails", "mail"), Quiet("quiet", "quiet")):
        box.register(m)
    return Choosing(tmp_path / "choices.json", Search(), box)


def names(found):
    return [choosing.name(m) for m, _ in found]


def ask(c, text):
    request = c.hear(text)
    c.toolbox.use_tools(text)
    c.handled(request)


def test_the_closest_feature_comes_first(c):
    assert names(c.fits("owe Priya")) == ["Tasks"]
    assert c.fits("owe Priya")[0][1] == pytest.approx(0.9)
    assert names(c.fits("answer my email")) == ["Mail"]


def test_nothing_when_small_talk_is_closer_or_nothing_is_close(c, monkeypatch):
    assert c.fits("haha") == [] and c.fits("hm") == []


def test_the_examples_are_read_once(c):
    c.fits("hm")
    before = c.search.asked
    c.fits("hm")
    assert c.search.asked == before + 1


def test_it_writes_down_what_the_words_and_the_meaning_chose(c):
    ask(c, "owe Priya")
    ask(c, "new mail")
    assert not c.store.path.exists()  # nothing yet: that's for a quiet moment
    c.write()
    first, second = c.store.load()
    assert (first["said"], first["words"], list(first["meaning"]), first["called"]) == ("owe Priya", [], ["Tasks"], None)
    assert (second["words"], second["called"]) == (["Mail"], "find_emails") and added(first) == ["Tasks"] and added(second) == []
    c.write()
    assert len(c.store.load()) == 2


def test_what_was_called_before_does_not_count(c):
    ask(c, "new mail")
    ask(c, "owe Priya")
    assert [r["called"] for r in c.waiting] == ["find_emails", None]


def test_old_notes_go(c, monkeypatch):
    monkeypatch.setattr(choosing, "KEEP", 2)
    old = (datetime.now() - timedelta(days=31)).isoformat()
    c.store.save([{"when": old, "said": "old", "words": [], "called": None, "meaning": {}}])
    for text in ("one", "two", "three"):
        ask(c, text)
    c.write()
    assert [r["said"] for r in c.store.load()] == ["two", "three"]


def test_without_the_embedding_model_there_are_no_notes(c):
    c.search.ready = False
    ask(c, "owe Priya")
    c.write()
    assert c.waiting == [] and not c.store.path.exists()


def test_a_request_is_kept_when_the_model_does_not_answer(c, monkeypatch):
    ask(c, "owe Priya")
    monkeypatch.setattr(c.search, "_embed", lambda texts, timeout: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        c.write()
    assert not c.due() and len(c.waiting) == 1
    monkeypatch.undo()
    c.again = 0.0
    assert c.due()
    c.write()
    assert len(c.store.load()) == 1 and not c.due()


def test_what_you_want_forgotten_is_not_kept(c):
    ask(c, "owe Priya")
    c.write()
    ask(c, "owe Priya")
    ask(c, "new mail")
    c.forget(lambda text: "Priya" in text)
    c.write()
    assert [r["said"] for r in c.store.load()] == ["new mail"]


def test_the_request_to_forget_it_is_not_kept_either(c):
    request = c.hear("forget about Priya")
    c.forget(lambda text: "Priya" in text)
    c.handled(request)
    ask(c, "new mail")
    assert [r["said"] for r in c.waiting] == ["new mail"]


def test_what_was_done_without_the_model_was_not_missed(c):
    c.toolbox.modules[0].command = lambda text, now: "Done."
    request = c.hear("owe Priya")
    c.toolbox.command("owe Priya")
    c.handled(request)
    assert c.waiting[0]["called"] == "command"


def test_the_report_puts_what_was_missed_first(c):
    assert "no notes yet" in report([])
    ask(c, "owe Priya")
    c.write()
    assert "1 requests" in report(c.store.load()) and "would add: Tasks" in report(c.store.load())


def test_every_feature_that_can_be_asked_for_has_examples():
    import behaviour, checkins, debrief, emails, evidence, filing, finished, goals, meetings, planning, reminders, reports, results, reviews, routines, steps, talks, tasks, thinking, triage, web, wrapup  # noqa: E401
    for found in (behaviour.Behaviour, checkins.Checkins, debrief.Debriefs, emails.Emails, evidence.Evidence, filing.Filing, finished.Finished, goals.Goals,
                  meetings.Meetings, planning.Planner, reminders.Reminders, reports.Reports, results.Results, reviews.Reviews, routines.Routines, steps.Steps,
                  talks.EarlierTalks, tasks.Tasks, thinking.Thinking, triage.Sorter, web.Web, wrapup.WrapUp):
        assert found.sounds_like and all(isinstance(x, str) for x in found.sounds_like) and not set(found.sounds_like) & set(CHAT)


# ================================================================ in the assistant

@pytest.fixture
def a(c):
    a = object.__new__(assistant.Assistant)
    a.choosing, a.notes = c, []
    a.presence = SimpleNamespace(note=a.notes.append)
    return a


def test_a_request_is_noted(a):
    with a._noting_choice("new mail"):
        a.choosing.toolbox.use_tools("new mail")
    assert a.choosing.waiting[0]["called"] == "find_emails"


def test_no_notes_when_it_is_off(a):
    a.choosing.on = False
    with a._noting_choice("new mail"):
        pass
    assert a.choosing.waiting == []


def test_the_request_goes_on_when_a_note_fails(a):
    a.choosing.hear = lambda text: 1 / 0
    done = []
    with a._noting_choice("new mail"):
        done.append(1)
    assert done and "ZeroDivisionError" in a.notes[0]
