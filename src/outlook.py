"""Reads the calendar of classic Outlook on this computer. It only reads, and nothing leaves the computer.

It asks the Outlook that's already open, through the automation that Windows has for it (COM, with the pywin32
package). It never starts Outlook, and has no code that writes to it. To see what it gets:

    python src/outlook.py

Two choices that matter:

    Another process  Outlook can keep a caller waiting, for instance while it shows a dialog. So read() starts this
                     file as a small program of its own, which it can stop after a while. The assistant never hangs.
    Which fields     Outlook may ask you for permission when a program reads who organizes a meeting, who's invited or
                     what the invitation says. None of those are read, so there is no such question. (Microsoft's list:
                     learn.microsoft.com/office/vba/outlook/how-to/security/protected-properties-and-methods)

The new Outlook has no such automation, so this can't read it. (outlook_mail.py does the same for your emails.)
"""

import ctypes
import json
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path

SECONDS = 25           # longest that a reading may take
MOST_ITEMS = 1000      # looked at in one calendar
CALENDAR = 9           # olFolderCalendar
APPOINTMENTS = 1       # olAppointmentItem: what a calendar folder holds
PUBLIC_FOLDERS = 2     # olExchangePublicFolder

WHY = {  # what's said when it doesn't work
    "windows": "I can only read the calendar of Outlook on Windows.",
    "pywin32": "To read your calendar I need the pywin32 package. Run pip install pywin32, then start me again.",
    "closed": "Outlook isn't open, so I can't read your calendar. Please open Outlook and ask me again.",
    "missing": "I can't find classic Outlook on this computer. The new Outlook doesn't let other programs read the calendar.",
    "blocked": "Windows doesn't let me talk to Outlook. That happens when one of us runs as administrator and the other doesn't, "
               "or when your company doesn't allow it.",
    "denied": "Outlook refused to let me read your calendar. Your company may not allow it.",
    "busy": "Outlook is busy or shows a question, so I can't read your calendar right now. Please look at Outlook, then ask me again.",
    "failed": "Something went wrong while I read your Outlook calendar. The details are in my window."}


class OutlookError(Exception):
    """why: a key of WHY. str() is what to say, detail is for the console."""
    def __init__(self, why, detail=""):
        self.why = why if why in WHY else "failed"
        self.detail = detail
        super().__init__(WHY[self.why])


# ================================================================ for the assistant

def read(first, last, also=(), names=False, seconds=SECONDS):
    """What's in the calendar from day first up to and including day last.
    also: other calendars to read, [{"name", "store", "id"}], as listed in 'calendars' before.
    names: look for the other calendars there are, which can take a while with an archive on the server.
    Returns {"events": [...], "calendars": [the other ones there are], "gone": [names of 'also' that aren't there]}."""
    if sys.platform != "win32":
        raise OutlookError("windows")
    try:
        done = run_apart(__file__, {"first": first.isoformat(), "last": last.isoformat(), "also": list(also), "names": names}, seconds)
    except subprocess.TimeoutExpired:
        raise OutlookError("busy", f"no answer in {seconds} seconds") from None
    except OSError as e:
        raise OutlookError("failed", str(e)) from e
    return _result(done.stdout, done.stderr)


def run_apart(script, request, seconds):
    """Runs one of the files that talk to Outlook as a small program of its own, which gets the request as JSON."""
    return subprocess.run([sys.executable, str(Path(script).resolve()), "--answer"], input=json.dumps(request).encode(),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=seconds,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _result(out, err=b""):
    try:
        answer = json.loads(out)
        if "error" not in answer:
            return {"events": answer["events"], "calendars": answer["calendars"], "gone": answer["gone"]}
    except (ValueError, KeyError, TypeError):
        raise OutlookError("failed", (err or out).decode("utf-8", "replace").strip()[-500:]) from None
    raise OutlookError(answer["error"], answer.get("detail", ""))


# ================================================================ in the process of its own

_CODES = {  # the errors of COM that say what's wrong
    0x800401F3: "missing", 0x80040154: "missing",                       # no such class: Outlook isn't there
    0x80080005: "blocked", 0x80070005: "blocked", 0x800702E4: "blocked",  # doesn't start for us, access denied, needs elevation
    0x80004004: "denied",                                               # you, or a policy, said no
    0x80010001: "busy", 0x8001010A: "busy"}                             # call rejected, try again later


def _why(error):
    """What a COM error means: a key of WHY."""
    codes = [getattr(error, "hresult", None)]
    if info := getattr(error, "excepinfo", None):
        codes.append(info[5])  # what Outlook itself said
    for code in reversed(codes):
        if isinstance(code, int) and (code & 0xFFFFFFFF) in _CODES:
            return _CODES[code & 0xFFFFFFFF]
    return "failed"


def _connect():
    """The Outlook that's open. Raises OutlookError('closed') rather than starting it."""
    try:
        import pythoncom
        import pywintypes
        import win32gui
        from win32com.client import dynamic
    except ImportError as e:
        raise OutlookError("pywin32", str(e)) from e
    pythoncom.CoInitialize()
    outlook = pywintypes.IID("Outlook.Application")  # fails when classic Outlook isn't there
    # Outlook only lists itself as running some time after it started. Its window is there right away.
    if not win32gui.FindWindow("rctrl_renwnd32", None):
        try:
            pythoncom.GetActiveObject(outlook)
        except pythoncom.com_error:
            raise OutlookError("closed") from None
    return dynamic.Dispatch("Outlook.Application")  # there's only ever one, so this is the one that's open


def windows_day(day):
    """Midnight at the start of a day, written the way Windows is set to write it: the only way Outlook reads it."""
    class SystemTime(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ushort) for n in ("year", "month", "weekday", "day", "hour", "minute", "second", "ms")]
    at, out, k = SystemTime(day.year, day.month, 0, day.day, 0, 0, 0, 0), ctypes.create_unicode_buffer(100), ctypes.windll.kernel32
    user = 0x400  # LOCALE_USER_DEFAULT
    k.GetDateFormatW(user, 1, ctypes.byref(at), None, out, 100)  # 1: the short date
    text = out.value
    k.GetTimeFormatW(user, 2, ctypes.byref(at), None, out, 100)  # 2: without seconds, or nothing is found
    return f"{text} {out.value}"


def _plain(when):
    """Outlook gives the time on your clock. pywin32 labels it as UTC, which it isn't."""
    return datetime(when.year, when.month, when.day, when.hour, when.minute)


def read_folder(folder, first, last, name="", written=windows_day):
    """The appointments in one calendar, each occurrence of a repeating one by itself."""
    items = folder.Items
    items.Sort("[Start]")            # first this, or repeating ones are left out
    items.IncludeRecurrences = True
    opens, end = datetime.combine(first, dtime.min), datetime.combine(last + timedelta(days=1), dtime.min)
    found = items.Restrict(f"[Start] < '{written(end)}' AND [End] > '{written(opens)}'")
    out, broken, item = [], None, found.GetFirst()
    for _ in range(MOST_ITEMS):      # (with repeating ones in it, a list has no length)
        if item is None:
            break
        try:
            start, stop = _plain(item.Start), _plain(item.End)
            if start < end and (stop > opens or start >= opens):
                out.append({"start": f"{start:%Y-%m-%d %H:%M}", "end": f"{stop:%Y-%m-%d %H:%M}",
                            "title": str(item.Subject or ""), "place": str(item.Location or ""), "all_day": bool(item.AllDayEvent),
                            "busy": int(item.BusyStatus), "meeting": int(item.MeetingStatus),
                            "answer": int(item.ResponseStatus), "calendar": name})
        except Exception as e:
            if _why(e) != "failed":
                raise
            broken = e  # one broken item doesn't hide the others
        item = found.GetNext()
    if broken and not out:
        raise broken  # not one could be read: that isn't an empty calendar
    return out


def other_calendars(session, main):
    """The calendars besides your main one: [{"name", "store", "id"}]. A calendar that's just called "Calendar"
    goes by the name of the mailbox or data file it's in, as in Outlook's own list."""
    out = []

    def add(folder, store, plain):
        if folder.EntryID != main.EntryID:
            name = str(folder.Name)
            out.append({"name": str(store.DisplayName) if name == plain else name, "store": store.StoreID, "id": folder.EntryID})
        for sub in folder.Folders:
            add(sub, store, plain)
    for store in session.Stores:
        try:
            if store.ExchangeStoreType == PUBLIC_FOLDERS:
                continue
            for folder in store.GetRootFolder().Folders:
                if folder.DefaultItemType == APPOINTMENTS:
                    add(folder, store, str(main.Name))
        except Exception:
            continue  # a mailbox that's offline, for instance
    return out


def answer(request, outlook=None, written=windows_day):
    """Does one reading. Returns what goes back to the assistant."""
    first, last = date.fromisoformat(request["first"]), date.fromisoformat(request["last"])
    session = (outlook or _connect()).GetNamespace("MAPI")
    main = session.GetDefaultFolder(CALENDAR)
    events, gone = read_folder(main, first, last, written=written), []
    for other in request["also"]:
        try:
            folder = session.GetFolderFromID(other["id"], other["store"])
            events += read_folder(folder, first, last, other["name"], written)
        except Exception as e:
            if _why(e) == "busy":
                raise
            gone.append(other["name"])
    return {"events": events, "calendars": other_calendars(session, main) if request.get("names") else [], "gone": gone}


def _try(request):
    """answer(), but again when Outlook was just busy, and with what's wrong instead of an exception."""
    for wait in (0.5, 1, 2, 4, None):
        try:
            return answer(request)
        except OutlookError as e:
            return {"error": e.why, "detail": e.detail}
        except Exception as e:
            if wait is None or _why(e) != "busy":
                return {"error": _why(e), "detail": f"{type(e).__name__}: {e}"}
            time.sleep(wait)


def main():
    if sys.argv[1:] == ["--answer"]:
        sys.stdout.write(json.dumps(_try(json.loads(sys.stdin.buffer.read()))))
        return
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a title with an emoji
    today = date.today()
    try:
        got = read(today, today + timedelta(days=6), names=True, seconds=120)
    except OutlookError as e:
        print(e)
        if e.detail:
            print(f"Details: {e.detail}")
        sys.exit(1)
    print(f"It works. Your main calendar has {len(got['events'])} entries in the next 7 days:")
    for e in sorted(got["events"], key=lambda e: e["start"]):
        print(f"  {e['start']} to {e['end'][11:]}  {e['title']}")
    print("Your other calendars: " + (", ".join(c["name"] for c in got["calendars"]) or "none"))


if __name__ == "__main__":
    main()
