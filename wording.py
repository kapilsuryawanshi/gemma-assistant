"""Small helpers for the words it says and hears: greetings, using your name, and cleaning up what the
model writes before it's spoken or kept.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import random
import re
from datetime import datetime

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


def clean_for_speech(text):
    text = re.sub(r"[*_#`>~]+", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.strip()


def strip_address(text, names):
    """Drop a greeting at the start of what was said: 'Hey Jarvis, what time is it?' ->
    'what time is it?'. Only 'hey/hi/ok <name>' or '<name>,' counts, so 'Jarvis is a nice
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

# The first words of the daily greeting, picked at random so it doesn't sound the same every day.
OPENINGS = {
    "morning": ["Good morning, {name}!", "Good morning, {name}, it's wonderful to see you.",
                "Morning, {name}! It's so good to see you."],
    "afternoon": ["Good afternoon, {name}!", "Good afternoon, {name}, it's lovely to see you."],
    "evening": ["Good evening, {name}!", "Good evening, {name}, it's really nice to see you."],
    "night": ["Hi {name}, you're up late!", "Hello {name}, nice to see you, even at this hour."],
}
GREETING_WORDS = re.compile(r"\b(?:good\s+(?:morning|afternoon|evening|day)|morning|afternoon|"
                            r"evening|hello|hi|hey|welcome|namaste)\b", re.I)


def opening_line(name, part=None):
    """'Good morning, Kapil!' for the time of day (without a name if none is known)."""
    line = random.choice(OPENINGS[part or part_of_day()])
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


def pretty_key(spec):
    """'<ctrl>+<alt>+<space>' -> 'Ctrl+Alt+Space' (for menu labels). '' for 'none'."""
    if not spec or spec.lower() == "none":
        return ""
    return "+".join(p.strip().strip("<>").capitalize() for p in spec.split("+"))
