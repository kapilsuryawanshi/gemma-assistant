"""The one folder that the assistant may work in, and everything it can do there.

Whatever the model asks for ends up in one of the methods of WorkFolder, and there's none that deletes or
overwrites anything. They only take places inside the folder: '..', another drive, and links that lead out of
it are refused. The words you use for it are in filing.py.

Nothing in here needs a window, the model or assistant.py.
"""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

import filetext

MOST_ENTRIES = 5000           # files and folders looked at; a larger folder is only partly seen
LONGEST_TEXT = 1_000_000      # characters read from one file
LARGEST_SEARCHED = 40_000_000  # bytes; larger files are only found by their name
LONGEST_NAME = 120
TEXT = (".txt", ".md", ".csv", ".tsv", ".log", ".json", ".xml", ".html", ".htm", ".ini", ".yaml", ".yml", ".eml", ".py", ".js", ".ts",
        ".java", ".cs", ".sql", ".css", ".toml", ".rst", ".tex", ".srt", ".puml", ".mmd", ".drawio")
WRITABLE = (".md", ".txt", ".csv", ".json", ".xml", ".html", ".yaml", ".yml", ".puml", ".mmd", ".sql", ".ini", ".toml", ".log")
SKIPPED = {"node_modules", "__pycache__", "$recycle.bin", "system volume information", "desktop.ini", "thumbs.db"}
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", re.I)  # names that Windows keeps for devices
_EXTENSION = re.compile(r"\.[a-z][a-z0-9]{0,7}$", re.I)
_ONLINE_ONLY = 0x400000 | 0x1000   # Windows: reading it would download it first (OneDrive)


class Refused(Exception):
    """It isn't done. The message is said to the user."""


@dataclass(frozen=True)
class Entry:
    place: str       # from the folder, with /: 'Finance/budget.xlsx'
    is_folder: bool
    changed: float = 0.0
    size: int = 0
    online_only: bool = False

    @property
    def name(self):
        return self.place.rpartition("/")[2]

    @property
    def folder(self):
        return self.place.rpartition("/")[0]

    @property
    def kind(self):
        return "" if self.is_folder else extension(self.name)

    @property
    def stem(self):
        return self.name[:len(self.name) - len(self.kind)]


def extension(name):
    """'.md', or "" when what's behind the last dot isn't one ('plan v1.2')."""
    m = _EXTENSION.search(name)
    return m[0].lower() if m and m.start() else ""


def clean_name(name):
    """What was asked for as a name that Windows takes, or "" if nothing is left."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", name or "").strip(" .-'")
    if len(name) > LONGEST_NAME:
        kind = extension(name)
        name = name[:LONGEST_NAME - len(kind)].rstrip(" .-") + kind
    return f"{name}_" if _RESERVED.match(name) and not extension(name) else "_" + name if _RESERVED.match(name) else name


def _real(path):
    return os.path.normcase(os.path.realpath(path))


def _within(path, folder):
    """Is this path in the folder, or the folder itself? Both from _real."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def why_not(path, off_limits=()):
    """Why this folder can't be the one, or None if it can. off_limits: the assistant's own folders."""
    path = Path(path)
    if not path.is_dir():
        return "I can't find that folder."
    real = _real(path)
    system = [os.environ.get(v) for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")] if os.name == "nt" else \
        ["/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/sbin", "/sys", "/usr"]
    if Path(real).parent == Path(real) or real == _real(Path.home()):
        return "That's too much for me to manage. Please pick a folder inside it."
    if any(_within(real, _real(s)) for s in system if s):
        return "That folder belongs to the system, so I'll stay out of it. Please pick another one."
    if any(_within(real, _real(o)) for o in off_limits):
        return "That's my own folder, so I'd better not work in there. Please pick another one."
    return None


class WorkFolder:
    def __init__(self, root, off_limits=()):
        self.root = Path(root)
        self.off_limits = [_real(o) for o in off_limits]

    # ---------------------------------------------------------------- where things are
    def path(self, place):
        """The path of a place in the folder. Everything goes through here, so nothing outside can be reached."""
        parts = [p for p in re.split(r"[\\/]+", place) if p]
        if any(p.strip() in (".", "..") or ":" in p or "\0" in p for p in parts):
            raise Refused("I can only work inside the folder you gave me.")
        path = self.root.joinpath(*parts)
        real = _real(path)
        if not _within(real, _real(self.root)):
            raise Refused("I can only work inside the folder you gave me.")
        if any(_within(real, o) for o in self.off_limits):
            raise Refused("That's where I keep my own files, so I'd better leave it alone.")
        return path

    def ready(self):
        if not self.root.is_dir():
            raise Refused(f"I can't find the folder {self.root.name} any more. Please pick it again in the tray menu, under Folder.")

    def entries(self):
        """Everything in the folder, by folder and then by name. Hidden files, links and the assistant's own files aren't in it."""
        self.ready()
        out, todo = [], [""]
        while todo and len(out) < MOST_ENTRIES:
            place = todo.pop(0)
            try:
                with os.scandir(self.root / place) as found:
                    here = sorted(found, key=lambda e: e.name.lower())
            except OSError:  # no access, or it's gone by now
                continue
            for e in here:
                try:
                    if e.name.startswith((".", "~$")) or e.name.lower() in SKIPPED or e.is_symlink():
                        continue
                    info, is_folder = e.stat(), e.is_dir()
                    marks = getattr(info, "st_file_attributes", 0)
                    if marks & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
                        continue
                    its = f"{place}/{e.name}" if place else e.name
                    if is_folder:
                        self.path(its)  # (a junction isn't a symlink, and may lead somewhere else)
                        todo.append(its)
                    elif not e.is_file():
                        continue
                except (OSError, Refused):
                    continue
                out.append(Entry(its, is_folder, info.st_mtime, info.st_size, bool(marks & _ONLINE_ONLY)))
        return out[:MOST_ENTRIES]

    # ---------------------------------------------------------------- reading
    def read(self, entry):
        """The text in a file (a filetext.FileText), or raises Refused."""
        path = self.path(entry.place)
        try:
            if filetext.is_document(path):
                return filetext.read(path)
            with open(path, "rb") as fh:
                raw = fh.read(LONGEST_TEXT * 4)
        except filetext.Unreadable as e:
            raise Refused(str(e)) from e
        text = _decoded(raw)[0]
        if text is None:
            raise Refused(f"I can read text, Word, PowerPoint and PDF files, and {entry.name} is none of those.")
        return filetext.FileText(text[:LONGEST_TEXT])

    # ---------------------------------------------------------------- changing. Nothing here deletes or overwrites
    def make_folder(self, place):
        """False if it was there already."""
        path = self.path(place)
        if path.is_dir():
            return False
        if path.exists():
            raise Refused(f"There's a file called {path.name}, so I can't make a folder with that name.")
        path.mkdir(parents=True)
        return True

    def create(self, place, text):
        path = self.path(place)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(path, "x", encoding="utf-8") as fh:  # x: fails if it's there
                fh.write(text.rstrip() + "\n" if text.strip() else "")
        except FileExistsError:
            raise Refused(f"There's already a {path.name}, and I don't overwrite files. Give me another name, or ask me to add to that one.") from None

    def add(self, place, text):
        """Puts text at the end of a text file. Returns the size it had."""
        path = self.path(place)
        if extension(path.name) not in TEXT:
            raise Refused(f"I can only add to text files, and {path.name} isn't one.")
        raw = path.read_bytes()
        old, encoding = _decoded(raw)
        if old is None:
            raise Refused(f"I can only add to text files, and {path.name} isn't one.")
        new = text.strip() + "\n"
        if old and not old.endswith("\n"):
            new = "\n" + new
        if "\r\n" in old:
            new = new.replace("\n", "\r\n")
        try:
            data = new.encode(encoding)
        except UnicodeEncodeError:
            raise Refused(f"{path.name} is in an old format that can't hold that text.") from None
        with open(path, "ab") as fh:
            fh.write(data)
        return len(raw), len(data)

    def take_back(self, place, size, added):
        """Takes off what add() put at the end, if nothing has come after it."""
        path = self.path(place)
        if path.stat().st_size != size + added:
            raise Refused(f"{path.name} has changed since then, so I left it alone.")
        os.truncate(path, size)

    def move(self, place, to):
        """Moves or renames a file or a folder."""
        path, new = self.path(place), self.path(to)
        if not path.exists():
            raise Refused(f"I can't find {path.name} any more.")
        if any(_within(o, _real(path)) for o in self.off_limits):
            raise Refused("My own files are in that folder, so I'd better leave it where it is.")
        if path.is_dir() and _within(_real(new.parent), _real(path)):
            raise Refused("I can't move a folder into itself.")
        if new.exists() and not os.path.samefile(path, new):  # (the same file: only capitals change)
            raise Refused(f"There's already a {new.name} there, and I don't overwrite files.")
        new.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.rename(path, new)  # on Windows this fails too if the name was taken a moment ago
        except FileExistsError:
            raise Refused(f"There's already a {new.name} there, and I don't overwrite files.") from None


def _decoded(raw):
    """(the text, its encoding), or (None, None) if it isn't text."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16-le" if raw[:1] == b"\xff" else "utf-16-be"
        return raw[2:].decode(encoding, errors="replace").replace("\0", ""), encoding
    if b"\0" in raw[:8192]:
        return None, None
    try:
        return raw.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError as e:
        if len(raw) >= LONGEST_TEXT * 4 and e.start >= len(raw) - 4:  # only cut off in the middle of a letter
            return raw.decode("utf-8-sig", errors="ignore"), "utf-8"
    return raw.decode("cp1252", errors="replace"), "cp1252"
