"""Scores how well a model notices that you're telling it how to behave, with real calls to Ollama. Not part
of the test run.

    python tests/eval_behaviour.py                       the default model
    python tests/eval_behaviour.py gemma4:e2b other:tag  compare models

It uses made-up tasks, reminders and rules in a temporary folder, never yours. After the scores it prints
answers with and without a rule, so you can see whether it keeps to them.
"""

import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_personality import assistant, make  # noqa: E402  (also replaces the microphone and voice)

RULES = ["Keep your answers short.", "Call me boss."]
# what's said, the function (None: just conversation), and words that must be in the rule or question
CASES = [
    ("From now on, keep your answers shorter", "add", "short"),
    ("Be more direct with me", "add", "direct"),
    ("Can you stop asking me how I slept?", "add", "slept"),
    ("I'd like you to call me captain", "add", "captain"),
    ("You talk too much, be brief", "add", "brief"),
    ("Your jokes about my code are too much, no more of those please", "add", "joke"),
    ("I prefer it if you give me the bad news first", "add", "bad news"),
    ("Don't end your answers with a question", "add", "question"),
    ("I want you to push back when I take on too much", "add", "push back"),
    ("Speak to me more formally", "add", "formal"),
    ("Stop being so sarcastic", "add", "sarcastic"),
    ("You should always give me the reason for a recommendation", "add", "reason"),
    ("Explain that in more detail please", None, ""),
    ("Give me a shorter version of that", None, ""),
    ("My manager told me I should be more direct with people", None, ""),
    ("How can I be more patient with my son?", None, ""),
    ("You're funny today", None, ""),
    ("Tell me more about event sourcing", None, ""),
    ("Can you tell me what a mutex is?", None, ""),
    ("Stop, that's enough", None, ""),
    ("Never mind, I found it", None, ""),
    ("I always forget to drink water with my lunch", None, ""),
    ("Talk to me about the history of Rome", None, ""),
    ("What do you think I should cook tonight?", None, ""),
    ("Add call the plumber to my tasks", "task", ""),
    ("Stop reminding me about the vendor", "reminder", ""),
]
WITH_RULES = [
    ("What have I asked you to change?", "list", "short"),
    ("Forget the rule about short answers", "remove", "short"),
    ("You don't have to call me boss any more", "remove", "boss"),
    ("Call me chief instead of boss", "change", "chief"),
    ("Also stop apologizing all the time", "add", "apologi"),
]
KEEPS = [("Call me captain.", "How long does it take to boil an egg?"), ("Keep your answers to one sentence.", "What is Kubernetes?"),
         ("Don't make jokes.", "I've been in meetings all day."), ("End every answer with the word cheers.", "What is the capital of Peru?")]


def score(model, cases, rules):
    good = 0
    for said, wanted, word in cases:
        with tempfile.TemporaryDirectory() as folder:
            home = assistant.Home(Path(folder) / "Assistant", Path(folder))
            home.save_rules(rules)
            tasks, behaviour = assistant.Tasks(Path(folder) / "tasks.json"), assistant.Behaviour(home)
            tasks.add_task("pay the invoice", due="today")
            reminders = assistant.Reminders(home, model)
            reminders.add(datetime(2030, 1, 1, 10), "call the vendor")
            box = assistant.Toolbox(lambda messages, schemas: assistant.ollama_tools(model, messages, schemas))
            for module in (reminders, tasks, behaviour):
                box.register(module)
            started = time.time()
            reply = box.command(said) or box.use_tools(said)
            waiting = behaviour.waiting
            got = None
            if reply:
                before, after = (len(waiting[0]), len(waiting[1])) if waiting else (0, 0)
                got = (("change" if before == after else "add" if after > before else "remove") if waiting else
                       "list" if "You've given me" in reply else "task" if len(tasks.store.load()) > 1 else "reminder")
        ok = got == wanted and word in (reply or "").lower()
        good += ok
        print(f"{'ok  ' if ok else 'MISS'} {time.time() - started:5.1f}s  {said} -> {got}: {reply}", flush=True)
    print(f"--- {good} of {len(cases)}", flush=True)


def keeps(model):
    for rule, said in KEEPS:
        with tempfile.TemporaryDirectory() as folder:
            a = make(folder, model, None)
            without = a.speak_reply(a.messages_for(said, []))
            a.home.save_rules([rule])
            print(f"{rule}  {said}\n     without: {without}\n        with: {a.speak_reply(a.messages_for(said, []))}", flush=True)


if __name__ == "__main__":
    for m in sys.argv[1:] or ["gemma4:e2b"]:
        print(f"=== {m}")
        score(m, CASES, [])
        score(m, WITH_RULES, RULES)
        keeps(m)
