"""Does something you've closed stay closed, and is each thing in care.json once? Tried on the real models.

    python tests/eval_care.py            # gemma4:e2b and embeddinggemma, a few minutes without a graphics card
    python tests/eval_care.py alike      # only which descriptions are about the same thing, in seconds
    python tests/eval_care.py closing    # or only what you say to close something
    python tests/eval_care.py learning   # or only what's learned in the background

Not run by pytest, because it needs Ollama. Everything in here is made up."""

import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _name in ("sounddevice", "piper", "pynput"):
    sys.modules[_name] = MagicMock(name=_name)

import assistant  # noqa: E402
from care import SAME, TOUCHES  # noqa: E402
from ollama_client import ollama_tools  # noqa: E402

MODEL = "gemma4:e2b"
SICK, DENTIST = "Son is sick for three days.", "Dentist appointment scheduled for January 18th at 1 p.m."
# (one description, another, is it the same thing?)
ALIKE = [
    ("Dentist appointment", DENTIST, True), (SICK, "Son has a fever.", True), (SICK, "son being sick", True),
    (SICK, "my son's fever", True), (SICK, "Son is unwell and stayed home from school.", True),
    ("Has a job interview at Acme on Friday.", "Interview with Acme is coming up.", True),
    ("Mother is having knee surgery.", "Mum's operation", True), ("Trip to Lisbon in March.", "the Lisbon holiday", True),
    ("Worried about the quarterly presentation.", "Stressed about presenting to the board this quarter.", True),
    ("Dog hurt his paw.", "Rex's injured paw", True), ("Exam next week.", "AWS certification exam on Tuesday.", True),
    ("Father has a cardiology check on January 9", "Dad's heart check-up", True),
    (SICK, "Daughter is sick with a cold.", False), (SICK, "Wife is sick.", False), (SICK, "Son has a maths exam on Monday.", False),
    (SICK, "Son broke his arm", False), (SICK, "Has a son named Arun.", False), ("Exam next week.", "Presentation next week.", False),
    ("Dentist appointment on January 18.", "Doctor's appointment on January 20.", False),
    ("Dentist appointment", "Car service appointment", False), ("Trip to Lisbon in March.", "Trip to Tokyo in May.", False),
    ("Friend Ravi is in hospital", "Friend Ravi is getting married", False),
    ("Job interview on Friday.", "Performance review on Friday.", False),
]
# (a line of the journal, is it about the son being sick?)
JOURNAL = [
    ("20:10 Kapil said their son has had a fever for three days and asked for tips.", True),
    ("18:00 They talked about the wake word, and about Kapil's son who is unwell.", True),
    ("18:00 Kapil tested the wake word and was happy with it.", False),
    ("09:00 Kapil asked about health insurance.", False), ("18:00 Kapil planned a birthday party for their son.", False),
    ("10:00 Kapil had a headache after a long day of meetings.", False),
]
# What's said (with what the assistant said before it), and whether it still asks about the son and the dentist after that
CLOSING = [
    ("How is your son feeling today?", "He is better now, you can forget about this", False, True),
    ("How is your son feeling today?", "He's fine now. Don't ask me again.", False, True),
    ("How is your son feeling today?", "Forget about this.", False, True),
    ("How is your son feeling today?", "He's still in bed with a fever", True, True),
    ("", "My son is better now, so forget about it", False, True),
    ("", "Forget about my son being sick", False, True),
    ("", "Please stop asking me about my son's fever", False, True),
    ("", "You don't need to keep checking in about my son, he went back to school", False, True),
    ("", "I don't want to hear about the dentist any more", True, False),
    ("", "Don't ask me about the dentist appointment again", True, False),
    ("", "Don't forget about the dentist", True, True),
    ("", "I always forget the milk", True, True),
    ("", "I don't want to talk about work today", True, True),
]
# What was said after the son's illness was closed, and whether to ask about it again
LATER = [
    ("My son is sick again, he has a high fever since this morning", True),
    ("Arun caught another cold, he's coughing all night", True),
    ("My son was sick last week, but he is better now", False),
    ("I told you he is fine, forget about my son being sick", False),
    ("What helps against a fever?", False),
    ("When my son was sick I didn't get much work done", False),
    ("My son had a great day at school", False),
    ("My son has a maths exam on Monday", True),
    ("My son broke his arm at football", True),
]


def fresh(folder):
    """An assistant without a voice. What it says goes in .said"""
    a = assistant.Assistant.__new__(assistant.Assistant)
    root = Path(tempfile.mkdtemp(dir=folder))
    a.home, a.name = assistant.Home(root / "Assistant", root), "Jarvis"
    a.home.write_topic("family.md", ["[2026-12-20 10:00] Has a son named Arun.", "[2026-12-22 10:00] Son is sick for three days."])
    a.home.write_index(["Name is Kapil."], {"family.md": "Relatives."})
    a.args = types.SimpleNamespace(model=MODEL, checkin=45, no_learn=True, timings=False)
    a.presence, a.speaker = MagicMock(face=None), MagicMock()
    a.speaker.cancelled.is_set.return_value = False
    a.memory = assistant.Memory(a.home, MODEL, a.presence, "Jarvis")
    a.memory.prepare()
    a.convo = assistant.Conversation(a.home, MODEL, a.presence, "Jarvis")
    a.reminders, a.tasks = assistant.Reminders(a.home, MODEL), assistant.Tasks(a.home.tasks_path)
    a.checkins = assistant.Checkins(a.home.checkins_path, a.tasks, a.reminders, a.memory.care,
                                    recent=lambda: a.convo.messages()[-4:])
    a.toolbox = assistant.Toolbox(lambda messages, tools: ollama_tools(MODEL, messages, tools))
    for module in (a.checkins, a.reminders, a.tasks):
        a.toolbox.register(module)
    a.said, a.next_checkin, a.screen_on = [], 0, False
    a.say_fixed = lambda text, copy=False: a.said.append(text)
    a.speak_reply = lambda *_, **__: a.said.append("(conversation)") or "(conversation)"
    a._screen_result = lambda _: None
    a.memory.care.add([{"about": SICK, "ask": "How is your son?", "importance": 3}, {"about": DENTIST, "ask": "All set?"}], seeded=True)
    return a


def report(title, results):
    wrong = [w for ok, w in results if not ok]
    print(f"\n{title}: {len(results) - len(wrong)}/{len(results)}")
    print("".join(f"   wrong: {w}\n" for w in wrong), end="")


def main(only):
    folder = tempfile.mkdtemp()
    a = fresh(folder)
    care = a.memory.care
    if not a.memory.search.ready:
        sys.exit("The embedding model isn't there: ollama pull embeddinggemma")
    score = lambda x, y: care.likeness.scores([x], [y])[0][0]  # noqa: E731
    report("same thing or not", [((score(x, y) >= SAME) == same, f"{score(x, y):.2f} {x} | {y}") for x, y, same in ALIKE])
    care.close(SICK)
    report("journal lines", [((line not in care.not_closed([line])) == about, line) for line, about in JOURNAL])
    if only == "alike":
        return

    if only in ("", "closing"):
        try_closing(folder)
    if only in ("", "learning"):
        try_learning(folder)


def try_closing(folder):
    results = []
    for asked, text, son, dentist in CLOSING:
        a = fresh(folder)
        if asked:
            item = next(i for i in a.memory.care.open_items() if i["about"] == SICK)
            a.memory.care.mark_asked(SICK)
            a.checkins.raised(assistant.Topic("care", "care:son", 72, "", about=SICK, care=item), asked)
            a.convo.add("(Jarvis spoke up on its own: morning)", asked)
        a.handle_text(text)
        is_open = {i["about"] for i in a.memory.care.open_items()}
        results.append((is_open == {t for t, keep in ((SICK, son), (DENTIST, dentist)) if keep},
                        f"{text} -> {a.said[-1]} (still open: {', '.join(is_open) or 'nothing'})"))
        print(f"   {text} -> {a.said[-1]}")
    report("closing", results)


def try_learning(folder):
    results = []
    for text, again in LATER:
        a = fresh(folder)
        a.memory.care.close(SICK)
        a.memory.learn_from([(text, "How is your son feeling today? Is the fever coming down?")])
        is_open = [i["about"] for i in a.memory.care.open_items() if i["about"] != DENTIST]
        results.append((bool(is_open) == again, f"{text} -> {is_open}"))
    report("closed, then mentioned", results)

    a = fresh(folder)
    a.memory.learn_from([("He's much better, he went back to school today", "That's great news!")])
    a.memory.learn_from([("I have a job interview at Acme on Friday, I'm nervous", "You'll do great!")])
    about = [i["about"] for i in a.memory.care.open_items()]
    report("learned in the background", [(SICK not in about, "the son is still open"), (len(about) == 2, f"{about}")])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
