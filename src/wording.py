"""Small helpers for the words it says and hears: greetings, using your name, and cleaning up what the
model writes before it's spoken or kept.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import re
from datetime import datetime

# Words that mean something may be wrong. It's told to be kind then, because a small model doesn't notice that
# by itself often enough.
SERIOUS = re.compile(
    r"\b(?:ill|illness|sick|sickness|fever|flu|unwell|not well|hurt|hurts|hurting|pain|painful|injur\w+|accident|hospital\w*|surgery|"
    r"emergency|doctor'?s?|medicines?|medication|pills?|diagnos\w+|cancer|tumou?r|heart attack|stroke|"
    r"miscarr\w+|pregnan\w+|die[ds]?|dying|dead|death|passed away|passed over|funeral|condolences|grie(?:f|v\w+)|suicid\w*|"
    r"kill(?:ing)? myself|hopeless|worthless|worr(?:y|ied|ying|ies)|afraid|scared|anxi\w+|panic\w*|"
    r"depress\w+|sad|cry|crying|upset|lonely|heartbroken|terrible|awful|miserable|"
    r"stress(?:ed|ful|ing)?|overwhelm\w+|burn(?:ed|t)?[ -]?out|exhausted|struggling|can't cope|failing|"
    r"ashamed|guilty|divorce\w*|break(?:ing)? up|broke up|laid off|layoffs?|fired|lost my|lose my|bad (?:news|day))\b", re.I)

QUESTION = re.compile(r"^\W*(?:(?:hey|ok|okay|so|and|please|gemma|jarvis)\W+)*(?:who|what|when|where|which|why|how|is|are|"
                      r"was|were|do|does|did|can|could|will|would|should|explain|tell me|describe|compare|define|"
                      r"calculate|convert|translate|spell|list|give me|summari[sz]e|help me)\b", re.I)

SMALL_QUESTION = re.compile(r"\b(?:how are you|how(?:'s| is) (?:it going|life|your)|how do you (?:feel|do)|what'?s up|"
                            r"are you (?:there|ok|okay|awake)|(?:tell me|make) (?:a joke|something funny))\b", re.I)

CONTEXT_ECHO = re.compile(r"^\s*\[(?:time:|background|current date and time)[^\]]*\]\s*", re.I)
NOTE_STARTS = ("[time:", "[background", "[current date and time")

# A reply that reads out the app's background note instead of answering: "It is 12:20 PM on
# Wednesday... Kapil is interested in... The reminder for... is set for...". These are kept out of
# the history sent to the model, because a small model copies its own earlier replies and would
# start every answer that way.
RECITAL = re.compile(r"^\s*(?:it(?:'s| is)|the (?:time|date) is|today is)\s+(?:now\s+)?"
                     r"\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?\s+on\b", re.I)
RECITAL_HINTS = ("the conversation covered", "the screenshot you mentioned", "the reminder for",
                 "is set for", "you mentioned", "is working on")


def is_serious(*texts):
    """Does this call for kindness: illness, loss, worry, stress or bad news?"""
    return any(SERIOUS.search((t or "").replace("\u2019", "'")) for t in texts)


def is_question(text):
    """Is something asked for, rather than told? Not 'how are you?'."""
    if SMALL_QUESTION.search(text.replace("\u2019", "'")):
        return False
    return "?" in text or bool(QUESTION.match(text))


def is_recital(text):
    t = (text or "").strip()
    if RECITAL.match(t):
        return True
    low = t.lower()
    return sum(h in low for h in RECITAL_HINTS) >= 2


def strip_context_echo(fragments):
    """Pass a streamed reply through, minus a copied '[Time: ...]' or '[Background ...]' note.

    Small models sometimes repeat the bracketed context note the app puts with each message: at the
    start of the reply, or after the answer. From a '[' on, the text is held back only while it could
    still be that note. A note at the start is dropped, and the answer after it is kept. One that
    comes later ends the reply, because nothing useful follows it."""
    held, started = "", False
    for frag in fragments:
        held += frag
        while held:
            at = held.find("[")
            if at < 0:
                started = started or bool(held.strip())
                yield held
                held = ""
                break
            if at:
                started = started or bool(held[:at].strip())
                yield held[:at]
                held = held[at:]
            low = held.lower()
            if any(low.startswith(p) for p in NOTE_STARTS):
                if started:
                    return
                if "]" not in held:
                    if len(held) > 600:  # no closing bracket: it wasn't the note after all
                        started = True
                        yield held
                        held = ""
                    break
                held = CONTEXT_ECHO.sub("", held, count=1)  # drop it, keep the rest
            elif any(p.startswith(low) for p in NOTE_STARTS):
                break  # too short to tell
            else:
                started = True
                yield held[0]
                held = held[1:]
    if held and not (started and any(held.lower().startswith(p) for p in NOTE_STARTS)):
        yield held


# Closing lines that say nothing: "How may I help you?", "Is there anything else I can do for you?", "Let me know if
# you need anything else." An offer of something real ("Would you like a reminder at 5?") isn't one.
_MORE = r"(?:any(?:thing|one)?(?: else| more)?|(?:any |some )?(?:further|more|other|additional)|help|assistance)"
OFFER = re.compile(
    r"^(?:(?:and|so|now|please|otherwise|in the meantime),? )?(?:"
    r"(?:how|what)(?: else)? (?:can|may|could|might|should) i (?:help|assist|do for|be of (?:help|service|assistance))"
    r"(?: to)?(?: you)?(?: with)?(?: (?:today|now|next|further|else|tonight|this (?:morning|afternoon|evening)))*|"
    r"(?:is|was) there (?:anything|something)(?: else| more| specific| in particular)?\b.*\b(?:help|assist|do for you|you(?:'d| would)? (?:need|like))\b.*|"
    r"(?:do you need|can i help(?: you)? with|would you like(?: any)?(?: help with)?) (?:anything|something)(?: else| more)?(?: today| from me)?|"
    r"anything else(?: (?:i can|you need)\b.*)?|"
    r"(?:just |please )?(?:let me know|feel free to (?:ask|reach out|let me know)|do(?:n't| not) hesitate to (?:ask|reach out))"
    rf"(?: if (?:you|there(?:'s| is)) .*\b{_MORE}\b.*| if i can (?:help|assist|be of).*| anytime| any time)?|"
    rf"(?:if you|should you) (?:need|have|want|require) {_MORE}\b.*\b(?:let me know|ask|here|tell me)\b.*|"
    r"i(?:'m| am) (?:always )?(?:here|ready|at your (?:service|disposal))(?: (?:to help|to assist|if|when|whenever)\b.*)?"
    r")[.!? ]*$", re.I)
_OFFER_STARTS = ("and", "so", "now", "please", "otherwise", "in the meantime", "how", "what", "is there", "was there", "do you need",
                 "can i help", "would you like", "anything else", "just let", "just feel", "let me know", "feel free", "don't hes",
                 "do not hes", "if you", "should you", "i'm ", "i am ")

# A question to you after a complete answer: "Which skill would you like to focus on?" With fewer words than this
# in front, the reply may be nothing but that question, and it stays. So does one it says that it needs.
ANSWERED = 25
_ASK_STARTS = ("which", "do ", "does", "did ", "are ", "is ", "have ", "has ", "can ", "could", "would", "will ", "shall", "should", "may i",
               "when", "where", "who", "why", "to ", "for ", "or ")
_NEEDS = re.compile(r"\b(?:i(?:'ll| will)? (?:first )?need|depends? on|before i|clarif\w+|specify|(?:more|further|some) (?:details?|information|context)|"
                    r"do you mean|did you mean)\b", re.I)
# "Quiz me", "ask me some questions first": then a question is what you asked for
WANTS_QUESTIONS = re.compile(r"\bask me\b|\bquiz|\bquestions?\b|\binterview|\bbrainstorm|\briddle|\btrivia|\brole.?play", re.I)


def tacked_on(sentence, before):
    """Is this last sentence a question that the answer before it doesn't need?"""
    before = before.replace("\u2019", "'")
    return (sentence.rstrip(" \n*_\"").endswith("?") and len(before.split()) >= ANSWERED
            and not _NEEDS.search(before[-200:] + " " + sentence.replace("\u2019", "'")))


def without_question(text):
    """A finished answer, minus the questions to you at its end; whether there were any."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    end = len(parts)
    while end and parts[end - 1].rstrip("*_\" ").endswith("?"):
        end -= 1
    rest = text.strip()
    for part in reversed(parts[end:]):
        rest = rest[:rest.rindex(part)].rstrip()
    return rest, end < len(parts)


def without_offers(fragments, questions=True):
    """Pass a streamed reply through, minus a standard offer to help at its very end (OFFER). Without questions,
    also minus the ones it tacked on after a complete answer (tacked_on).

    A sentence is held back only while it could still be one. An offer with something after it stays: it
    may be part of a letter. So does one that is the whole reply."""
    held, offers, said, passing, last, text = "", "", False, False, "", ""
    starts = _OFFER_STARTS if questions else _OFFER_STARTS + _ASK_STARTS

    def leave_out(sentence):
        return OFFER.match(sentence) or not questions and tacked_on(sentence, text)
    for frag in fragments:
        out = ""
        for ch in frag:
            ends = ch == "\n" or ch.isspace() and last in ".!?"
            last = ch
            if passing:
                out += ch
                text += ch
                passing = not ends
                continue
            held += ch
            low = held.strip("*_ \n").lower().replace("\u2019", "'")
            if not low:
                continue
            if ends and leave_out(low):
                offers, held = offers + held, ""
            elif ends or not any(low.startswith(s) or s.startswith(low) for s in starts):
                text += offers + held
                out, offers, held, passing = out + offers + held, "", "", not ends
        if out:
            said = said or bool(out.strip())
            yield out
    if held.strip() and not leave_out(held.strip("*_ \n").replace("\u2019", "'")) or not said:
        held = offers + held
        if held:
            yield held


def clean_for_speech(text):
    text = re.sub(r"[*_#`>~]+", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.strip()


class ReadAloud:
    """Turns a written answer, as it's being written, into sentences to say out loud: without the
    marks of headings and lists, and without code blocks (they're only useful to look at)."""

    MARK = re.compile(r"^\s*(?:#{1,6}|[-*\u2022]|\d+[.)])\s+")
    END = re.compile(r"(?<=[.!?])\s+")

    def __init__(self):
        self.line, self.in_code = "", False

    def feed(self, fragment):
        """The sentences this fragment completes."""
        *lines, self.line = (self.line + fragment).split("\n")
        out = []
        for line in lines:
            out += self._whole(line)
        if not self.in_code and not self.line.lstrip().startswith("`"):  # (that may become a code block)
            *done, self.line = self.END.split(self.MARK.sub("", self.line))
            out += done
        return self._clean(out)

    def finish(self):
        """The answer is complete: what's left of it."""
        line, self.line = self.line, ""
        return self._clean(self._whole(line))

    def _whole(self, line):
        if line.strip().startswith("```"):
            self.in_code = not self.in_code
            return []
        return [] if self.in_code else self.END.split(self.MARK.sub("", line))

    @staticmethod
    def _clean(parts):
        return [p for p in map(clean_for_speech, parts) if re.search(r"\w", p)]


def strip_address(text, names):
    """Drop a greeting at the start of what was said: 'Hey Gemma, what time is it?' ->
    'what time is it?'. Only 'hey/hi/ok <name>' or '<name>,' counts, so 'Gemma is a nice
    name' is left alone. If nothing would be left, the text is returned unchanged."""
    for name in names:
        if not name:
            continue
        n = re.escape(name)
        pat = rf"^\s*(?:(?:hey|hi|hello|ok|okay)[\s,]+{n}\b|{n}\s*[,.!?:])[\s,.!?:;-]*"
        rest = re.sub(pat, "", text, count=1, flags=re.I)
        if rest != text and rest.strip():
            return rest
    return text


def part_of_day(now=None):
    """'morning' (5-12), 'afternoon' (12-17), 'evening' (17-22) or 'night'."""
    h = (now or datetime.now()).hour
    if 5 <= h < 12:
        return "morning"
    if 12 <= h < 17:
        return "afternoon"
    if 17 <= h < 22:
        return "evening"
    return "night"


PART_PHRASE = {"morning": "this morning", "afternoon": "this afternoon", "evening": "this evening",
               "night": "tonight"}

# The first words of the daily greeting.
OPENINGS = {"morning": "Good morning, {name}.", "afternoon": "Good afternoon, {name}.",
            "evening": "Good evening, {name}.", "night": "Hello, {name}."}
GREETING_WORDS = re.compile(r"\b(?:good\s+(?:morning|afternoon|evening|day)|morning|afternoon|"
                            r"evening|hello|hi|hey|welcome|namaste)\b", re.I)


def opening_line(name, part=None):
    """'Good morning, Kapil.' for the time of day (without a name if none is known)."""
    part = part or part_of_day()
    line = OPENINGS[part]
    if not name or name == "the user":
        line = re.sub(r",?\s*\{name\}", "", line)
    return line.format(name=name)


def personalize(text, user):
    """What's said to you, in the second person: 'Kapil's project' -> 'your project', 'Kapil was
    testing' -> 'you were testing', 'the user' -> 'you'. A safety net for when the model slips into
    talking about you instead of to you. ('Good morning, Kapil!' is left alone.)"""
    if not text:
        return text
    pats = [(r"the user['\u2019]s", "your"), (r"the user", "you")]
    if user and user != "the user":
        n = re.escape(user)
        pats = [(rf"{n}['\u2019]s", "your"), (rf"{n} is", "you're"), (rf"{n} was", "you were"),
                (rf"{n} has", "you have"), (rf"{n} had", "you had")] + pats
    for pat, new in pats:
        def repl(m, new=new):
            before = m.string[:m.start()].rstrip()
            return new[0].upper() + new[1:] if (not before or before[-1] in ".!?\"") else new
        text = re.sub(rf"\b{pat}\b", repl, text, flags=re.I)
    return text


def ago(stamp, now=None):
    """'2026-12-22 18:00' -> 'yesterday' (or 'earlier today', '3 days ago', 'recently')."""
    try:
        d = datetime.strptime(str(stamp)[:10], "%Y-%m-%d").date()
    except ValueError:
        return "recently"
    days = ((now or datetime.now()).date() - d).days
    if days <= 0:
        return "earlier today"
    return "yesterday" if days == 1 else f"{days} days ago"


def key_name(key):
    """'alt_r' -> 'right Alt', as pynput calls one key and as you do."""
    name, _, side = key.partition("_")
    return {"r": "right ", "l": "left "}.get(side, "") + (name.capitalize() if side in ("", "r", "l") else key.replace("_", " ").capitalize())


def pretty_key(spec):
    """'<ctrl>+<alt>+<space>' -> 'Ctrl+Alt+Space' (for menu labels). '' for 'none'."""
    if not spec or spec.lower() == "none":
        return ""
    return "+".join(p.strip().strip("<>").capitalize() for p in spec.split("+"))
