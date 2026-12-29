"""The ongoing conversation: the latest messages word for word, and a summary of the older ones.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import json
import re
import threading
from datetime import datetime, timedelta

from home import write_safely
from journal import write_entries
from ollama_client import Interrupted, ollama_json
from wording import is_recital

RECENT_TURNS = 12             # messages kept word-for-word; older ones get summarized
MAX_HISTORY = 24              # most messages sent at once, if summarizing falls behind
COMPACT_CHUNK = 6             # how many old messages are folded into the summary at a time


def said_at(turn):
    """When a message was said. Now, if it's from before the date was kept."""
    try:
        return datetime.strptime(f"{turn['date']} {turn['time'][-5:]}", "%Y-%m-%d %H:%M")
    except (KeyError, ValueError):
        return datetime.now()


class Conversation:
    """One endless conversation: recent turns word-for-word + a rolling summary of the rest."""

    def __init__(self, home, model, presence, name):
        self.home, self.model, self.presence, self.name = home, model, presence, name
        self.lock = threading.Lock()
        self.summary, self.turns = "", []
        if home.conversation_path.exists():
            try:
                data = json.loads(home.conversation_path.read_text(encoding="utf-8"))
                self.summary, self.turns = data.get("summary", ""), data.get("turns", [])
            except Exception:
                pass

    def save(self):
        with self.lock:
            data = {"summary": self.summary, "turns": self.turns}
        write_safely(self.home.conversation_path, json.dumps(data, indent=1, ensure_ascii=False))

    def add(self, user, assistant):
        stamp = datetime.now().strftime("%a %H:%M")
        day = f"{datetime.now():%Y-%m-%d}"  # lets recall find what was said on a day before it's journaled
        with self.lock:
            self.turns.append({"role": "user", "content": user, "time": stamp, "date": day})
            self.turns.append({"role": "assistant", "content": assistant, "time": stamp, "date": day})
        self.save()

    def not_journaled(self, day):
        """What was said on a day (YYYY-MM-DD) and isn't in the journal yet."""
        with self.lock:
            return [t for t in self.turns if t.get("date") == day]

    def recent_text(self, n=6):
        return "\n".join(f"{t['role']}: {t['content']}" for t in self.turns[-n:])

    def forget(self, about):
        """Leaves out the exchanges and the sentences of the summary that about(text) is true for: what you asked to
        forget must not come back from here, nor get into the journal."""
        with self.lock:
            keep, i = [], 0
            while i < len(self.turns):
                n = 2 if [t["role"] for t in self.turns[i:i + 2]] == ["user", "assistant"] else 1
                if not any(about(t["content"]) for t in self.turns[i:i + n]):
                    keep += self.turns[i:i + n]
                i += n
            summary = " ".join(s for s in self.sentences() if not about(s))
            changed = len(keep) != len(self.turns) or summary != " ".join(self.sentences())
            if changed:
                self.turns, self.summary = keep, summary
        if changed:
            self.save()

    def sentences(self):
        """The summary, one sentence at a time."""
        return re.split(r"(?<=[.!?])\s+", self.summary) if self.summary else []

    def messages(self):
        """The conversation for the model: every turn not yet folded into the summary (normally
        12 to 18 messages), minus replies that recited the background note (and the message each
        answered), so that pattern never gets copied. Words only: screenshots are never kept.

        It starts from a fixed point on purpose. A window that slid forward by one exchange each
        turn would change the start of the prompt, and Ollama would re-read the whole
        conversation before every answer instead of reusing it."""
        out = []
        for t in self.turns[-MAX_HISTORY:]:
            if t["role"] == "assistant" and is_recital(t["content"]):
                if out and out[-1]["role"] == "user":
                    out.pop()
                continue
            out.append({"role": t["role"], "content": t["content"]})
        return out

    def just_now(self, n=4, minutes=30):
        """The last messages, if you're still talking: 'search for it' isn't about something from yesterday."""
        if not self.turns or datetime.now() - said_at(self.turns[-1]) > timedelta(minutes=minutes):
            return []
        return self.messages()[-n:]

    def needs_compaction(self):
        return len(self.turns) > RECENT_TURNS

    def compact(self, cancel=None):
        """Fold the oldest turns into the summary and the daily journal."""
        with self.lock:
            if len(self.turns) <= RECENT_TURNS:
                return
            old = self.turns[:COMPACT_CHUNK]
        user = self.home.user_name()
        text = "\n".join(f"[{t.get('time', '')}] {user if t['role'] == 'user' else self.name}: "
                         f"{t['content']}" for t in old)
        prompt = (
            f"You keep a running summary of an ongoing conversation between {user} and their voice "
            f"assistant {self.name}.\n"
            f"Current summary:\n{self.summary or '(empty)'}\n\n"
            f"Older messages to fold in:\n{text}\n\n"
            f"Always call them {user}, never 'the user'. {user}'s projects and plans are {user}'s, "
            f"not {self.name}'s. {self.name}'s jokes and exaggerations aren't facts: leave them out. "
            "Return 'summary': the updated running summary in at most 120 words, keeping what is "
            "still relevant (open questions, plans, ongoing topics, anything that matters in their "
            "life such as someone unwell, a worry or good news) and dropping trivia."
        )
        schema = {"type": "object", "required": ["summary"], "properties": {"summary": {"type": "string"}}}
        try:
            out = ollama_json(self.model, prompt, schema, cancel)
        except Interrupted:
            raise
        except Exception as e:
            self.presence.note(f"[memory] summary skipped: {e}")
            return
        entries = self._journal_entries(old, cancel)  # before anything is saved: an interruption redoes it all
        with self.lock:
            if self.turns[:len(old)] != old:
                return  # you had something forgotten meanwhile: it's done again without that
            self.summary = out.get("summary", self.summary).strip()
            self.turns = self.turns[len(old):]
        self.save()
        for when, entry in entries:
            self.home.add_journal(entry, when)
            self.presence.note(f"[journal] + {entry}")

    def _journal_entries(self, turns, cancel):
        """[(when it was said, entry)] for these messages, one model call for each day they're from.
        None for the assistant speaking up without an answer: it brings up what's already known."""
        user, days, out = self.home.user_name(), {}, []
        for t in turns:
            if not t["content"].startswith(f"({self.name} spoke up on its own"):  # (a note, not your words)
                days.setdefault(said_at(t).date(), []).append(t)
        for day, said in days.items():
            if not any(t["role"] == "user" for t in said):
                continue
            words = [(f"{said_at(t):%H:%M}", user if t["role"] == "user" else self.name, t["content"]) for t in said]
            try:
                entries = write_entries(lambda prompt, schema: ollama_json(self.model, prompt, schema, cancel),
                                        words, [ln[6:] for ln in self.home.read_journal(day)], user, self.name)
            except Interrupted:
                raise
            except Exception as e:
                self.presence.note(f"[journal] skipped: {e}")
                continue
            out += [(datetime.combine(day, datetime.strptime(at, "%H:%M").time()), entry) for at, entry in entries]
        return out
