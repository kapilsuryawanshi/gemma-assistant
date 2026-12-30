"""One search across everything that was collected (knowledge.py). The embedding model is replaced by one that compares words."""
import json
import re
import threading
from contextlib import nullcontext
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

import assistant
import knowledge
from commands import Commands
from debrief import Debriefs
from emails import Emails
from evidence import Evidence
from goals import Goals
from knowledge import Found, Knowledge, LookBack, Piece, Source, collected, from_files
from memory import Memory
from ollama_client import Interrupted
from recall import words
from talks import Talks
from tasks import Tasks
from toolbox import Tool, Toolbox


def ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


class Search:
    """Texts are as close as they have words in common."""
    ready, model, keeping_chat_model = True, "m", staticmethod(nullcontext)

    def __init__(self):
        self.asked, self.column = [], {}

    def _embed(self, texts, timeout):
        self.asked.append(list(texts))
        out = np.zeros((len(texts), 400), dtype=np.float32)
        for row, text in zip(out, texts):
            for w in words(re.sub(r"^task: search result \| query: |^title: | text:", "", text)):
                row[self.column.setdefault(w, len(self.column))] = 1
            row /= max(np.linalg.norm(row), 1)
        return out


MOVED = Piece("meeting", "Atlas steering", "Decided: postpone the launch of Atlas", "2026-11-20", group="meeting 1")
LATE = Piece("conversation", "Atlas data", "Findings: 14,000 records have no country code, so the Atlas import failed", "2026-11-19", group="talk a")
OTHER = [Piece("conversation", "Kitchen", f"Plan: {w} worktop", "2026-11-01", group="talk k") for w in ("oak", "stone", "steel")]
PIECES = [MOVED, LATE, *OTHER]


@pytest.fixture(autouse=True)
def by_shared_words(monkeypatch):
    """Two texts that share a word or two are less close here than their meaning would make them."""
    monkeypatch.setattr(knowledge, "BELONGS", 0.15)


def make(tmp_path, pieces=PIECES, **more):
    said = []
    k = Knowledge(tmp_path, [Source("all", lambda: len(pieces), lambda: list(pieces))], Search(), note=said.append, **more)
    k.said = said
    return k


# ================================================================ finding

def test_the_reason_comes_along_with_the_decision(tmp_path):
    k = make(tmp_path)
    assert k.due() and k.prepare() == 5 and not k.due()
    found = k.find("Why did we postpone the launch?")
    assert found.pieces == [LATE, MOVED]  # in order of time
    assert "- (meeting \u201cAtlas steering\u201d, November 20" in found.block()


@pytest.mark.parametrize("text", ["How do volcanoes work?", "I'm tired", "What was it?", ""])
def test_nothing_goes_along_with_anything_else(tmp_path, text):
    k = make(tmp_path)
    k.prepare()
    assert k.find(text) is None


def test_without_the_embedding_model_it_goes_by_words(tmp_path):
    k = make(tmp_path)
    k.search.ready = False
    assert not k.due() and k.find("postpone launch Atlas").pieces[-1] == MOVED and not k.search.asked


def test_what_is_not_read_yet_is_found_by_its_words(tmp_path):
    pieces = list(PIECES)
    k = make(tmp_path, pieces)
    k.prepare()
    pieces.append(Piece("task", "", "Task: order scanners"))
    assert k.find("order scanners").pieces == [pieces[-1]]
    assert k.due()


def test_a_question_does_not_fail_with_the_model(tmp_path):
    k = make(tmp_path)
    k.prepare()
    k.search._embed = MagicMock(side_effect=OSError("gone"))
    assert k.find("postpone launch Atlas").pieces and "only by words" in k.said[-1]
    k.find("postpone the launch of Atlas")
    assert k.search._embed.call_count == 1  # it isn't tried again with every question


def test_the_vectors_are_kept_without_the_texts(tmp_path):
    make(tmp_path).prepare()
    assert b"postpone" not in (tmp_path / "knowledge.npz").read_bytes()
    k = make(tmp_path)
    assert not k.due()
    (tmp_path / "knowledge.npz").write_bytes(b"broken")
    assert make(tmp_path).due()


def test_only_what_is_new_is_read_and_what_is_gone_is_dropped(tmp_path):
    pieces = list(PIECES)
    k = make(tmp_path, pieces)
    k.prepare()
    pieces[0:2] = [Piece("task", "", "Task: order scanners"), Piece("task", "", "Task: call Tom"), Piece("task", "", "Task: buy tea")]
    k.search.asked.clear()
    assert k.prepare() == 3 and len(k.search.asked[0]) == 3 and MOVED.id not in k.vectors


def test_reading_stops_when_you_start_talking(tmp_path, monkeypatch):
    monkeypatch.setattr(knowledge, "BATCH", 2)
    k, cancel = make(tmp_path), threading.Event()
    embed = k.search._embed
    k.search._embed = lambda texts, timeout: cancel.set() or embed(texts, timeout)
    with pytest.raises(Interrupted):
        k.prepare(cancel)
    assert len(make(tmp_path).vectors) == 2  # what was read is kept


def test_one_source_that_cannot_be_read_does_not_stop_the_others(tmp_path):
    k = make(tmp_path)
    k.sources.append(Source("broken", lambda: 1, lambda: 1 / 0))
    assert len(k._read()) == 5 and len(k._read()) == 5
    assert [s for s in k.said if "broken" in s] == ["[knowledge] broken: ZeroDivisionError: division by zero"]


def test_the_conversation_that_is_going_on_is_left_out(tmp_path):
    k = make(tmp_path, going_on=lambda: "a")
    k.prepare()
    assert k.find("Why did we postpone the launch?").pieces == [MOVED]


def test_the_days_that_are_named_go_first(tmp_path, monkeypatch):
    monkeypatch.setattr(knowledge, "FOUND", 1)
    monkeypatch.setattr(knowledge, "JOINED", 0)
    same = [Piece("meeting", "Weekly", f"Decided: wait with the order {n}", f"2026-11-0{n}") for n in (1, 2, 3)]
    k = make(tmp_path, same, days=lambda text: (date(2026, 11, 2), date(2026, 11, 2)))
    k.prepare()
    assert k.find("What did we decide in the weekly about the order?").pieces == [same[1]]


def test_it_never_takes_more_than_its_share_of_the_window(tmp_path):
    many = [Piece("meeting", f"Atlas {n}", "Decided: " + f"postpone the launch of Atlas {n} " * 9, "2026-11-20") for n in range(30)]
    k = make(tmp_path, many)
    k.prepare()
    assert len(k.find("postpone the launch of Atlas").block()) < knowledge.MOST_CHARS + 200


# ================================================================ sources

def test_only_what_the_answer_used_is_named():
    found = Found("Why did we postpone the launch?", [LATE, MOVED, *OTHER], 1.0)
    said = found.sources("Probably because the import failed on November 19: 14,000 records have no country code.")
    assert said == "Sources:\n- Conversation \u201cAtlas data\u201d, November 19" + ("" if date.today().year == 2026 else ", 2026")
    assert found.sources("I have nothing about that.") == ""


def test_an_email_is_a_link():
    mail = Piece("email", "Scanner order on hold", "Email from Lena about Scanner order on hold until the budget is approved", ago(1), key="k1")
    found = Found("What's holding it up?", [mail], 1.0)
    assert found.sources("The scanner order is on hold until the budget is approved.", lambda p: f"[Open email](email:{p.key})") == "Sources:\n- [Open email](email:k1)"


# ================================================================ forgetting

def test_what_was_forgotten_does_not_come_back_from_here(tmp_path):
    k = make(tmp_path)
    k.prepare()
    k.forget(lambda text: "country code" in text, "the country codes")
    assert k.find("Why did we postpone the launch?").pieces == [MOVED]
    assert "country" not in (tmp_path / "knowledge-forgotten.json").read_text()
    k = make(tmp_path)  # also after a restart
    assert LATE not in [p for p, _ in k._read()]
    k.forget(lambda text: False, "something else")
    k.unforget("the country codes")
    assert LATE in [p for p, _ in k._read()]


# ================================================================ the real sources

@pytest.fixture
def app(home, monkeypatch):
    def put(name, data):
        path = home.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    put("debriefs.json", {"debriefs": [{"id": 1, "at": f"{ago(5)} 11:00", "start": f"{ago(5)} 10:00", "title": "Atlas steering", "decisions": ["postpone the launch of Atlas"],
                                        "mine": ["tell the branches"], "theirs": [{"id": 3, "who": "Tom", "what": "the test plan"}], "done": []}]})
    put(f"conversations/{ago(6)} Atlas data.md", "# Atlas data\n\n## Findings\n\n- 14,000 records for the launch of Atlas have no country code\n")
    put(f"activity/{ago(6)[:7]}.json", {ago(6): [{"id": "x", "name": "Atlas data", "from": "10:00", "to": "10:10", "lines": ["14,000 records for the launch of Atlas have no country code", "The import is planned for Thursday"]}]})
    put("tasks.json", [{"title": "Tell the branches", "project": "Atlas", "status": "todo", "due": ago(-3), "created": ago(5)}])
    put("emails.json", {"mails": {"k1": {"id": "1", "box": "in", "at": f"{ago(1)} 09:00", "subject": "Atlas test plan", "who": "Tom", "conversation": "c", "bulk": False},
                                  "k2": {"id": "2", "box": "in", "at": f"{ago(1)} 09:00", "subject": "Atlas sale", "who": "Shop", "conversation": "d", "bulk": True}},
                        "waiting": [{"id": 3, "what": "the test plan", "who": "Tom", "to": [], "conversation": "", "key": "", "at": f"{ago(5)} 11:00", "by": ago(1)}]})
    put("evidence.json", {"evidence": [{"id": "E1", "what": "Trained two colleagues", "result": None, "date": ago(9), "goals": []}]})
    put(f"journal/{ago(40)}.md", "- 10:15 Talked about the Atlas budget\n")
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.args, a.presence = home, "Jarvis", SimpleNamespace(model="m", ask_tokens=9999, checkin=30, timings=False, no_learn=True), MagicMock(face=None)
    a.memory, a.convo = Memory(home, "m", a.presence, "Jarvis"), Talks(home, "m", a.presence, "Jarvis")
    a.goals = Goals(home.goals_path, None)
    a.tasks = Tasks(home.tasks_path)
    a.emails, a.evidence = Emails(home.emails_path, a.tasks, reads=False), Evidence(home.evidence_path, a.goals)
    a.debriefs = Debriefs(home.debriefs_path, a.tasks, a.emails)
    a.filing = a.web = None
    a.background, a.said, a.sent, a.calls = MagicMock(), [], [], []
    a.speaker = SimpleNamespace(cancelled=threading.Event(), reset=lambda: None, wait=lambda: None, say=a.said.append, say_done=None)
    a.reminders = MagicMock(pending=lambda: [])
    a._checkin_gap, a.copy_on = lambda: 60, False
    a.look_back = LookBack()
    a.knowledge = Knowledge(home.root, collected(a), Search(), a.presence.note, going_on=lambda: a.convo.talk.id)
    a.knowledge.prepare()
    a.debriefs.known_elsewhere = a._known_elsewhere
    a.toolbox = Toolbox(lambda messages, tools: a.calls.append([t["function"]["name"] for t in tools]) or [("meeting_outcomes", {})])
    a.toolbox.register(a.debriefs)
    a.toolbox.register(a.look_back)

    def reply(messages, **_more):
        a.sent.append(messages[-1]["content"])
        return "Probably because 14,000 records have no country code."
    a.speak_reply = reply
    return a


def test_every_source_is_read_and_nothing_twice(app):
    texts = [f"{p.kind}: {p.text}" for p, _ in app.knowledge._read()]
    assert texts == ["meeting: Decided: postpone the launch of Atlas", "meeting: To do for you: tell the branches", "meeting: Tom promised the test plan",
                     "conversation: Findings: 14,000 records for the launch of Atlas have no country code", "day: The import is planned for Thursday", "day: Talked about the Atlas budget",
                     f"task: Task: Tell the branches (project Atlas, still to do, due {ago(-3)})", f"owed: Tom still owes you the test plan, asked on {ago(5)}, due {ago(1)}",
                     "email: Email from Tom about Atlas test plan", "evidence: Trained two colleagues"]
    assert next(p for p, _ in app.knowledge._read() if p.kind == "conversation").day == ago(6)  # when it came up


def test_a_change_is_noticed(app):
    app.tasks.add_task("Order the scanners")
    assert app.knowledge.due() and "Order the scanners" in str(app.knowledge._read())


def test_files_go_by_their_names():
    entries = [SimpleNamespace(name="Budget.xlsx", folder="Atlas", changed=1e9, is_folder=False), SimpleNamespace(name="Atlas", folder="", changed=2e9, is_folder=True)]
    filing = SimpleNamespace(folder=SimpleNamespace(index=SimpleNamespace(entries=lambda wait: entries)))
    assert [(p.title, p.text) for p in from_files(filing)] == [("Budget.xlsx", "File in Atlas, last changed then")]


# ================================================================ in an answer

def test_a_spoken_question_is_answered_from_all_of_it_with_the_sources(app):
    app.handle_text("Why did we postpone the launch of Atlas?")
    assert "postpone the launch" in app.sent[0] and "no country code" in app.sent[0] and "probably because" in app.sent[0]
    shown = app.convo.turns[-1]
    assert shown["content"] == "Probably because 14,000 records have no country code."  # what's read aloud and sent along later
    assert "Sources:\n- Conversation \u201cAtlas data\u201d" in shown["shown"]


def test_decisions_are_answered_from_all_of_it_when_there_is_more(app):
    app.handle_text("What did we decide in the meeting about the launch of Atlas?")
    assert app.calls and "no country code" in app.sent[0]


def test_a_small_remark_brings_nothing_along(app):
    app.handle_text("Thanks, that's nice")
    assert "collected" not in app.sent[0]


def test_when_nothing_is_collected_about_it_the_model_is_told_so(app):
    app.look_back.look()
    found = app._collected("What do we know about Contoso?")
    assert found.pieces == [] and "nothing about this was collected" in app._from_work(found)


def test_when_only_this_fits_the_model_does_not_have_to_choose(app):
    app.toolbox.by_meaning = lambda text: [app.look_back, app.debriefs]
    assert Commands(app).handle("Why is Atlas late?") is None
    assert app.look_back.wanted and not app.calls
    Commands(app).handle("Is Atlas late, going by the notes from the meeting?")
    assert app.calls  # by its words, that can be for another feature too


def test_your_own_work_is_not_searched_for_on_the_internet(app):
    app.web = MagicMock(surely=lambda text: False, ordered=lambda text: False, goes_on=lambda text: False)
    assert Commands(app).from_this_talk("Why was the launch of Atlas postponed?")
    assert not app._may_look_up("Why was the launch of Atlas postponed?", app._collected("Why was the launch of Atlas postponed?"))
    app.web.surely = lambda text: True  # the newest version of something you also use
    assert not Commands(app).from_this_talk("Why was the launch of Atlas postponed?")


def test_forgetting_by_voice_reaches_older_conversations(app):
    app.home.write_topic("work.md", ["[2026-12-01 10:00] The country code is missing."])
    app.home.write_index([], {"work.md": "Work."})
    app.choosing = SimpleNamespace(forget=lambda about: None)
    app.commands.forget("the country code")
    assert "country code" not in str(app.knowledge._read())
    app.commands.memory_command("Restore that memory")
    assert "country code" in str(app.knowledge._read())


def test_the_tool_only_chooses():
    look = LookBack()
    assert isinstance(look.tools[0], Tool) and look.tools[0].run({}) is None and look.wanted
    look.command("something else")
    assert not look.wanted


@pytest.mark.parametrize("said, left", [("Remind me why we moved the go-live", "why we moved the go-live"), ("Can you tell me again, who tests it?", "who tests it?"),
                                        ("Tell me about the portal", "the portal"), ("Remind me", "Remind me"), ("Why did we tell me-too brands no?", "Why did we tell me-too brands no?")])
def test_how_a_question_begins_is_not_looked_for(said, left):
    assert knowledge._ASKING.sub("", said) == left
