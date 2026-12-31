"""The assistant's name: Gemma, unless you picked another one. It used to be Jarvis."""

from types import SimpleNamespace

import pytest

import assistant
from behaviour import tidy_rule
from document import about_it
from wording import strip_address


def named(home, from_args=None):
    a = object.__new__(assistant.Assistant)
    a.home = home
    return a._resolve_name(from_args)


def test_a_new_one_is_called_gemma(home):
    assert named(home) == "Gemma" and home.load_settings()["name"] == "Gemma"


def test_the_old_default_becomes_gemma_once(home):
    home.change_settings(name="Jarvis", wake_word=True)
    assert named(home) == "Gemma"
    assert home.load_settings()["name"] == "Gemma" and home.load_settings()["wake_word"]
    home.change_settings(name="Jarvis")  # you want the old name back
    assert named(home) == "Jarvis"


def test_a_name_that_you_picked_stays(home):
    home.change_settings(name="Friday")
    assert named(home) == "Friday" and named(home) == "Friday"
    assert named(home, "Jarvis") == "Jarvis" and named(home) == "Jarvis"


@pytest.mark.parametrize("said, left", [
    ("Hey Gemma, what's due today?", "what's due today?"), ("Gemma, remind me at 5", "remind me at 5"),
    ("Hey Jemma, what's due today?", "what's due today?"),  # speech-to-text can write it like that
    ("Hey Jarvis, what's due today?", "what's due today?"),  # the wake word is still this one
    ("Gemma 4 is a language model", "Gemma 4 is a language model"), ("Hey Emma, are you there?", "Hey Emma, are you there?")])
def test_calling_it_by_its_name(said, left):
    a = object.__new__(assistant.Assistant)
    a.name, a.wake = "Gemma", SimpleNamespace(phrase="Hey Jarvis")
    assert strip_address(said, a.address_names()) == left


@pytest.mark.parametrize("line, page", [
    ("**Memory:** Gemma recommended two sticks of 16 GB.", "**Memory:** Two sticks of 16 GB."),
    ("**Model:** Gemma 4 fits on the laptop.", "**Model:** Gemma 4 fits on the laptop."),
    ("**Model:** use one of the Gemma models.", "**Model:** use one of the Gemma models."),
    ("**Model:** gemma4:e4b is faster than Google's Gemma.", "**Model:** gemma4:e4b is faster than Google's Gemma.")])
def test_the_model_with_the_same_name_keeps_it_on_the_page(line, page):
    assert about_it(line, "Kapil", "Gemma") == page


def test_a_rule_loses_the_name_only_when_you_call_it():
    assert tidy_rule("Gemma, keep it short, Gemma") == "Keep it short."
    assert tidy_rule("always say that you run on Gemma") == "Always say that you run on Gemma."


def test_what_it_said_by_itself_under_its_old_name_is_still_known(home):
    talk = assistant.Talks(home, "m", SimpleNamespace(note=print), "Gemma")
    assert talk._unasked({"role": "user", "content": "(Jarvis spoke up on its own: checkin)"})
    assert talk._unasked({"role": "user", "content": "(Gemma spoke up on its own: checkin)"})
    assert not talk._unasked({"role": "user", "content": "She spoke up on its own merits"})
