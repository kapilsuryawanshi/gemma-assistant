"""What the model can use in its programs (steps.py) for the files in your folders.

The program works on a copy: the names and places of the files as they would be. What differs at the end is shown to you, and
after your yes it's done by workfolder.py, which can't delete or overwrite anything.
"""

import re
import time
from collections import Counter
from datetime import datetime

import filetext
from steps import Copy, Item, Wrong
from workfolder import TEXT, WRITABLE, Entry, Refused, extension

EXAMPLES = 10            # changes shown before it asks to go ahead
READ_CHARS = 200_000     # of one file, for a program that looks at the text
READ_SECONDS = 25        # for all files that one program reads
_BAD = re.compile(r'[<>:"\\|?*\x00-\x1f]+')
SORTS = {"PDFs": "pdf", "Word documents": "word", "Presentations": "presentation", "Spreadsheets": "spreadsheet", "Pictures": "picture", "Notes": "text", "Videos": "video",
         "Audio": "audio", "Archives": "archive", "Diagrams": "diagram", "Emails": "email", "Programs": "program"}


class FileKit:
    items = "files"
    offers = f"""files: a list of all files in the user's folders, at any depth. Each file has
  .name ('budget v2.xlsx'), .stem ('budget v2'), .ext ('.xlsx', in lower case), .kind (one of {', '.join(repr(s) for s in SORTS.values())}, 'other'),
  .folder ('Finance/2026'), .path ('Finance/2026/budget v2.xlsx'), .size (in bytes), .created and .modified (both datetime)
folders: a list of all folders, as texts like 'Finance/2026'
inside(file, folder): is it in this folder, or in a folder in there? .folder is only the folder it's right in.
find(words): a list of the files with these words in their name, in any spelling
text(file): what's written in a file, as one text ('' for pictures and such). Which files mention, contain or say something is in their text, not in their name.
subject(file): one or two words for what a file is about, going by its name, such as 'Travel'
same_content(file, other): are two files copies of each other? Copies often have other names. Slow, so compare .size first.
rename(file, new_name): gives a file another name
move(file, folder): puts a file in a folder, which is made if it isn't there
create_folder(folder): makes an empty folder
create_file(path, text): makes a new text file
add_text(file, text): adds text at the end of a text file
Files can't be deleted, overwritten, copied, opened, sent or printed: there's no function for that."""
    examples = [
        ("Which spreadsheets did I change yesterday?", "# All spreadsheets with a change on the day before today: say which.\nfound = [f for f in files if f.kind == 'spreadsheet' and f.modified.date() == date.today() - timedelta(days=1)]\n"
         "say('\\n'.join(f.path for f in found) or 'None.')"),
        ("Sort the emails into folders by year", "# All emails, each to a folder for its year in the folder where it is.\n# Example: Mail/offer.msg -> Mail/2025/offer.msg\nfor f in files:\n    if f.kind == 'email':\n        move(f, f\"{f.folder}/{f.modified:%Y}\")"),
        ("Put my initials KS at the end of the names of the contracts, unless they're there",
         "# All files with contract in their name that don't end with KS: add _KS before the extension.\n# Example: Legal/Contract Acme.docx -> Legal/Contract Acme_KS.docx\n"
         "for f in files:\n    if 'contract' in f.name.lower() and not f.stem.endswith('_KS'):\n        rename(f, f\"{f.stem}_KS{f.ext}\")"),
        ("How many of my notes are about the merger?", "# All texts that have merger in them: say how many.\nfound = [f for f in files if f.kind == 'text' and 'merger' in text(f).lower()]\n"
         "say(f\"{len(found)} notes are about the merger.\")"),
        ("Print the budget", "cannot(\"I can't print files.\")"),
    ]

    def __init__(self, filing):
        self.filing = self.owner = filing

    def about(self, text):
        return bool(self.filing.folder) and (self.filing.about(text) or self.filing.names_a_kind(text))

    def names_some(self, text):
        return bool(self.filing.folder) and self.filing.names_some(text)

    def wants(self, text):
        return bool(self.filing.folder) and (self.filing.wants_change(text) or self.filing.meant(text))

    @property
    def shown_at(self):
        return self.filing.at_hand[0]

    def _files(self):
        return [e for e in self.filing.folder.entries() if not e.is_folder and not e.name.startswith((".", "~$"))]

    def sight(self):
        """A few files of every kind and folder, so the model knows what names look like here."""
        seen, some, files = Counter(), [], self._files()
        for e in files:
            if seen[e.kind] < 2 and seen[e.folder] < 2 and len(some) < 10:
                seen.update((e.kind, e.folder))
                some.append(e)
        folders = [e.place for e in self.filing.folder.entries() if e.is_folder]
        folders.sort(key=lambda p: p.count("/"))
        return (f"There are {len(files)} files. Some of them:\n" + "\n".join(f"- {e.place} ({e.size:,} bytes, modified {datetime.fromtimestamp(e.changed):%Y-%m-%d})" for e in some)
                + (f"\nFolders: {', '.join(folders[:15])}{' ...' if len(folders) > 15 else ''}" if folders else ""))

    # ---------------------------------------------------------------- the copy
    def copy(self):
        filing, self.unread = self.filing, []
        there = filing.folder.entries()
        items, made, new, added = {}, [], [], []
        have = {e.place.lower(): e.place for e in there if e.is_folder}
        for e in self._files():
            stem = e.name[:len(e.name) - len(e.kind)] if e.kind else e.name
            kind = next((s for k, s in SORTS.items() if e.kind in filing.KINDS[k]), "text" if e.kind in TEXT else "other")
            items[e.place] = item = Item("file", name=e.name, stem=stem, ext=e.kind.lower(), kind=kind, folder=e.folder, path=e.place, size=e.size,
                                         created=datetime.fromtimestamp(e.made or e.changed), modified=datetime.fromtimestamp(e.changed))
            item._entry = e
        started = [None]

        def need(file):
            if isinstance(file, str) and file in items:
                return items[file]
            if not isinstance(file, Item) or file._sort != "file":
                raise Wrong("this needs one file from files, not a " + type(file).__name__)
            return file

        def put(file, folder, name):
            ext = extension(name)
            stem = name[:len(name) - len(ext)] if ext else name
            file._fields.update(folder=folder, name=name, stem=stem, ext=ext.lower(), path=f"{folder}/{name}" if folder else name)

        def rename(file, new_name):
            file, name = need(file), str(new_name)
            name = name.replace("\\", "/")
            folder, _, name = name.rpartition("/")
            if folder and folder.lower() != file._fields["folder"].lower():
                raise Wrong("a new name can't have a / in it, because that's for folders. Put _ between the parts of a name.")
            name, old = filing.named(file._entry, _tidy(name)), file._entry.name
            ext = len(extension(old))
            if ext and extension(old).lower() in (inner := name[:-ext]).lower() and extension(old).lower() not in old[:-ext].lower():  # 'plan.docx_v2.docx'
                name = re.sub(re.escape(extension(old)), "", inner, flags=re.I) + name[-ext:]
            if len(name) > len(old) and (name.endswith(old) and old.startswith(name[:-len(old)]) or  # what's added in front or behind is there already
                                         name.startswith(stem := old[:len(old) - ext]) and stem.endswith(name[len(stem):len(name) - ext])):
                return
            put(file, file._fields["folder"], name)

        def place(folder, near=""):
            folder = _BAD.sub("-", str(folder).replace("\\", "/")).strip("/ ")
            parts = [p.strip(" .") for p in folder.split("/") if p.strip(" .")]
            roots = list(filing.folder.roots)
            if roots != [""] and (not parts or parts[0].lower() not in (r.lower() for r in roots)):  # with several folders, places start with one of them
                parts.insert(0, filing.folder.root_of(near) if near else roots[0])
            out = ""
            for p in parts:  # as it's written already: 'finance' is Finance
                out = f"{out}/{p}" if out else p
                out = have.setdefault(out.lower(), out)
            return out

        def move(file, folder):
            file = need(file)
            if isinstance(folder, Item):
                raise Wrong("the second argument is a folder, as a text")
            folder = str(folder).replace("\\", "/").strip("/ ")
            while folder.rpartition("/")[2].lower() == file._fields["name"].lower():  # the whole place was given, with the name
                folder = folder.rpartition("/")[0]
            put(file, place(folder, file._entry.place), file._fields["name"])

        def create_folder(folder):
            known = {e.place for e in there if e.is_folder}
            if str(folder).rstrip("/ ").rpartition("/")[2] in {i._entry.name for i in items.values()}:  # the place of a file, which move() makes the folder for
                return
            if (to := place(folder)) not in known and to not in made:
                made.append(to)

        def create_file(path, text=""):
            folder, _, name = str(path).replace("\\", "/").rpartition("/")
            name = _tidy(name)
            name += "" if extension(name) in WRITABLE else ".md"
            folder = place(folder)
            to = f"{folder}/{name}" if folder else name
            if any(e.place.lower() == to.lower() for e in there) or any(p == to for p, _ in new):
                raise Wrong(f"there's a {to} already, and files aren't overwritten. Take another name, or use add_text.")
            new.append((to, str(text)))

        def add_text(file, text):
            file = need(file)
            if file._entry.kind not in TEXT:
                raise Wrong(f"text can only be added to a text file, and {file._fields['name']} isn't one")
            added.append((file, str(text)))

        def text(file):
            e = need(file)._entry
            started[0] = started[0] or time.time()
            if e.kind not in TEXT and e.kind not in filetext.KINDS or e.online_only:
                return ""
            if time.time() - started[0] > READ_SECONDS or filing.stopped():
                self.unread.append(e)
                return ""
            try:
                return filing.words_in(e)[:READ_CHARS]
            except (Refused, OSError):
                self.unread.append(e)
                return ""

        def find(words):
            wanted = " ".join(words) if isinstance(words, (list, tuple)) else str(words)
            return [items[e.place] for e in filing.with_words(wanted, [i._entry for i in items.values()])]

        def inside(file, folder):
            to, at = str(folder).replace("\\", "/").strip("/ ").lower(), need(file)._fields["folder"].lower()
            return not to or f"/{at}/".startswith(f"/{to}/") or "/" not in to and f"/{to}/" in f"/{at}/"

        def same_content(file, other):
            a, b = need(file)._entry, need(other)._entry
            return a.place == b.place or a.size == b.size and not (a.online_only or b.online_only) and filing.folder.fingerprint(a.place) == filing.folder.fingerprint(b.place)

        def subject(file):
            return filing.subject(need(file)._entry)

        def changes():
            return bool(made or new or added) or any(i._fields["path"] != p for p, i in items.items())
        seen = {e.place for e in filing._recent()}
        out = Copy({"files": list(items.values()), "folders": [e.place for e in there if e.is_folder], "rename": rename, "move": move, "create_folder": create_folder, "create_file": create_file,
                    "add_text": add_text, "text": text, "find": find, "inside": inside, "same_content": same_content, "subject": subject}, changes, [items[e.place] for e in filing._recent() if e.place in items and e.place in seen])
        out.moves = lambda: [(p, i._fields["path"]) for p, i in items.items() if i._fields["path"] != p]
        out.made, out.new, out.added, out.items = made, new, added, items
        return out

    def check(self, copy, program):
        """Did a file from the example in the program end up where the model itself expected it?"""
        moves = dict(copy.moves())
        if doubled := sorted(t for t, n in Counter(t.lower() for t in moves.values()).items() if n > 1):
            return f"several files would get the same name: {doubled[0]}"
        by_place = {p.lower(): p for p in copy.items}
        for old, new in re.findall(r"^\s*#\s*Example:\s*(.+?)\s*->\s*(.+?)\s*$", program, re.M | re.I):
            old = old.strip("'\"` ").lower()
            place = by_place.get(old) or next((p for low, p in by_place.items() if low.endswith("/" + old)), None)
            if not place:
                continue
            want, got = new.strip("'\"` "), moves.get(place, place)
            want = want if "/" in want or "/" not in place else f"{place.rpartition('/')[0]}/{want}"
            if got != place and want.lower() != got.lower():
                return f"your example says {place} -> {want}, but the program makes it {got}. Correct what is wrong: the example or the program."
        return None

    # ---------------------------------------------------------------- agreeing, and doing it
    def preview(self, copy, program):
        moves, typed, name = copy.moves(), self.filing.typed, self.filing._name
        renamed = [m for m in moves if m[0].rpartition("/")[0] == m[1].rpartition("/")[0]]
        what = [f"rename {_count(len(renamed), 'file')}"] if renamed else []
        what += [f"move {_count(len(moves) - len(renamed), 'file')}"] if len(moves) > len(renamed) else []
        what += [f"make {_count(len(copy.made), 'folder')}"] if copy.made else []
        what += [f"make {_count(len(copy.new), 'new file')}"] if copy.new else []
        what += [f"add text to {_count(len({id(f) for f, _ in copy.added}), 'file')}"] if copy.added else []
        said = f"I'd {', '.join(what[:-1]) + ' and ' + what[-1] if len(what) > 1 else what[0]}"
        if typed:
            lines = [f"- {p} \u2192 {t.rpartition('/')[2] if p.rpartition('/')[0] == t.rpartition('/')[0] else t}" for p, t in moves]
            lines += [f"- new folder: {p}" for p in copy.made] + [f"- new file: {p} ({_short(t)})" for p, t in copy.new] + [f"- {f._entry.place}: + {_short(t)}" for f, t in copy.added]
            said += ":\n" + "\n".join(lines[:EXAMPLES]) + (f"\n- and {_count(len(lines) - EXAMPLES, 'other')}" if len(lines) > EXAMPLES else "")
        elif moves:
            p, t = moves[0]
            new = Entry(t, False)
            said += f". For example, {name(Entry(p, False))} " + (f"becomes {new.stem}." if (p, t) in renamed else f"goes to {new.folder.replace('/', ', ') or 'the main folder'}.")
        else:
            said += "."
        notes = []
        if ".created" in program and moves:
            entries = [copy.items[p]._entry for p, _ in moves]
            if any(not e.made for e in entries):
                notes.append("I don't know when some of these were created, so I use the date of the last change for them.")
            elif n := sum(e.made - e.changed > 86400 for e in entries):
                notes.append(f"{n} of them {'was' if n == 1 else 'were'} last changed before {'it was' if n == 1 else 'they were'} created here, so probably copied. Their creation date is the day of the copy.")
        if self.unread:
            notes.append(f"I couldn't read {_count(len({e.place for e in self.unread}), 'file')}, so check if some are missing here.")
        return said + ("\n\n" if typed and notes else " " if notes else "") + " ".join(notes)

    def carry_out(self, copy):
        return self.filing.carry_out(copy.moves(), copy.made, copy.new, [(f._entry.place, f._fields["path"], t) for f, t in copy.added])


def _tidy(name):
    """A name without what Windows refuses, and without the gaps that taking out a word leaves: 'plan  (1) .docx'"""
    name = re.sub(r"\s{2,}", " ", _BAD.sub("-", name)).strip()
    return re.sub(r"[ .]+(?=\.[A-Za-z][A-Za-z0-9]{0,7}$)", "", name).rstrip(" .")


def _short(text):
    line = " ".join(text.split())
    return line if len(line) <= 60 else line[:57] + "..."


def _count(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"
