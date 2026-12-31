"""The conversation document: one page with what a conversation came to so far, instead of who said what.

The model doesn't write the page again each time. It gets the page with a number for each line and says which
ones to change and what to add, and the code does that. So a line that nothing was said about can't get lost or
change on the way, which is what happens when a small model rewrites a whole page. It can't take lines out:
when it could, it often took out the wrong ones. A line about something that was cancelled says so instead.

A list in an answer (a template, the slides of a presentation) is taken over by the code as it was written, see
written.py. The model says where it belongs, and what it takes the place of.

The page is Markdown: a title, a few words on what it's about, a heading for each subject, and a bullet for each
point, with others under it. A line under another one has two spaces in front for each level.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import re

from written import CHANGES, LABEL, PARAGRAPH, Written, block, depth, is_part, label, part, words

LONGEST = 14000         # characters. A longer page gets its longest section shortened
SAID_CHARS = 6000       # of one message, such as a long text in the quick bar, that the model sees
SHORT = 150             # characters: "Create a slide layout for this presentation"
MAX_EDITS = 12          # in one go
MOST_SECTIONS = 6       # with more, the lines are put under fewer headings: a small model makes one for each detail
_COMMON = words("the and for with this that section part list help structure create make write you your")
DEEPEST = 3             # levels under a point
_EXAMPLE = re.compile(r"\s*\((?:e\.g\.|for example|such as)[^()]*(?:\([^()]*\)[^()]*)*\)")
AI = "AI"               # what the assistant is called on the page, whatever its name is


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
    """A line that says what is so, and not who said it ("Gemma suggested that X" becomes "X"). "" for one that
    only says that something was asked. The model is told to write it like that, and forgets it now and then."""
    # (not in "Hey Gemma", and not when it's a language model with that name: "Gemma 4", "the Gemma models")
    text = re.sub(rf"(?<!hey )(?<!google )(?<!google's )\b{re.escape(name)}\b(?![\s-]*\d|\s+(?:language )?models?\b)", AI, text, flags=re.I)
    label = m[0] if (m := LABEL.match(text)) else ""
    who = rf"(?:the )?(?:{re.escape(user)}|user|{AI}|assistant)"
    said = text[len(label):]
    if re.search(rf"\b(?:the|this) conversation\b|\buser (?:is |was )?request|\b{AI}(?:'s)? (?:response|answer)|\(content from", said, re.I) or re.search(r"\b(?:template|outline|layout|list|structure|overview|draft)\b.{0,60}\b(?:was|were|has been|is|are) (?:provided|given|created|"
                 r"requested|suggested|proposed|needed|required)\b", said, re.I):
        return ""  # the list itself is there
    if re.match(r"(?:a|the|one) question\b.*\b(?:asked|raised|answered)\b", said, re.I) or re.match(rf"{who} (?:has |also )*(?:asked|asks|greeted|thanked|wondered)\b", said, re.I) or (
            re.fullmatch(rf"\*\*{who}:?\*\*:?\s*", label, re.I) and said.endswith("?")):
        return ""
    said = re.sub(rf"^{who} (?:has |also |then )*(?:said|says|explained|explains|noted|notes|mentioned|mentions|stated|states|confirmed|"
                  r"confirms|answered|replied|suggested|suggests|recommended|recommends|advised|advises|decided)(?: that\b| to\b|:)?\s+", "", said, flags=re.I)
    if m := re.match(rf"(?:the )?(?:user|{re.escape(user)}) (?:wants|needs|would like|plans|intends) to\s+", said, re.I):
        said = said[m.end():]  # (what it's for, and not that someone wants it)
        label = label or "**Goal:** "
        return label + said[:1].upper() + said[1:]
    if re.fullmatch(rf"\*\*(?:the )?(?:{AI}|assistant):?\*\*:?\s*", label, re.I):
        label = ""
    return label + (said[:1].upper() + said[1:] if said != text[len(label):] else said)


class Document:
    def __init__(self, title="", sections=(), lists=()):
        """lists: the headings of the sections that were taken over from an answer."""
        self.title, self.lists = title, set(lists)
        self.sections = [(heading, list(lines)) for heading, lines in sections]  # lines without their "- "

    @classmethod
    def parse(cls, text):
        """From Markdown, also when you've changed the file yourself."""
        doc = cls()
        for raw in text.splitlines():
            ln = raw.strip()
            if m := re.match(r"#\s+(.*)", ln):
                doc.title = doc.title or m[1].strip()
            elif m := re.match(r"##+\s+(.*)", ln):
                doc.sections.append((m[1].strip(), []))
            elif ln and not re.fullmatch(r"_.*_", ln):  # (the line under the title that says when it was)
                m = re.match(r"[-*\u2022]\s+(.*)", ln)
                if not doc.sections:
                    doc.sections.append(("Notes" if m else "", []))
                raw = raw.expandtabs(4)
                deep = "  " * min(DEEPEST, (len(raw) - len(raw.lstrip())) // 2)
                doc.sections[-1][1].append(deep + (m[1] if m else PARAGRAPH + ln))
        doc.lists = {h for h, some in doc.sections if sum(map(bool, map(depth, some))) > len(some) / 2}  # (the best guess)
        doc._tidy()
        return doc

    def _tidy(self):
        self.sections = [(h, lines) for h, lines in self.sections if lines]

    def __bool__(self):
        return bool(self.sections)

    def lines(self):
        return [ln for _, lines in self.sections for ln in lines]

    def intro(self):
        return next((lines[0].removeprefix(PARAGRAPH) for h, lines in self.sections if not h and lines), "")

    def without(self, gone):
        """A new document without the lines that gone(line) is true for, and what's under them."""
        doc = Document(self.title, lists=self.lists)
        for heading, lines in self.sections:
            kept, i = [], 0
            while i < len(lines):
                if gone(lines[i]):
                    i = block(lines, i)
                else:
                    kept.append(lines[i])
                    i += 1
            doc.sections.append((heading, kept))
        doc._tidy()
        return doc

    def markdown(self, note="", keep=None):
        """note: a line under the title. keep(lines) returns the lines to show, if not all of them."""
        doc = self
        if keep is not None:
            kept = set(keep(self.lines()))
            doc = self.without(lambda ln: ln not in kept)
        parts = [f"# {self.title or 'Conversation'}"] + ([f"_{note}_"] if note else [])
        for heading, lines in doc.sections:
            text = ""
            for ln in lines:
                deep, said = "  " * depth(ln), ln.strip()
                text += f"\n{deep}{said.removeprefix(PARAGRAPH)}\n\n" if said.startswith(PARAGRAPH) else f"{deep}- {said}\n"
            text = re.sub(r"\n{3,}", "\n\n", text).strip("\n")
            parts.append(f"## {heading}\n\n{text}" if heading else text)
        return "\n\n".join(parts) + "\n"

    def is_list(self, heading):
        """Is this section a list from an answer, rather than loose points?"""
        return heading in self.lists

    def numbered(self, about=""):
        """The lines with their numbers, for the model, and which numbers it can change. Of a list that was taken
        over from an answer, that's only what the words in about are about; of the rest it sees what there is."""
        out, n, open_ = [], 0, []
        for heading, lines in self.sections:
            if heading:
                out.append(f"## {heading}")
            shown = not self.is_list(heading)
            for i, ln in enumerate(lines):
                n += 1
                if not depth(ln) and self.is_list(heading):
                    p = part(ln.split(":")[0])
                    shown = bool(p and re.search(rf"\b{p[0]}\s+{p[1]}\b", about, re.I))
                if not heading:
                    continue  # (what it's about is asked for separately)
                if shown:
                    open_.append(n)
                    out.append(f"{'  ' * depth(ln)}[{n}] {ln.strip().removeprefix(PARAGRAPH)}")
                elif not depth(ln):
                    out.append(f"{ln.strip()[:120]}{' (with details)' if block(lines, i) > i + 1 else ''}")
        return "\n".join(out), open_

    def find(self, which):
        """(the lines, the number) of slide 5, say, or None. When there are more, the newest list has it."""
        return next(((some, i) for _, some in reversed(self.sections) for i, ln in enumerate(some) if is_part(ln, which)), None)

    def edited(self, title, changes, new, intro=""):
        """A new document with these changes. One that makes no sense is skipped."""
        def flat(text):
            return " ".join(str(text or "").split())

        def line(text):
            text = re.sub(r"^(?:\[\d+\]\s*|[-*\u2022]\s+|#+\s*)+", "", flat(text)).removesuffix(" (with details)")
            text = re.sub(r"^([A-Z][\w'-]*(?: [\w'-]+){0,3}:)(?= )", r"**\1**", text)  # (it forgets that sometimes)
            text = re.sub(r"^(\*\*[^*]+:\*\* )([a-z])(?=[a-z]* )", lambda m: m[1] + m[2].upper(), text)
            return text

        def split(text):
            """A line with two labels in it is two points."""
            return re.split(r"(?<=[.;!?]) (?=\*\*[A-Z][^*]{1,40}:\*\* )", text)
        before = self.lines()
        now = dict(enumerate(before, 1))
        added, under = [], [h for h, some in self.sections for _ in some]
        for c in changes[:MAX_EDITS]:
            number, text = c.get("line"), line(c.get("text"))
            if number in now and text:
                old = before[number - 1]
                text, *more = split(text)
                added += [(under[number - 1] or "Notes", line(t)) for t in more]
                paragraph = old.strip().startswith(PARAGRAPH)
                if paragraph or _same_point(old.strip(), text):
                    now[number] = "  " * depth(old) + (PARAGRAPH if paragraph else "") + text
                else:  # a small model also writes something new over a line about something else
                    added.append((under[number - 1] or "Notes", text))
        added += [(flat(n.get("section")).strip("# ").removeprefix("New Section: ") or "Notes", line(t))
                  for n in new[:MAX_EDITS] for t in split(line(n.get("text")))]
        doc, n, seen = Document(flat(title).strip("# ") or self.title, lists=self.lists), 0, set()

        listed = " ".join([intro or self.intro(), *(ln for h, some in self.sections if self.is_list(h) for ln in [h, *some])])
        known, listed = words(listed), listed.lower() if self.lists else ""

        def says_more(text):
            """Not only in other words what a list from an answer, or the text above it, says already."""
            said = words(LABEL.sub("", text))
            return bool(said) and not (listed and len(said & known) >= 0.6 * len(said) and all(f in listed for f in _facts(text)))

        def once(text):
            """Not when it's there already, also when only the label is different (in a sentence, not for a date)."""
            said = LABEL.sub("", text)
            key = re.sub(r"\W+", " ", said if len(said.split()) > 4 else text).strip().lower()
            return key and key not in seen and not seen.add(key)
        for heading, some in self.sections:
            kept = [now[n + i + 1] for i in range(len(some))]
            n += len(some)
            # (what's in a list may say the same thing twice, such as "**Focus:** ..." under two slides)
            doc.sections.append((heading, [t for i, t in enumerate(kept) if depth(t) or block(kept, i) > i + 1 or once(t)]))
        for heading, text in added:
            if re.search(r"\bconversation\b", heading, re.I):
                heading = "Background"
            if says_more(text) and once(text):
                old = next(((some, i) for _, some in doc.sections for i, ln in enumerate(some) if _moved(ln, text)), None)
                if old:
                    old[0][old[1]] = text
                    continue
                which = part(heading) or part(label(text))
                if which and (found := doc.find(which)):  # it's about slide 5, which is there already
                    some, i = found
                    some.insert(block(some, i), "  " * (depth(some[i]) + 1) + text)
                    continue
                place = next((some for h, some in doc.sections if h.lower() == heading.lower()), None)
                if place is None:
                    place = []
                    doc.sections.append((heading, place))
                place.append(text)
        if intro := flat(intro):
            doc.sections = [("", [PARAGRAPH + intro]), *((h, some) for h, some in doc.sections if h)]
        doc._join()
        doc._tidy()
        return doc

    def _join(self):
        """Points with the same label in one section become one point, with what they say under it. One that only
        says what another says as well goes."""
        def cap(text):
            return text[:1].upper() + text[1:]
        for heading, some in self.sections:
            i = 0
            while i < len(some) and not self.is_list(heading):
                name, bold = label(some[i]), LABEL.match(some[i])
                if name and not depth(some[i]):
                    end = block(some, i)
                    same = [j for j in range(end, len(some)) if not depth(some[j]) and label(some[j]) == name and block(some, j) == j + 1]
                    if same or end > i + 1:
                        kids = [some[i][bold.end():], *(ln[2:] for ln in some[i + 1:end]), *(some[j] for j in same)]
                        said = []
                        for text in (LABEL.sub("", t) if label(t) == name else t for t in kids):
                            at = next((n for n, old in enumerate(said) if _repeats(old, text)), None)
                            if at is None:
                                said += [cap(text)] if text else []
                            elif len(text) >= len(said[at]):
                                said[at] = cap(text)
                        rest = [ln for j, ln in enumerate(some) if j >= end and j not in same]
                        now = [f"{bold[0].strip()} {said[0]}"] if len(said) == 1 else [bold[0].strip(), *("  " + t for t in said)]
                        some[:] = [*some[:i], *now, *rest]
                i += 1
            if heading and some and re.fullmatch(LABEL, some[0]) and label(some[0]) == heading.lower() and block(some, 0) == len(some):
                some[:] = [ln[2:] for ln in some[1:]]  # the heading says that already


def _repeats(a, b):
    """Does one of these say nothing that the other doesn't? Another number or name is something else."""
    if depth(a) or depth(b):
        return False
    short, long = sorted((a, b), key=len)
    return _overlap(short, long) >= 0.8 and all(f in long.lower() for f in _facts(short))


def _choose(ask, prompt, **fields):
    return ask(prompt, {"type": "object", "required": list(fields), "properties": fields})


def _put_under(ask, lines, i, new, asked):
    """Puts the lines of a list under line i, or among the points of a whole section when i is -1. What it's a
    better version of goes: a point with the same label, and what the model says it takes the place of."""
    def name(ln):
        return label(ln) or (PARAGRAPH if ln.strip().startswith(PARAGRAPH) else None)
    deep = depth(lines[i]) + 1 if i >= 0 else 0
    end = block(lines, i) if i >= 0 else len(lines)
    old, new = lines[i + 1:end], ["  " * min(DEEPEST, depth(ln) + deep) + ln.strip() for ln in new]
    tops = [j for j, ln in enumerate(old) if depth(ln) == deep]
    fresh = [ln for ln in new if depth(ln) == deep]
    names = {name(ln) for ln in fresh} - {None}
    gone = {j for j in tops if name(old[j]) in names}
    left = [j for j in tops if j not in gone]
    if left and CHANGES.search(asked):
        numbers = {"type": "array", "maxItems": len(left), "items": {"type": "integer", "enum": list(range(1, len(left) + 1))}}
        about = lines[i].strip("* ") if i >= 0 else "this part"
        found = _choose(
            ask, f"A document has these points about '{about}':\n" + "\n".join(f"[{n}] {old[j].strip()}" for n, j in enumerate(left, 1)) +
            f"\n\nThe user asked: {asked[:500]}\n\nThese new points were written for that:\n" +
            "\n".join(f"- {ln.strip()[:200]}" for ln in fresh) +
            "\n\nReturn 'replaced': the numbers of the old points that the new ones are a better version of. A point about "
            "something that the new ones don't deal with stays, so it isn't in the list.", replaced=numbers)
        gone |= {left[n - 1] for n in found.get("replaced") or [] if 0 < n <= len(left)}
    at = min(gone, default=len(old))

    def kept(first):
        return [ln for j in tops if j not in gone and (j < at) == first for ln in old[j:block(old, j)]]
    first = [ln for ln in new if name(ln) == PARAGRAPH and depth(ln) == deep]  # a paragraph comes before the points
    lines[i + 1:end] = [*first, *kept(True), *(ln for ln in new if ln not in first), *kept(False)]


def _overlap(a, b):
    a, b = words(a), words(b)
    return len(a & b) / max(1, min(len(a), len(b)))


def take_over(ask, doc, asked, found):
    """The document with the list from an answer in it, as it was written. asked: what the user said before it."""
    doc, new = Document(doc.title, doc.sections, doc.lists), found.lines
    blocks = [new[i:block(new, i)] for i, ln in enumerate(new) if not depth(ln)]
    which = part(asked) or part(found.title)
    if which and sum(part(b[0].split(":")[0]) is not None for b in blocks) < 2 and (place := doc.find(which)):
        _put_under(ask, *place, new, asked)  # a better slide 5
        return doc

    # is it about the same points as a list that's there already, such as the design of the same slides?
    def same(ln, top):
        if p := part(top.split(":")[0]):
            return is_part(ln, p) and _overlap(ln.partition(":")[2], top.partition(":")[2]) >= 0.5
        return bool(label(top)) and label(ln) == label(top)

    def there(lines, top):
        return next((i for i, ln in enumerate(lines) if not depth(ln) and same(ln, top)), None)
    count, lines = max(((sum(there(some, b[0]) is not None for b in blocks), some) for _, some in doc.sections), key=lambda c: c[0], default=(0, None))
    if count >= 2 and count >= len(blocks) / 2:
        for b in blocks:
            i = there(lines, b[0])
            if i is None:
                lines += b
            elif len(b) == 1 or CHANGES.search(asked):  # a new version of the list
                lines[i:block(lines, i)] = b
            else:
                _put_under(ask, lines, i, [ln[2:] for ln in b[1:]], asked)
        return doc

    # otherwise the model says where it belongs
    places, outline, heading = [], [], {"type": "string"}
    for h, some in doc.sections:
        if h:
            places.append((some, -1))
            outline.append(f"[{len(places)}] {h}")
            for i, ln in enumerate(some):
                if not depth(ln) and block(some, i) > i + 1:
                    places.append((some, i))
                    outline.append(f"  [{len(places)}] {ln.strip('* ')[:120]}")
    title, after, shown = found.title, len(doc.sections), "\n".join(f"{'  ' * depth(ln)}- {ln.strip()[:120]}" for ln in new if depth(ln) < 2)[:2500]
    if places:
        out = _choose(
            ask, "The parts of a document, each with a number:\n" + "\n".join(outline) +
            f"\n\nThe user asked: {asked[:500]}\n\nThis was written for that" + (f", about '{title}'" if title else "") + f":\n{shown}\n\n"
            "It has to go in the document, in one place. Return:\n"
            "- 'place': the number of the part that it's a new version of, or that it works out in detail. 0 when it's "
            "about something that has no part yet.\n"
            "- 'heading': two to five words that say what it's about, as the heading of a new part.",
            place={"type": "integer", "enum": list(range(len(places) + 1))}, heading=heading)
        title = title or str(out.get("heading") or "")
        if 0 < (out.get("place") or 0) <= len(places):
            some, i = places[out["place"] - 1]
            # (it likes to pick a place, so one list only goes in another when that's sure)
            if CHANGES.search(asked) if i < 0 else len(words(some[i]) & words(f"{title} {asked}") - _COMMON) >= 2:
                _put_under(ask, some, i, new, asked)
                return doc
            after = next(n for n, s in enumerate(doc.sections, 1) if s[1] is some)  # then it comes right after that
    elif not title:
        title = str(_choose(ask, f"The user asked: {asked[:500]}\n\nThis was written for that:\n{shown}\n\nReturn 'heading': two to five "
                            "words that say what it's about, as a heading.", heading=heading).get("heading") or "")
    title = " ".join(title.split()).strip("# ") or "Notes"
    lines = next((some for h, some in doc.sections if h.lower() == title.lower()), None)
    if lines is None:
        doc.sections.insert(after, (title, list(new)))
        doc.lists.add(title)
    else:
        _put_under(ask, lines, -1, new, asked)
    return doc


def update(ask, doc, said, user, name):
    """The document with a new piece of the conversation worked into it.

    ask(prompt, schema) calls the model. said: [(who, words)]."""
    rest, asked, lists = [], "", 0
    for who, text in said:
        if who == user:
            asked = text
        elif found := Written(text):
            doc = take_over(ask, doc, asked, found)
            lists += 1
            # what's around a list is mostly "I can certainly help" and "Which one do you want to start with?"
            more = [ln for ln in found.rest.split("\n") if re.search(r"\d", ln) and not ln.endswith(("?", ":"))]
            text = "\n".join([*more, f"(A list about {found.title or 'this'}, which is in the document already.)"])
        rest.append((who, text))
    if lists and doc.intro() and lists == sum(who != user for who, _ in said) and all(len(t) < SHORT for who, t in said if who == user):
        return doc  # there's nothing in it besides the lists
    called = {user: "User", name: AI}
    conversation = "\n".join(f"{called.get(who, who)}: {t if len(t) <= SAID_CHARS else t[:SAID_CHARS] + ' ...'}" for who, t in rest)
    numbered, count = doc.numbered(conversation)
    schema = {"type": "object", "required": ["new", "title"], "properties": {
        "new": {"type": "array", "maxItems": MAX_EDITS, "items": {
            "type": "object", "required": ["section", "text"], "properties": {"section": {"type": "string"}, "text": {"type": "string"}}}},
        "title": {"type": "string"}}}
    if count:  # in this order, so it looks at what's there before it adds anything
        number = {"type": "integer", "enum": count}
        schema["required"] = ["changes", *schema["required"]]
        schema["properties"] = {
            "changes": {"type": "array", "maxItems": MAX_EDITS, "items": {
                "type": "object", "required": ["line", "text"], "properties": {"line": number, "text": {"type": "string"}}}},
            **schema["properties"]}
    prompt = (
        f"You keep one document with what came out of a conversation between a user ({user}) and an AI. It reads like "
        "notes on the subjects themselves: someone who wasn't there can use it, and doesn't notice that it was a "
        "conversation.\n\n"
        + (f"The document now, with a number for each line:\n<document>\n{numbered}\n</document>\n\n" if doc else "The document is still empty.\n\n") +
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
    new = doc.edited(out.get("title"), changes, new, doc.intro())
    return new if new.intro() and new.title == doc.title or not new else introduced(ask, new, next((t for who, t in said if who == user), ""))


def introduced(ask, doc, asked):
    """The document with a sentence or two at the top on what it's about."""
    parts = "\n".join(f"## {h}\n" + "\n".join(f"- {ln.strip()[:150]}" for ln in some if not depth(ln)) for h, some in doc.sections if h)
    text = str(_choose(ask, f"This is a document with the title '{doc.title}':\n\n{parts[:4000]}\n\nIt started with this request: {asked[:1000]}\n\nReturn 'about': one or two short sentences for "
                       "the top of it, that say what the whole document is about and what it's for, such as 'A plan for moving to a new house in June, with "
                       "the costs and who does what.' Don't mention the user. No details, because they come after it.", about={"type": "string"}).get("about") or "")
    if not text.strip() or re.search(rf"\b(?:conversation|user|{AI})\b", text):
        return doc
    return doc.edited(doc.title, [], [], text)


def grouped(ask, doc):
    """The document with its points under fewer headings, when there are too many. The model only gives the
    numbers of the points for each heading, so the points themselves stay as they are. A section that's a list
    from an answer stays too."""
    loose = [(h, some) for h, some in doc.sections if h and not doc.is_list(h)]
    if len(loose) <= MOST_SECTIONS:
        return doc
    points = [(h, some[i:block(some, i)]) for h, some in loose for i, ln in enumerate(some) if not depth(ln)]
    count = len(points)
    fewer = max(3, min(MOST_SECTIONS - 1, count // 4))
    schema = {"type": "object", "required": ["sections"], "properties": {"sections": {
        "type": "array", "minItems": 2, "maxItems": fewer, "items": {"type": "object", "required": ["heading", "lines"], "properties": {
            "heading": {"type": "string"},
            "lines": {"type": "array", "items": {"type": "integer", "enum": list(range(1, count + 1))}, "maxItems": count}}}}}}
    prompt = (
        "These are the lines of a document, each with a number:\n\n" + "\n".join(f"[{i}] {' '.join(p)}" for i, (_, p) in enumerate(points, 1)) +
        f"\n\nPut them under at most {fewer} headings, so that it's easy to read. Return 'sections': for each one a short, broad "
        "'heading' and the numbers of its 'lines'. Different subjects, such as a trip and a computer, never share a heading. "
        "Each line goes under one heading, and none is left out.")
    sections, placed = [], set()
    for found in ask(prompt, schema).get("sections") or []:
        numbers = sorted({n for n in found.get("lines") or [] if n not in placed and 0 < n <= count})
        heading = " ".join(str(found.get("heading") or "").split()).strip("# ")
        if numbers and heading:
            placed.update(numbers)
            sections.append((heading, [ln for n in numbers for ln in points[n - 1][1]]))
    for n, (heading, p) in enumerate(points, 1):  # what it left out stays under the heading it had
        if n not in placed:
            same = next((some for h, some in sections if h.lower() == heading.lower()), None)
            if same is None:
                sections.append((heading, list(p)))
            else:
                same += p
    first = next(i for i, s in enumerate(doc.sections) if any(s[1] is some for _, some in loose))
    rest = [s for s in doc.sections if not any(s[1] is some for _, some in loose)]
    new = Document(doc.title, [*rest[:first], *sections, *rest[first:]], doc.lists)
    new._join()
    new._tidy()
    return new if len(new.sections) < len(doc.sections) else doc


def _facts(line):
    """The names, numbers, dates and codes in a line."""
    said = LABEL.sub("", line)
    return {w.lower() for i, w in enumerate(re.findall(r"\w+(?:[.,:]\d+)*", said)) if re.search(r"\d", w) or i and w[0].isupper()}


def fitted(doc, longest):
    """The document made to fit, without the model: the examples and then the deepest points go, from the longest
    list first."""
    doc = Document(doc.title, doc.sections, doc.lists)
    while len(doc.markdown()) > longest:
        for _, some in sorted((s for s in doc.sections if doc.is_list(s[0])), key=_size, reverse=True):
            fewer = [_EXAMPLE.sub("", ln) for ln in some]
            if fewer == some and max(map(depth, some)) > 0:
                fewer = [ln for ln in some if depth(ln) < max(map(depth, some))]
            if fewer != some:
                some[:] = fewer
                break
        else:
            break
    return doc


def _size(section):
    return sum(map(len, section[1]))


def shorten(ask, doc, sent=LONGEST):
    """The document with its longest section said in fewer words, when it has become too long. The other
    sections stay as they are, and so does each line with a name or a number that would get lost.
    sent: how much of it can go to the model each time (see fitted)."""
    if len(doc.markdown()) > LONGEST:
        doc = fitted(doc, LONGEST)
    if len(doc.markdown()) <= sent or len(fitted(doc, sent).markdown()) <= sent:
        return doc
    flat = [i for i, (h, some) in enumerate(doc.sections) if h and h not in doc.lists and not any(map(depth, some))]
    if not flat:
        return doc
    i = max(flat, key=lambda i: _size(doc.sections[i]))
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
    return Document(doc.title, [*doc.sections[:i], (heading, new), *doc.sections[i + 1:]], doc.lists)


def points(doc):
    """The page as separate points in plain text, each one complete by itself: [(heading, point)]."""
    def plain(ln):
        return ln.strip().removeprefix(PARAGRAPH).replace("**", "")
    out = []
    for heading, lines in doc.sections:
        for i, ln in enumerate(lines):
            if not heading or depth(ln):  # (the introduction says nothing new)
                continue
            under = [plain(t) for t in lines[i + 1:block(lines, i)]]
            if under and LABEL.fullmatch(ln.strip()) and not doc.is_list(heading):  # points with one label
                out += [(heading, f"{plain(ln)} {t}") for t in under]
            else:
                out.append((heading, plain(ln) + (" " if plain(ln).endswith(":") else ": ") + "; ".join(under) if under else plain(ln)))
    return out


def news(before, after):
    """(the points that are new on the page, the ones that are no longer on it), in plain text. A list that was
    taken over as a whole is one point."""
    def key(text):
        return re.sub(r"\W+", " ", text).strip().lower()
    old, now = points(before), points(after)
    had, has = {key(t) for _, t in old}, {key(t) for _, t in now}
    new, whole = [], set()
    for heading, text in now:
        if key(text) in had or heading in whole:
            continue
        if after.is_list(heading) and not any(key(t) in had for h, t in now if h == heading):
            whole.add(heading)
            text = f"{heading}: " + "; ".join(ln.replace("**", "").removeprefix(PARAGRAPH).strip(" :") for h, some in after.sections
                                              if h == heading for ln in some if not depth(ln))
        new.append(text)
    return new, [t for _, t in old if key(t) not in has]
