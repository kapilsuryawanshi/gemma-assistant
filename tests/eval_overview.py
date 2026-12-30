"""Does the overview open when you ask for it, and only then? With real calls to Ollama. Not part of the test run.

    python tests/eval_overview.py [gemma4:e4b]
"""

import sys
import time

from eval_choosing import build, by_words, call, name

ASKED = {"Show me an overview of everything": "overview", "Open the dashboard": "overview", "Put all the things you're tracking on the screen": "overview",
         "Open the jobs tab": "jobs", "Let me look at your memory": "memory", "Open the goals tab in the sidebar": "goals", "Show me what's in your soul file": "soul",
         "Bring up the panel with my reminders": "reminders"}
# These have a function of their own, or none
OTHERS = {"What are my reminders?": "Reminders", "Remind me at 5 to call Tom": "Reminders", "What's on my to-do list?": "Tasks", "Add buy milk to my tasks": "Tasks",
          "Which routines do I have?": "Routines", "Every weekday at 9, give me an overview of my tasks": "Routines", "What are my goals?": "Goals",
          "Give me an overview of my week": "Reviews", "What's on my calendar tomorrow?": "Meetings", "Give me an overview of event sourcing": None, "What's a good dashboard for sales?": None}


def main():
    model = sys.argv[1] if len(sys.argv) > 1 else "gemma4:e4b"
    a, good = build(), 0
    a.tasks.add_task(["Send the slides"])
    for text, wanted in {**ASKED, **OTHERS}.items():
        started, features = time.time(), by_words(a, text) | {name(m) for m, _ in a.choosing.fits(text)}
        a.show_tracked.show = lambda tab: opened.append(tab)
        opened = []
        feature, function = call(a, model, text, features) if features else (None, None)
        ok = feature == "ShowOverview" if text in ASKED else feature == wanted
        good += ok
        print(f"{'ok' if ok else 'WRONG':5} {text}: {function}  (from {', '.join(sorted(features)) or 'nothing'}; {time.time() - started:.0f} s)", flush=True)
    print(f"{good} of {len(ASKED) + len(OTHERS)}")


if __name__ == "__main__":
    main()
