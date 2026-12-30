"""goal-results.md: what you did for each goal, ready to fill in your appraisal with.

Everything in it comes from the confirmed goals, the logged evidence and the linked tasks, put together
by the code here. A goal without evidence is named as a gap. The file is written at once. After that, at
a quiet moment, the model writes a draft response for each goal that has evidence. A draft with a number
or a name that isn't in the evidence is thrown away, and a plain one is made from the evidence itself.

Your own changes are safe: a results file that's there is kept under another name before a new one is
written. Nothing in here needs the microphone, the voice or assistant.py.
"""

import hashlib
import os
import re
from datetime import date, datetime
from pathlib import Path

from phrases import content_words, counted, joined
from store import write_safely
from toolbox import Tool

DRAFT_EVIDENCE = 25   # most pieces of evidence about one goal that the model reads
_ABOUT = re.compile(r"\b(?:results?|report|summary|summari[sz]e|write ?up|responses?|overview|self[- ]?(?:assessment|review|appraisal))\b", re.I)
_GOALS = re.compile(r"\b(?:goals?|objectives?|appraisal|evidence|self[- ]?(?:assessment|review)|(?:mid|end)[- ](?:of[- ](?:the[- ])?)?year|year[- ]end)\b", re.I)
_MAKE = re.compile(r"\b(?:create|make|write|generate|prepare|build|give|update|refresh|put|collect|gather|draft|compile|need|want|do|start)\b", re.I)

_NUMBER_WORDS = {w: str(n) for n, w in enumerate(
    "two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 2)}
_NUMBER_WORDS |= {w: str(n) for n, w in zip(range(20, 100, 10), "twenty thirty forty fifty sixty seventy eighty ninety".split())}
_NUMBER_WORDS |= {"hundred": "100", "thousand": "1000", "dozen": "12", "half": "50"}


class Results:
    def __init__(self, path, goals, evidence, tasks=None, later=None, today=None):
        """later(): asks for write_drafts() to be called at a quiet moment."""
        self.path = Path(path)
        self.goals, self.evidence, self.tasks = goals, evidence, tasks
        self.later = later
        self.today = today or date.today
        self.asked = ""
        self.drafts = {}      # {goal ID: (the evidence it was written from, draft)}
        self.written = None   # the fingerprint of the file as it was written

    # ================================================================ the file
    def _line(self, e):
        said = f"- {date.fromisoformat(e['date']):%Y-%m-%d}: {e['what'][:1].upper() + e['what'][1:]}"
        said += f". Result: {e['result']}" if e["result"] else ""
        said += f". Proof: {e['where']}" if e["where"] else ". Proof: not noted yet"
        return f"{said} ({e['id']})"

    def _gaps(self):
        return [g for g in self.goals.objectives() if not self.evidence.all(g["id"])]

    def text(self):
        goals, tops = self.goals.all(), self.goals.objectives()
        gaps, everything = self._gaps(), self.evidence.all()
        no_proof = [e for e in everything if not e["where"]]
        out = ["# Goal results\n", f"Made on {self.today():%B} {self.today().day}, {self.today().year}, from {counted(len(everything), 'piece')} of "
               "logged evidence. The number after each piece, like (E3), is its ID in evidence.json.\n"]
        if gaps or no_proof:
            out.append("## Still missing\n")
            out += [f"- **{g['id']} {g['title']}**: no evidence yet" for g in gaps]
            items = [g for g in goals if g["parent"] and g["parent"] not in {x["id"] for x in gaps} and not self.evidence.all(g["id"])]
            out += [f"- {g['id']} {g['title']}: nothing for this item yet" for g in items]
            if no_proof:
                out.append(f"- Where the proof is, for {', '.join(e['id'] for e in no_proof)}")
            out.append("")
        for top in tops:
            facts = self.goals._facts(top)
            out.append(f"## {top['id']} {top['title']}\n")
            if facts:
                out.append(f"{facts[:1].upper() + facts[1:]}.\n")
            if top["measures"]:
                out += ["Measured by:\n", *(f"- {m}" for m in top["measures"]), ""]
            mine = self.evidence.all(top["id"])
            if mine:
                draft = self.drafts.get(top["id"])
                out.append("### Draft response\n")
                out.append((draft[1] if draft and draft[0] == self._key(mine) else self._plain(mine)) + "\n")
            out.append("### Evidence\n")
            direct = [e for e in mine if top["id"] in e["goals"]]
            out += [self._line(e) for e in direct] or ([] if mine else ["Nothing logged yet."])
            out.append("")
            for item in (g for g in goals if g["parent"] == top["id"]):
                out.append(f"**{item['id']} {item['title']}**\n")
                out += [f"Measured by: {m}\n" for m in item["measures"]]
                out += [self._line(e) for e in mine if item["id"] in e["goals"]] or ["Nothing logged for this item."]
                out.append("")
            ids = self.goals.under(top["id"])
            left = [t["title"] for t in self.tasks.store.load() if t["goal"] in ids and t["status"] != "done"] if self.tasks else []
            if left:
                out += ["Still open:\n", *(f"- {t}" for t in left), ""]
        here = {g["id"] for g in goals}
        if loose := [e for e in everything if not here & set(e["goals"])]:
            out += ["## Not linked to a current goal\n", *(self._line(e) for e in loose), ""]
        return "\n".join(out).rstrip() + "\n"

    def _fingerprint(self):
        try:
            return hashlib.md5(self.path.read_bytes()).hexdigest()
        except OSError:
            return None

    def _write(self):
        """Writes the file. One that's there is kept, unless it's just as it was written."""
        if self.path.exists() and self._fingerprint() != self.written:
            kept = self.path.with_name(f"{self.path.stem}-until-{datetime.now():%Y%m%d-%H%M%S}.md")
            os.replace(self.path, kept)
        write_safely(self.path, self.text())
        self.written = self._fingerprint()

    # ================================================================ the drafts
    @staticmethod
    def _key(items):
        return repr([(e["id"], e["what"], e["result"]) for e in items])

    @staticmethod
    def _plain(items):
        """A draft made without the model: what was done, and what came of it."""
        done = [e["what"] + (f" (result: {e['result']})" if e["result"] else "") for e in items]
        return f"What I did: {'; '.join(done)}."

    @staticmethod
    def _made_up(draft, source):
        """Numbers and names in the draft that the evidence and the goal don't have."""
        known = set(re.findall(r"\d+(?:[.,]\d+)?", source))
        words = {w.lower() for w in re.findall(r"[^\W\d_]+", source)}
        out = [n for n in re.findall(r"\d+(?:[.,]\d+)?", draft) if n not in known]
        out += [w for w in re.findall(r"[a-z]+", draft.lower()) if w in _NUMBER_WORDS and w not in words and _NUMBER_WORDS[w] not in known]
        for sentence in re.split(r"(?<=[.!?])\s+", draft):
            names = re.findall(r"(?<!^)\b[A-Z][^\W\d_]*\b", sentence)
            out += [w for w in names if w != "I" and w.lower() not in words]
        return out

    def write_drafts(self, ask_model, cancel=None):
        """Writes the drafts that aren't there yet, and puts them in the file. ask_model(prompt, schema)
        returns parsed JSON. Interrupted, it keeps what it has and can be called again."""
        for top in self.goals.objectives():
            mine = self.evidence.all(top["id"])
            if not mine or self.drafts.get(top["id"], ("",))[0] == self._key(mine):
                continue
            facts = "\n".join(f"- {e['what']}" + (f". Result: {e['result']}" if e["result"] else "") for e in mine[-DRAFT_EVIDENCE:])
            prompt = (
                "Write the response to one objective in someone's yearly appraisal form, as them, in the first person.\n\n"
                f"The objective: {top['title']}\n\nWhat they did for it:\n{facts}\n\n"
                "Write two to four plain, factual sentences in the past tense. Use only what's in the list. Don't add numbers, "
                "names, effects or praise that aren't there, and don't say that the objective was met.")
            schema = {"type": "object", "required": ["response"], "properties": {"response": {"type": "string"}}}
            draft = re.sub(r"\s+", " ", str(ask_model(prompt, schema).get("response") or "")).strip()
            covered = set(content_words(draft)) & set(content_words(facts))
            if len(covered) < 2 or self._made_up(draft, facts + " " + top["title"]):
                draft = self._plain(mine)
            self.drafts[top["id"]] = (self._key(mine), draft)
        if self.path.exists() and self._fingerprint() == self.written:
            self._write()
            return True
        return False  # you changed the file meanwhile: it stays yours

    # ================================================================ what the model can call
    def create_results(self):
        if not (_ABOUT.search(self.asked) and _MAKE.search(self.asked)):
            return None
        try:
            self._write()
        except OSError as e:
            print(f"[results] {e}")
            return "I couldn't write the results file. Close it if it's open somewhere, and ask me again."
        tops, gaps = self.goals.objectives(), self._gaps()
        said = "I've written goal results dot M D, in my folder"
        if len(gaps) == len(tops):
            return said + ", but there's no evidence for any of your goals yet."
        if self.later:
            self.later()
            said += ". I'll put better drafts of your responses in it when it's quiet"
        if not gaps:
            return said + ". Every goal has evidence."
        return f"{said}. There's no evidence yet for {joined(self.goals.name(g['id']) for g in gaps)}."

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.asked = text
        return None

    sounds_like = ("make the document with the results for my appraisal", "write my appraisal responses")

    def rules_out(self, text):
        return not self.goals.ready

    def about(self, text):
        return not self.rules_out(text) and bool(_ABOUT.search(text) and _GOALS.search(text) and _MAKE.search(text))

    def context(self, text="", now=None):
        self.asked = text or self.asked
        return ("The goal results file is a document with everything the user did for their goals, with drafts for their "
                "appraisal form.")

    @property
    def tools(self):
        return [Tool("create_results", "Create the goal results file, when the user asks for the results, a report, a summary or "
                     "their responses for their goals or appraisal as a document.", self.create_results, {})]
