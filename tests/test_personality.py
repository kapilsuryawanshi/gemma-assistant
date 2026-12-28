"""The sense of humor: getting into soul.md, and when it's used."""

import random
import types
from datetime import datetime

import pytest

import assistant
from checkins import Checkins
from home import HUMOR, HUMOR_HEADING, NEW_HUMOR_LINE, OLD_HUMOR_LINES
from routines import report_messages
from wording import OPENINGS, is_question, is_serious, opening_line


# ---------------------------------------------------------------- soul.md

def old_home(tmp_path, soul):
    root = tmp_path / "Assistant"
    root.mkdir()
    (root / "soul.md").write_text(soul, encoding="utf-8")
    return lambda: assistant.Home(root, tmp_path)


@pytest.mark.parametrize("line", OLD_HUMOR_LINES)
def test_an_existing_soul_gets_the_humor_and_keeps_the_rest(tmp_path, line):
    soul = "# Soul\n\nYou're {name}.\n\n## Your mission\nMine.\n\n## Vibe\n- My own line\n" + line
    home = old_home(tmp_path, soul)()
    assert home.soul_path.read_text(encoding="utf-8") == soul.replace(line, NEW_HUMOR_LINE) + "\n" + HUMOR
    assert (home.root / "soul.before-humor.md").read_text(encoding="utf-8") == soul
    assert home.has_humor()


def test_humor_that_was_taken_out_stays_out(tmp_path):
    again = old_home(tmp_path, "# Soul\n\nYou're {name}.\n")
    home = again()
    home.soul_path.write_text("# Soul\n\nYou're {name}.\n", encoding="utf-8")
    assert not again().has_humor()


def test_a_new_soul_has_the_humor_once(home):
    template = (assistant.Path(assistant.__file__).parent / "template" / "soul.md").read_text(encoding="utf-8")
    for text in (home.soul("Jarvis"), template):
        assert text.count(HUMOR_HEADING) == 1 and not any(line in text for line in OLD_HUMOR_LINES)
    assert HUMOR in template and not (home.root / "soul.before-humor.md").exists()


# ---------------------------------------------------------------- when it jokes

@pytest.mark.parametrize("text", [
    "My son has a high fever", "My grandfather died this morning", "I'm so stressed", "I got passed over for the promotion",
    "take the medicine", "I\u2019m worried about the review", "I had a bad day", "She's in the hospital", "I can't cope", "I don't feel well, I'm sick"])
def test_serious(text):
    assert is_serious(text)


@pytest.mark.parametrize("text", ["I've been in meetings all day", "I fixed the bug", "call the vendor", "", None, "The diet starts today",
                                  "Will you still be there?", "I need a new skill"])
def test_not_serious(text):
    assert not is_serious(text)


def test_questions():
    assert all(map(is_question, ["What is 17 times 6", "Hey Jarvis, tell me the capital of Peru", "It's Thursday, right?"]))
    assert not any(map(is_question, ["I fixed the bug", "Thank you", "Whatever works", "How are you doing?", "Hey, what\u2019s up?", "Island life suits me"]))


@pytest.fixture
def app(home):
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.before, a.sent = home, "Jarvis", [], []
    a.args = types.SimpleNamespace(model="m")
    a.convo = types.SimpleNamespace(messages=lambda: a.before, summary="", add=lambda *_: None)
    a.memory = types.SimpleNamespace(notes_block=lambda _: "", core_block=lambda: "", recent_topics=[],
                                     care=types.SimpleNamespace(seeded=True, pick=lambda: None, mark_asked=lambda _: None,
                                                                not_closed=list))
    a.goals, a.reminders = None, types.SimpleNamespace(pending=lambda: [], remove=lambda _: None)
    a.presence = types.SimpleNamespace(note=lambda *_, **__: None)
    a.speaker = types.SimpleNamespace(cancelled=types.SimpleNamespace(is_set=lambda: False))
    a.last_day_notes = lambda: (None, [])
    a._checkin_gap = lambda: 60
    a.speak_reply = lambda messages, **said: a.sent.append((messages[-1]["content"], said.get("opening"))) or "Hi"
    return a


def last(app, said):
    return app.turn_message(said, [])["content"]


def test_what_goes_along_with_a_message(app):
    assert last(app, "I fixed the bug").endswith(assistant.FUNNY)
    assert last(app, "How many days are in a leap year?").endswith(assistant.ANSWER_FIRST)
    assert last(app, "My son has a fever").endswith(assistant.KIND)


def test_it_stays_kind_for_the_next_messages(app):
    app.before = [{"role": "user", "content": "My son has a fever"}, {"role": "assistant", "content": "I'm sorry."}]
    assert last(app, "Thank you").endswith(assistant.KIND)
    app.before += [{"role": "user", "content": "Lunch time"}, {"role": "assistant", "content": "Good."}] * 2
    assert last(app, "Thank you").endswith(assistant.FUNNY)


def test_without_the_section_nothing_is_added(app):
    app.home.soul_path.write_text("You're {name}.", encoding="utf-8")
    assert last(app, "I fixed the bug").endswith("]")


def test_greetings_and_welcomes_may_joke(app):
    for kind in ("morning", "welcome"):
        app.proactive(kind, 45)
        assert app.sent[-1][0].endswith(assistant.FUNNY_ALOUD)


def test_a_greeting_about_something_hard_does_not_joke(app):
    app.memory.care.pick = lambda: {"about": "Has an exam.", "noted": "2026-12-20 10:00"}
    plain = {line.format(name="Kapil") for part in OPENINGS.values() for line in part}
    for _ in range(20):
        app.proactive("morning", 0)
        assert app.sent[-1][0].endswith(assistant.KIND) and app.sent[-1][1] in plain
    app.memory.care.pick = lambda: None
    app.last_day_notes = lambda: (datetime.now().date(), ["18:00 Kapil's grandfather died."])
    for _ in range(20):
        app.proactive("morning", 0)
        assert app.sent[-1][0].endswith(assistant.KIND) and app.sent[-1][1] in plain


def test_a_reminder_is_said_plainly_first(app):
    app.reminders_queued = app.reminders_called = set()
    app._remind = lambda _: True
    for what, tone in (("call the vendor", assistant.REMINDER_FIRST), ("take the medicine", assistant.KIND)):
        app.proactive("reminder", {"when": f"{datetime.now():%Y-%m-%d %H:%M}", "what": what})
        assert app.sent[-1][0].endswith(tone)


def test_openings():
    seen = {opening_line("Kapil", "morning", witty=True) for _ in range(200)}
    assert any("make a fuss" in line for line in seen) and "Good morning, Kapil!" in seen
    assert not any("{" in opening_line(None, part, witty=True) for part in OPENINGS for _ in range(20))


# ---------------------------------------------------------------- check-ins and routines

def questions(tmp_path, witty, **task):
    tasks = assistant.Tasks(tmp_path / f"tasks{random.random()}.json")
    tasks.add_task(task.pop("title"), due=task.pop("due", None))
    if task:
        tasks.update_task(tasks.store.load()[0]["title"], **task)
    c = Checkins(tmp_path / "checkins.json", tasks, witty=lambda: witty)
    return {t.text for _ in range(40) for t in c._candidates(c._load(), datetime.now()) if t.kind == "task"}


def test_check_ins_are_witty_only_when_that_is_fine(tmp_path):
    deck = {"title": "prepare the deck", "status": "in_progress"}
    assert "You started on prepare the deck. Who's winning, you or it?" in questions(tmp_path, True, **deck)
    assert questions(tmp_path, True, **deck).isdisjoint(questions(tmp_path, False, **deck))
    doctor = {"title": "call the doctor", "status": "in_progress"}
    assert questions(tmp_path, True, **doctor) == questions(tmp_path, False, **doctor)
    late = {"title": "pay the invoice", "due": "yesterday"}
    assert questions(tmp_path, True, **late) == questions(tmp_path, False, **late)  # no teasing about being late


def test_a_routine_may_joke_unless_it_is_serious():
    def system(job, facts, witty):
        routine = {"activity": job, "only_if": False, "said": []}
        return report_messages(routine, facts, "Jarvis", "Kapil", datetime.now(), witty)[0]["content"]
    assert "joke" in system("go through my tasks", {"tasks": "- write the test plan"}, True)
    assert "joke" not in system("go through my tasks", {"tasks": "- write the test plan"}, False)
    assert "joke" not in system("remind me to take my pills", {}, True)


def test_your_rules_come_last(app):
    app.home.save_rules(["Call me boss."])
    text = last(app, "I fixed the bug")
    assert assistant.FUNNY in text and text.endswith("Call me boss.)")
    app.home.save_rules(["Don't make jokes."])
    text = last(app, "I fixed the bug")
    assert assistant.FUNNY not in text and text.endswith("Don't make jokes.)")
