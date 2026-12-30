"""The same answer means the same, whichever feature asked (see phrases.py). Each question here is one where a yes changes something."""

from datetime import datetime, timedelta

import pytest

from reminders import Reminders
from routines import Routines
from tasks import Tasks
from test_phrases import NO, YES

NOW = datetime(2026, 12, 23, 12, 0)


def reminder(home, tmp_path):
    r = Reminders(home, "test-model")
    r.add(NOW + timedelta(hours=3), "call the vendor")
    r.command("Cancel the reminder to call mom", NOW)
    return lambda text: r.command(text, NOW), lambda: not r.pending()


def task(home, tmp_path):
    t = Tasks(tmp_path / "tasks.json")
    t.add_task(["call the dentist"])
    assert "Do you mean" in t.remove_task("dentist appointment on Main Street")
    return t.command, lambda: not t.store.load()


def routine(home, tmp_path):
    r = Routines(tmp_path / "routines.json")
    r.command("every weekday at 9 am go through my tasks", NOW)
    r.create_routine(name="morning review", activity="Go through the tasks", when="every weekday at 9 am", looks_at=["tasks"])
    r.command("I don't want the morning review any more", NOW)
    assert r.remove_routine(number=1).startswith("Do you want")
    return lambda text: r.command(text, NOW), lambda: not r.store.load()


ASKERS = [reminder, task, routine]


@pytest.mark.parametrize("ask", ASKERS)
@pytest.mark.parametrize("text", YES)
def test_a_yes_does_it(home, tmp_path, ask, text):
    answer, done = ask(home, tmp_path)
    assert not done()
    assert answer(text) and done()


@pytest.mark.parametrize("ask", ASKERS)
@pytest.mark.parametrize("text", NO)
def test_a_no_leaves_it(home, tmp_path, ask, text):
    answer, done = ask(home, tmp_path)
    assert "left it" in answer(text) and not done()
    assert not answer("yes") and not done()  # the question is closed


@pytest.mark.parametrize("ask", ASKERS)
@pytest.mark.parametrize("text", ["Okay, thanks", "right?", "Don't cancel it", "don't remove it", "What's the weather like?", "yes and no"])
def test_what_is_neither_changes_nothing(home, tmp_path, ask, text):
    answer, done = ask(home, tmp_path)
    answer(text)
    assert not done()
