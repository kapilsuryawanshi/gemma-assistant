"""Scores how well a model notices that you're turning its thinking on or off, with real calls to Ollama, and
shows answers with and without thinking. Not part of the test run.

    python tests/eval_thinking.py                       the default model
    python tests/eval_thinking.py gemma4:e2b other:tag  compare models
"""

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_personality import assistant, make  # noqa: E402  (also replaces the microphone and voice)

# was it on, what's said, and is it on afterwards
CASES = [
    (False, "Always think before you answer me", True),
    (False, "From now on I want you to do some thinking before you reply", True),
    (False, "Could you start thinking longer before every answer?", True),
    (True, "Stop thinking so long before you answer", False),
    (True, "You can switch that thinking thing off, it's too slow", False),
    (True, "No more thinking please, just answer", False),
    (False, "I want to stop thinking about work every evening", False),
    (True, "How do I stop overthinking and start reasoning clearly?", True),
]
QUESTIONS = ["Think carefully: a bat and a ball cost 1.10 together, and the bat costs 1 more than the ball. What does the ball cost?"]


def main(model):
    good = 0
    for was, said, wanted in CASES:
        with tempfile.TemporaryDirectory() as folder:
            home = assistant.Home(Path(folder) / "Assistant", Path(folder))
            switch = assistant.Thinking(was, lambda on: None, lambda: True)
            box = assistant.Toolbox(lambda messages, schemas: assistant.ollama_tools(model, messages, schemas))
            box.register(switch)
            box.register(assistant.Behaviour(home))
            started = time.time()
            reply = box.command(said) or box.use_tools(said)
        ok = switch.on == wanted
        good += ok
        print(f"{'ok  ' if ok else 'MISS'} {time.time() - started:5.1f}s  {said} -> {switch.on}: {reply}", flush=True)
    print(f"--- {good} of {len(CASES)}", flush=True)
    with tempfile.TemporaryDirectory() as folder:
        a = make(folder, model, None)
        for question in QUESTIONS:
            for think in (False, True):
                started = time.time()
                reply = a.speak_reply(a.messages_for(question, []), think=think)
                print(f"{time.time() - started:5.1f}s  thinking {'on ' if think else 'off'}  {question}\n        -> {reply}", flush=True)


if __name__ == "__main__":
    for m in sys.argv[1:] or ["gemma4:e2b"]:
        print(f"=== {m}")
        main(m)
