"""Asks about a made-up yesterday, with real calls to Ollama. Not part of the test run.

    python tests/eval_activity.py          the log, the answers and a greeting (about 3 minutes without a graphics card)

Two conversations are kept the way the assistant would. The next day, it's asked what they were about.
"""

import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from eval_document import MODEL, TRIP, assistant_with
import ollama_client

LAPTOP = [t for t in TRIP if re.search(r"laptop|memory|disk|sticks", t[0])]
WORK = [
    ("I have to give the import service demo on Friday at 10. What should be in it?",
     "Show one good file, one file with errors, and the alert it sends. Keep it to 15 minutes, with 5 for questions."),
    ("Good. We decided to use Kafka instead of files, so change that.", "Then show a message arriving, a broken message going to the dead letter topic, and the alert."),
    ("Lena still has to give me the test data.", "Ask her by Wednesday, so there's a day left to try it out."),
]
QUESTIONS = [
    ("What did we talk about yesterday?", r"(laptop|memory).*(demo|import)|(demo|import).*(laptop|memory)"),
    ("What did we decide yesterday about the memory for my laptop?", r"32|two"),
    ("What was I working on lately?", r"demo|import"),
    ("What did I say about Lena yesterday?", r"test data"),
    ("What did we talk about on December 1st?", r"\b(?:no|not|nothing|don't)\b"),
]


def main():
    a = assistant_with("document", Path(tempfile.mkdtemp()))
    a.home.user_name = lambda: "Kapil"
    a.memory.notes_block.return_value, a.reminders = "", type("R", (), {"pending": lambda _: []})()
    yesterday = datetime.now() - timedelta(days=1)
    for hour, said in ((9, LAPTOP), (14, WORK)):
        a.convo.new()
        for you, it in said:
            a.convo.add(you, it)
        for t in a.convo.turns:
            t.update(date=f"{yesterday:%Y-%m-%d}", time=f"{yesterday:%a} {hour:02}:10")
        a.convo.talk.last -= 90000
        while a.convo.needs_compaction():
            a.convo.compact()
    a.convo.new()
    print("\n".join(a._day_notes(yesterday.date())), "\n", flush=True)
    system, good = a.system_prompt(), 0
    for question, right in QUESTIONS:
        answer = " ".join(ollama_client.ollama_chat(MODEL, [{"role": "system", "content": system}, a.turn_message(question, {})], temperature=0).split())
        ok = bool(re.search(right, answer, re.I | re.S))
        good += ok
        print(f"{'ok   ' if ok else 'WRONG'} {question}  ->  {answer}", flush=True)
    print(f"== {good} of {len(QUESTIONS)}\n")
    a.checkins, a.speaker, a.memory.care.pick.return_value = None, a.presence, None
    a._checkin_gap, a._add_own = lambda: 0, lambda *_: None
    a.memory.recent_topics = {}
    a.speak_reply = lambda messages, **_: print("greeting:", ollama_client.ollama_chat(MODEL, messages, temperature=0))
    a.proactive("morning", "")


if __name__ == "__main__":
    sys.exit(main())
