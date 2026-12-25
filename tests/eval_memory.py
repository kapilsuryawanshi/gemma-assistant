"""Scores how well the right memory topics are found, with real calls to Ollama. Not part of the test run.

    python tests/eval_memory.py                                the embedding model (recall.py)
    python tests/eval_memory.py gemma4:e2b gemma3:1b           chat models picking, for comparison

It uses made-up notes in a temporary folder, never your own.
"""

import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import home as home_module  # noqa: E402
from memory import Memory  # noqa: E402

TOPICS = {
    "family.md": ("Relatives and people close to the user.", ["Has a sister named Priya who lives in Pune.","Priya's birthday is on June 14; she loves pottery.","Son Aarav is eight and plays chess.","Wife Neha is a dentist."]),
    "work.md": ("Job, colleagues and meetings.", ["Works as a solution architect at a bank.","Manager is Rohan; one-to-one every Tuesday.","Uses Kafka and Kubernetes on the payments platform.","The security review is on January 12."]),
    "projects.md": ("Personal and side projects.", ["Is building a local voice assistant in Python with Ollama.","Wants better sound cues in the assistant.","Is planning a home automation setup with a Raspberry Pi."]),
    "routines.md": ("Daily habits and schedule.", ["Wakes at 6:30 and goes for a walk.","Has lunch at 1 PM.","Does deep work from 9 to 11 in the morning."]),
    "plans.md": ("Upcoming plans and events.", ["Is travelling to Goa in February with friends.","Wants to renew the passport before March.","Is planning a dinner on New Year's Eve."]),
    "health.md": ("Health, diet and exercise.", ["Is allergic to peanuts.","Has lower back pain after long sitting.","Is trying to lose five kilos by summer."]),
    "preferences.md": ("Likes, dislikes and tastes.", ["Prefers dark roast coffee without sugar.","Likes science fiction films, especially Interstellar.","Dislikes long emails."]),
    "learning.md": ("Courses, books and skills being learned.", ["Is studying for the AWS architect certification.","Is reading Designing Data-Intensive Applications.","Practises the tabla on weekends."]),
    "finance.md": ("Money, bills and savings.", ["Pays rent on the 5th of each month.","Is saving for an electric car.","Has a home loan application in progress."]),
}

# what's said, what was said just before it, and the topic needed ("a/b": either; "": none)
CASES = [
    ('What should I get my sister for her birthday?', '', 'family'),
    ("When is Priya's birthday?", '', 'family'),
    ('And what about her hobbies?', "When is Priya's birthday?", 'family'),
    ('What are the action items remaining in the to do text file on the screen?', '', ''),
    ('Which game could I play with my son tonight?', '', 'family'),
    ('Can you suggest a snack for the afternoon?', '', 'health/preferences'),
    ('Is pad thai a safe choice for me?', '', 'health'),
    ('My back hurts again, what can I do?', '', 'health'),
    ('What should I prepare for my meeting with Rohan?', '', 'work'),
    ('How do I explain consumer lag to my team?', '', 'work'),
    ('When is my security review?', '', 'work'),
    ('How long do I have until it?', 'When is my security review?', 'work'),
    ('What feature should I add next to the voice assistant?', '', 'projects'),
    ('What could I do with the Raspberry Pi?', '', 'projects'),
    ('What should I pack for the beach trip?', '', 'plans'),
    ('Are my travel documents in order?', '', 'plans'),
    ('What should I cook on December 31st?', '', 'plans'),
    ('Recommend a movie for tonight.', '', 'preferences'),
    ('What kind of beans should I buy for my espresso machine?', '', 'preferences'),
    ('How should I prepare for the certification exam?', '', 'learning'),
    ('What was I reading lately?', '', 'learning'),
    ('Give me a practice idea for my drumming.', '', 'learning'),
    ('Can I afford a new car this year?', '', 'finance'),
    ('When is the rent due?', '', 'finance'),
    ("What's the status of my loan?", '', 'finance'),
    ('What time do I usually get up?', '', 'routines'),
    ('When is the best time for me to focus?', '', 'routines'),
    ("Draft a short message to my manager that I'm running late.", '', 'work'),
    ('Who should I ask about a toothache?', '', 'family'),
    ('Help me plan my workout for this week.', '', 'health'),
    ("What's the capital of Australia?", '', ''),
    ('Explain how photosynthesis works.', '', ''),
    ('Tell me a joke about penguins.', '', ''),
    ('Convert 45 miles to kilometres.', '', ''),
    ('What does this error message mean?', '', ''),
    ("Summarize the page I'm looking at.", '', ''),
    ('How do you spell accommodation?', '', ''),
    # added after MIN_SCORE and MARGIN were settled, so nothing was tuned to these
    ("Does Neha have a day off this week?", "", "family"),
    ("How is my boy doing at his chess club?", "", "family"),
    ("What gift would she like?", "My sister is visiting on Sunday.", "family"),
    ("Can I eat this satay sauce?", "", "health"),
    ("Is it bad to sit at a desk for ten hours?", "What films would I enjoy?", "health"),
    ("How should I structure the threat model document?", "", "work"),
    ("Our pods keep restarting, any ideas?", "Tell me a story.", "work"),
    ("What do I need to discuss on Tuesday?", "", "work"),
    ("What sounds should the assistant make when it hears me?", "", "projects"),
    ("Which sensors work for lights that turn on by themselves?", "When is the rent due?", "projects"),
    ("Is my passport still fine for next year?", "", "plans"),
    ("Who's coming along to Goa?", "", "plans"),
    ("What time should I book a table for the party on the last day of the year?", "", "plans"),
    ("Can you shorten this email the way I like it?", "", "preferences"),
    ("Something to watch that has space travel in it?", "How is my loan going?", "preferences"),
    ("Quiz me on AWS networking.", "", "learning"),
    ("How far am I in that book about data systems?", "", "learning"),
    ("How much should I put aside each month for the electric car?", "", "finance"),
    ("What did the bank say about my house loan?", "", "finance"),
    ("Can I schedule a call at one in the afternoon?", "", "routines"),
    ("When do I go for my walk?", "Convert 10 dollars to rupees.", "routines"),
    ("And when is it?", "I have a security review coming up.", "work"),
    ("Who wrote Hamlet?", "", ""),
    ("What is 17 times 23?", "When is Priya's birthday?", ""),
    ("Translate good morning into Japanese.", "", ""),
    ("Why is the sky blue?", "", ""),
    ("What does the dialog on my screen say?", "", ""),
]
FRESH = 37  # the cases from here on are the untuned ones


def score(label, pick):
    found, times = [], []
    for said, before, _ in CASES:
        started = time.time()
        found.append([t[:-3] for t in pick(said, before)])
        times.append(time.time() - started)
    print(f"\n=== {label}: median {sorted(times)[len(times) // 2]:.2f}s, slowest {max(times):.2f}s")
    for part, cases in (("tuned on", range(FRESH)), ("fresh", range(FRESH, len(CASES)))):
        needed = [i for i in cases if CASES[i][2]]
        missed = [i for i in needed if not set(CASES[i][2].split("/")) & set(found[i])]
        none = [i for i in cases if not CASES[i][2]]
        print(f"{part}: right topic {len(needed) - len(missed)}/{len(needed)}, "
              f"nothing opened when nothing was needed {sum(not found[i] for i in none)}/{len(none)}, "
              f"{sum(len(found[i]) for i in cases) / len(cases):.1f} files on average")
        for i in missed:
            print(f"   missed {CASES[i][2]}: {CASES[i][0]} -> {', '.join(found[i]) or 'nothing'}")


def main():
    folder = Path(tempfile.mkdtemp())
    home = home_module.Home(folder / "Assistant", folder)
    for topic, (_, notes) in TOPICS.items():
        home.write_topic(topic, [f"[2026-12-20 10:00] {n}" for n in notes])
    home.write_index(["Name is Kapil."], {t: about for t, (about, _) in TOPICS.items()})
    if sys.argv[1:]:
        for model in sys.argv[1:]:
            memory = Memory(home, model, MagicMock(note=print), "Jarvis")
            score(model, lambda said, before: memory.select_topics(said, before))
        return
    search = Memory(home, "gemma4:e2b", MagicMock(note=print), "Jarvis").search
    started = time.time()
    search.prepare()
    print(f"notes read in {time.time() - started:.1f}s")
    score(search.model, lambda said, before: search.find(said, before))


if __name__ == "__main__":
    main()
