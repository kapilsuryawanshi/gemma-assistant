"""The conversation document: one page with what a conversation came to so far, instead of who said what.

The model doesn't write the page again each time. It gets the page with a number for each line and says which
ones to change and what to add, and the code does that. So a line that nothing was said about can't get lost or
change on the way, which is what happens when a small model rewrites a whole page. It can't take lines out:
when it could, it often took out the wrong ones. A line about something that was cancelled says so instead.

The page is Markdown: a title, a heading for each subject, and a bullet for each point.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import re

LONGEST = 5000          # characters. A longer page gets its longest section shortened
SAID_CHARS = 1500       # of one message, such as a long text in the quick bar, that the model sees
MAX_EDITS = 12          # in one go
MOST_SECTIONS = 6       # with more, the lines are put under fewer headings: a small model makes one for each detail
AI = "AI"               # what the assistant is called on the page, whatever its name is
LABEL = re.compile(r"^\*\*[^*]+\*\*\s*")


def _same_point(old, new):
    """Is the new line about what the old one is about: the same label, or mostly the same words?"""
    (a, old), (b, new) = ((m[0] if (m := LABEL.match(ln)) else "", set(re.findall(r"\w+", LABEL.sub("", ln).lower()))) for ln in (old, new))
    return bool(a) and a.lower().strip() == b.lower().strip() or len(old & new) >= 0.5 * len(old)


DAY = re.compile(r"(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec|mon|tues?|wed|thu|fri|sat|sun)[a-z]*", re.I)


def _moved(old, new):
    """Is the new line the old one with only another date in it? Then it takes its place: the model often adds it."""
    (a, old), (b, new) = ((m[0].lower() if (m := LABEL.match(ln)) else "", set(re.findall(r"\w+", LABEL.sub("", ln).lower()))) for ln in (old, new))
    return (bool(a) and a == b and len(old & new) >= 2 and any(DAY.fullmatch(w) for w in old | new)
            and all(DAY.fullmatch(w) or re.fullmatch(r"\d+(?:st|nd|rd|th)?", w) for w in old ^ new))


def about_it(text, user, name):
    """A line that says what is so, and not who said it ("Jarvis suggested that X" becomes "X"). "" for one that
    only says that something was asked. The model is told to write it like that, and forgets it now and then."""
    text = re.sub(rf"(?<!hey )\b{re.escape(name)}\b", AI, text, flags=re.I)
    label = m[0] if (m := LABEL.match(text)) else ""
    who = rf"(?:the )?(?:{re.escape(user)}|user|{AI}|assistant)"
    said = text[len(label):]
    if re.match(r"(?:a|the|one) question\b.*\b(?:asked|raised|answered)\b", said, re.I) or re.match(rf"{who} (?:has |also )*(?:asked|asks|greeted|thanked|wondered)\b", said, re.I) or (
            re.fullmatch(rf"\*\*{who}:?\*\*:?\s*", label, re.I) and said.endswith("?")):
        return ""
    said = re.sub(rf"^{who} (?:has |also |then )*(?:said|says|explained|explains|noted|notes|mentioned|mentions|stated|states|confirmed|"
                  r"confirms|answered|replied|suggested|suggests|recommended|recommends|advised|advises|decided)(?: that\b| to\b|:)?\s+", "", said, flags=re.I)
    if re.fullmatch(rf"\*\*(?:the )?(?:{AI}|assistant):?\*\*:?\s*", label, re.I):
        label = ""
    return label + (said[:1].upper() + said[1:] if said != text[len(label):] else said)


class Document:
    def __init__(self, title="", sections=()):
        self.title = title
        self.sections = [(heading, list(lines)) for heading, lines in sections]  # lines without their "- "

    @classmethod
    def parse(cls, text):
        """From Markdown, also when you've changed the file yourself."""
        doc = cls()
        for ln in text.splitlines():
            ln = ln.strip()
            if m := re.match(r"#\s+(.*)", ln):
                doc.title = doc.title or m[1].strip()
            elif m := re.match(r"##+\s+(.*)", ln):
                doc.sections.append((m[1].strip(), []))
            elif ln and not re.fullmatch(r"_.*_", ln):  # (the line under the title that says when it was)
                if not doc.sections:
                    doc.sections.append(("Notes", []))
                doc.sections[-1][1].append(re.sub(r"^[-*\u2022]\s+", "", ln))
        doc._tidy()
        return doc

    def _tidy(self):
        self.sections = [(h, lines) for h, lines in self.sections if lines]

    def __bool__(self):
        return bool(self.sections)

    def lines(self):
        return [ln for _, lines in self.sections for ln in lines]

    def markdown(self, note="", keep=None):
        """note: a line under the title. keep(lines) returns the lines to show, if not all of them."""
        kept = None if keep is None else set(keep(self.lines()))
        parts = [f"# {self.title or 'Conversation'}"] + ([f"_{note}_"] if note else [])
        for heading, lines in self.sections:
            shown = [ln for ln in lines if kept is None or ln in kept]
            if shown:
                parts.append(f"## {heading}\n\n" + "\n".join(f"- {ln}" for ln in shown))
        return "\n\n".join(parts) + "\n"

    def numbered(self):
        out, n = [], 0
        for heading, lines in self.sections:
            out.append(f"## {heading}")
            for ln in lines:
                n += 1
                out.append(f"[{n}] {ln}")
        return "\n".join(out)

    def edited(self, title, changes, new):
        """A new document with these changes. One that makes no sense is skipped."""
        def words(text):
            return " ".join(str(text or "").split())

        def line(text):
            text = re.sub(r"^(?:\[\d+\]\s*|[-*\u2022]\s+|#+\s*)+", "", words(text))
            return re.sub(r"^([A-Z][\w'-]*(?: [\w'-]+){0,3}:)(?= )", r"**\1**", text)  # (it forgets that sometimes)
        before = self.lines()
        now = dict(enumerate(before, 1))
        added, under = [], [h for h, some in self.sections for _ in some]
        for c in changes[:MAX_EDITS]:
            number, text = c.get("line"), line(c.get("text"))
            if number in now and text:
                if _same_point(before[number - 1], text):
                    now[number] = text
                else:  # a small model also writes something new over a line about something else
                    added.append((under[number - 1], text))
        added += [(words(n.get("section")).strip("# ") or "Notes", line(n.get("text"))) for n in new[:MAX_EDITS]]
        doc, n, seen = Document(words(title).strip("# ") or self.title), 0, set()

        def once(text):
            """Not when it's there already, also when only the label is different (in a sentence, not for a date)."""
            said = LABEL.sub("", text)
            key = re.sub(r"\W+", " ", said if len(said.split()) > 4 else text).strip().lower()
            return key and key not in seen and not seen.add(key)
        for heading, some in self.sections:
            kept = [now[n + i + 1] for i in range(len(some))]
            n += len(some)
            doc.sections.append((heading, [t for t in kept if once(t)]))
        for heading, text in added:
            if once(text):
                old = next(((some, i) for _, some in doc.sections for i, ln in enumerate(some) if _moved(ln, text)), None)
                if old:
                    old[0][old[1]] = text
                    continue
                place = next((some for h, some in doc.sections if h.lower() == heading.lower()), None)
                if place is None:
                    place = []
                    doc.sections.append((heading, place))
                place.append(text)
        doc._tidy()
        return doc


def update(ask, doc, said, user, name):
    """The document with a new piece of the conversation worked into it.

    ask(prompt, schema) calls the model. said: [(who, words)]."""
    count = len(doc.lines())
    called = {user: "User", name: AI}
    conversation = "\n".join(f"{called.get(who, who)}: {words if len(words) <= SAID_CHARS else words[:SAID_CHARS] + ' ...'}" for who, words in said)
    schema = {"type": "object", "required": ["new", "title"], "properties": {
        "new": {"type": "array", "maxItems": MAX_EDITS, "items": {
            "type": "object", "required": ["section", "text"], "properties": {"section": {"type": "string"}, "text": {"type": "string"}}}},
        "title": {"type": "string"}}}
    if count:  # in this order, so it looks at what's there before it adds anything
        number = {"type": "integer", "enum": list(range(1, count + 1))}
        schema["required"] = ["changes", *schema["required"]]
        schema["properties"] = {
            "changes": {"type": "array", "maxItems": MAX_EDITS, "items": {
                "type": "object", "required": ["line", "text"], "properties": {"line": number, "text": {"type": "string"}}}},
            **schema["properties"]}
    prompt = (
        f"You keep one document with what came out of a conversation between a user ({user}) and an AI. It reads like "
        "notes on the subjects themselves: someone who wasn't there can use it, and doesn't notice that it was a "
        "conversation.\n\n"
        + (f"The document now, with a number for each line:\n<document>\n{doc.numbered()}\n</document>\n\n" if count else "The document is still empty.\n\n") +
        f"The newest part of the conversation:\n<conversation>\n{conversation}\n</conversation>\n\n"
        "Work the newest part into the document, so that it's right and complete again. Return:\n"
        + ("- 'changes': only the lines that the newest part makes wrong or incomplete. 'line': its number. 'text': the "
           "whole new line, with everything in it that's still true, and without a word about how it was. One new "
           "date, number or decision often changes several lines, so go through all of them, but never list a line "
           "that stays the same. When something was dropped or cancelled, its line says that.\n" if count else "") +
        "- 'new': what isn't in the document yet. 'section' is the subject it belongs to: the exact heading if it's in "
        "the document already, otherwise a new short heading.\n"
        "- 'title': two to six words for what the whole conversation is about. "
        + (f"It's '{doc.title}' now. Keep that, unless another big subject was added: then name both.\n\n" if doc.title else "\n\n") +
        "Write down: the useful content of the AI's answers (every name that was recommended, steps, explanations, "
        "options), and the facts, names, numbers, dates (from when until when), wishes, decisions and open questions "
        "in what the user says, short but with the details. For each person that's mentioned: what they do, and when "
        "they're away.\n"
        "Leave out: greetings, thanks and jokes. When there's nothing worth keeping, the lists stay empty, which is fine.\n"
        "Say what is so, not who said, asked or suggested it: not 'The user asked about hotels and the AI suggested "
        "100 euros a night', but '**Hotels:** about 100 euros a night.'\n"
        "Each line is one point in a short full sentence that starts with a **bold** label of one to three words, "
        "such as '**Budget:** at most 900 euros for the two of them.'"
    )
    out = ask(prompt, schema)
    # a small model can start to copy the conversation ("**User:** And please? **AI:** Por favor.")
    copied = re.compile(rf"\*\*(?:{re.escape(user)}|user):?\*\*.*\*\*(?:{re.escape(name)}|{AI}):?\*\*", re.I)
    changes, new = ([{**e, "text": about_it(" ".join(str(e.get("text") or "").split()), user, name)} for e in out.get(kind) or []
                     if not copied.search(str(e.get("text")))] for kind in ("changes", "new"))
    return doc.edited(out.get("title"), changes, new)


def grouped(ask, doc):
    """The document with its lines under fewer headings, when there are too many. The model only gives the
    numbers of the lines for each heading, so the lines themselves stay as they are."""
    lines = doc.lines()
    if len(doc.sections) <= MOST_SECTIONS:
        return doc
    fewer = max(3, min(MOST_SECTIONS - 1, len(lines) // 4))
    schema = {"type": "object", "required": ["sections"], "properties": {"sections": {
        "type": "array", "minItems": 2, "maxItems": fewer, "items": {"type": "object", "required": ["heading", "lines"], "properties": {
            "heading": {"type": "string"},
            "lines": {"type": "array", "items": {"type": "integer", "enum": list(range(1, len(lines) + 1))}, "maxItems": len(lines)}}}}}}
    prompt = (
        "These are the lines of a document, each with a number:\n\n" + "\n".join(f"[{i}] {ln}" for i, ln in enumerate(lines, 1)) +
        f"\n\nPut them under at most {fewer} headings, so that it's easy to read. Return 'sections': for each one a short, broad "
        "'heading' and the numbers of its 'lines'. Different subjects, such as a trip and a computer, never share a heading. "
        "Each line goes under one heading, and none is left out.")
    sections, placed = [], set()
    for found in ask(prompt, schema).get("sections") or []:
        numbers = [n for n in dict.fromkeys(found.get("lines") or []) if n not in placed and 0 < n <= len(lines)]
        placed.update(numbers)
        heading = " ".join(str(found.get("heading") or "").split()).strip("# ")
        if numbers and heading:
            sections.append((heading, [lines[n - 1] for n in sorted(numbers)]))
        else:
            placed.difference_update(numbers)
    n, left = 0, []
    for heading, some in doc.sections:  # what it left out stays under the heading it had
        rest = [ln for i, ln in enumerate(some, n + 1) if i not in placed]
        n += len(some)
        same = next((lines for h, lines in sections if h.lower() == heading.lower()), None)
        if same is None:
            left.append((heading, rest))
        else:
            same += rest
    new = Document(doc.title, sections + left)
    new._tidy()
    return new if len(new.sections) < len(doc.sections) else doc


def _facts(line):
    """The names, numbers, dates and codes in a line."""
    said = LABEL.sub("", line)
    return {w.lower() for i, w in enumerate(re.findall(r"\w+(?:[.,:]\d+)*", said)) if re.search(r"\d", w) or i and w[0].isupper()}


def shorten(ask, doc, longest=LONGEST):
    """The document with its longest section said in fewer words, when it has become too long. The other
    sections stay as they are, and so does each line with a name or a number that would get lost."""
    if len(doc.markdown()) <= longest:
        return doc
    i = max(range(len(doc.sections)), key=lambda i: sum(map(len, doc.sections[i][1])))
    heading, lines = doc.sections[i]
    fewer = max(1, len(lines) * 2 // 3)
    schema = {"type": "object", "required": ["lines"], "properties": {
        "lines": {"type": "array", "maxItems": fewer, "items": {"type": "string"}}}}
    prompt = (
        f"This is the section '{heading}' of a document:\n\n" + "\n".join(f"- {ln}" for ln in lines) +
        f"\n\nReturn 'lines': the same section in at most {fewer} lines and fewer words. Join lines that belong "
        "together. Keep every name, number, date and decision, and what's still open; leave out what matters least. "
        "Start each line with its **bold** label.")
    new = [t for ln in ask(prompt, schema).get("lines") or [] if (t := re.sub(r"^[-*\u2022]\s+", "", " ".join(str(ln).split())))]
    there = set().union(*map(_facts, new), *(re.findall(r"\w+(?:[.,:]\d+)*", ln.lower()) for ln in new))
    new += [ln for ln in lines if ln not in new and not _facts(ln) <= there]
    if not new or sum(map(len, new)) >= sum(map(len, lines)):
        return doc
    return Document(doc.title, [*doc.sections[:i], (heading, new), *doc.sections[i + 1:]])
