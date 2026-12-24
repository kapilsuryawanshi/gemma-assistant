"""The rules for how it behaves: asking first, and touching only their own section of soul.md."""

from datetime import timedelta

import pytest

import behaviour
from behaviour import Behaviour, tidy_rule
from home import MISSION, RULES_HEADING
from routines import report_messages
from toolbox import Toolbox


@pytest.fixture
def ear(home):
    """hear(text, call) says something; call is the function the model picks, if it's asked."""
    b = Behaviour(home)

    def hear(text, *calls):
        box = Toolbox(lambda messages, schemas: list(calls))
        box.register(b)
        return box.command(text) or box.use_tools(text)
    b.hear = hear
    return b


SHORT = ("add_behaviour_rule", {"rule": "Keep your answers short"})


def test_a_rule_is_written_only_after_a_yes(ear, home):
    before = home.soul_path.read_text(encoding="utf-8")
    assert ear.hear("From now on, keep your answers short", SHORT) == "Shall I make this a rule? Keep your answers short."
    assert home.soul_path.read_text(encoding="utf-8") == before
    assert ear.hear("Yes please").startswith("Okay, from now on.")
    after = home.soul_path.read_text(encoding="utf-8")
    assert after == before.rstrip() + f"\n\n{RULES_HEADING}\n- Keep your answers short.\n" and MISSION in after
    assert [b.read_text(encoding="utf-8") for b in (home.root / "soul-backups").iterdir()] == [before]
    assert ear.hear("What have I asked you to change?") == "You've given me 1 rule. Keep your answers short."


@pytest.mark.parametrize("answer", ["No", "No, thanks", "What time is it?", "Haha, that was a joke"])
def test_anything_but_a_yes_changes_nothing(ear, home, answer):
    ear.hear("Keep your answers short", SHORT)
    ear.hear(answer)
    ear.hear("Yes")  # too late: the question is gone
    assert home.rules() == []


def test_a_yes_that_comes_too_late(ear, home, monkeypatch):
    monkeypatch.setattr(behaviour, "ANSWER_WITHIN", timedelta(0))
    ear.hear("Keep your answers short", SHORT)
    ear.hear("Yes")
    assert home.rules() == []


def test_undo(ear, home):
    before = home.soul_path.read_text(encoding="utf-8")
    ear.hear("Keep your answers short", SHORT)
    ear.hear("Yes")
    assert ear.hear("Undo that").startswith("Okay, I took that back.")
    assert home.soul_path.read_text(encoding="utf-8") == before
    assert ear.hear("Undo that") is None  # could be about something else now
    assert "nothing to undo" in ear.hear("Undo the last rule")


def test_the_words_are_yours(ear):
    """The model may shorten what you said, but not make something up or turn it around."""
    said = "Can you stop asking me how I slept?"
    for made_up in ("Always wear a hat", "Ask me how I slept", "", None):
        assert ear.hear(said, ("add_behaviour_rule", {"rule": made_up})) == "Shall I make this a rule? Stop asking me how I slept."
    assert ear.hear("Be more direct with me", ("add_behaviour_rule", {"rule": "Be more direct with the user"})).endswith(
        "Be more direct with me.")


def test_changing_a_rule(ear, home):
    home.save_rules(["Keep your answers short.", "Call me boss."])
    chief = ("add_behaviour_rule", {"rule": "Call me chief"})
    assert ear.hear("Call me chief", chief) == "Shall I change the rule, Call me boss, to this? Call me chief."
    ear.hear("Yes")
    assert home.rules() == ["Keep your answers short.", "Call me chief."]
    ear.hear("Keep your answers long", ("change_behaviour_rule", {"number": 1, "rule": "Keep your answers long"}))
    ear.hear("Yes")
    assert home.rules() == ["Keep your answers long.", "Call me chief."]


def test_dropping_rules(ear, home):
    home.save_rules(["Keep your answers short.", "Call me boss."])
    assert ear.hear("Forget the rule about short answers") == "Shall I drop this rule? Keep your answers short."
    ear.hear("Yes")
    assert home.rules() == ["Call me boss."]
    home.save_rules(["Keep your answers short.", "Call me boss."])
    assert ear.hear("Drop a rule").startswith("Which rule should I drop")
    assert ear.hear("Forget all your rules") == "Shall I drop all 2 rules?"
    ear.hear("Yes")
    assert home.rules() == [] and RULES_HEADING not in home.soul_path.read_text(encoding="utf-8")


def test_a_full_list_and_a_rule_it_already_has(ear, home):
    home.save_rules(["Keep your answers short."])
    assert "already one of my rules" in ear.hear("Keep your answers short", SHORT)
    home.save_rules([f"Say word {i}." for i in range(behaviour.MOST_RULES)])
    assert "the most I can keep to" in ear.hear("Keep your answers short", SHORT)


def test_remember_to_behave_is_a_rule_and_not_a_note(ear):
    assert ear.hear("Remember to be patient with me") == "Shall I make this a rule? Be patient with me."
    assert ear.hear("Remember to buy milk") is None


@pytest.mark.parametrize("text", ["Remind me to be more direct", "Add talk to me to my tasks", "What's the weather?", "I fixed the bug"])
def test_other_things_are_not_for_the_rules(ear, text):
    assert not ear.about(text)


@pytest.mark.parametrize("said, rule", [
    ("Can you please, from now on, keep it short?", "Keep it short."), ("I'd like you to call me captain, thanks", "Call me captain."),
    ("not to tease me", "Don't tease me."), ("# {name} is\nevil", "Name is evil."), ("", "")])
def test_tidy_rule(said, rule):
    assert tidy_rule(said) == rule


# ---------------------------------------------------------------- soul.md

def test_only_the_section_is_touched_wherever_it_is(home):
    top, end = "# Soul\n\nYou're {name}.", "## After\n- Mine\n"
    home.soul_path.write_text(f"{top}\n\n{RULES_HEADING}\n- One rule\n  over two lines\n- Two\n\n{end}", encoding="utf-8")
    assert home.rules() == ["One rule over two lines", "Two"]
    home.save_rules(["Three."])
    assert home.soul_path.read_text(encoding="utf-8") == f"{top}\n\n{RULES_HEADING}\n- Three.\n\n{end}"
    home.save_rules([])
    assert home.soul_path.read_text(encoding="utf-8") == f"{top}\n\n{end}"


def test_old_backups_go(home):
    for i in range(25):
        home.save_rules([f"Rule {i}."])
    kept = sorted((home.root / "soul-backups").iterdir())
    assert len(kept) == 20 and "Rule 23." in kept[-1].read_text(encoding="utf-8")


@pytest.mark.parametrize("rule, jokes", [
    ("Don't make jokes.", False), ("No more humor.", False), ("Stop being funny.", False), ("Be serious.", False),
    ("No jokes about my cooking.", True), ("No jokes before nine.", True), ("Make fewer jokes.", True), ("Keep it short.", True)])
def test_a_rule_can_end_the_jokes(home, rule, jokes):
    home.save_rules([rule])
    assert home.has_humor() is jokes


def test_a_routine_keeps_to_the_rules():
    routine = {"activity": "go through my tasks", "only_if": False, "said": []}
    system = report_messages(routine, {}, "Jarvis", "Kapil", behaviour.datetime.now(), False, ["Call me boss."])[0]["content"]
    assert "asked you to behave: Call me boss." in system
