"""The daily journal: which past days a question is about ("what did we talk about yesterday?"), and
what's worth writing down of a conversation. The journal files themselves are read and written by home.py.

Nothing in here needs the microphone, the voice or assistant.py.
"""

import re
from datetime import datetime, timedelta

from memory import plain_words, same_word

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# A question is about the past only if it has one of these: 'what did we talk about yesterday?',
# 'what was I working on last week?', 'remind me what we decided on Monday'.
PAST_CUE = re.compile(r"\b(?:did|was|were|had|talk(?:ed)?|discuss(?:ed)?|worked|said|told|mentioned|"
                      r"happen(?:ed)?|decided|ago|last|yesterday|earlier|previous|lately|recently|"
                      r"recap|remember|recall|journal)\b", re.I)
COUNT_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
               "seven": 7, "a couple of": 2, "couple of": 2, "a few": 3, "few": 3}


def journal_window(text, today=None):
    """The days a question about the past asks about, as (first day, last day), or None.

    Understands: yesterday, N days ago, last week, this week, lately / recently / the past week,
    the other day / the last few days, a weekday ('on Monday' = the most recent one), a date
    ('December 20', '20th of Dec'), and today / this morning / earlier."""
    today = today or datetime.now().date()
    t = text.lower()
    if not PAST_CUE.search(t):
        return None
    if re.search(r"\byesterday\b", t):
        d = today - timedelta(days=1)
        return d, d
    m = re.search(r"\b(\d+|an?|one|two|three|four|five|six|seven|a couple of|couple of|a few|few)\s+days?\s+ago\b", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else COUNT_WORDS.get(m.group(1), 1)
        d = today - timedelta(days=min(n, 60))
        return d, d
    if re.search(r"\blast\s+week\b", t):
        start = today - timedelta(days=today.weekday() + 7)
        return start, start + timedelta(days=6)
    if re.search(r"\bthis\s+week\b", t):
        return today - timedelta(days=today.weekday()), today
    if re.search(r"\b(?:lately|recently|past\s+week|last\s+(?:7|seven)\s+days)\b", t):
        return today - timedelta(days=7), today
    if re.search(r"\b(?:the\s+other\s+day|(?:past|last)\s+(?:few|couple of)\s+days)\b", t):
        return today - timedelta(days=4), today - timedelta(days=1)
    m = re.search(r"\b(" + "|".join(WEEKDAYS) + r")\b", t)
    if m:
        back = (today.weekday() - WEEKDAYS.index(m.group(1))) % 7 or 7
        d = today - timedelta(days=back)
        return d, d
    months = "|".join(MONTHS)
    m = (re.search(rf"\b({months})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t) or
         re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({months})[a-z]*\b", t))
    if m:
        a, b = m.groups()
        mon, day = (a, b) if not a.isdigit() else (b, a)
        try:
            d = today.replace(month=MONTHS.index(mon[:3]) + 1, day=int(day))
            if d > today:
                d = d.replace(year=d.year - 1)
            return d, d
        except ValueError:
            return None
    if re.search(r"\b(?:today|this\s+morning|this\s+afternoon|earlier)\b", t):
        return today, today
    return None


# ---- what goes in
MAX_ENTRIES = 3         # per piece of conversation
# The model says what kind each entry is. It's better at that than at leaving things out, so it may write
# down the ones that aren't worth keeping, and they're dropped here.
KEPT = ["finished", "decision", "plan", "result", "problem", "news", "looked up"]
DROPPED = ["started or continued work", "break or meal", "small talk", "trivia", "about the assistant"]
SHOWN_ENTRIES = 15      # how many of the day's entries the model sees, newest first
SAME_WORDS = 0.7        # an entry with this share of its words in one that's already there is a repeat
# Words that don't show what an entry is about
EMPTY_WORDS = frozenset("""a an the and or of in on at to for with from by about into as is are was were be been
    being has have had do does did it its this that these those he she they his her their him them while also
    including regarding related various some user assistant ai conversation conversations message messages
    discussion discussions discussed discussing discuss talked talking talk covered involved chat asked asking
    working worked work ongoing actively currently continued continues""".split())
# Two entries that differ in one of these say something different, however alike they are: "needs to book the
# flight" and "booked the flight", "sent the report" and "didn't send the report"
STAGES = [set(words.split()) for words in (
    "will plan plans planned planning needs need needed wants want wanted should decided intends going",
    "finished done completed complete solved fixed resolved",
    "not no never without cancelled canceled dropped stopped rejected",
    "moved postponed changed rescheduled",
    "failed failing broke broken lost")]


# "Kapil is working on his app", "Kapil went to work on the report": true every hour, and says nothing
ONLY_WORKING = re.compile(r"^\S+ (?:(?:is|was|has been|went|started|began|continued|kept|decided|plans|planned|"
                          r"spent (?:some )?time) )?(?:still |actively )?(?:to )?work(?:ed|ing)? on\b", re.I)


def _telling_words(text, names):
    return [w for w in plain_words(text) if w not in EMPTY_WORDS and w not in names]


def _stages(text):
    words = {"not" if w.endswith("n't") else w for w in plain_words(text)}
    return [bool(words & stage) for stage in STAGES]


def is_repeat(entry, already, names=()):
    """Is this in one of the entries that are already there, in about the same words? names: who's
    talking, because they're in every entry. With a new number, or another outcome, it isn't a repeat."""
    names = {w for n in names for w in plain_words(n)}
    words = _telling_words(entry, names)
    if not words:
        return True  # nothing but "Kapil talked with Jarvis"
    for old in already:
        have = _telling_words(old, names)
        new = [w for w in words if not any(same_word(w, h) for h in have)]
        if (len(new) <= (1 - SAME_WORDS) * len(words) and not any(w[0].isdigit() for w in new)
                and _stages(entry) == _stages(old)):
            return True
    return False


def write_entries(ask, said, already, user, name):
    """What's worth keeping of a piece of conversation, as [(time, journal entry)]: often nothing.

    ask(prompt, schema) calls the model. said: [("HH:MM", who, words)], all from one day. already: the
    entries that day has so far. The summary of the whole conversation is left out on purpose: with it, old
    topics came back in every entry."""
    conversation = "\n".join(f"[{at}] {who}: {words}" for at, who, words in said)
    times = sorted({at for at, _, _ in said})
    schema = {"type": "object", "required": ["entries"], "properties": {"entries": {
        "type": "array", "items": {"type": "object", "required": ["time", "entry", "kind"], "properties": {
            "time": {"type": "string", "enum": times}, "entry": {"type": "string"},
            "kind": {"type": "string", "enum": KEPT + DROPPED}}}}}}
    seen = "\n".join(f"- {e}" for e in already[-SHOWN_ENTRIES:])
    prompt = (
        f"You keep {user}'s daily journal. This is a piece of a conversation between {user} and their "
        f"assistant {name}:\n\n{conversation}\n\n"
        + (f"Already in today's journal:\n{seen}\n\n" if seen else "") +
        f"Return 'entries': what {user} will want to look back on, from this piece only. That is: something "
        f"{user} finished, wrote or got done, a decision, a plan or a date, a result or a problem, news from their "
        f"life, or something they looked up for their work or home, with the answer. At most {MAX_ENTRIES}, "
        "and an empty list when there's nothing like that, which is often. "
        "Leave out what's already in the journal, unless something about it changed.\n"
        "'time': when it was said.\n"
        f"'entry': one short sentence that starts with '{user}' and says what happened, with the names, "
        "numbers and dates that were said. Never write that they talked, discussed something or are "
        "working on something: write what came out of it.\n"
        "'kind': what it is. Greetings and testing the microphone are 'small talk', fun facts and jokes are "
        f"'trivia', and asking {name} to behave differently is 'about the assistant'."
    )
    entries, first_name = [], user.split()[0].lower()
    for found in ask(prompt, schema).get("entries") or []:
        entry, at = " ".join(str(found.get("entry", "")).split()), found.get("time")
        if not entry.lower().startswith(first_name) or ONLY_WORKING.match(entry):
            continue  # a joke of the assistant's, for example
        if found.get("kind") in KEPT and not is_repeat(entry, already + [e for _, e in entries], (user, name)):
            entries.append((at if at in times else times[-1], entry))
    return entries[:MAX_ENTRIES]
