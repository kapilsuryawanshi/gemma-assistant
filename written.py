"""Lists in an answer (a template, an outline, the slides of a presentation), taken over in the conversation
document as they were written.

A small model that puts such a list in its own words leaves half of it out. So the code takes the list over, and
the model only says where it belongs (see document.py). A list about something that's in the document already
goes to where that is: a better version of slide 5 goes under slide 5.

A line is a text with two spaces in front for each level it's under another line. One that starts with PARAGRAPH
isn't a bullet.
"""

import re

PARAGRAPH = "\u00b6 "
LEAST = 3               # fewer bullets than this aren't a list, only a way to say something
LABEL = re.compile(r"^\*\*[^*]+\*\*:?\s*")
_BULLET = re.compile(r"^(\s*)(?:[-*\u2022+]|\d{1,2}[.)])\s+(.*)")
_HEADING = re.compile(r"^\s*(#{1,6})\s+(.*)|^\s*\*\*([^*]{3,90})\*\*:?\s*$")
_PART = re.compile(r"\b(slide|step|section|chapter|part|phase|day|week|option|question|module|lesson|stage|item|point)\s+#?(\d{1,3})\b", re.I)
_OF_THE_CHAT = re.compile(r"\s*\((?=[^()]*\b(?:previous|above|earlier|last|detailed|provided)\b)[^()]*\b(?:response|answer|message|above|conversation|chat)\b[^()]*\)\.?"
                          r"|,?\s*\b(?:as|that was) (?:described|detailed|provided|mentioned|discussed|given) (?:above|previously|earlier|before|in (?:the|my) (?:previous|last|earlier) (?:response|answer|message))\b", re.I)
_LAYOUT_WORDS = re.compile(r"^(?:(?:the|a|an|my|here is|suggested|proposed|refined|revised|updated|improved|new|final|recommended)\s+)+|"
                           r"\s+(?:proposal|suggestions?|recommendations?)$", re.I)
CHANGES = re.compile(r"\b(?:refin|rewrit|rework|chang|updat|adjust|improv|shorten|simplif|expand|extend|revis|correct|fix|replac|add|remov|merg|mak(?:e|ing) (?:it|this|that|them|the))", re.I)


def depth(line):
    return (len(line) - len(line.lstrip(" "))) // 2


def label(line):
    """The bold words a line starts with, to compare."""
    m = LABEL.match(line.strip())
    return re.sub(r"\W+", " ", m[0]).strip().lower() if m else ""


def words(text):
    return {w for w in re.findall(r"[^\W_]+", text.lower()) if len(w) > 2 or w.isdigit()}


def part(text):
    """("slide", 5) for 'Slide 5: Learnings', also when it isn't at the start. None when it's about more than one."""
    found = {(m[1].lower(), int(m[2])) for m in _PART.finditer(text)}
    return found.pop() if len(found) == 1 else None


def is_part(line, which):
    """Is this the line of slide 5 itself, not one that only mentions it?"""
    m = _PART.match(re.sub(r"^[\s*]+", "", line))
    return bool(m) and (m[1].lower(), int(m[2])) == which


def block(lines, i):
    """Where the lines under line i end."""
    end = i + 1
    while end < len(lines) and depth(lines[end]) > depth(lines[i]):
        end += 1
    return end


def _plain(formula):
    for name, sign in (("rightarrow", "\u2192"), ("to", "\u2192"), ("leq", "\u2264"), ("geq", "\u2265"), ("times", "\u00d7"), ("approx", "\u2248"), ("log", "log")):
        formula = re.sub(rf"\\{name}\b", sign, formula)
    return formula if "\\" not in formula else f"${formula}$"


def clean(text):
    """A line as it should be in a document: the same kind of label everywhere, and nothing about the chat."""
    text = _OF_THE_CHAT.sub("", " ".join(text.split()))
    text = re.sub(r"\$((?!\d)[^$\n]{1,60})\$", lambda m: _plain(m[1]), text)  # $O(n^2)$ and $\\rightarrow$
    text = re.sub(r"^\*([^*]+?):?\*(:?)\s+", lambda m: f"**{m[1]}:** ", text)            # *Focus:* text
    text = re.sub(r"^\*\*([^*]+?):?\*\*:?\s+(?=\S)", lambda m: f"**{m[1]}{'' if m[1][-1] in '?!.' else ':'}** ", text)  # **Focus**: text
    text = re.sub(r"^([A-Z][\w'/&-]*(?: [\w'/&()-]+){0,4}:)(?= )", r"**\1**", text)
    return re.sub(r"^([A-Z][^:*.]{1,60}:)$", r"**\1**", text.strip())


def heading(text):
    text = re.sub(r"^\d+[.)]\s+", "", " ".join(text.split()).replace("**", "").strip("# :"))
    short = _LAYOUT_WORDS.sub("", text).strip()
    return short[:1].upper() + short[1:] if short else text


class Written:
    """The list in an answer. title: what it's about ("" if the answer doesn't say), lines: the list,
    rest: the answer without it."""

    def __init__(self, answer):
        self.title, self.lines, rest = "", [], []
        raw = [ln for ln in re.sub(r"```.*?(?:```|\Z)", "", answer, flags=re.S).split("\n")
               if ln.strip() and not re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", ln)]
        heads = [len(m[1]) if m[1] else 7 for ln in raw if not _BULLET.match(ln) and (m := _HEADING.match(ln))]
        top = min(heads, default=0)
        one = heads.count(top) == 1  # then that's the title of all of it
        levels, base, last, steps = [], -1, "", [0]  # levels: the headings above this line
        for i, ln in enumerate(raw):
            if m := _BULLET.match(ln):
                indent = len(m[1].expandtabs(4))
                if last != "bullet":
                    steps = [indent]
                else:
                    while len(steps) > 1 and indent < steps[-1]:
                        steps.pop()
                    if indent > steps[-1]:
                        steps.append(indent)
                self.lines.append("  " * (base + len(steps)) + clean(m[2]))
                last = "bullet"
            elif m := _HEADING.match(ln):
                level, text = (len(m[1]), m[2]) if m[1] else (7, m[3])
                last = "heading"
                if level == top and one and not self.lines:
                    self.title = heading(text)
                    continue
                while levels and levels[-1] >= level:
                    levels.pop()
                levels.append(level)
                base = len(levels) - 1
                self.lines.append("  " * base + f"**{heading(text)}**")
            elif last == "heading" and i + 1 < len(raw) and not ln.strip().endswith(("?", ":")) and not re.match(r"\s*(?:here|i|i'\w+|sure|certainly|below)\b", ln, re.I):
                self.lines.append("  " * (base + 1) + PARAGRAPH + clean(ln))
                last = "text"
            else:
                if last == "bullet" and ln.startswith("  "):  # a bullet that goes on on the next line
                    self.lines[-1] += " " + clean(ln)
                    continue
                rest.append(ln.strip())
                last = "text"
        self._under_headings()
        self._nested()
        for ln in [ln for ln in rest if self.lines and re.match(r"\*\*[^*]+:\*\*\s", ln) and not ln.endswith("?")]:
            rest.remove(ln)  # "**Goal:** ..." under the list
            self.lines.append(clean(ln))
        bullets = sum(1 for ln in self.lines if not ln.lstrip().startswith(PARAGRAPH))
        if bullets < LEAST:
            self.title, self.lines, rest = "", [], [answer]
        self.rest = "\n".join(rest)

    def __bool__(self):
        return bool(self.lines)

    def _under_headings(self):
        """A heading that nothing is under is a line of its own; one that only holds the others isn't needed."""
        out = [ln for i, ln in enumerate(self.lines)
               if not re.fullmatch(r"\*\*[^*]+\*\*", ln.strip()) or block(self.lines, i) > i + 1 or "**Title:**" in ln or ":" in ln]
        tops = [i for i, ln in enumerate(out) if depth(ln) == 0]
        for i in reversed(tops):
            kids = [ln for ln in out[i + 1:block(out, i)] if depth(ln) == 1]
            if len(kids) >= LEAST and sum(bool(_PART.match(k.strip(" *"))) for k in kids) > len(kids) / 2:
                out[i:block(out, i)] = [ln[2:] for ln in out[i + 1:block(out, i)]]
        for i, ln in enumerate(out):  # "Slide Title Suggestion: Hard Problems" is a point, not a heading
            what, _, text = ln.strip("* ").partition(": ")
            if text and re.fullmatch(r"\*\*[^*]+\*\*", ln.strip()) and heading(what) != what and block(out, i) == i + 1:
                out[i] = "  " * depth(ln) + f"**{heading(what)}:** {text}"
        tops = [i for i, ln in enumerate(out) if depth(ln) == 0 and not ln.startswith(PARAGRAPH)]
        if len(tops) == 1 and sum(depth(ln) == 1 for ln in out[tops[0] + 1:]) >= LEAST:  # one that everything is under
            i, name = tops[0], out[tops[0]].strip("* ")
            under = [ln[2:] if depth(ln) else ln for ln in out[i + 1:]]
            what, _, text = name.partition(": ")
            self.title = self.title or heading(name)
            out[i:] = ([f"**{heading(what)}:** {text}"] if text and heading(what) != what else []) + under
        self.lines = out

    def _nested(self):
        """Sometimes everything is on one level: what comes after 'Slide 1' and before 'Slide 2' belongs under it."""
        if any(depth(ln) for ln in self.lines):
            return
        parts = [bool(_PART.match(ln.strip(" *"))) for ln in self.lines]
        if sum(parts) >= 2 and parts[0] and not all(parts):
            self.lines = [ln if p else "  " + ln for ln, p in zip(self.lines, parts)]
