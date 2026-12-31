"""Skills on disk: folders with instructions in plain text, that you can read and change without touching the code.

    skills/<name>/                   the ones that come with the assistant
    Assistant/skills/<name>/         yours: a new skill, or a file that takes the place of the same one above
    Assistant/skills/<name>/wishes.md   what you said that a skill should do differently

A skill has a SKILL.md, like the ones for Claude: a few lines between --- at the top, then the instructions.

    name          the same as its folder
    description   what it does and when to use it. The model chooses by this
    first         functions that always run, in this order
    tools         functions that the model may choose from ("allowed-tools" is fine too)
    instead_of    functions that aren't needed when you call the skill by its name, because it does that already
    answer        results (default): what the functions say, as it is. written: the model words it from that.
                  plan: it writes a plan, carries it out step by step and writes the result (see skills.py)
    change        the function that changes what comes out of it, if there is one

The other files are questions for the model, or fixed texts, that a feature uses while it works. Words in {braces} are filled
in by the code. A file of yours without one that it needs isn't used, because then the model wouldn't see the email, for
instance. What the model may answer, the checks on that, and what needs your yes are all in the code: no skill can change those.

This file only needs paths.py and store.py of the other parts, so they can all import it freely.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from paths import PROGRAM
from store import write_safely

BUILT_IN = PROGRAM / "skills"
WISHES = "wishes.md"
MOST_WISHES, LONGEST_WISH = 8, 200
LONGEST_BODY = 4000     # characters of the instructions that a small model gets
ANSWERS = ("results", "written", "plan")

_HEAD = re.compile(r"\A\ufeff?\s*---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)(.*)", re.S)
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
_HOLE = re.compile(r"\{([a-z_]+)\}")
_OPTIONAL = {"wishes"}  # a file may leave these out


@dataclass
class Skill:
    name: str
    description: str = ""
    body: str = ""
    first: list = field(default_factory=list)
    tools: list = field(default_factory=list)
    answer: str = "results"
    change: str = ""
    instead_of: list = field(default_factory=list)
    yours: bool = False          # it, or a part of it, is in your folder
    wishes: list = field(default_factory=list)

    @property
    def spoken(self):
        return self.name.replace("-", " ")

    @property
    def does_something(self):
        """Can you use it? If not, it's only how something that works by itself does its job, which you can still change."""
        return bool(self.first or self.tools or self.answer != "results")

    @property
    def short(self):
        """What it does, without when to use it."""
        return re.split(r"(?<=[.])\s", self.description, maxsplit=1)[0]


def _listed(text):
    return [w for w in re.split(r"[\s,\[\]\"']+", text) if w and w != "-"]


def read_head(text):
    """({key: text}, the rest) of a SKILL.md. A value may go on over the next lines, when they're indented."""
    m = _HEAD.match(text.replace("\r\n", "\n"))
    if not m:
        return {}, _COMMENT.sub("", text).strip()
    head, key = {}, None
    for line in m[1].split("\n"):
        if pair := re.match(r"([\w-]+)\s*:\s*(.*)", line):
            key = pair[1].lower()
            head[key] = pair[2].strip().strip("\"'").removeprefix(">-").removeprefix(">").removeprefix("|")
        elif key and line.strip():
            head[key] = f"{head[key]} {line.strip()}".strip()
    return head, _COMMENT.sub("", m[2]).strip()


def _read(path):
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, ValueError):
        return None


class Skillbook:
    def __init__(self, built_in=BUILT_IN, yours=None, note=print):
        self.built_in, self.yours, self.note = Path(built_in), Path(yours) if yours else None, note
        self.told = set()    # what's wrong with a file is said once

    def _folders(self):
        return [f for f in (self.built_in, self.yours) if f and f.is_dir()]

    def _tell(self, text):
        if text not in self.told:
            self.told.add(text)
            self.note(f"[skills] {text}")

    def names(self):
        return sorted({f.parent.name for folder in self._folders() for f in folder.glob("*/SKILL.md")})

    def all(self):
        return [s for s in map(self.get, self.names()) if s]

    def get(self, name):
        """The skill with this name, as its files are now. None if there isn't one."""
        if not re.fullmatch(r"[\w][\w -]*", name or ""):
            return None
        own = _read(self.yours / name / "SKILL.md") if self.yours else None
        for text, yours in ((own, True), (_read(self.built_in / name / "SKILL.md"), False)):
            if text is None:
                continue
            head, body = read_head(text)
            if not head.get("description"):
                self._tell(f"{name}/SKILL.md has no description between the --- lines, so it isn't used")
                continue
            answer = head.get("answer", "").lower() or ("results" if head.get("first") or head.get("tools") else "written")
            return Skill(name, re.sub(r"\s+", " ", head["description"]), body[:LONGEST_BODY], _listed(head.get("first", "")),
                         _listed(head.get("tools") or head.get("allowed-tools") or ""), answer if answer in ANSWERS else "written",
                         head.get("change", ""), _listed(head.get("instead_of") or head.get("instead-of") or ""), yours or bool(self.yours and (self.yours / name).is_dir()), self.wishes(name))
        return None

    # ---- the other files
    def text(self, name, file):
        """What's in a file of a skill: yours when it can be used, or else the built-in one."""
        standard, own = _read(self.built_in / name / file), _read(self.yours / name / file) if self.yours else None
        if own is not None:
            needed = set(_HOLE.findall(standard or "")) - _OPTIONAL
            if missing := needed - set(_HOLE.findall(_COMMENT.sub("", own))):
                self._tell(f"your {name}/{file} has no {', '.join(f'{{{m}}}' for m in sorted(missing))} in it, so the standard one is used")
            elif own.strip():
                standard = own
        return _COMMENT.sub("", standard or "").strip()

    def fill(self, name, file, /, **values):
        """A file with the words in braces filled in. What's filled in isn't looked at again: an email can have braces too."""
        values.setdefault("wishes", self.wishes_text(name))
        return _HOLE.sub(lambda m: str(values[m[1]]) if m[1] in values else m[0], self.text(name, file))

    def part(self, name, file, heading, /, **values):
        """One text of a file with several, each under a line like '## heading'. One of yours without what it needs isn't used."""
        standard = self._parts(_COMMENT.sub("", _read(self.built_in / name / file) or "")).get(heading)
        yours = _read(self.yours / name / file) if self.yours else None
        own = standard if yours is None else self._parts(_COMMENT.sub("", yours)).get(heading)
        good = own is not None and own and not set(_HOLE.findall(standard or "")) - set(_HOLE.findall(own))
        if own != standard and not good:
            self._tell(f"'{heading}' in your {name}/{file} is missing or not complete, so the standard one is used")
        return _HOLE.sub(lambda m: str(values[m[1]]) if m[1] in values else m[0], (own if good else standard) or "")

    @staticmethod
    def _parts(text):
        pieces = re.split(r"^##[ \t]+(.+?)[ \t]*$", text, flags=re.M)
        return {h.strip(): t.strip() for h, t in zip(pieces[1::2], pieces[2::2])}

    # ---- what you want to be different
    def wishes(self, name):
        text = _read(self.yours / name / WISHES) if self.yours else None
        return [w[:LONGEST_WISH] for line in _COMMENT.sub("", text or "").splitlines() if (w := line.strip().lstrip("-* ").strip()) and not line.startswith("#")][:MOST_WISHES]

    def wishes_text(self, name):
        """For in a question to the model. '' when you have none, and then the question is just as it was."""
        wishes = self.wishes(name)
        return "\n\nThis is how the user wants it, and it comes before what's said above:\n" + "\n".join(f"- {w}" for w in wishes) if wishes else ""

    def save_wishes(self, name, wishes):
        folder = self.yours / name
        folder.mkdir(parents=True, exist_ok=True)
        write_safely(folder / WISHES, f"# What you want the skill {name} to do differently\n\n" + "".join(f"- {w}\n" for w in wishes))


BOOK = Skillbook()     # the assistant tells it where your folder is
