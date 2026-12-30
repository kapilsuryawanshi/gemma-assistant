"""Common answers, and that every feature that asks something understands them the same way."""

import pytest

from phrases import after_no, after_yes, asks_something, joined, said_no, said_yes, same_word, says_undo

YES = ["yes", "Yes.", "Yeah", "Yep, please", "yup", "sure", "Sure, go ahead", "ok", "Okay.", "okay, do it", "that's right", "Correct!", "exactly", "absolutely",
       "definitely", "of course", "please", "Please do", "go ahead", "yes, do that please", "sounds good", "I do", "Yes, please go ahead and do that", "yes, thanks",
       "Could you do that?", "that\u2019s fine", "fine"]
NO = ["no", "No.", "Nope", "nah", "No thanks", "no, thank you", "never mind", "Nevermind", "don't", "Don\u2019t do it", "do not", "leave it", "No, leave it", "forget it",
      "not now", "not yet", "no need", "Not really", "okay, leave it", "no, that's fine"]
NEITHER = ["", "what's the weather?", "right?", "okay, thanks", "thanks", "perfect, thank you", "Tell me a joke", "yes, but not the second one", "the second one", "I went for a walk",
           "ok google", "no, the second one", "Nobody came", "yesterday", "the one", "that", "do you", "yes and no", "Friday", "sure is cold today", "it's not right", "don't you agree?"]


@pytest.mark.parametrize("text", YES)
def test_yes(text):
    assert said_yes(text) and not said_no(text)


@pytest.mark.parametrize("text", NO)
def test_no(text):
    assert said_no(text) and not said_yes(text)
    assert after_no(text) == ""


@pytest.mark.parametrize("text", NEITHER)
def test_neither(text):
    assert not said_yes(text) and not said_no(text)


def test_the_words_of_a_question():
    assert said_yes("yes, cancel the reminder", ("cancel",), ("reminder",))
    assert said_yes("cancel it", ("cancel",)) and not said_yes("cancel it")
    assert not said_yes("the reminder", ("cancel",), ("reminder",))
    assert not said_yes("don't cancel it", ("cancel",))
    assert said_no("no, don't cancel the reminder", about=("reminder",), verbs=("cancel",))
    assert not said_no("don't cancel the second one", verbs=("cancel",))


def test_what_follows():
    assert after_no("No, the second one") == "the second one"
    assert after_no("the second one") is None
    assert after_no("don't cancel it") is None   # or 'cancel it' would be left
    assert after_no("Nobody came") is None
    assert after_yes("Yes, the customer approved it") == "the customer approved it"
    assert after_yes("yes, please") == "" and after_yes("yesterday") is None


def test_a_long_answer_is_quick():
    assert not said_yes("do it " * 6 + "now then x")
    assert not said_yes("do that " * 5000)


def test_undo_and_questions():
    assert says_undo("Undo that") and says_undo("okay, put it back, please") and not says_undo("undo the last change to the plan")
    assert asks_something("What did I say") and asks_something("it's done?") and not asks_something("it's done")


@pytest.mark.parametrize("a, b", [("write", "writing"), ("study", "studied"), ("city", "cities"), ("stop", "stopped"), ("invoice", "invoices"), ("plan", "planning"), ("add", "added"),
                                  ("cancel", "cancelling"), ("movie", "movies"), ("see", "seeing"), ("call", "calling")])
def test_the_same_word(a, b):
    assert same_word(a, b) and same_word(b, a)


def test_joined():
    assert joined(["a"]) == "a" and joined(["a", "b", "c"]) == "a, b and c"
