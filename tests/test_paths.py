"""The program finds what's next to the src folder, and both ways to start it work."""
import subprocess
import sys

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


def test_the_old_way_to_start_it(tmp_path):
    """assistant.py was next to the launchers before, so a shortcut may still point there."""
    program = tmp_path / "somewhere else"
    (program / "src").mkdir(parents=True)
    (program / "assistant.py").write_text((PROGRAM / "assistant.py").read_text(encoding="utf-8"), encoding="utf-8")
    (program / "src" / "other.py").write_text("NAME = 'the part'", encoding="utf-8")
    (program / "src" / "assistant.py").write_text(
        "import sys\nimport other\nif __name__ == '__main__':\n    print(other.NAME, sys.argv[1:])\n    raise SystemExit(3)", encoding="utf-8")
    done = subprocess.run([sys.executable, str(program / "assistant.py"), "--name", "Friday"], capture_output=True, text=True, cwd=tmp_path, timeout=60)
    assert done.stdout.strip() == "the part ['--name', 'Friday']" and done.returncode == 3, done.stderr
