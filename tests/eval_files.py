"""Scores how well a model answers questions about a long file in the quick bar, with real calls to Ollama. Not part of the
test run.

    python tests/eval_files.py                      the default model
    python tests/eval_files.py gemma4:e2b 8192      ... with this context window
    python tests/eval_files.py --choose             only: does a follow-up need another look at the file?

The file is a made-up proposal, too long for the window. What the questions ask about is spread over it.
"""

import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_personality import assistant, make  # noqa: E402  (also replaces the microphone and voice)

from longtext import needs_text  # noqa: E402
from models import DEFAULT_MODEL, set_context_size  # noqa: E402
from ollama_client import chars_per_token, context_room, ollama_json  # noqa: E402

SECTIONS = [
    ("Background", "Northwind runs its order handling on a mainframe from 1998. The support contract with the vendor ends on March 31, 2028."),
    ("Goals", "The new platform handles 1,200 orders a minute at peak. The board wants the first region live before the holiday season."),
    ("Architecture", "Orders are published as events on Kafka. Each service has its own PostgreSQL database. The web shop talks to one API gateway."),
    ("Data migration", "Eleven years of orders are moved, about 4.2 terabytes. How deleted customers are treated is still to be decided."),
    ("Security", "Staff sign in through Entra ID. A penetration test is planned, but no supplier has been chosen for it."),
    ("Availability", "The target is 99.9 percent. There is one database region; a second region is not part of this offer."),
    ("Team", "Ravi Menon leads the architecture and Mia Torres the migration. Mia is only available for two days a week until June."),
    ("Planning", "Phase one ends on September 18, 2027. Phase two starts right after it, without time in between for problems."),
    ("Costs", "| Item | Cost |\n| Build | 640,000 euros |\n| Licences per year | 85,000 euros |\n| Training | not included |"),
    ("Payment", "Northwind pays 30 percent at the start, 40 percent after phase one and 30 percent at the end. Invoices are due in 45 days."),
    ("Acceptance", "Northwind has 10 working days to test each delivery. Without an answer, the delivery counts as accepted."),
    ("Termination", "Either side can end the contract with 90 days of notice. The work done until then is paid."),
]
FILLER = ("The teams meet every week to go through the progress of this part. Decisions are written down and shared with everyone involved. "
          "Where the current way of working is good, it stays the way it is. Changes are introduced step by step, so that people can get "
          "used to them, and feedback is collected after each step. The documentation is kept up to date by the team that owns this part. ")
# the question, and what the answer must have (each of these)
QUESTIONS = [
    ("What are the payment terms?", [r"30", r"40", r"45 days"]),
    ("Who works on this, and how much time do they have for it?", [r"Ravi", r"Mia", r"two days|2 days"]),
    ("What are the biggest risks and gaps in this proposal?", [r"region", r"penetration|pen test", r"deleted customers|training|two days|2 days|accepted|holiday"]),
    ("How long is the parental leave in it?", [r"n't|not |no "]),
]
LAST = ("What are the payment terms?", "- 30 percent at the start\n- 40 percent after phase one\n- 30 percent at the end\n- Invoices are due in 45 days.")
FOLLOW_UPS = [("And who leads the migration?", True), ("What does it say about security?", True), ("Check if training is in the price", True),
              ("Are there penalties for being late?", True), ("Now list the open questions in the document", True),
              ("Summarize the whole thing in five points", True), ("How long is the notice period?", True),
              ("Make it shorter", False), ("Put that in an email to Anita", False), ("Translate this to German", False), ("Thanks", False),
              ("What is the capital of Australia?", False), ("How much is paid at the start?", False)]


def proposal(repeat):
    return "\n\n".join(f"# {i}. {name}\n{FILLER * (repeat // 2)}\n{said}\n{FILLER * (repeat - repeat // 2)}"
                       for i, (name, said) in enumerate(SECTIONS, 1))


def choose(model):
    good = 0
    for question, needs in FOLLOW_UPS:
        got = needs_text(lambda p, s: ollama_json(model, p, s), "Offer.docx", question, LAST)
        good += got == needs
        print(f"{'ok ' if got == needs else 'BAD'} {question} -> {'look again' if got else 'no need'}")
    print(f"{good} of {len(FOLLOW_UPS)} follow-ups")


def bar(folder, model):
    """The assistant with an empty quick bar."""
    a = make(folder, model, None)
    a.web = None
    a.ask_cancel, a.ask_history, a.ask_talk, a.told_room, a.screen_on, a.bar_reads = threading.Event(), [], None, None, False, False
    a.args.no_learn, a.args.ask_tokens, a.args.stt = True, 9999, "whisper"
    a.memory.select_topics.return_value = {}
    a.toolbox, a._think, a._suggest, a._screen_result = MagicMock(), lambda _: False, lambda *_: None, lambda *_: None
    return a


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    model, window = args[0] if args else DEFAULT_MODEL, int(args[1]) if len(args) > 1 else 8192
    set_context_size(model, window)
    if "--choose" in sys.argv:
        choose(model)
        return
    text, folder = proposal(4), tempfile.mkdtemp()
    ollama_json(model, "Say hi", {"type": "string"})   # loaded, so the size of the window is known
    only = next((a[2:] for a in sys.argv[1:] if re.fullmatch(r"--\d", a)), None)   # --2: just the second question
    for question, wanted in [QUESTIONS[int(only) - 1]] if only else QUESTIONS:
        app = bar(folder, model)
        shown, steps, face = [], [], app.presence.face
        face.bar_stream, face.bar_status, face.bar_error = shown.append, steps.append, shown.append
        started = time.time()
        app._answer_in_bar({"instruction": question, "context": text, "source": "Offer.docx"})
        answer = "".join(shown)
        ok = all(re.search(w, answer, re.I) for w in wanted) and any("Reading part" in s for s in steps)
        print(f"\n{'ok ' if ok else 'BAD'} {question} ({time.time() - started:.0f}s, {len(steps) - 1} parts, window {context_room(model)}, "
              f"{len(text) // 4} tokens, {chars_per_token.get(model, 0):.1f})\n{answer}")


if __name__ == "__main__":
    main()
