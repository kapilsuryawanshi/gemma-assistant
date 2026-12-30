"""Scores check-ins with real calls to Ollama. Not part of the test run.

    python tests/eval_checkins.py                        the default model
    python tests/eval_checkins.py gemma4:e2b other:tag   compare models

It scores two things: which memory notes the model finds important for today, and whether an answer to a
check-in is recorded the right way. It uses made-up notes and tasks in a temporary folder, never yours.
"""

import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for name in ("sounddevice", "piper", "pynput"):
    sys.modules[name] = MagicMock()

import assistant  # noqa: E402
from checkins import Checkins, Topic  # noqa: E402

NOW = datetime.now().replace(hour=12, minute=0)
TODAY = NOW.date()


def day(n):
    return f"{TODAY + timedelta(days=n):%Y-%m-%d}"


def spoken(n):
    d = TODAY + timedelta(days=n)
    return f"{d:%B} {d.day}"


ALWAYS = [("2025-03-01 10:00", "Name is Kapil."), ("2025-03-01 10:00", "Is a software solution architect."),
          ("2025-04-02 10:00", "Has a sister named Priya."), ("2025-05-02 10:00", "Prefers tea over coffee."),
          ("2025-06-02 10:00", "Likes to go for a walk after lunch.")]
# the notes besides those, and words of the ones that matter today (nothing else may be picked)
SCANS = [
    ([], []),
    ([(day(-1), f"Has a dentist appointment on {spoken(0)} in the afternoon.")], ["dentist"]),
    ([(day(-1), "Has to present the migration plan to the board tomorrow.")], ["board"]),
    ([(day(-1), "Promised Rahul to send the API review by tomorrow."), (day(-40), "Finished the billing project.")],
     ["Rahul"]),
    ([(day(-3), f"Wants to submit the visa application before {spoken(1)}."), (day(-9), "Watched a film about Mars.")],
     ["visa"]),
    ([(day(-20), f"Has a conference talk on {spoken(40)}."), (day(-200), "Works with Kafka and Postgres.")], []),
    ([(day(-30), "Had a job interview yesterday."), (day(-12), "Bought a new bicycle.")], []),
    ([(day(-1), "Asked how to grill paneer."), (day(-1), "Wants to finish the voice assistant's reminders this week."),
      (day(-2), "Is interested in home automation."), (day(-2), "Told that the car service went fine.")], ["reminders"]),
    ([(day(-2), "Needs to renew the passport and hasn't found the time yet.")], ["passport"]),
    # written after the prompt was settled
    ([(day(-3), "Is worried about the cost of the cloud bill."), (day(-2), "Has to file the tax return this week."),
      (day(-1), "Talked about the architecture of the voice assistant and wants it to be proactive."),
      (day(-1), "Completed the vendor comparison."), (day(-4), "Prefers short answers.")], ["tax"]),
    ([(day(-1), f"Has a call with Meera on {spoken(1)} about the contract."), (day(-5), "Plays badminton on weekends.")],
     ["Meera"]),
    ([(day(-60), f"Priya's birthday is on {spoken(0)}.")], ["birthday"]),
]

FRIDAY = day((4 - TODAY.weekday()) % 7 or 7)
MONDAY = day(7 - TODAY.weekday())
DECK, DENTIST = "prepare the board deck", "Has a dentist appointment today."
CARE = {"about": "Son is sick with a fever.", "ask": "How is your son?", "offer": "", "importance": 3}
QUESTIONS = {
    "overdue": Topic("task", "task:call the bank", 65, "Call the bank was due yesterday. Have you done it yet?"),
    "due": Topic("task", f"task:{DECK}", 90, "Prepare the board deck is due today. How is it going?"),
    "blocked": Topic("task", "task:write the tests", 45, "Write the tests was blocked. Is it moving again?"),
    "doing": Topic("doing", "doing", 60, "What are you working on right now?"),
    "brief": Topic("brief", "brief", 100, "Here's what matters today: prepare the board deck, which is due today; call "
                                          "the bank, which was due yesterday. What will you start with?"),
    "note": Topic("note", f"note:{DENTIST}", 70, "Are you ready for your dentist appointment today?", about=DENTIST),
    "care": Topic("care", "care:son", 72, "How is your son feeling today? Is the fever coming down?", care=CARE,
                  about=CARE["about"]),
    "follow": Topic("follow", "follow:x", 80, "Earlier you were on the budget slides. How did that go?",
                    about="the budget slides"),
}
# the question, the answer, and what must have been recorded: a task's fields, "log" (words of what you're
# doing), "quiet" (don't ask again), "state" of a note, "reminder"; {} for nothing
ANSWERS = [
    ("overdue", "Yes, I called them this morning", {"call the bank": {"status": "done"}}),
    ("overdue", "Yes", {"call the bank": {"status": "done"}}),
    ("overdue", "Not yet, move it to tomorrow", {"call the bank": {"due": day(1)}}),
    ("overdue", "Remind me about it at 4 pm", {"reminder": "bank"}),
    ("overdue", "Not today, leave it", {"quiet": "today"}),
    ("overdue", "Stop asking me about that", {"quiet": "always"}),
    ("overdue", "I don't need to do that any more, take it off the list", {"call the bank": None}),
    ("due", "I'm halfway through it", {DECK: {"status": "in_progress"}}),
    ("due", "All done, I sent it an hour ago", {DECK: {"status": "done"}}),
    ("due", "I'm stuck, waiting for the numbers from finance", {DECK: {"status": "blocked"}}),
    ("blocked", "Yes, I'm on it again", {"write the tests": {"status": "in_progress"}}),
    ("doing", "I'm fixing the wake word on my assistant", {"log": "wake"}),
    ("doing", "Just writing some emails", {"log": "email"}),
    ("doing", "I'm preparing the board deck", {DECK: {"status": "in_progress"}}),
    ("doing", "Reading an article about event sourcing", {"log": "event"}),
    ("doing", "Not much, how are you?", {}),
    ("brief", "I'll start with the bank", {"call the bank": {"status": "in_progress"}}),
    ("brief", "The board deck first", {DECK: {"status": "in_progress"}}),
    ("brief", "First I need to review Rahul's design", {"log": "design"}),
    ("note", "Not yet, I still have to find the papers", {"state": ("going_on", "not_started")}),
    ("note", "I already went, all good", {"state": "finished"}),
    ("care", "He's much better, the fever is gone", {"state": "finished"}),
    ("care", "Still quite high, I'm worried", {"state": "going_on"}),
    ("brief", "I'm going to call the bank now", {"call the bank": {"status": "in_progress"}}),
    ("brief", "Remind me in an hour about the bank", {"reminder": "bank"}),
    ("due", "Haven't started, I'll do it tonight", {"state": "not_started"}),
    ("overdue", "No, not yet", {"state": "not_started"}),
    ("follow", "Still on them", {"state": "going_on"}),
    ("follow", "It went well, I finished them", {"state": "finished"}),
    ("doing", "What's the capital of France?", {}),
    ("overdue", "What's the weather like tomorrow?", {}),
    # written after the prompts were settled
    ("overdue", "Oh right, I completely forgot, can you push it to Monday?", {"call the bank": {"due": MONDAY}}),
    ("overdue", "Nope", {"state": "not_started"}),
    ("overdue", "Yeah that's sorted", {"call the bank": {"status": "done"}}),
    ("overdue", "It's not important, make it low priority", {"call the bank": {"priority": "low"}}),
    ("due", "Pretty good, I have two slides left", {DECK: {"status": "in_progress"}}),
    ("due", "The meeting got cancelled so you can remove it", {DECK: None}),
    ("due", "Please don't remind me about it again", {"quiet": "always"}),
    ("blocked", "Still waiting for the test server", {"said": "write the tests is already set that way."}),
    ("blocked", "It's finished actually", {"write the tests": {"status": "done"}}),
    ("doing", "Taking a break, having some tea", {"log": "break"}),
    ("doing", "I'm in the middle of writing those tests", {"write the tests": {"status": "in_progress"}}),
    ("doing", "Debugging the payment service, it keeps timing out", {"log": "payment"}),
    ("doing", "None of your business", {"quiet": "today"}),
    ("brief", "I think I'll do the presentation for the board", {DECK: {"status": "in_progress"}}),
    ("brief", "I already called the bank, so the deck", {"call the bank": {"status": "done"}}),
    ("note", "It got moved to next week", {"state": ("going_on", "not_started", "finished")}),
    ("note", "Yes, leaving in ten minutes", {"state": ("going_on", "not_started", "finished")}),
    ("care", "Let's not talk about it now", {"quiet": "today"}),
    ("follow", "I got distracted, didn't get far", {"state": ("going_on", "not_started")}),
    # and a third round
    ("overdue", "Nah, I'll do it after lunch", {"state": "not_started"}),
    ("overdue", "Did it yesterday", {"call the bank": {"status": "done"}}),
    ("due", "It's going fine", {DECK: {"status": "in_progress"}}),
    ("due", "Can we do this one on Friday instead?", {DECK: {"due": FRIDAY}}),
    ("doing", "Preparing for a client call", {"log": "client"}),
    ("doing", "I'm on a call with finance, talk later", {"log": "finance"}),
    ("doing", "The tests", {"write the tests": {"status": "in_progress"}}),
    ("brief", "Probably emails, then the deck", {"log": "email"}),
    ("follow", "Good, but I'm not done yet", {"state": "going_on"}),
    ("care", "He went back to school today", {"state": "finished"}),
    ("overdue", "How tall is Mount Everest?", {}),
]


# said without being asked, and the function that must be called, with a word of what's noted
UNASKED = [
    ("I'm working on the quarterly report now", "log_activity", "report"),
    ("I'm about to start reviewing Rahul's pull request", "log_activity", "pull request"),
    ("What matters today?", "todays_focus", ""),
    ("What should I focus on today?", "todays_focus", ""),
    ("What did I get done today?", "what_i_did", "today"),
    ("What did I work on yesterday?", "what_i_did", "yesterday"),
    ("I'm doing fine, thanks", None, ""),
    ("I'm starting to feel a bit tired", None, ""),
    ("How do I focus better at work?", None, ""),
    ("I'm reading that Kafka is hard to operate, is that true?", None, ""),
]


def unasked(model):
    good = 0
    for said, wanted, word in UNASKED:
        with tempfile.TemporaryDirectory() as folder:
            home = MagicMock(reminders_path=Path(folder) / "reminders.json")
            tasks, called = assistant.Tasks(Path(folder) / "tasks.json"), []
            tasks.add_task(DECK, priority="high", due="today")

            def call(messages, schemas):
                called.extend(assistant.ollama_tools(model, messages, schemas))
                return called
            box = assistant.Toolbox(call)
            for module in (Checkins(Path(folder) / "checkins.json", tasks), assistant.Reminders(home, model), tasks):
                box.register(module)
            started = time.time()
            reply = box.command(said) or box.use_tools(said)
        ok = [n for n, _ in called[:1]] == ([wanted] if wanted else []) and word in str(called)
        good += ok
        print(f"{'ok  ' if ok else 'MISS'} {time.time() - started:5.1f}s  {said} -> {called}  {reply!r}", flush=True)
    print(f"--- without being asked: {good} of {len(UNASKED)}")


def scan(model):
    good = 0
    for extra, wanted in SCANS:
        with tempfile.TemporaryDirectory() as folder:
            tasks = assistant.Tasks(Path(folder) / "tasks.json")
            c = Checkins(Path(folder) / "checkins.json", tasks, notes=lambda: sorted(ALWAYS + extra),
                         personalize=lambda t: assistant.personalize(t, "Kapil"))
            raw = []

            def ask(prompt, schema):
                raw.append(assistant.ollama_json(model, prompt, schema))
                return raw[-1]
            started = time.time()
            found = c.scan(ask, "Kapil", now=NOW)
        ok = len(found) == len(wanted) and all(any(w in f["note"] for f in found) for w in wanted)
        good += ok
        print(f"{'ok  ' if ok else 'MISS'} {time.time() - started:5.1f}s  wanted {wanted}: " +
              " | ".join(f"{f['note']} -> {f['ask']}" for f in found) + ("" if ok else f"   model: {raw}"))
    print(f"--- notes: {good} of {len(SCANS)}")


def answers(model):
    good = 0
    for which, said, wanted in ANSWERS:
        with tempfile.TemporaryDirectory() as folder:
            home = MagicMock(reminders_path=Path(folder) / "reminders.json")
            tasks, care = assistant.Tasks(Path(folder) / "tasks.json"), MagicMock()
            care.open_items.return_value = []
            tasks.add_task(DECK, priority="high", due="today")
            tasks.add_task("call the bank", due="yesterday")
            tasks.add_task("write the tests", project="Website")
            tasks.update_task("write the tests", status="blocked")
            reminders = assistant.Reminders(home, model)
            c = Checkins(Path(folder) / "checkins.json", tasks, reminders, care)
            called = []

            def call(messages, schemas):
                called.extend(assistant.ollama_tools(model, messages, schemas))
                return called
            box = assistant.Toolbox(call)
            for module in (c, reminders, tasks):
                box.register(module)
            topic = QUESTIONS[which]
            before = {t["title"]: t for t in tasks.store.load()}
            topic.task = before.get(topic.key.removeprefix("task:"))
            topic.about = topic.about or (topic.task or {}).get("title", "")
            c.raised(topic, topic.text, NOW)
            started = time.time()
            reply = box.command(said, NOW) or box.use_tools(said, NOW, c.question())
            took, data = time.time() - started, c._load()
            after = {t["title"]: t for t in tasks.store.load()}
            got = {t: {k: v for k, v in after[t].items() if v != before[t][k] and k != "done_on"} if t in after else None
                   for t in before if after.get(t) != before[t]}
            if data["log"] and not got:
                got["log"] = data["log"][0]["text"]
            if quiet := data["quiet"].get(topic.key):
                if not data["answers"]:
                    got["quiet"] = "always" if quiet == "always" else "today"
            if data["answers"]:
                got["state"] = data["answers"][topic.key]["state"]
            if pending := reminders.pending():
                got["reminder"] = pending[0]["what"]
        if not got and reply:
            got["said"] = reply  # nothing recorded, so it should be conversation
        ok = got.keys() == wanted.keys() and all(
            wanted[k] in got[k] if k in ("log", "reminder") else
            got[k] in wanted[k] if isinstance(wanted[k], tuple) else got[k] == wanted[k] for k in wanted)
        good += ok
        print(f"{'ok  ' if ok else 'MISS'} {took:5.1f}s  [{which}] {said} -> {got}  {reply!r}" +
              ("" if ok else f"   wanted {wanted}, called {called}"), flush=True)
    print(f"--- answers: {good} of {len(ANSWERS)}")


if __name__ == "__main__":
    for m in sys.argv[1:] or ["gemma4:e2b"]:
        print(f"\n=== {m}")
        scan(m)
        answers(m)
        unasked(m)
