"""Does an answer in the quick bar stop when it's done, without a question to you tacked on? And does it still ask
when it can't go on without you? Asks the real model (Ollama has to run):

    python tests/eval_endings.py [--raw] [words to pick requests by]

--raw: what the model writes, before the code takes a tacked-on question away. Also prints the suggestions."""

import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_personality as base  # noqa: E402

import assistant  # noqa: E402
import suggest  # noqa: E402

APPRAISAL = ("I want to improve four of the skills for my annual appraisal and for that reason I need to prepare a presentation for each "
             "of the four skills. I will be mentioning the sources I used to learn the skills, the data structure that I created to test it "
             "and some learnings of mine. Help me prepare a standard template for the presentation.")
TEMPLATE = ("# Presentation Template for Appraisal Skills\n- **Title Slide:** the skill and your name.\n- **Introduction:** the goal behind this "
            "skill.\n- **Learning Sources:** books, courses, projects.\n- **Application/Testing:** the data structure you created.\n"
            "- **Learnings:** key takeaways and challenges.\n- **Conclusion:** how it helps your goals.\n\n"
            "Which four skills are you intending to focus on for these presentations?")
# the request, the exchange before it, and whether it has to ask something back
ASKS = [
    (APPRAISAL, (), False),
    ("Help me structure the data structure section.", (APPRAISAL, TEMPLATE), False),
    ("Create a slide layout for this presentation", (APPRAISAL, TEMPLATE), False),
    ("How do I prepare for an architecture review?", (), False),
    ("Give me three ideas for learning Kubernetes", (), False),
    ("Is that a good price?", (), True),
    ("How long will the drive take me?", (), True),
]


def main(raw, picked):
    good = total = 0
    with tempfile.TemporaryDirectory() as folder:
        a = base.make(folder, "gemma4:e2b", None)
        a.web, a.reminders.pending.return_value = None, []
        a.journal_block = lambda _: ""
        for asked, before, needed in ASKS:
            if picked and not any(w.lower() in asked.lower() for w in picked):
                continue
            began, req = time.time(), {"instruction": asked}
            history = [{"role": r, "content": c} for r, c in zip(("user", "assistant"), before)]
            messages = [{"role": "system", "content": a.text_system_prompt()}, *history, a.ask_message(req)]
            frags = assistant.stream_chat("gemma4:e2b", messages)
            text = "".join(frags if raw else a._to_the_point(frags, asked)).strip()
            asks = text.rstrip("*_ ").endswith("?") or len(text.split()) < 30 and bool(re.search("provide|specify|tell me|clarify", text, re.I))
            total, good = total + 1, good + (asks == needed)
            print(f"\n{'ok ' if asks == needed else 'BAD'} {asked[:80]}\n    {len(text.split())} words, ends: ...{text[-170:]!r} ({time.time() - began:.0f}s)")
            if not raw:
                for s in suggest.suggestions("gemma4:e2b", asked, text, before[0] if before else ""):
                    print("    >", s)
    print(f"\n{good} of {total} ended right")


if __name__ == "__main__":
    args = sys.argv[1:]
    main("--raw" in args, [x for x in args if x != "--raw"])
