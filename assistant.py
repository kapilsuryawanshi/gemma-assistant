"""Starts the assistant, which is in the src folder. For shortcuts and habits from when it was here:

    python assistant.py --name Jarvis
"""

import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    src = Path(__file__).resolve().parent / "src"
    sys.path.insert(0, str(src))  # where it finds its other parts, as when you start it there
    runpy.run_path(str(src / "assistant.py"), run_name="__main__")
