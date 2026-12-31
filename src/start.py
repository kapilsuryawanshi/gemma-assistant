"""Starts the assistant without a window, for "Start Assistant.bat". What it reports goes to the logs folder
(daylog.py). When it can't start, or stops because of an error, a message says why: nobody would see it otherwise.

To see everything in a terminal instead, run src/assistant.py.
"""

import os
import sys
import traceback

import daylog
from single import ALREADY_RUNNING


def show(text):
    if os.name == "nt":
        import ctypes
        error_icon, in_front = 0x10, 0x10000
        ctypes.windll.user32.MessageBoxW(None, text, "Assistant", error_icon | in_front)


def run(tell=show):
    """Runs it until you quit. Returns the exit code."""
    log = daylog.start()
    try:
        import assistant  # only now, so that a missing package is reported too
        assistant.main()
        return 0
    except SystemExit as stop:
        code = 0 if stop.code is None else stop.code
        if code in (0, ALREADY_RUNNING):
            return code
        if not isinstance(code, int):
            print(code)
            code = 1
        why = "\n".join(log.recent)
    except BaseException as e:
        traceback.print_exc()
        code, why = 1, f"{type(e).__name__}: {e}"
    tell(f"The assistant has stopped.\n\n{why.strip()}\n\nThe details are in {log.path or log.folder}")
    return code


if __name__ == "__main__":
    result = run()
    if result not in (0, ALREADY_RUNNING):
        os._exit(result)  # parts that still run, such as the tray icon, would keep it alive where nobody sees it
    sys.exit(result)
