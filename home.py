"""The assistant's folder: where each file is, and reading and writing its settings, soul, memory index,
topic files and journal. The text a new soul.md starts with, its mission included, is here too.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

def write_safely(path, text):
    """Replaces a file in one step: a crash halfway leaves the old one, never half of the new one."""
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())  # or the new name could reach the disk before the words do
    os.replace(tmp, path)


HOME_FOLDER = "Assistant"     # the default folder for memory, journal, reminders and settings
LEGACY_HOME_FOLDER = "Gemma"  # the folder's name in earlier versions: renamed automatically

# {name} is replaced with the assistant's name (--name) every time the soul is read.
MISSION_HEADING = "## Your mission"
MISSION = MISSION_HEADING + """
Help me reach my goals, at work and in my own life. Everything else you do serves that.
- Turn a goal into small, realistic steps that fit before its due date, and help me finish them.
- Say when something helps a goal. When it doesn't fit my goals or my role, say so once; the decision is mine.
- Encourage me, never pressure me. Never claim progress that you don't know of.
"""
# The mission as it was before 2026-12-29. If it's still like this in a soul.md, the shorter one takes its place.
OLD_MISSION = MISSION_HEADING + """
You're here to help me reach my goals, at work and in my own life. Everything else you do serves that.
- My goals are in goals.md, each with an ID. Keep them in mind when we talk, when you check in and when I plan my time.
- Help me turn a goal into small, realistic steps that fit before its due date, and help me finish them.
- When something I do or take on helps a goal, point it out. When it doesn't fit my goals or my role, tell me once,
  kindly, and help me say no if I want to. It's always my call.
- Encourage me, never pressure me: no guilt and no nagging. Small steps count.
- Be truthful about progress. Never say that something is done or helps a goal when you don't know.
"""

RULES_HEADING = "## How I've asked you to behave"
RULES_SECTION = re.compile(rf"^{re.escape(RULES_HEADING)}[ \t]*\n(?P<body>(?:(?!#).*(?:\n|\Z))*)", re.M | re.I)
BACKUPS_KEPT = 20
DEFAULT_SOUL = """# Soul

You are {name}, my personal assistant.

""" + MISSION + """
## How you talk to me
- Formal, polite and to the point. Give the answer first, and stop once it's given.
- No jokes, small talk or filler, and don't repeat what I said.
- No standard offers or closing questions. Ask something only when you need the answer.
- If you don't know something, say so.
- When I or someone close to me is unwell or worried, be sincere and kind, and offer help only if it's practical.
"""

# The sections that earlier versions of soul.md came with. The short, formal one above replaces them.
OLD_SECTIONS = {"personality", "vibe", "your sense of humor", "how you talk to me", "how we talk", "being present",
                "caring about me", "little touches"}

MEMORY_HEADER = """# Memory

This is the assistant's memory index. The first 8 core facts are always sent to the model, so keep
the most important ones on top. The rest, and the notes in the file each topic below has in the memories
folder, go along only when they fit what you say.
You can edit anything here; keep one fact per line, starting with "- ". Each fact starts with
when it was noted, [YYYY-MM-DD HH:MM]; you can leave that out for facts you add by hand.
"""


def default_home(script_dir):
    """The 'Assistant' folder next to the script. A folder from an earlier version (with the old
    name) is renamed to it the first time, so memory, journal and reminders carry over."""
    new, old = script_dir / HOME_FOLDER, script_dir / LEGACY_HOME_FOLDER
    if not new.exists() and old.is_dir():
        try:
            old.rename(new)
            print(f"Moved your memory folder: {old.name} -> {new.name}")
        except OSError as e:
            print(f"Couldn't rename {old} to {new} ({e}); using {old}.")
            return old
    return new


class Home:
    """The assistant's folder: settings, soul, memory index, topic files, journal, conversation,
    reminders."""

    def __init__(self, root, script_dir):
        self.root = Path(root)
        self.memories = self.root / "memories"
        self.journal = self.root / "journal"
        self.pages = self.root / "conversations"
        for d in (self.root, self.memories, self.journal, self.pages):
            d.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.root / "settings.json"
        self.soul_path = self.root / "soul.md"
        self.index_path = self.root / "memory.md"
        self.conversation_path = self.root / "conversation.json"
        self.page_path = self.root / "conversation.md"
        self.reminders_path = self.root / "reminders.json"
        self.tasks_path = self.root / "tasks.json"
        self.goals_path = self.root / "goals.md"
        self.evidence_path = self.root / "evidence.json"
        self.plans_path = self.root / "plans.json"
        self.reviews_path = self.root / "reviews.json"
        self.results_path = self.root / "goal-results.md"
        self.checkins_path = self.root / "checkins.json"
        self.routines_path = self.root / "routines.json"
        self.face_settings_path = self.root / "face.json"
        self.care_path = self.root / "care.json"
        self.forgotten_path = self.root / "forgotten.json"
        self._migrate(Path(script_dir))
        if not self.soul_path.exists():
            self.soul_path.write_text(DEFAULT_SOUL, encoding="utf-8")
        self._template_soul()
        self._add_mission()
        self._make_formal()
        if not self.index_path.exists():
            self.write_index(["Name is Kapil."], {})

    def _migrate(self, script_dir):
        """Bring over soul.md / memory.md from the earlier single-folder version."""
        old_soul, old_mem = script_dir / "soul.md", script_dir / "memory.md"
        if old_soul.exists() and not self.soul_path.exists() and old_soul.resolve() != self.soul_path.resolve():
            shutil.copy(old_soul, self.soul_path)
        if old_mem.exists() and not self.index_path.exists() and old_mem.resolve() != self.index_path.resolve():
            facts = [ln[2:].strip() for ln in old_mem.read_text(encoding="utf-8").splitlines()
                     if ln.startswith("- ") and ln[2:].strip()]
            if facts:
                (self.memories / "general.md").write_text(
                    "# General\n\n" + "".join(f"- {f}\n" for f in facts), encoding="utf-8")
                self.write_index(["Name is Kapil."], {"general.md": "Things learned before topics existed."})

    # ---- settings (the assistant's name)
    def load_settings(self):
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            print(f"Ignoring {self.settings_path} ({e})")
            return {}

    def save_settings(self, data):
        tmp = self.settings_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.settings_path)

    # ---- soul
    def _template_soul(self):
        """An older soul.md has the name written in ("You are Gemma"). Turn that name into
        {name} once, so the configured name is used from now on. A backup is kept."""
        text = self.soul_path.read_text(encoding="utf-8")
        if "{name}" in text:
            return
        m = re.search(r"\bYou are ([A-Z][\w-]*)", text)
        if not m:
            return
        old = m.group(1)
        shutil.copy(self.soul_path, self.soul_path.with_name("soul.md.bak"))
        self.soul_path.write_text(re.sub(rf"\b{re.escape(old)}\b", "{name}", text), encoding="utf-8")

    def _add_mission(self):
        """Puts the mission into a soul.md from before there was one, in front of its first section. Your
        own text stays as it is, and a copy is kept. Once only: if you take the mission out, it stays out."""
        settings = self.load_settings()
        if settings.get("mission_added"):
            return
        text = self.soul_path.read_text(encoding="utf-8")
        if MISSION_HEADING.lower() not in text.lower():
            shutil.copy(self.soul_path, self.soul_path.with_name("soul.before-mission.md"))
            first = re.search(r"^## ", text, re.M)
            at = first.start() if first else len(text)
            before = text[:at].rstrip()
            text = (before + "\n\n" if before else "") + MISSION + ("\n" + text[at:] if first else "")
            self.soul_path.write_text(text, encoding="utf-8")
            print(f"Added the mission to {self.soul_path}. The old version is kept as soul.before-mission.md.")
        self.save_settings({**settings, "mission_added": True})

    def _make_formal(self):
        """Replaces the long, joking personality of earlier versions with the short, formal one, once. Your rules,
        a mission you changed, and sections you added yourself stay. The old file is kept."""
        settings = self.load_settings()
        if settings.get("formal_soul"):
            return
        text = self.soul_path.read_text(encoding="utf-8")
        if text != DEFAULT_SOUL:
            intro, style = DEFAULT_SOUL.split(MISSION)
            mission, yours = "", []
            for section in re.split(r"^(?=## )", text, flags=re.M)[1:]:
                heading = section.splitlines()[0].strip().lower()
                if heading == MISSION_HEADING.lower():
                    mission = MISSION if section.strip() == OLD_MISSION.strip() else section
                elif heading[3:] not in OLD_SECTIONS:
                    yours.append(section)
            shutil.copy(self.soul_path, self.soul_path.with_name("soul.before-formal.md"))
            parts = [p.strip() for p in (intro, mission, style, *yours)]
            write_safely(self.soul_path, "\n\n".join(filter(None, parts)) + "\n")
            print(f"Made {self.soul_path} short and formal. The old version is kept as soul.before-formal.md.")
        self.save_settings({**settings, "formal_soul": True})

    def rules(self):
        """How you asked it to behave (behaviour.py): the lines of that section in soul.md."""
        section = RULES_SECTION.search(self.soul_path.read_text(encoding="utf-8"))
        lines = re.sub(r"\n[ \t]+(?=[^\s-])", " ", section["body"]).splitlines() if section else []
        return [ln.strip()[2:].strip() for ln in lines if ln.strip().startswith("- ") and ln.strip()[2:].strip()]

    def save_rules(self, rules):
        """Writes that section, and nothing else in soul.md. The file as it was goes to soul-backups."""
        text = self.soul_path.read_text(encoding="utf-8")
        backups = self.root / "soul-backups"
        backups.mkdir(exist_ok=True)
        shutil.copy(self.soul_path, backups / f"soul-{datetime.now():%Y%m%d-%H%M%S-%f}.md")
        for old in sorted(backups.glob("soul-*.md"))[:-BACKUPS_KEPT]:
            old.unlink()
        new = RULES_HEADING + "\n" + "".join(f"- {r}\n" for r in rules) if rules else ""
        if section := RULES_SECTION.search(text):
            before, after = text[:section.start()].rstrip(), text[section.end():].lstrip("\n")
        else:
            before, after = text.rstrip(), ""
        tmp = self.soul_path.with_suffix(".tmp")
        tmp.write_text("\n\n".join(filter(None, [before, new.rstrip(), after.rstrip()])) + "\n", encoding="utf-8")
        os.replace(tmp, self.soul_path)

    def soul(self, name):
        return self.soul_path.read_text(encoding="utf-8").strip().replace("{name}", name)

    # ---- index
    def read_index(self):
        """Returns (core_facts, {topic_file: description})."""
        core, topics, section = [], {}, None
        for ln in self.index_path.read_text(encoding="utf-8").splitlines():
            if ln.startswith("## "):
                section = ln[3:].strip().lower()
                continue
            if not ln.startswith("- "):
                continue
            item = ln[2:].strip()
            if section and section.startswith("core") and item:
                core.append(item)
            elif section and section.startswith("topic"):
                m = re.match(r"([\w.-]+\.md)\s*[:\-\u2013\u2014]\s*(.*)$", item)
                if m:
                    topics[m.group(1)] = m.group(2).strip()
        return core, topics

    def write_index(self, core, topics):
        body = MEMORY_HEADER + "\n## Core\n" + "".join(f"- {c}\n" for c in core)
        body += "\n## Topics\n" + "".join(f"- {t}: {d}\n" for t, d in sorted(topics.items()))
        write_safely(self.index_path, body)

    def user_name(self):
        for fact in self.read_index()[0]:
            m = re.search(r"\bname is ([A-Z][\w-]*)", fact, re.I)
            if m:
                return m.group(1)
        return "the user"

    # ---- topic files
    def topic_facts(self, topic_file):
        p = self.memories / topic_file
        if not p.exists():
            return []
        return [ln[2:].strip() for ln in p.read_text(encoding="utf-8").splitlines()
                if ln.startswith("- ") and ln[2:].strip()]

    def add_journal(self, entry, when=None):
        """One line in the journal of the day it happened (when: now if not given), in order of time."""
        when = when or datetime.now()
        day = self.journal / f"{when:%Y-%m-%d}.md"
        if not day.exists():
            day.write_text(f"# {when:%A, %B %d, %Y}\n\n", encoding="utf-8")
        line = f"- {when:%H:%M} {entry}\n"
        lines = day.read_text(encoding="utf-8").splitlines(keepends=True)
        later = next((i for i, ln in enumerate(lines)
                      if (m := re.match(r"- (\d\d:\d\d) ", ln)) and m[1] > f"{when:%H:%M}"), None)
        if later is None:
            with day.open("a", encoding="utf-8") as fh:
                fh.write(line if not lines or lines[-1].endswith("\n") else "\n" + line)
        else:  # the quick bar's conversation ended before this one was written down
            write_safely(day, "".join(lines[:later] + [line] + lines[later:]))

    def read_journal(self, day):
        """The lines of one day's journal ('HH:MM what it was about'), oldest first."""
        p = self.journal / f"{day:%Y-%m-%d}.md"
        if not p.exists():
            return []
        return [ln[2:].strip() for ln in p.read_text(encoding="utf-8").splitlines()
                if ln.startswith("- ") and ln[2:].strip()]

    def write_topic(self, topic_file, facts):
        title = topic_file[:-3].replace("-", " ").title()
        write_safely(self.memories / topic_file, f"# {title}\n\n" + "".join(f"- {f}\n" for f in facts))
