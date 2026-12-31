"""Scores how well a question about past work is answered from everything that was collected (knowledge.py), with real calls to
Ollama. Not part of the test run.

    python tests/eval_knowledge.py                       which pieces are found: under a minute, without a chat model
    python tests/eval_knowledge.py --answer gemma4:e4b   also the answers, from the request to what's shown under it
    python tests/eval_knowledge.py --answer gemma4:e4b --only 0:6

All projects, people and emails in it are made up, and it works in a temporary folder, never in your own.
"""

import argparse
import json
import re
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for _name in ("sounddevice", "piper", "pynput"):
    sys.modules[_name] = MagicMock()

import assistant  # noqa: E402
from background import Background  # noqa: E402
from filing import Found as FileFound  # noqa: E402
from ollama_client import ollama_chat  # noqa: E402
from wording import strip_context_echo  # noqa: E402

TODAY = date.today()


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


# ---- three made-up projects, of which each source knows a part
MEETINGS = [
    ("Northwind steering", 24, ["go live with the customer database on the first Monday of next month", "keep the old system as a fallback for two weeks"], ["ask Ravi for the licence count"], [("Ravi", "the licence count")], []),
    ("Northwind steering", 10, ["postpone the go-live of the customer database by six weeks"], ["tell the branch offices about the new date"], [("Hanna", "a new test plan")], []),
    ("Portal design review", 16, ["use Keycloak for the sign-in of the customer portal", "no mobile app this year"], ["draw the sign-in flow"], [], []),
    ("Portal weekly", 5, ["show invoices in the portal only as PDF"], [], [("Omar", "the texts for the help pages")], ["the sign-in demo was approved by the client"]),
    ("Warehouse kick-off", 30, ["start with the Leipzig site"], ["visit Leipzig"], [("Petra", "the floor plan")], []),
    ("Warehouse planning", 12, ["buy the scanners from Zebra", "train the night shift first"], [], [("Petra", "the shift schedule")], []),
    ("Architecture board", 20, ["every new service gets its own database", "stop using shared libraries for business logic"], ["write the guideline for new services"], [], []),
    ("Budget round", 28, ["cut the training budget by 10 percent"], [], [("Finance", "the final numbers")], []),
]
PAGES = [
    ("Northwind data quality", 11, {"Findings": ["The test import failed because 14,000 customer records have no country code", "The country codes were dropped by an export script from 2019", "Cleaning the records by hand would take about five weeks"],
                                    "Options": ["Fill in the country from the postal code, which covers 92 percent of the records", "Ask the branch offices for the rest"]}),
    ("Choosing a sign-in service", 17, {"Comparison": ["Auth0 would cost about 40,000 euros a year for the expected number of users", "Keycloak is free but has to be run by the platform team", "Both support single sign-on with the client's directory"],
                                        "Open points": ["The platform team wants a second person who knows Keycloak"]}),
    ("Scanner comparison", 13, {"Scanners": ["The Honeywell scanner lost its connection in the cold store at minus 20 degrees", "The Zebra scanner kept working in the cold store for a full shift", "The Zebra scanner is 80 euros more expensive"]}),
    ("Presentation tips", 9, {"Structure": ["Start with the decision that is needed", "One message for each slide"], "Delivery": ["Pause after a question", "Bring a printed copy of the numbers"]}),
    ("Kitchen renovation", 21, {"Plan": ["Oak worktop with a white front", "The plumber comes before the tiler"], "Costs": ["The estimate is 12,000 euros"]}),
    ("Kafka basics", 19, {"Concepts": ["A topic is split into partitions", "Consumers in one group share the partitions", "Retention is set for each topic"]}),
    ("Trip to Lisbon", 26, {"Ideas": ["Take tram 28 early in the morning", "A day trip to Sintra"], "Hotel": ["The hotel near Rossio has free cancellation until the 5th"]}),
    ("API versioning", 7, {"Approach": ["Put the version in the path", "Support the previous version for 12 months"], "Risks": ["Clients that never upgrade"]}),
]
LOGGED = [  # what isn't on a page any more
    (18, "Choosing a sign-in service", ["Auth0 is the favourite because the team knows it"]),
    (14, "Northwind data quality", ["The test import is planned for Thursday"]),
]
TASKS = [
    ("Write the script that fills in the country codes", "Northwind", "in_progress", None, 9), ("Tell the branch offices about the new date", "Northwind", "todo", 3, 10),
    ("Order 40 Zebra scanners", "Warehouse", "blocked", 6, 11), ("Draw the sign-in flow", "Portal", "done", None, 15), ("Find a second person for Keycloak", "Portal", "todo", 10, 14),
    ("Write the guideline for new services", None, "todo", 14, 20), ("Renew the passport", "Home", "todo", 30, 20), ("Book the plumber", "Home", "done", None, 20),
    ("Prepare the talk for the team day", None, "todo", 8, 6), ("Submit the travel expenses", None, "done", None, 4), ("Update the risk list", None, "todo", 5, 9),
]
MAILS = [
    ("in", "Lena Vogt", "Scanner order on hold until the budget is approved", 6), ("in", "Hanna Berg", "Northwind test plan, second draft", 4), ("out", "Ravi Iyer", "Licence count for Northwind", 12),
    ("in", "Omar Haddad", "Help page texts are delayed to next week", 2), ("in", "Facilities", "New parking rules", 8), ("in", "Petra Lang", "Floor plan of the Leipzig site", 22),
    ("in", "Travel desk", "Your booking to Hamburg", 5), ("in", "Nils Holm", "Agenda for the team day", 7), ("out", "Marta Silva", "Slides for the architecture board", 21),
]
EVIDENCE = [("Client approved the sign-in demo of the portal", "First milestone paid", 5), ("Trained two colleagues in event-driven design", None, 33), ("Reduced the cloud costs of the test systems", "18 percent less each month", 40)]
NOTES = {"work.md": ("Job and colleagues.", ["Manager is Helen; one-to-one every Tuesday.", "Ravi works for the vendor of the old customer database.", "Works best in the morning."]),
         "family.md": ("Relatives.", ["Has a sister named Clara who lives in Madrid.", "Leo plays chess on Saturdays."])}

# (question, what has to be among the pieces: a pattern for each, what the answer has to say, sources: how many it takes)
ASKED = [
    ("Why did we postpone the go-live of the customer database?", ["postpone the go-live", "no country code"], "country"),
    ("Why did we choose Keycloak?", ["use Keycloak", "40,000 euros"], "40,000|cost|free"),
    ("What's holding up the scanner order?", ["on hold until the budget"], "budget"),
    ("Why did we go for Zebra and not Honeywell?", ["buy the scanners from Zebra", "lost its connection"], "cold|connection"),
    ("Bring me up to speed on Northwind", ["postpone the go-live", "no country code", "fills in the country codes"], "six weeks|postpone"),
    ("What did we decide about the sign-in of the portal, and why?", ["use Keycloak", "40,000 euros|free but"], "Keycloak"),
    ("What do we still need from Omar?", ["Omar .*help pages|Help page texts"], "help"),
    ("Where does the warehouse project stand?", ["Zebra", "on hold until the budget|Order 40"], "scanner"),
    ("What was the problem with the test import?", ["no country code"], "country"),
    ("How long would it take to clean up the records by hand?", ["five weeks"], "five|5"),
    ("Who is working on a new test plan?", ["Hanna"], "Hanna"),
    ("Which site are we starting with for the scanners?", ["Leipzig"], "Leipzig"),
    ("What did the client say about the sign-in demo?", ["approved"], "approved"),
    ("Can we still offer the client a mobile app?", ["no mobile app"], "no|not"),
    ("How will we fill in the missing countries?", ["postal code"], "postal"),
    ("What happens to the old system after the go-live?", ["fallback"], "two weeks|fallback"),
    ("Remind me why we postponed the go-live", ["no country code"], "country"),
    ("Why was the go-live moved?", ["no country code"], "country"),
]
UNKNOWN = ["Why did we fire the agency for the Globex campaign?", "What did we agree with Contoso about penalties?", "Who approved the security audit of the payroll system?"]
OTHER = ["How do volcanoes work?", "What's the difference between a mutex and a semaphore?", "Who wrote War and Peace?", "What's a good recipe for lentil soup?", "I'm a bit tired today",
         "Explain what a circuit breaker does in software", "What's the capital of Australia?", "Give me three tips for a job interview", "Who created Kafka?", "What's the latest version of Keycloak?",
         "How do database migrations work in general?", "How much does a Zebra scanner cost?", "That was a long day", "Translate good morning to Spanish"]


def write_world(root):
    def put(name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    put("debriefs.json", {"debriefs": sorted([{"id": i, "at": f"{ago(d)} 11:00", "title": t, "start": f"{ago(d)} 10:00", "decisions": dec, "mine": mine, "theirs": [{"id": 100 + i, "who": w, "what": x} for w, x in theirs],
                                               "done": done} for i, (t, d, dec, mine, theirs, done) in enumerate(MEETINGS, 1)], key=lambda x: x["at"])})
    months = {}
    for i, (name, d, sections) in enumerate(PAGES):
        when = datetime.combine(TODAY - timedelta(days=d), datetime.min.time()).replace(hour=15)
        put(f"conversations/{ago(d)} {name}.md", f"# {name}\n\n_Started {when:%B} {when.day}, {when.year} at 15:00. Last updated {when:%B} {when.day}, {when.year} at 15:30._\n\n"
            + "\n".join(f"## {h}\n\n" + "\n".join(f"- {p}" for p in points) + "\n" for h, points in sections.items()))
        months.setdefault(ago(d)[:7], {}).setdefault(ago(d), []).append({"id": f"p{i}", "name": name, "from": "15:00", "to": "15:30", "lines": [p for ps in sections.values() for p in ps]})
    for d, name, lines in LOGGED:
        months.setdefault(ago(d)[:7], {}).setdefault(ago(d), []).append({"id": f"x{d}", "name": name, "from": "09:00", "to": "09:10", "lines": lines})
    for month, days in months.items():
        put(f"activity/{month}.json", days)
    put("tasks.json", [{"title": t, "project": p, "priority": "normal", "status": s, "due": due and (TODAY + timedelta(days=due)).isoformat(), "created": ago(made), "done_on": ago(made - 2) if s == "done" else None} for t, p, s, due, made in TASKS])
    put("emails.json", {"mails": {f"k{i}": {"id": str(i), "store": "s", "mid": "", "box": box, "at": f"{ago(d)} 09:00", "subject": subject, "who": who, "conversation": f"c{i}", "bulk": False, "folder": ""}
                                  for i, (box, who, subject, d) in enumerate(MAILS)},
                        "waiting": [{"id": 104, "what": "the texts for the help pages", "who": "Omar", "to": [], "conversation": "", "key": "", "source": "Portal weekly", "at": f"{ago(5)} 11:00", "by": ago(1)}]})
    put("evidence.json", {"next": 9, "evidence": [{"id": f"E{i}", "what": w, "result": r, "date": ago(d), "goals": []} for i, (w, r, d) in enumerate(EVIDENCE, 1)]})
    put("memory.md", "# Memory\n\n## Core facts\n\n- Name is Sam.\n- Works as a solution architect.\n\n## Topics\n\n" + "\n".join(f"- [{t}](memories/{t}): {d}" for t, (d, _) in NOTES.items()) + "\n")
    for t, (_, notes) in NOTES.items():
        put(f"memories/{t}", "\n".join(f"- [{ago(20)} 10:00] {n}" for n in notes) + "\n")


def build(model="none"):
    got = []

    class Stop(Exception):
        pass

    def grab(args):
        got.append(args)
        raise Stop
    root = Path(tempfile.mkdtemp()) / "Assistant"
    write_world(root)
    sys.argv = ["assistant.py", "--home", str(root), "--no-face", "--model", model, "--no-proactive"]
    with patch.object(assistant, "Assistant", grab):
        try:
            assistant.main()
        except Stop:
            pass
    with patch.object(Background, "loop", lambda self: None):  # its quiet moments would slow down what's measured
        a = assistant.Assistant(got[0])
    a.background.put = lambda job: None
    a.presence.set = lambda *_: None
    a.memory.search.fits_with = a.memory.search.chat_model()
    a.memory.search.ready = True
    return a


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--answer")
    parser.add_argument("--only", default=":")
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--pages", help="a folder with project pages (*.md) that eval_projectpages.py wrote, to use for the answers")
    args = parser.parse_args()
    a = build(args.answer or "none")
    k = a.knowledge
    started = time.time()
    k.prepare()
    for path in Path(args.pages).glob("*.md") if args.pages else ():
        a.project_pages.folder.mkdir(exist_ok=True)
        (a.project_pages.folder / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        a.project_pages._change(path.stem, at=time.time())
    print(f"{len(k._read())} pieces read in {time.time() - started:.1f}s; {k.path.stat().st_size / 1024:.0f} KB")
    right = times = 0
    for q, wanted, _ in ASKED:
        t = time.time()
        found = k.find(q)
        times += time.time() - t
        there = [any(re.search(w, p.text, re.I) for p in found.pieces) if found else False for w in wanted]
        right += all(there)
        print(f"{'ok  ' if all(there) else 'MISS'} {found.score if found else 0:.2f} {len(found.pieces) if found else 0:2d} {q}" + ("" if all(there) else f"   lacks {[w for w, t in zip(wanted, there) if not t]}"))
        if args.show and found:
            print(*("      " + p.line() for p in found.pieces), sep="\n")
    print(f"{right} of {len(ASKED)} questions have all their pieces; {times / len(ASKED) * 1000:.0f} ms each")
    for q in UNKNOWN + OTHER:
        found = k.find(q)
        print(f"{'unknown' if q in UNKNOWN else 'other'} {found.score if found else 0:.2f} {'SURE' if found and found.sure else ''} {q}" + (f" -> {found.pieces[-1].text[:60]}" if found else ""))
    if args.answer:
        answers(a, args)


def answers(a, args):
    first, _, last = args.only.partition(":")
    asked = [(q, says) for q, _, says in ASKED] + [(q, r"\b(?:no|not|nothing|n't)\b") for q in UNKNOWN] + [(q, "") for q in OTHER]
    a.web = None
    a.choosing.prepare()
    right = 0
    asked = asked[int(first or 0):int(last) if last else None]
    for q, says in asked:
        started = time.time()
        done = a.commands.handle(q)
        chose = time.time() - started
        if done is not None:
            reply, sources = getattr(done, "said", None) or (isinstance(done, FileFound) and done.text) or "", f"[{a.toolbox.called}]"
        else:
            found = a._collected(q)
            topics = a.memory.select_topics(q)
            reply = "".join(strip_context_echo([ollama_chat(args.answer, a.messages_for(q, topics, found=found), most=220)])).strip()
            sources = a._sources(found, topics, reply)
        ok = bool(re.search(says, reply, re.I))
        right += ok
        print(f"\n{'ok  ' if ok else 'MISS'} {q}   ({a.toolbox.called}, choosing {chose:.0f}s, all {time.time() - started:.0f}s)\n   {reply}\n   {sources.replace(chr(10), chr(10) + '   ')}", flush=True)
    print(f"\n{right} of {len(asked)} right")


if __name__ == "__main__":
    main()
