"""The folders that the assistant may work in, and everything it can do there.

Whatever the model asks for ends up in one of the methods of WorkFolders, and there's none that deletes or
overwrites anything. They only take places inside the folders: '..', another drive, and links that lead out of
it are refused. The words you use for it are in filing.py.

Nothing in here needs a window, the model or assistant.py.
"""

import errno
import hashlib
import os
import re
import stat
import time
from collections import deque
from dataclasses import dataclass
from itertools import count
from pathlib import Path

import filetext

MOST_ENTRIES = 200_000        # files and folders it knows; of more, the deepest ones are left out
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


@dataclass(frozen=True, slots=True)
class Entry:
    place: str       # from the folder, with /: 'Finance/budget.xlsx' (see WorkFolders)
    is_folder: bool
    changed: float = 0.0
    size: int = 0
    online_only: bool = False
    made: float = 0.0     # 0: not known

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


def within(path, folder):
    """Is this folder the other one, or somewhere in it?"""
    return _within(_real(path), _real(folder))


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


def labels(roots):
    """{how a folder is called: its path}. With one folder there's no need for a name in front, so it's "" then."""
    roots = [Path(r) for r in roots]
    if len(roots) == 1:
        return {"": roots[0]}
    out = {}
    for root in roots:
        name, above = root.name, root.parent
        while name.lower() in (n.lower() for n in out):  # two folders with the same name: 'Docs (Work)'
            name = f"{root.name} ({above.name})" if above.name and above != above.parent else name + " 2"
            above = above.parent
        out[name] = root
    return out


class WorkFolders:
    """Places start with the name of the folder when there are several: 'Work/Finance/budget.xlsx'."""

    def __init__(self, roots, off_limits=()):
        self.roots = labels(roots)
        self.off_limits = [_real(o) for o in off_limits]
        self.index = None    # a FileIndex, if there is one. Otherwise each question goes through the folders

    # ---------------------------------------------------------------- where things are
    def path(self, place):
        """The path of a place in the folders. Everything goes through here, so nothing outside can be reached."""
        parts = [p for p in re.split(r"[\\/]+", place) if p]
        if any(p.strip() in (".", "..") or ":" in p or "\0" in p for p in parts):
            raise Refused("I can only work inside the folders you gave me.")
        if "" in self.roots:
            root = self.roots[""]
        else:
            root = self.roots.get(parts[0]) if parts else None
            if root is None:
                raise Refused("I can only work inside the folders you gave me.")
            parts = parts[1:]
        path = root.joinpath(*parts)
        real = _real(path)
        if not _within(real, _real(root)):
            raise Refused("I can only work inside the folders you gave me.")
        if any(_within(real, o) for o in self.off_limits):
            raise Refused("That's where I keep my own files, so I'd better leave it alone.")
        return path

    def where(self, place):
        """The path of a place that's known to be in the folders, only to know it by."""
        label = self.root_of(place)
        return os.path.join(self.roots[label], place[len(label) + 1:] if label else place)

    @staticmethod
    def place(label, path):
        path = path.replace("\\", "/") if os.name == "nt" else path
        return f"{label}/{path}" if label and path else label or path

    def is_root(self, place):
        return place in self.roots

    def root_of(self, place):
        """The name of the folder that this is in."""
        return "" if "" in self.roots else place.partition("/")[0]

    def ready(self):
        if not any(r.is_dir() for r in self.roots.values()):
            names = " or ".join(r.name for r in self.roots.values())
            raise Refused(f"I can't find the folder {names} any more. Please add it again in the tray menu, under Folders I can manage.")

    def entries(self, wait=True):
        """Everything in the folders, at any depth. Hidden files, links and the assistant's own files aren't in it."""
        self.ready()
        return self.index.entries(wait) if self.index else self.scan()

    def all_names(self):
        return self.index.all_names() if self.index else "\n".join(e.place for e in self.scan()).lower()

    def _seen(self, e, place):
        """The Entry for something that os.scandir found, or None if it's left alone."""
        if e.name.startswith((".", "~$")) or e.name.lower() in SKIPPED or e.is_symlink():
            return None
        info, is_folder = e.stat(), e.is_dir()
        marks = getattr(info, "st_file_attributes", 0)
        if marks & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM) or not (is_folder or e.is_file()):
            return None
        if is_folder and (marks & stat.FILE_ATTRIBUTE_REPARSE_POINT or self.off_limits):
            self.path(place)  # (a junction isn't a symlink, and may lead somewhere else)
        # when it was made: only Windows and macOS know
        made = getattr(info, "st_birthtime", info.st_ctime if os.name == "nt" else 0.0)
        return Entry(place, is_folder, info.st_mtime, info.st_size, bool(marks & _ONLINE_ONLY), made)

    def entry(self, place):
        """The Entry of one place, or None if there's nothing (that it looks at) there now."""
        parts = place.split("/")
        if any(p.startswith((".", "~$")) or p.lower() in SKIPPED for p in parts):
            return None
        try:
            path = self.path(place)
            if self.is_root(place):
                return Entry(place, True) if path.is_dir() else None
            with os.scandir(path.parent) as found:
                return next((self._seen(e, place) for e in found if e.name == path.name), None)
        except (OSError, Refused):
            return None

    def scan(self, below=None, stop=lambda: False):
        """Goes through the folders, or through one place in them, the ones on top first."""
        out, todo = [], deque([below] if below else self.roots)
        if not below:
            out += [Entry(label, True) for label, root in self.roots.items() if label and root.is_dir()]
        for n in count(1):
            if not todo or len(out) >= MOST_ENTRIES or stop():
                break
            if n % 50 == 0:
                time.sleep(0)   # the voice comes first
            place = todo.popleft()
            try:
                with os.scandir(self.path(place) if place else self.roots[""]) as found:
                    here = sorted(found, key=lambda e: e.name.lower())
            except (OSError, Refused):  # no access, or it's gone by now
                continue
            for e in here:
                its = f"{place}/{e.name}" if place else e.name
                try:
                    entry = self._seen(e, its)
                except (OSError, Refused):
                    continue
                if entry:
                    out.append(entry)
                    if entry.is_folder:
                        todo.append(its)
        return out[:MOST_ENTRIES]

    def _changed(self, *places):
        for place in places if self.index else ():
            self.index.refresh(place)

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

    def fingerprint(self, place):
        """The same for files that are exactly the same inside."""
        path, out = self.path(place), hashlib.sha256()
        with open(path, "rb") as fh:
            while part := fh.read(1 << 20):
                out.update(part)
        return out.hexdigest()

    # ---------------------------------------------------------------- changing. Nothing here deletes or overwrites
    def make_folder(self, place):
        """False if it was there already."""
        path = self.path(place)
        if path.is_dir():
            return False
        if path.exists():
            raise Refused(f"There's a file called {path.name}, so I can't make a folder with that name.")
        path.mkdir(parents=True)
        self._top(place)
        return True

    def _top(self, place):
        """Tells the index about something new, and the folders that were made for it."""
        if self.index:
            known = self.index.found
            parts = place.split("/")
            new = next((n for n in range(1, len(parts)) if "/".join(parts[:n]) not in known), len(parts))
            self._changed("/".join(parts[:new]))

    def create(self, place, text):
        path = self.path(place)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(path, "x", encoding="utf-8") as fh:  # x: fails if it's there
                fh.write(text.rstrip() + "\n" if text.strip() else "")
        except FileExistsError:
            raise Refused(f"There's already a {path.name}, and I don't overwrite files. Give me another name, or ask me to add to that one.") from None
        self._top(place)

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
        self._changed(place)
        return len(raw), len(data)

    def take_back(self, place, size, added):
        """Takes off what add() put at the end, if nothing has come after it."""
        path = self.path(place)
        if path.stat().st_size != size + added:
            raise Refused(f"{path.name} has changed since then, so I left it alone.")
        os.truncate(path, size)
        self._changed(place)

    def move(self, place, to):
        """Moves or renames a file or a folder."""
        path, new = self.path(place), self.path(to)
        if self.is_root(place) or self.is_root(to):
            raise Refused("That's one of the folders you gave me, and I leave those where they are.")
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
        except OSError as e:
            if e.errno == errno.EXDEV or getattr(e, "winerror", 0) == 17:
                raise Refused("That's on another drive. I'd have to delete it here after copying, and I don't delete files.") from None
            raise
        self._changed(place)
        self._top(to)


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
