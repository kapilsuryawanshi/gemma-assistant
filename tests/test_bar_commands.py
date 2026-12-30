"""Commands in the quick bar: reminders, tasks and memory really happen there, and texts are left alone."""
import json
import threading
import types
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

import assistant
from behaviour import Behaviour
from conversation import Conversation
from memory import Memory
from reminders import Reminders
from tasks import Tasks
from toolbox import Toolbox


@pytest.fixture
def bar(home, monkeypatch):
    """bar(text) returns what the quick bar shows. bar.calls is what the model calls, bar.offered which functions it had."""
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.args = home, "Jarvis", types.SimpleNamespace(model="m", ask_tokens=9999, checkin=30)
    shown = []
    a.presence = MagicMock()
    a.presence.face.bar_stream = shown.append
    a.speaker = types.SimpleNamespace(cancelled=threading.Event(), reset=lambda: None, wait=lambda: None)
    a.memory = Memory(home, "m", a.presence, "Jarvis")
    a.memory.select_topics = lambda *_: {}
    a.reminders, a.tasks, a.behaviour = Reminders(home, "m"), Tasks(home.tasks_path), Behaviour(home)
    a.background, a.ask_history, a.ask_cancel = MagicMock(), [], threading.Event()
    a.convo = Conversation(home, "m", a.presence, "Jarvis")
    a.bar_reads, a.copy_on, a.told_room = False, False, None
    a._checkin_gap, a._think = lambda: 60, lambda _: False
    a.ask_message, a.text_system_prompt = lambda req, _: {"role": "user", "content": req["instruction"]}, lambda: "s"

    def model(_messages, tools):
        ask.offered.append({t["function"]["name"] for t in tools})
        return ask.calls
    a.toolbox = Toolbox(model)
    for module in (a.reminders, a.tasks, a.behaviour):
        a.toolbox.register(module)
    monkeypatch.setattr(assistant, "stream_chat", lambda *_a, **_k: iter(["(an ordinary answer)"]))

    def ask(text, **more):
        shown.clear()
        a.handle_ask({"instruction": text, **more})
        return "".join(shown)
    ask.app, ask.calls, ask.offered = a, [], []
    return ask


def test_a_reminder_is_really_set(bar):
    assert bar("Remind me tomorrow at 9 to send the report").endswith("at 9:00 AM to send the report.")
    tomorrow = datetime.now().date() + timedelta(days=1)
    assert bar.app.reminders.pending() == [{"when": f"{tomorrow} 09:00", "what": "send the report"}]
    assert "send the report" in bar("What are my reminders?")
    assert not bar.offered  # all without the model


def test_a_task_is_really_added(bar):
    bar.calls = [("add_task", {"titles": ["buy milk"]})]
    assert "Added buy milk" in bar("Add buy milk to my to-do list")
    assert [t["title"] for t in bar.app.tasks.store.load()] == ["buy milk"]
    assert bar.app.ask_history[-1]["content"].startswith("Added buy milk")


def test_a_note_is_really_kept(bar, home):
    assert bar("Remember that I like green tea") == "Got it, I'll remember that."
    assert "green tea" in home.topic_facts("general.md")[0]
    assert "green tea" in bar("Forget about green tea") and not home.topic_facts("general.md")


@pytest.mark.parametrize("text", [
    "Write an email asking Bob to remind me about the review", "Can you draft a message: remind me to call you",
    "Translate this to Spanish: remind me at 4 pm to call mum", "Forget the last paragraph", "Make it less formal",
    "Don't be so formal", "I finished the report, how should I open the talk?"])
def test_a_text_is_not_a_command(bar, text):
    bar.calls = [("set_reminder", {"what": "call", "when": "at 4 pm"}), ("add_behaviour_rule", {"rule": "x"})]
    bar.app.tasks.add_task(["Write the report"])
    assert bar(text) == "(an ordinary answer)" and not bar.offered
    assert not bar.app.reminders.pending() and not bar.app.home.rules()


def test_selected_text_is_never_a_command(bar):
    assert bar("Remind me at 4 pm to call mum", context="some text") == "(an ordinary answer)"
    assert not bar.app.reminders.pending()


@pytest.mark.parametrize("text", ["Add eggs to my list", "Please mark the report as done", "Take the plumber off my to-do list"])
def test_what_was_not_done_is_not_confirmed(bar, text):
    assert bar(text) == assistant.NOT_DONE  # the model called nothing


# ---------------------------------------------------------------- the history that goes along
def test_old_messages_drop_out_several_at_once(bar, monkeypatch):
    a, starts = bar.app, []
    for n in range(20):
        a.ask_history += [{"role": "user", "content": f"q{n}", "spoken": True}, {"role": "assistant", "content": f"a{n}"}]
        sent = a._bar_history("s")
        starts.append(sent[0]["content"])
        assert len(sent) >= min(len(a.ask_history), assistant.ASK_KEEP) and "spoken" not in sent[0]
    assert len(set(starts)) < 6 and starts[:12] == ["q0"] * 12


def test_a_small_window_leaves_out_more(bar, monkeypatch):
    monkeypatch.setattr(assistant, "context_room", lambda _: 2048)
    bar.app.ask_history = [{"role": "user", "content": "x" * 760}] * 20
    assert len(bar.app._bar_history("s")) == 2


def test_the_open_bar_is_read_ahead(bar, monkeypatch):
    a, read, done = bar.app, [], threading.Event()
    a.hearing = None
    a.args.stt, a.busy, a.reading_ahead, a.bg_cancel = "whisper", threading.Event(), threading.Lock(), threading.Event()
    a.presence.face.bar_open.is_set.return_value = True
    a.ask_history = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]
    monkeypatch.setattr(assistant, "read_ahead", lambda _m, messages, _stop: (read.extend(messages), done.set()))
    a.on_bar_open()
    assert done.wait(3) and [m["content"] for m in read] == ["s", "q", "a", "Hi"]


# ---------------------------------------------------------------- notes are sorted later
def test_a_note_moves_to_its_topic(bar, home, monkeypatch):
    m = bar.app.memory
    note = m.remember("I like green tea")
    assert m.remember("I like green tea") is None
    asked = []
    monkeypatch.setattr("memory.ollama_json", lambda _m, prompt, *_: asked.append(prompt) or {
        "facts": [{"fact": "Likes green tea.", "topic": "food", "core": False}]})
    assert m.sort_note(note) == ["Likes green tea."]
    assert "Asked to remember" not in asked[0]  # or the model would say it's known already
    assert home.topic_facts("food.md") and not any("green tea" in f for f in home.topic_facts("general.md"))


@pytest.mark.parametrize("answer", [{"facts": []}, RuntimeError("no Ollama")])
def test_a_note_that_cannot_be_sorted_stays(bar, home, monkeypatch, answer):
    def model(*_):
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr("memory.ollama_json", model)
    m = bar.app.memory
    assert m.sort_note(m.remember("I like green tea")) == [] and "green tea" in home.topic_facts("general.md")[0]


def test_a_forgotten_note_does_not_come_back(bar, home, monkeypatch):
    m = bar.app.memory
    note = m.remember("I like green tea")

    def model(*_):
        m.forget("green tea")
        return {"facts": [{"fact": "Likes green tea.", "topic": "food", "core": False}]}
    monkeypatch.setattr("memory.ollama_json", model)
    assert m.sort_note(note) == [] and not home.topic_facts("food.md")


# ---------------------------------------------------------------- files
def test_damaged_reminders_are_put_aside(home):
    home.reminders_path.write_text('[{"when": "2026-12-', encoding="utf-8")
    r = Reminders(home, "m")
    assert r.pending() == []
    r.add(datetime(2027, 1, 1, 9), "call")
    assert home.reminders_path.with_name("reminders.damaged.json").read_text(encoding="utf-8").startswith('[{"when"')


def test_a_crash_while_saving_keeps_the_old_file(home, monkeypatch):
    r = Reminders(home, "m")
    r.add(datetime(2027, 1, 1, 9), "call")
    monkeypatch.setattr("home.os.replace", lambda *_: (_ for _ in ()).throw(OSError("power cut")))
    with pytest.raises(OSError):
        r.add(datetime(2027, 1, 2, 9), "write")
    assert [x["what"] for x in json.loads(home.reminders_path.read_text(encoding="utf-8"))] == ["call"]


# ================================================================ a skill from the plus menu

@pytest.fixture
def skilled(bar, tmp_path):
    from skillbook import BUILT_IN, Skillbook
    from skills import Skills
    a = bar.app
    a.asked = []

    def ask(prompt, _schema):
        a.asked.append(prompt)
        return {"good": "It convinces.", "steps": [{"kind": "write", "title": "Offer", "what": "the offer"}, {"kind": "write", "title": "Costs", "what": "the costs"}]} if len(a.asked) == 1 else {"parts": []}
    a.skills = Skills(Skillbook(BUILT_IN, tmp_path / "skills"), a.toolbox, ask, lambda p: a.asked.append(p) or "Some words.", lambda: "Kapil",
                      on_status=a._skill_status, on_plan=a._skill_plan, copy=lambda _: False)
    a.toolbox.register(a.skills)
    return bar


def test_a_picked_skill_does_the_request_with_what_is_attached(skilled):
    said = skilled("a proposal for the migration", skill="plan", shown="a proposal for the migration (skill: plan)", context="All old text", source="Old.docx")
    assert said.count("**Plan**") == 1 and said.index("**Plan**") < said.index("## Offer") < said.index("## Costs")
    assert any("All old text" in p for p in skilled.app.asked) and "All old text" not in skilled.app.asked[0]
    assert "(skill: plan)" in str(skilled.app.ask_history)


def test_the_plus_menu_gets_the_skills_from_the_folders(skilled, tmp_path):
    assert [n for n, _ in skilled.app.on_bar_skills()] == ["plan", "process-emails", "reply-drafts", "status-report"]
    (tmp_path / "skills" / "brief").mkdir(parents=True)
    (tmp_path / "skills" / "brief" / "SKILL.md").write_text("---\ndescription: Sums up a client.\n---\nBe brief.", encoding="utf-8")
    assert ("brief", "Sums up a client.") in skilled.app.on_bar_skills()


def test_a_skill_that_fails_or_is_gone_says_so(skilled, monkeypatch):
    assert "isn't there any more" in skilled("x", skill="gone")
    monkeypatch.setattr(skilled.app.skills, "ask_model", lambda *_: 1 / 0)
    assert "didn't work just now" in skilled("a proposal for the migration", skill="plan")
    assert skilled.app.skills.typed is False
