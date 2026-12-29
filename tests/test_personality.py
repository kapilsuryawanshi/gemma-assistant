"""The formal tone: getting into soul.md, what the model is told, and dropping standard offers to help."""

import types
from datetime import datetime

import pytest

import assistant
from home import DEFAULT_SOUL, MISSION, OLD_MISSION, RULES_HEADING
from wording import OFFER, OPENINGS, is_question, is_serious, opening_line, without_offers

JOKING = "# Soul\n\nYou're {name}: part sidekick.\n\n" + OLD_MISSION + """
## Vibe
- Playful when the moment allows it.

## My own section
- Talk about sailing now and then.

## Your sense of humor
You have the dry wit of Jarvis.
- "I bought a monitor." -> "Naturally."
"""
RULES = RULES_HEADING + "\n- Call me boss.\n- Keep it short.\n"


# ---------------------------------------------------------------- soul.md

def old_home(tmp_path, soul):
    root = tmp_path / "Assistant"
    root.mkdir()
    (root / "soul.md").write_text(soul, encoding="utf-8")
    return lambda: assistant.Home(root, tmp_path)


def test_an_existing_soul_becomes_formal_and_keeps_what_is_yours(tmp_path):
    soul = JOKING + "\n" + RULES
    home = old_home(tmp_path, soul)()
    own = "## My own section\n- Talk about sailing now and then.\n"
    assert home.soul_path.read_text(encoding="utf-8") == DEFAULT_SOUL + "\n" + own + "\n" + RULES
    assert home.rules() == ["Call me boss.", "Keep it short."]
    assert (home.root / "soul.before-formal.md").read_text(encoding="utf-8") == soul


def test_a_mission_you_changed_stays(tmp_path):
    mission = "## Your mission\nHelp me sail around the world.\n"
    text = old_home(tmp_path, JOKING.replace(OLD_MISSION, mission))().soul("Jarvis")
    assert mission in text and MISSION not in text and "Vibe" not in text


def test_it_happens_once(tmp_path):
    again = old_home(tmp_path, JOKING)
    home = again()
    home.soul_path.write_text(JOKING, encoding="utf-8")
    assert again().soul_path.read_text(encoding="utf-8") == JOKING


def test_a_new_soul_is_the_short_one(home):
    template = (assistant.Path(assistant.__file__).parent / "template" / "soul.md").read_text(encoding="utf-8")
    assert home.soul_path.read_text(encoding="utf-8") == template == DEFAULT_SOUL
    assert not (home.root / "soul.before-formal.md").exists()


# ---------------------------------------------------------------- what goes along with a message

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
    assert last(app, "I fixed the bug").endswith(assistant.FORMAL)
    assert last(app, "My son has a fever").endswith(assistant.KIND)


def test_it_stays_kind_for_the_next_messages(app):
    app.before = [{"role": "user", "content": "My son has a fever"}, {"role": "assistant", "content": "I'm sorry."}]
    assert last(app, "Thank you").endswith(assistant.KIND)
    app.before += [{"role": "user", "content": "Lunch time"}, {"role": "assistant", "content": "Good."}] * 2
    assert last(app, "Thank you").endswith(assistant.FORMAL)


def test_speaking_up_is_formal_too(app):
    for kind in ("morning", "welcome"):
        app.proactive(kind, 45)
        assert app.sent[-1][0].endswith(assistant.FORMAL_ALOUD)
    app.reminders_queued = app.reminders_called = set()
    app._remind = lambda _: True
    for what, tone in (("call the vendor", assistant.FORMAL_REMINDER), ("take the medicine", assistant.KIND)):
        app.proactive("reminder", {"when": f"{datetime.now():%Y-%m-%d %H:%M}", "what": what})
        assert app.sent[-1][0].endswith(tone)


def test_a_greeting_about_something_hard_is_kind(app):
    app.memory.care.pick = lambda: {"about": "Has an exam.", "noted": "2026-12-20 10:00"}
    app.proactive("morning", 0)
    assert app.sent[-1][0].endswith(assistant.KIND)


def test_openings():
    assert opening_line("Kapil", "morning") == "Good morning, Kapil." and opening_line(None, "night") == "Hello."
    assert not any("{" in opening_line(None, part) for part in OPENINGS)


def test_your_rules_come_last(app):
    app.home.save_rules(["Call me boss."])
    text = last(app, "I fixed the bug")
    assert assistant.FORMAL in text and text.endswith("Call me boss.)")


# ---------------------------------------------------------------- standard offers to help

OFFERS = ["How may I help you?", "How can I assist you today?", "What else can I do for you?", "Is there anything else I can help you with?",
          "Is there anything specific you would like?", "Let me know if you need anything else.", "Please let me know if you have any other questions.",
          "Feel free to ask if you need further help.", "If you need anything else, just let me know.", "I'm here if you need me.",
          "Anything else?", "I am here to help.", "I am ready to assist you.", "Do you need anything else?", "I\u2019m always here to help!", "Would you like help with anything else?"]
REAL = ["I am ready for the review.", "Would you like me to remind you at 5 PM?", "How is the report going?", "Let me know when the deploy is done.", "What time suits you?",
        "I'm sorry to hear that.", "If you need the report by Friday, start today.", "Is there a deadline?", "How can I reach the vendor?",
        "Is there anything blocking the report?", "What can I say, it works.", "Let me look that up.", "How can I help you prepare the review on Thursday?"]


@pytest.mark.parametrize("size", [1, 7, 500])
def test_a_standard_offer_at_the_end_is_dropped(size):
    def run(text):
        return "".join(without_offers(text[i:i + size] for i in range(0, len(text), size))).strip()
    for offer in OFFERS:
        assert run(f"It is 3.5 km. Done! {offer}") == "It is 3.5 km. Done!", offer
        assert run(offer) == offer  # it's all there is
        letter = f"Dear Anita,\nThe report is late. {offer}\n\nRegards,\nKapil"
        assert run(letter) == letter
    assert run(f"Done. {OFFERS[0]} {OFFERS[5]}") == "Done."
    for text in REAL:
        assert not OFFER.match(text) and run(f"Done. {text}") == f"Done. {text}"


def test_words_are_not_held_back():
    parts = iter(["The capital", " is Canberra", ". How is", " it"])
    out = without_offers(parts)
    assert next(out) == "The capital" and next(out) == " is Canberra"


COMPLETE = ("# Outline\n\n- **Objective:** what the structure was meant to show, and for which skill.\n- **Design:** the parts, and why you "
            "chose them.\n- **Testing:** what you put in, and what came out of it.\n- **Outcome:** what it taught you.")


def shown(text, asked="Help me structure this section", size=3):
    return "".join(assistant.Assistant._to_the_point((text[i:i + size] for i in range(0, len(text), size)), asked)).strip()


@pytest.mark.parametrize("size", [1, 7, 5000])
@pytest.mark.parametrize("question", [
    "Which four skills are you intending to focus on for these presentations?", "Which skill would you like to focus on structuring this presentation for?",
    "Do you have a specific skill in mind for which you need to structure this section?", "**Would you like an example?**",
    "Is it for one skill? Or for all four?"])
def test_a_question_after_a_complete_answer_is_left_out(question, size):
    assert shown(f"{COMPLETE}\n\n{question}", size=size) == COMPLETE
    assert shown(f"{COMPLETE} {question}\n", size=size) == COMPLETE


def test_a_question_it_needs_stays():
    for text in ("Which reminder do you mean?", "I can plan that. Which city are you going to?",
                 f"{COMPLETE}\n\nI need more details for the rest. Which skill is it for?",
                 f"{COMPLETE}\n\nDo you mean the first section?",
                 f"{COMPLETE}\n\nWhich skill is it for? That decides the order of the slides."):
        assert shown(text) == text


def test_questions_stay_when_they_are_what_you_want():
    asks = f"{COMPLETE}\n\nWhich part is the hardest?"
    for asked in ("Quiz me on this", "Write an email to Tom about it", "I'm really worried about my son"):
        assert shown(asks, asked) == asks
