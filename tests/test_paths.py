"""The program finds what's next to the src folder, and the launchers find the program."""
import assistant
from paths import PROGRAM
from skillbook import BUILT_IN


def test_what_is_next_to_src():
    assert (PROGRAM / "src" / "assistant.py").is_file() and (PROGRAM / "template" / "soul.md").is_file()
    assert (BUILT_IN / "plan").is_dir()
    assert assistant.default_home(PROGRAM) == PROGRAM / "Assistant"


def test_the_launchers_start_a_file_that_is_there():
    assert "python src\\assistant.py " in (PROGRAM / "Start Assistant.bat").read_text(encoding="utf-8")
    assert " src/assistant.py " in (PROGRAM / "start_assistant.sh").read_text(encoding="utf-8")
