"""Does the model go on with the right earlier conversation, and only when that's asked? With real calls to
Ollama. Not part of the test run.

    python tests/eval_continue.py
"""

import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from document import Document  # noqa: E402
from home import Home  # noqa: E402
from ollama_client import ollama_tools  # noqa: E402
from talks import EarlierTalks, Talk, Talks  # noqa: E402
from toolbox import Toolbox  # noqa: E402

PAGES = {"2026-12-20 Trip to Portugal": ["Dates", "Lisbon", "Food"], "2026-12-22 Slow laptop": ["Memory", "Disk"],
         "2026-12-26 Warehouse import service": ["Data flow", "Error handling", "Demo"]}
CASES = [("Let's continue about the trip.", "Portugal"), ("Can we go back to where we left off with the laptop?", "laptop"),
         ("Pick up the conversation about the warehouse project again.", "Warehouse"), ("Let's carry on with our holiday plans.", "Portugal"),
         ("I want to go on with the import service.", "Warehouse"), ("Resume the previous conversation about my computer.", "laptop"),
         ("Continue.", None), ("Go on, tell me more about the garden.", None), ("I'm going back to work now.", None),
         ("Let's get back to the tomatoes.", None), ("When did they pick up the parcel?", None)]


def main():
    folder = Path(tempfile.mkdtemp())
    talks = Talks(Home(folder / "Assistant", folder), "gemma4:e2b", MagicMock(), "Jarvis")
    for name, heads in PAGES.items():
        (talks.home.pages / f"{name}.md").write_text(Document(name[11:], [(h, ["..."]) for h in heads]).markdown(), encoding="utf-8")
    box = Toolbox(lambda messages, tools: ollama_tools("gemma4:e2b", messages, tools))
    box.register(EarlierTalks(talks, None))
    good = 0
    for text, wanted in CASES:
        talks.talk, talks.closing = Talk(page=Document("Garden", [("Tomatoes", ["They need water."])]).markdown()), []
        said = box.use_tools(text)
        ok = (wanted in said) if wanted and said else said is None and wanted is None
        good += ok
        print("ok   " if ok else "WRONG", text, "->", said, flush=True)
    print(f"{good} of {len(CASES)} right")


if __name__ == "__main__":
    main()
