"""Scores how well the right memory notes are found, with real calls to Ollama. Not part of the test run.

    python tests/eval_memory.py                     the embedding model (recall.py)
    python tests/eval_memory.py gemma4:e2b          a chat model picking whole topics, for comparison

It uses made-up notes in a temporary folder, never your own.
"""

import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import home as home_module  # noqa: E402
from memory import Memory  # noqa: E402

CORE = [
    'Name is Sam.',
    'Lives in the city of Leeds, England.',
    'Works as a solution architect at a bank.',
    'Is married to Nora and has two children, Leo and Ada.',
    'Speaks English and Spanish.',
    'Birthday is on March 3.',
    'Drives a blue Skoda.',
    'Uses a Windows laptop with two monitors.',
    'Is vegetarian on weekdays.',
    'Has a black cat named Pixel.',
    'Supports Leeds United.',
    'Works from home on Mondays and Fridays.',
    'Is left-handed.',
    'Grew up in Valencia.',
]
TOPICS = {
    'family.md': ('Relatives and people close to the user.', [
        'Has a sister named Clara who lives in Madrid.',
        "Clara's birthday is on June 14; she loves pottery.",
        'Leo is eight and plays chess on Saturdays.',
        'Ada is three and started nursery in September.',
        'Nora is a dentist and works on Wednesdays until 8 PM.',
        'Father Miguel had a knee operation in October.',
        'Mother Rosa visits for two weeks every spring.',
        'Leo is afraid of dogs.',
        "Ada's favourite book is about a hungry caterpillar.",
        'Cousin Mateo is getting married in Seville in May.',
        "Nora's parents live in York.",
        'Leo needs new football boots, size 33.',
    ]),
    'work.md': ('Job, colleagues and meetings.', [
        'Manager is Helen; one-to-one every Tuesday at 10.',
        'The payments platform runs on Kafka and Kubernetes.',
        'The security review of PAY-417 is on January 12.',
        'Priti leads the testing team.',
        'The team stand-up is at 9:15 every day.',
        'Presented the cloud cost report to the board in November.',
        'The mainframe will be switched off at the end of 2027.',
        'Omar is the contact at the vendor Nexio.',
        'Is writing the architecture decision record for event sourcing.',
        'Prefers design reviews in the morning.',
        'The on-call rota changes every second Friday.',
        'Project Bluebird moves customer data to the new platform.',
        'Helen wants fewer slides and more diagrams.',
        'The budget for new licences was cut by ten percent.',
    ]),
    'projects.md': ('Personal and side projects.', [
        'Is building a local voice assistant in Python.',
        'Wants better sound cues in the assistant.',
        'Is planning home automation with a Raspberry Pi.',
        'The greenhouse sensor reports temperature every ten minutes.',
        'Restores an old Peugeot bicycle.',
        'Has a blog about software design with 40 posts.',
        'Wants to publish the assistant as open source.',
        'The bicycle still needs a new rear wheel.',
        'Uses a 3D printer for cable holders.',
    ]),
    'routines.md': ('Daily habits and schedule.', [
        'Wakes at 6:30 and goes for a walk.',
        'Has lunch at 1 PM.',
        'Does deep work from 9:30 to 11 in the morning.',
        'Reads for half an hour before bed.',
        'Does the weekly shopping on Thursday evening.',
        'Takes vitamin D with breakfast.',
        'Waters the plants on Sundays.',
        'Checks email only three times a day.',
    ]),
    'plans.md': ('Upcoming plans and events.', [
        'Is travelling to Lisbon in February with friends.',
        'Wants to renew the passport before March.',
        "Is planning a dinner on New Year's Eve for eight people.",
        'Booked a table at the restaurant Olmo for the anniversary on April 9.',
        'Wants to repaint the kitchen in spring.',
        'Is looking at summer camps for Leo.',
        'Has concert tickets for July 20.',
    ]),
    'health.md': ('Health, diet and exercise.', [
        'Is allergic to peanuts.',
        'Has lower back pain after long sitting.',
        'Is trying to lose five kilos by summer.',
        'Runs five kilometres twice a week.',
        'Sleeps badly after coffee in the evening.',
        'The dentist recommended a night guard.',
        'Blood pressure was slightly high in November.',
        'Physiotherapist is called Ewan.',
    ]),
    'preferences.md': ('Likes, dislikes and tastes.', [
        'Prefers dark roast coffee without sugar.',
        'Likes science fiction films, especially Interstellar.',
        'Dislikes long emails.',
        'Listens to jazz while working.',
        'Prefers aisle seats on flights.',
        'Likes answers with a short summary first.',
        "Doesn't like coriander.",
        'Favourite cuisine is Lebanese.',
    ]),
    'learning.md': ('Courses, books and skills being learned.', [
        'Is studying for the AWS architect certification; the exam is on March 21.',
        'Is reading Designing Data-Intensive Applications.',
        'Practises the drums on weekends.',
        'Finished a course on Rust in August.',
        'Wants to improve public speaking.',
        'Learns ten Portuguese words a day.',
    ]),
    'finance.md': ('Money, bills and savings.', [
        'Pays the mortgage on the 5th of each month.',
        'Is saving for an electric car.',
        'The home insurance runs out on February 28.',
        'Pays 45 pounds a month for the gym.',
        'Has a savings goal of 12,000 pounds for next year.',
        'The tax return is due on January 31.',
    ]),
}

# what's said, what was said just before it, and words from every note that's needed ("": none is)
TUNED = [
    ("When is my sister's birthday?", '', 'June 14'),
    ('What could I give Clara for her birthday?', '', 'pottery'),
    ('And what does she like to do?', "When is Clara's birthday?", 'pottery'),
    ('Tell me about my family. Who are they and what do they do?', '', 'Nora|Clara|Leo|Ada'),
    ('What do my children like?', '', 'chess|caterpillar'),
    ("What's the status of PAY-417?", '', 'PAY-417'),
    ('When is the security review?', '', 'January 12'),
    ('How long do I have until it?', 'When is the security review?', 'January 12'),
    ('Who do I call about Nexio?', '', 'Omar'),
    ('What should I prepare for my one-to-one?', '', 'Helen; one-to-one'),
    ('What does my manager care about in presentations?', '', 'fewer slides'),
    ('What is Bluebird about?', '', 'Bluebird'),
    ('What did I cut from the licence budget?', '', 'ten percent'),
    ('What does my bike still need?', '', 'rear wheel'),
    ('What should I pack for the trip with my friends?', '', 'Lisbon'),
    ('Is my passport still fine?', '', 'passport'),
    ('Is this satay sauce okay for me?', '', 'peanuts'),
    ('My back hurts again, what can I do?', '', 'back pain'),
    ('Recommend a film for tonight.', '', 'Interstellar'),
    ('Which seat should I book?', '', 'aisle'),
    ('When is my exam?', '', 'March 21'),
    ('When do I have to do my taxes?', '', 'January 31'),
    ('When does the insurance end?', '', 'February 28'),
    ('When can I focus best?', '', 'deep work'),
    ("What's my cat called?", '', 'Pixel'),
    ('Which football team do I support?', '', 'Leeds United'),
    ("What's the capital of Australia?", '', ''),
    ('Convert 45 miles to kilometres.', '', ''),
    ('How do you spell accommodation?', '', ''),
]
# Nothing was tuned to these, except that broad questions ("what do you know about my health?") led to MOST_NAMED.
FRESH = [
    ('What size shoes does my son need?', '', 'size 33'),
    ("How is my dad's knee?", '', 'knee operation'),
    ('Who is getting married this year?', '', 'Mateo'),
    ('Can Nora pick up the kids on Wednesday evening?', '', 'Wednesdays until 8'),
    ('Is Leo okay with visiting a friend who has a labrador?', '', 'afraid of dogs'),
    ('Who leads testing?', '', 'Priti'),
    ('What time is stand-up?', '', '9:15'),
    ('What are we running the payments on?', 'Tell me a joke.', 'Kafka'),
    ('When does the mainframe go away?', '', '2027'),
    ('What was that decision record about?', '', 'event sourcing'),
    ('What does the greenhouse sensor measure?', '', 'greenhouse'),
    ('How many posts does my blog have?', '', '40 posts'),
    ('When do I water the plants?', '', 'Sundays'),
    ('What do I take with breakfast?', '', 'vitamin D'),
    ('Where are we eating for our anniversary?', '', 'Olmo'),
    ("How many people are coming for New Year's Eve?", '', 'eight people'),
    ("What's my physio's name?", '', 'Ewan'),
    ('Why did I sleep so badly?', '', 'coffee in the evening'),
    ('Suggest a restaurant for Friday.', '', 'Lebanese'),
    ('Should I put coriander in the soup?', '', 'coriander'),
    ('What am I reading?', '', 'Data-Intensive'),
    ('Am I on track for the electric car?', '', 'electric car'),
    ('How much is the gym?', '', '45 pounds'),
    ('When is the mortgage due?', '', '5th'),
    ('And when does it start?', 'I have a concert in July.', 'July 20'),
    ('Which car do I drive?', '', 'Skoda'),
    ('Where did I grow up?', '', 'Valencia'),
    ('Who is my wife?', '', 'Nora'),
    ('What do you know about my health?', '', 'peanuts|back pain|Blood pressure'),
    ('What is going on at work?', '', 'Bluebird|security review'),
    ('What is 17 times 23?', "When is Clara's birthday?", ''),
    ('Translate good morning into Japanese.', '', ''),
    ('Why is the sky blue?', '', ''),
    ('What does the dialog on my screen say?', '', ''),
    ('What are my plans?', '', 'Lisbon|Olmo|concert'),
    ('Give me an overview of my finances.', '', 'mortgage|electric car|tax return'),
    ('What projects am I working on?', '', 'voice assistant|Raspberry Pi|bicycle'),
    ('What are my preferences?', '', 'dark roast|aisle'),
    ('How is my morning routine?', '', '6:30|vitamin D'),
    ('What am I learning at the moment?', '', 'AWS|Rust|Portuguese'),
    ('Does Omar work with us?', '', 'Omar'),
    ("Suggest a restaurant for my mother's visit.", '', 'Lebanese|two weeks every spring'),
    ('Which budget was reduced?', '', 'ten percent'),
    ('What did I present to the board?', '', 'cloud cost report'),
    ('What music do I like while working?', '', 'jazz'),
    ('Is there anything I should tell my dentist?', '', 'night guard'),
    ('Which languages do I speak?', '', 'Spanish'),
    ('What do I print at home?', '', 'cable holders'),
    ("What do Nora's parents do for Christmas, do we have to drive far?", '', 'York'),
    ('Who should I invite to a chess game?', '', 'Leo'),
    ('Help me write a birthday card for Clara.', '', 'pottery'),
    ('Is the on-call rota changing soon?', '', 'second Friday'),
    ('What is a linked list?', '', ''),
    ('Tell me something about the Roman empire.', '', ''),
]


def score(memory):
    for label, cases in (("tuned on", TUNED), ("fresh", FRESH)):
        found, times, missed = [], [], []
        for said, before, needed in cases:
            started = time.time()
            found.append(memory.notes_block(memory.select_topics(said, before)))
            times.append(time.time() - started)
            lacks = [n for n in needed.split("|") if n not in found[-1] + memory.core_block()]
            if lacks:
                missed.append(f"   missed {', '.join(lacks)}: {said}")
        needy = sum(bool(needed) for *_, needed in cases)
        print(f"{label}: every note needed {needy - len(missed)}/{needy}, "
              f"{sum(map(len, found)) // len(found)} characters of notes on average, "
              f"nothing sent when nothing was needed {sum(not f for f, c in zip(found, cases) if not c[2])}/"
              f"{len(cases) - needy}, median {sorted(times)[len(times) // 2]:.2f}s")
        print("\n".join(missed), end="\n" if missed else "")


def main():
    folder = Path(tempfile.mkdtemp())
    home = home_module.Home(folder / "Assistant", folder)
    dated = "[2026-12-20 10:00] {}".format
    for topic, (_, notes) in TOPICS.items():
        home.write_topic(topic, [dated(n) for n in notes])
    home.write_index([dated(c) for c in CORE], {t: about for t, (about, _) in TOPICS.items()})
    for model in sys.argv[1:] or [None]:
        memory = Memory(home, model or "gemma4:e2b", MagicMock(note=print), "Jarvis")
        if not model:
            memory.search.prepare()
        print(f"\n=== {model or memory.search.model}: always sent {len(memory.core_block())} characters")
        score(memory)


if __name__ == "__main__":
    main()
