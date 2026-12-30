"""Are the three suggested prompts any good, and how long do they take? Asks the real model (Ollama has to run):

    python tests/eval_suggest.py [model] [words to pick chats by]

Prints them to read; there's no score, apart from how many were left after tidying."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import suggest  # noqa: E402

WROTE = ("write", "make it")  # these ask for a text (WRITING in assistant.py)

CHATS = [
    ("What's the difference between Kafka and SQS?", "Kafka is a distributed log: messages stay after they're read, so several "
     "consumers can replay them. SQS is a managed queue: a message is gone once it's processed. Kafka suits event streaming "
     "with high throughput. SQS suits simple work queues with little to run yourself.", ""),
    ("Write an email telling Tom that Thursday at 2 works", "Hi Tom,\n\nThursday at 2 pm works for me. See you then.\n\nBest,\nKapil", ""),
    ("What's on my task list?", "You have 3 open tasks: finish the architecture review (high, due Friday), book the dentist, and "
     "renew the car insurance (due January 4).", ""),
    ("How high is Mount Everest?", "Mount Everest is 8,849 metres high.", ""),
    ("Forget about the kitchen project", "I found 2 notes about the kitchen project. Shall I delete them?", ""),
    ("Let's plan goal 2", "Goal 2 is to get the AWS Solutions Architect certificate by June 30. I suggest 5 steps: pick a course, "
     "finish the networking part, finish storage and databases, take 2 practice exams, and book the exam. How many hours a week "
     "can you spend on it?", ""),
    ("make it shorter", "The migration moves billing to the new platform in 3 phases and ends in March. The main risk is the data "
     "cut-over in February.", "Summarize this document about the billing migration"),
]
model = sys.argv[1] if len(sys.argv) > 1 else "gemma4:e2b"
CHATS = [c for c in CHATS if len(sys.argv) < 3 or any(w.lower() in c[0].lower() for w in sys.argv[2:])]
suggest.suggestions(model, "Hi", "Hello")  # loads the model
kept, times = 0, []
for question, answer, earlier in CHATS:
    began = time.time()
    found = suggest.suggestions(model, question, answer, earlier, wrote=question.lower().startswith(WROTE))
    times.append(time.time() - began)
    kept += len(found)
    print(f"\n{question}\n  ({answer[:90]})\n" + "\n".join(f"    > {f}" for f in found) + f"\n  {times[-1]:.1f}s")
print(f"\n{kept} of {suggest.COUNT * len(CHATS)} shown, {sum(times) / len(times):.1f}s on average, {max(times):.1f}s at most")
