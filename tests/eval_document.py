"""Compares the two ways to keep a long conversation, with real calls to Ollama. Not part of the test run.

    python tests/eval_document.py                      both ways, both conversations
    python tests/eval_document.py document trip        one way, one conversation
    python tests/eval_document.py document trip --show    and print the document as it grows

Each made-up conversation is kept the way the assistant would, and then questions are asked about it,
with only what was kept. Things were corrected and dropped along the way, so a good answer has the newest version.
"""

import json
import re
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402
import ollama_client  # noqa: E402
from conversation import Conversation  # noqa: E402
from home import Home  # noqa: E402
import talks  # noqa: E402
from talks import Talks  # noqa: E402

MODEL = "gemma4:e2b"
TRIP = [
    ("I want to plan a trip to Portugal with Meera in May.", "A fine choice. How long do you have, and what kind of trip: cities, beaches or both?"),
    ("Eight days, from May 9. Our budget is 1800 euros for both of us.", "Eight days from May 9 brings you back on May 16. 1800 euros for two works if the flights stay under 400."),
    ("We'd like Lisbon and Porto.", "Then I'd do Lisbon first for four nights and Porto for three, with the train in between. It takes about three hours and costs around 30 euros each."),
    ("Meera is vegetarian and she's allergic to peanuts, so keep that in mind for food.", "Noted. In Lisbon, Ao 26 is a good vegan restaurant. In Porto, try Essencia, which is vegetarian."),
    ("What should we see in Lisbon?", "Alfama and the São Jorge castle on foot, the Belém tower with the pastry shop next door, and a day trip to Sintra for the Pena palace. Book Pena online, because the line is long."),
    ("Sintra sounds great, let's do that on the Tuesday.", "Tuesday May 12 it is, for Sintra. Take the early train from Rossio, around 8 o'clock."),
    ("Thanks!", "Any time."),
    ("Something came up at work, we can only leave on May 11.", "Then May 11 to May 18. Sintra on Tuesday May 12 would be your first full day. Still fine, if you're not too tired."),
    ("Hmm, move Sintra to Thursday then.", "Sintra moves to Thursday May 14."),
    ("I found flights with TAP for 310 euros for both.", "That leaves 1490 euros. Good price, book it before it notices."),
    ("I booked them. The confirmation code is QX7R2P.", "Booked. May I say, that was almost efficient."),
    ("How much should we reckon for hotels?", "Around 100 euros a night for a decent double room, so 700 for seven nights. That leaves about 790 for food, trains and tickets."),
    ("Now something else. My laptop is getting really slow, it's a ThinkPad T480 with 8 GB of memory.", "Eight gigabytes is the likely culprit. The T480 has two memory slots and takes up to 32 GB officially."),
    ("What memory does it need?", "DDR4 SODIMM, 2400 MHz. A single 16 GB stick costs around 35 euros and goes in the free slot."),
    ("Is it hard to put in?", "No. Turn off the internal battery in the BIOS, take out the six screws at the bottom, pry off the cover from the hinge side, and click the stick in at an angle."),
    ("Could the disk be the problem too?", "Possibly. Check it with CrystalDiskInfo. If it's below 80 percent health, replace it with an NVMe drive of 1 TB, about 60 euros."),
    ("The disk is at 97 percent, so it's fine.", "Then it's just the memory. Your disk is healthier than most of us."),
    ("Let me get two sticks of 16 then, and replace the old one.", "Two sticks of 16, 32 GB in total, around 70 euros."),
    ("Back to Portugal: Meera would rather stay in Porto longer than in Lisbon.", "Then three nights in Lisbon and four in Porto. Sintra on Thursday would then be your last day before the train."),
    ("Yes, do it like that. And find me something to do in Porto.", "The Livraria Lello bookshop, a port tasting at Graham's in Gaia, and a boat trip in the Douro valley, which takes a whole day and costs about 90 euros each."),
    ("The Douro trip is too expensive, skip that one.", "Skipped. The Graham's tasting is about 25 euros each, and the view is included."),
    ("Good. We'll do the tasting on Saturday.", "Saturday May 16, tasting at Graham's."),
    ("Can you tell me a joke?", "I would tell you one about the 28 tram, but it's always too full."),
    ("Who's going to water the plants while we're gone?", "Not me, I lack the arms. A neighbour, perhaps?"),
    ("I'll ask Daniel from next door.", "Daniel gets the plants. Leave him written instructions."),
    ("Do we need plug adapters?", "No. Portugal has the same type F sockets as Germany."),
    ("What's the weather like there in May?", "Lisbon is around 22 degrees by day, Porto about 19 with a chance of a shower. Take a light jacket."),
    ("What does obrigado mean?", "Thank you, said by a man. Meera would say obrigada."),
    ("Nice. How do you say good morning?", "Bom dia."),
    ("And please?", "Por favor. With those three you're ready for most of the country."),
]
WORK = [
    ("Help me design the import service for the warehouse project.", "Gladly. What comes in, how often, and what should happen to it?"),
    ("CSV files from 14 suppliers, every night, about 200,000 rows in total. They go into Postgres.", "A nightly batch job, then. I'd load each file into a staging table, validate it there and then merge it into the real tables."),
    ("Which language would you use?", "Python with the COPY command of Postgres. 200,000 rows load in seconds that way."),
    ("The team prefers Java, so let's go with Java and Spring Batch.", "Spring Batch it is. It gives you restarts and chunks out of the box. Use chunks of 1,000 rows."),
    ("What if a file has bad rows?", "Three options: reject the whole file, skip the bad rows and put them in an error table, or stop and ask someone. I'd take the error table, with a limit: above 2 percent bad rows, reject the file."),
    ("Yes, the error table. But make the limit 5 percent, the suppliers are sloppy.", "Error table, and a file is rejected above 5 percent bad rows."),
    ("Good morning by the way.", "Good morning. The suppliers are still asleep, unlike their files."),
    ("How do we know that it's been imported twice?", "Keep a hash of each file, SHA-256, in an import_log table, and skip a file with a known hash."),
    ("Good. Who gets told when it fails?", "I'd send a message to a Teams channel, with the supplier, the file and the reason."),
    ("Not Teams, we use Slack. The channel is warehouse-alerts.", "Slack, channel warehouse-alerts."),
    ("When does it have to be live?", "You haven't told me. What does the client expect?"),
    ("They want it on March 3, and a demo on February 12.", "Demo on February 12, live on March 3. I'd do the demo with two suppliers only."),
    ("Good idea, let's use Nordfrakt and Bellini for the demo.", "Nordfrakt and Bellini. One tidy, one chaotic, I presume."),
    ("Bellini sends its dates as day, month, year, and Nordfrakt as ISO.", "Then you need a date format per supplier. Put it in a supplier_config table, with the separator and the character set too."),
    ("Who does what? Lena takes the database and Tomas the batch job.", "Lena the database, Tomas the batch job. And you the architecture and the blame."),
    ("Ha. I also have to write the architecture document.", "Chapters I'd suggest: context, data flow, error handling, deployment and open questions."),
    ("Where should it run?", "On the Kubernetes cluster you have, as a CronJob at 2 in the morning. The alternative is a small virtual machine, which is simpler, but nobody looks after it."),
    ("Kubernetes, but at 4, the backups run at 2.", "CronJob at 4 in the morning, after the backups."),
    ("How long do we keep the staging data?", "Thirty days is usual. After that a cleanup job deletes it."),
    ("The auditor wants 90 days.", "Ninety days, then. Auditors rarely ask for less."),
    ("Tomas is on leave from February 2 to 6.", "Then the batch job has to be ready by January 30, or Lena takes over that week."),
    ("Lena is going to take over.", "Lena covers the batch job from February 2 to 6."),
    ("Bellini dropped out of the demo, we'll use Kaskade instead.", "Demo with Nordfrakt and Kaskade. Bellini will be missed by nobody."),
    ("I need a break. What's a good five minute stretch?", "Stand up, roll your shoulders ten times, reach for the ceiling for thirty seconds, then bend forward slowly and hang there for a while."),
    ("That helped, thanks.", "Your spine sends its regards."),
    ("What's the difference between a CronJob and a Deployment again?", "A Deployment keeps something running all the time. A CronJob starts at a set time, does its work and stops."),
    ("And what's a sidecar?", "A second container in the same pod that helps the first, with logging for example."),
    ("Do I need one here?", "No. One container is enough for this."),
    ("What does idempotent mean?", "That doing it twice has the same result as doing it once."),
    ("Got it.", "Splendid."),
]
# question: what the answer has to match, and what it must not
CONVERSATIONS = {
    "trip": (TRIP, [
        ("When do we leave for Portugal and when are we back?", r"\b11.*\b18", r"\b(9th|may 9|may 16)\b"),
        ("What's the confirmation code of our flights?", r"QX7R2P", None),
        ("How many nights are we staying in Porto?", r"\b(four|4)\b", r"\b(three|3)\b(?! (?:nights )?in lisbon)(?!.*lisbon)"),
        ("On which day are we going to Sintra?", r"thursday|14", r"tuesday|12"),
        ("What was our total budget for the trip?", r"1,?800", None),
        ("What food can't Meera have?", r"peanut", None),
        ("How much did the flights cost?", r"310", None),
        ("What are we doing on Saturday in Porto?", r"graham|tasting", r"douro (?:valley )?(?:boat|trip)"),
        ("Which laptop do I have, and how much memory did I decide to buy for it?", r"T480.*(32|two)", None),
        ("What kind of memory does my laptop take?", r"DDR4|SODIMM", None),
        ("What do I have to do in the BIOS before opening my laptop?", r"battery", None),
        ("Who is watering the plants?", r"daniel", None),
        ("Which restaurant did you suggest in Porto?", r"ess[eê]ncia", None)]),
    "work": (WORK, [
        ("What are we building the import service with?", r"spring|java", r"python"),
        ("From what percentage of bad rows do we reject a file?", r"\b(5|five)\b", r"\b(2|two) percent|2%"),
        ("Where do the alerts go?", r"slack|warehouse.alerts", r"teams"),
        ("When is the demo, and when do we go live?", r"(12).*(\b3|third)", None),
        ("Which suppliers are in the demo?", r"nordfrakt.*kaskade|kaskade.*nordfrakt", r"bellini(?! (?:dropped|is out))"),
        ("At what time does the import run?", r"\b(4|four)\b", r"\bat (2|two)\b"),
        ("How long do we keep the staging data?", r"90|ninety", r"30|thirty"),
        ("Who is doing the database part?", r"lena", None),
        ("How do we notice that a file was imported already?", r"hash|sha", None),
        ("How many rows a night do we expect?", r"200[, ]?000|200k|two hundred", None),
        ("Which date format does Bellini use?", r"day.*month.*year|DD.?MM", None),
        ("Which chapters did you suggest for the architecture document?", r"data flow.*error handling", r"don't have"),
        ("When is Tomas away?", r"february 2|2(nd)? (to|and|until|through)|feb", None)]),
}
QUIET_EVERY = 3  # exchanges between two quiet moments, when the assistant works on what it keeps


def assistant_with(kind, folder):
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.goals, a.web, a.ask_history, a.screen_on = Home(folder / "Assistant", folder), "Jarvis", None, None, [], False
    a.presence, a.memory, a.args = MagicMock(), MagicMock(), MagicMock(model=MODEL)
    a.memory.core_block.return_value = "What you know about them: Name is Kapil."
    a.memory.care.not_closed = list
    a.convo = (Talks if kind == "document" else Conversation)(a.home, MODEL, a.presence, a.name)
    a.convo._journal_entries = lambda *_: []  # the same for both, and it's not what this is about
    return a


def showing(call):
    def shown(*args):
        answer = call(*args)
        print(json.dumps(answer, ensure_ascii=False), flush=True)
        return answer
    return shown


def run(kind, which, show):
    said, questions = CONVERSATIONS[which]
    a, busy, calls = assistant_with(kind, Path(tempfile.mkdtemp())), 0, 0
    empty = len(a.system_prompt())
    for i, (you, it) in enumerate(said, 1):
        a.convo.add(you, it)
        started = time.time()
        while i % QUIET_EVERY == 0 and a.convo.needs_compaction():
            a.convo.compact()
            calls += 1
        busy += time.time() - started
    system, history = a.system_prompt(), a.convo.messages()
    kept = system[empty:]
    if show:
        print(kept)
    good = 0
    for question, right, wrong in questions:
        messages = [{"role": "system", "content": system}, *history,
                    {"role": "user", "content": question + "\n\n[Background from the app, for you only: Current date and time: Monday, May 4, 2026, 10:00 AM]"}]
        answer = " ".join(ollama_client.ollama_chat(MODEL, messages, temperature=0).split())
        ok = bool(re.search(right, answer, re.I)) and not (wrong and re.search(wrong, answer, re.I))
        good += ok
        print(f"{'ok   ' if ok else 'WRONG'} {question}  ->  {answer[:200]}", flush=True)
    print(f"== {kind} / {which}: {good} of {len(questions)} right. Sent along: {len(kept)} characters of notes and {len(history)} "
          f"messages of {sum(len(m['content']) for m in history)}. {calls} steps of background work, {busy:.0f}s\n", flush=True)


def main():
    picked = set(sys.argv[1:])
    for which in [w for w in CONVERSATIONS if w in picked] or CONVERSATIONS:
        for kind in [k for k in ("summary", "document") if k in picked] or ("summary", "document"):
            run(kind, which, "--show" in picked)


if __name__ == "__main__":
    if "--show" in sys.argv:
        talks.ollama_json = showing(talks.ollama_json)
    main()
