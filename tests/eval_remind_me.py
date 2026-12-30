"""Scores whether "remind me" is taken as what it is: a reminder for later, or a question to answer now. With real calls to
Ollama, and all features to choose from. Not part of the test run.

    python tests/eval_remind_me.py                    gemma4:e4b, on NEW
    python tests/eval_remind_me.py --seen             the requests it was adjusted to
    python tests/eval_remind_me.py --model gemma4:e2b

It uses made-up goals and files in a temporary folder, never your own.
"""

import argparse
import re
import sys
import time
from unittest.mock import MagicMock

from eval_choosing import build

from ollama_client import ollama_tools

LATER, NOW = "a reminder", "an answer"
# Adjusted to these. When one of NEW needs an adjustment, move it here and write another for NEW.
SEEN = [
    ("Remind me what we decided on Monday", NOW),
    ("Remind me who Tomas is", NOW),
    ("Can you remind me how the backup works?", NOW),
    ("Remind me what's on my list", NOW),
    ("Remind me about the vendor meeting next Friday at 9", LATER),
    ("Remind me to call mum", LATER),
    ("Remind me which meetings I have tomorrow", NOW),
    ("Remind me again, what's the difference between REST and GraphQL?", NOW),
    ("Remind me to find out why the build failed on Monday", LATER),
    ("Remind me before lunch to send the invoice", LATER),
    ("Remind me about the parcel at half past 4", LATER),
    ("Set a reminder for the dentist next Tuesday at 11", LATER),
    ("Remind me tomorrow what we decided about the budget", LATER),
    ("Remind me to ask what they decided on Monday", LATER),
    ("Remind me every day at 10 pm to take my vitamins", LATER),
]
NEW = [
    ("Remind me why we chose Postgres", NOW),
    ("Remind me when the project started", NOW),
    ("Hey, remind me of the name of that restaurant we talked about last week", NOW),
    ("Could you remind me where I said I'd put the contract?", NOW),
    ("Remind me what the plan for the migration was", NOW),
    ("Remind me which tasks are due this week", NOW),
    ("Remind me again, how does a load balancer work?", NOW),
    ("Remind me after dinner to send the invoice", LATER),
    ("Remind me on January 5 at 9 that the insurance ends", LATER),
    ("Remind me about the laundry at quarter past 5", LATER),
    ("Remind me to look into the failed backup on Tuesday", LATER),
    ("Remind me on Friday where I parked the car", LATER),
    ("Remind me to water the plants", LATER),
    ("Set a reminder for the garage next Monday at 10", LATER),
    ("Remind me each Friday at 4 to fill in my hours", LATER),
]
REMINDS = ("set_reminder", "change_reminder", "create_routine")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="gemma4:e4b")
    p.add_argument("--seen", action="store_true")
    args = p.parse_args()
    a, good, calls = build(), 0, []

    def ask(messages, tools):
        calls.extend(got := ollama_tools(args.model, messages, tools))
        return got
    a.toolbox.call_model, a.reminders.model = ask, args.model
    a.presence = MagicMock()
    a.steps.last_resort = lambda text: None   # not what this is about, and slow
    cases = SEEN if args.seen else NEW
    for text, right in cases:
        calls.clear()
        a.reminders.file.save([])
        a.toolbox.drop_questions()
        a.toolbox.called = None
        started = time.time()
        done = a.commands.handle(text)
        said = getattr(done, "said", done)
        reminds = bool(a.reminders.pending() or a.reminders.waiting) or a.toolbox.called in REMINDS
        ok = reminds if right == LATER else not reminds and not re.search("couldn't|catch when|any reminders", str(said))
        good += ok
        print(f"{'ok  ' if ok else 'MISS'} {time.time() - started:5.1f}s  {text}\n             {calls[:1] or 'no function'} -> {str(said)[:150]}", flush=True)
    print(f"{args.model}: {good} of {len(cases)} taken as they were meant")


if __name__ == "__main__":
    sys.exit(main())
