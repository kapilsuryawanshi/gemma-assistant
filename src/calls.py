"""Are you in a call? It counts as one when another app is using the microphone, whichever app that is.

Windows notes for each app when it last started and stopped using the microphone (what you see in Settings,
Privacy, Microphone). An app that hasn't stopped is using it now. Only those notes are read: nothing is
recorded, and which call it is stays unknown. Outside Windows there are none, so there it's never a call.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import ctypes
import ntpath
import time

try:
    import winreg
except ImportError:
    winreg = None  # not on Windows

NOTES = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
AFTER_CALL = 60  # seconds the microphone must be free: switching headsets, or a next call, isn't the end
# The assistant itself, which has the microphone open while it listens to you. By name, because the same Python can
# have more than one path (a virtual environment, a link). A Python from the Store has a package's name.
OWN = ("python.exe", "pythonw.exe", "pythonsoftwarefoundation.python.")
NAMES = {"ms-teams": "Teams", "msteams": "Teams", "msedge": "Edge", "chrome": "Chrome", "cpthost": "Zoom"}


def _subkeys(key):
    for i in range(winreg.QueryInfoKey(key)[0]):
        try:
            yield winreg.EnumKey(key, i)
        except OSError:
            return  # one was removed meanwhile


def _value(key, name):
    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def noted():
    """The apps that Windows has noted as using the microphone, as (app, since when). app is the file name of a
    desktop program ('zoom.exe'), or the package name of an app from the Store ('msteams_8wekyb3d8bbwe')."""
    found = []

    def look(path, desktop):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                for name in _subkeys(key):
                    if name == "NonPackaged":
                        continue
                    try:
                        with winreg.OpenKey(key, name) as app:
                            if _value(app, "LastUsedTimeStop") == 0:
                                # a desktop program's key is its path, with # for each backslash
                                found.append(((name.split("#")[-1] if desktop else name).lower(),
                                              _value(app, "LastUsedTimeStart") or 0))
                    except OSError:
                        pass  # removed meanwhile
        except OSError:
            pass  # nothing has used the microphone yet
    look(NOTES, False)
    look(NOTES + r"\NonPackaged", True)
    return found


def programs():
    """The running programs that may be looked at, as (path, when it started), in the same time units as the notes."""
    from ctypes import wintypes
    k32, psapi = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("psapi", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    psapi.EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    ids, used = (wintypes.DWORD * 8192)(), wintypes.DWORD()
    if not psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used)):
        raise ctypes.WinError(ctypes.get_last_error())
    found = []
    for pid in ids[:used.value // ctypes.sizeof(wintypes.DWORD)]:
        process = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            continue  # one of Windows' own
        try:
            path, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
            started, *others = (wintypes.FILETIME() for _ in range(4))
            if (k32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
                    and k32.GetProcessTimes(process, ctypes.byref(started), *map(ctypes.byref, others))):
                found.append((path.value, started.dwHighDateTime << 32 | started.dwLowDateTime))
        finally:
            k32.CloseHandle(process)
    return found


def _is_from(app, path):
    """Does the program at this path belong to that app?"""
    path = path.lower()
    if ntpath.basename(path) == app:
        return True
    package, _, publisher = app.rpartition("_")  # its folder: MSTeams_25.1.2.3_x64__8wekyb3d8bbwe
    return bool(package) and any(folder.startswith(package + "_") and folder.endswith("_" + publisher)
                                 for folder in path.split("\\"))


def still_there(app, since, running):
    """Has the app been running since then? If it crashed, or the computer lost power, its note never got an
    end, and without this check the assistant would stay quiet for good."""
    return any(started <= since and _is_from(app, path) for path, started in running) if since else (
        any(_is_from(app, path) for path, _ in running))


def spoken_name(app):
    """'ms-teams.exe' and 'msteams_8wekyb3d8bbwe' -> 'Teams'"""
    name = app.removesuffix(".exe") if app.endswith(".exe") else app.rpartition("_")[0].split(".")[-1] or app
    return NAMES.get(name, name[:1].upper() + name[1:40])


class Calls:
    def __init__(self, not_calls=lambda: ()):
        """not_calls(): file or package names of apps that use the microphone without it being a call."""
        self.not_calls = not_calls
        self.app, self.seen = None, 0.0

    def _using_it(self):
        if winreg is None:
            return None
        apps = [(app, since) for app, since in noted() if not app.startswith(OWN)]
        if not apps:
            return None
        ignored = [str(n).lower() for n in self.not_calls()]
        apps = [(app, since) for app, since in apps if app not in ignored]
        try:
            running = programs()
        except OSError:
            return apps[0][0]  # it can't be checked, so the notes are taken at their word
        return next((app for app, since in apps if still_there(app, since, running)), None)

    def now(self):
        """The name of the app you're in a call with, or None. It's still a call for a minute after."""
        if app := self._using_it():
            self.app, self.seen = app, time.monotonic()
        elif self.app and time.monotonic() - self.seen >= AFTER_CALL:
            self.app = None
        return self.app and spoken_name(self.app)


if __name__ == "__main__":  # to see what it sees: python src/calls.py
    print("Using the microphone, according to Windows:", noted() if winreg else "(only works on Windows)")
    print("Counts as a call:", Calls().now())
