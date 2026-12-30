"""Reminders: "remind me in 20 minutes to stretch", "cancel my reminder to stretch", "move the vendor
reminder to 4 pm". Also how a yes is recognised, to a question about a reminder or to "Hey Kapil?".

Exact commands are handled here in code. Anything else goes to the model, which picks one of the
functions in Reminders.tools (see toolbox.py). Nothing in here needs the microphone, the voice or
assistant.py, which decides when a reminder is spoken.
"""

import re
from datetime import datetime, time, timedelta

import requests

from dates import WEEKDAY, next_weekday, parse_due
from ollama_client import ollama_json
from phrases import ORDINALS, after_no, said_no, said_yes, same_word, stem
from questions import OpenQuestion
from store import JsonStore
from toolbox import Tool

_ONES = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
          "eighteen", "nineteen"]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
NUMBER_WORDS = {"a": 1, "an": 1, "a couple of": 2, "couple of": 2,
                **{w: n for n, w in enumerate(_ONES + _TEENS, 1)},
                **{w: n * 10 for n, w in enumerate(_TENS, 2)},
                **{f"{t} {o}": n * 10 + k for n, t in enumerate(_TENS, 2) for k, o in enumerate(_ONES, 1)}}
REMIND = re.compile(r"\bremind me\b|\b(?:set|create|add|make)(?: up)?(?: me)? (?:an? |another )?(?:new )?reminder\b", re.I)

# Lengths of time: '20 minutes', 'an hour and a half', '1 hour and 30 minutes', '2 hours, 5 minutes'.
_UNIT = r"(?:weeks?|days?|hours?|hrs?|minutes?|mins?|seconds?|secs?)\b"
_NUMBER = (r"(?:\d{1,4}(?:\.\d+)?|(?:" + "|".join(_TENS) + r")(?:[- ](?:" + "|".join(_ONES) + r"))?|"
           + "|".join(sorted(_ONES + _TEENS, key=len, reverse=True)) + r"|(?:a )?couple of|an?)")
_FRACTION = r"(?:\s+and\s+(?:a\s+)?(?:half|quarter))"
_LENGTH = (r"(?:(?:a )?half[- ](?:an? )?" + _UNIT + r"|(?:a |three )?quarters? of an hour\b|"
           + _NUMBER + _FRACTION + r"?[\s-]*" + _UNIT + r"(?:" + _FRACTION + r"\b)?)")
DURATION = _LENGTH + r"(?:,?\s+(?:and\s+)?" + _LENGTH + r")*"
RELATIVE = re.compile(rf"\bin\s+({DURATION})(?:\s+from now\b)?|\b({DURATION})\s+from now\b", re.I)
UNIT_SECONDS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text):
    """'1 hour and 30 minutes' or 'an hour and a half' as a timedelta."""
    total = 0
    for m in re.finditer(_LENGTH, text.lower()):
        part = m.group(0)
        if "of an hour" in part:
            total += 2700 if part.startswith("three") else 900
            continue
        unit = UNIT_SECONDS[re.search(_UNIT, part).group(0)[0]]
        if re.match(r"(?:a )?half", part):
            total += unit / 2
            continue
        n = re.match(_NUMBER, part).group(0).replace("-", " ")
        amount = float(n) if n[0].isdigit() else NUMBER_WORDS[n]
        if fraction := re.search(r"\b(half|quarter)\b", part):
            amount += 0.5 if fraction.group(1) == "half" else 0.25
        total += amount * unit
    return timedelta(minutes=-(-total // 60))  # reminders are kept to the minute, so round up


# Cancelling and changing: 'cancel my reminder to stretch', 'move the 3 pm reminder to 4 pm'.
# Both must start the sentence, so 'remind me to cancel my gym membership' still sets a reminder.
_LEAD = (r"^\s*(?:(?:please|kindly|hey|ok|okay|yes|yeah|yep|sure|alright|well|so|and|then|also|just|actually|no|now|"
         r"can you|could you|would you|will you|can we|let's|go ahead and|i want to|i want you to|i need you to|"
         r"i'd like to|i'd like you to|i would like to|i would like you to)[\s,.]+)*")
_THE_REMINDER = r"(?=\s+(?:\S+\s+){0,6}?\S*reminders?\b)\s+(?P<rest>.+)$"
CANCEL_REMINDER = re.compile(
    _LEAD + r"(?:(?P<verb>cancel|delete|remove|clear|erase|drop|scrap|dismiss|get rid of|turn off|stop|forget)"
    + _THE_REMINDER + r"|(?:don['\u2019]?t|do not|stop|no need to)\s+remind(?:ing)? me\b\s*(?P<dont>.+)$)", re.I | re.S)
CHANGE_REMINDER = re.compile(
    _LEAD + r"(?P<verb>change|modify|adjust|alter|move|reschedule|update|edit|shift|bring|postpone|delay|push|extend)"
    + _THE_REMINDER, re.I | re.S)
PUT_OFF = {"postpone", "delay", "push", "extend"}  # these mean 'later' without saying so
SHIFT = re.compile(rf"\b((?:(?:by|for|back|up|forward)\s+)*)({DURATION})(\s+(?:later|earlier|sooner|back|up|forward))?"
                   r"[\s,.!?]*(?:please)?[\s.!?]*$", re.I)

# What the model gets to decide about: anything cancel() and change() don't recognise. See toolbox.py.
REMINDER_TALK = re.compile(r"\b(?:remind\w*|alarm|nudge|notify|alert me|ping me|wake me|let me forget)\b", re.I)
# Answers to 'Should I cancel that one?'
# Words of a yes, when the rest of the answer says which reminder is meant.
YES_WORDS = set("yes yeah yep yup sure ok okay correct right exactly absolutely definitely please do go".split())
ANSWER_WITHIN = timedelta(minutes=3)  # how long a question about a reminder stays open

# A time of day: '3 pm', '4:30', 'at 4', "5 o'clock", 'noon'.
_HOUR = r"\d{1,2}|" + "|".join(_ONES + _TEENS[:3])
CLOCK = re.compile(rf"\b(?:(?:at|for|around)\s+)?(?:(?P<word>noon|midday|midnight)|(?P<h>{_HOUR})(?::(?P<m>\d\d))?"
                   r"\s*(?P<half>am|pm|o'clock))\b"
                   r"|\b(?:(?:at|for|around)\s+)?(?P<h2>\d{1,2}):(?P<m2>\d\d)\b"
                   rf"|\b(?:at|for|around)\s+(?P<h3>{_HOUR})\b(?!\s*{_UNIT})")
DAY = re.compile(r"\b(?:(?:on|for)\s+)?(today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b")
PART_OF_DAY = {"morning": (0, 12), "afternoon": (12, 17), "evening": (17, 24), "night": (17, 24)}
# Words that can make up a new time. If anything else is in it, it's new text for the reminder.
TIME_FILLER = {"at", "on", "in", "the", "of", "this", "around", "about", "instead", "please", "now", "from", "and", "a"}
TIME_WORDS = re.compile(r"\d+(?::\d\d)?(?:st|nd|rd|th|am|pm)?|today|tonight|tomorrow|noon|midday|midnight|am|pm|"
                        r"o'clock|morning|afternoon|evening|night|next|half|quarter|past|after|week|weekend|month|"
                        r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:jan|febr)uary|march|april|may|june|july|"
                        r"august|(?:septem|octo|novem|decem)ber|" + "|".join(_ONES + _TEENS + _TENS))
# Words that don't say which reminder is meant. Any other word that matches nothing stops the
# command ('all my reminders except the vendor one'), rather than being ignored.
REMINDER_FILLER = set("""a about an and at back any anymore called concerning do for from have i in is it just me my named now of off on one please
    regarding related relating reminder reminders said saying set thank thanks that the these this those time to was which with
    you your""".split())


def plain(text):
    """Lowercase, without punctuation, and with 'p.m.' as 'pm'."""
    text = re.sub(r"\b([ap])\.\s?m\b\.?", r"\1m", text.lower().replace("\u2019", "'"))
    return re.sub(r"\s+", " ", re.sub(r"'s\b|[^\w\s':]|:(?!\d)", " ", text)).strip()


def reminder_words(text):
    return [w for w in re.findall(r"[\w':]+", plain(text)) if w not in REMINDER_FILLER]


def similar_word(a, b):
    """'stretch' also matches 'stretching', and 'eat fruits' matches 'eating fruit'."""
    short, long = sorted((a, b), key=len)
    return (same_word(a, b) or
            (len(short) >= 4 and long.startswith(short) and len(long) - len(short) <= 3))


def heard_reminder(text):
    """Speech-to-text often writes 'remainder' for 'reminder'."""
    if re.search(r"\b(?:divi\w+|quotient|modulo|subtract\w*)\b", text, re.I):
        return text
    return re.sub(r"\bremainder(s?)\b", r"reminder\1", text, flags=re.I)


# The answer to "Hey Kapil?". Strict on purpose: in a meeting the microphone hears other talk, and
# starting to speak then is worse than asking again later.
_CALL_YES = (r"yes|yeah|yep|yup|sure|ok|okay|mm ?hmm|uh ?huh|go ahead|go on|tell me|what up|what is up|what is it|"
             r"i'm (?:here|listening|free|all ears)|i am (?:here|listening|free|all ears)")
_CALL_FILLER = r"please|hey|hi|hello|i do|i have|a minute|a moment|now"


def answers_call(text, names=()):
    """Is this a yes to being called ('Yes?', 'yeah, go ahead', "I'm here, what's up?")?"""
    said = re.sub(r"[-\s]+", " ", plain(text))
    filler = "|".join([_CALL_FILLER, *(re.escape(n.lower()) for n in names if n)])
    return bool(re.search(rf"\b(?:{_CALL_YES})\b", said) and re.fullmatch(rf"(?:(?:{_CALL_YES}|{filler})\b ?)+", said))


def read_clock(m):
    """(hour, minute, sure) from a CLOCK match; not sure = it could be am or pm. None if it's no time."""
    if m["word"]:
        return (0 if m["word"] == "midnight" else 12), 0, True
    h = m["h"] or m["h2"] or m["h3"]
    hour, minute = int(h) if h.isdigit() else NUMBER_WORDS[h], int(m["m"] or m["m2"] or 0)
    if hour > 23 or minute > 59:
        return None
    if m["half"] in ("am", "pm") and 1 <= hour <= 12:
        return hour % 12 + (12 if m["half"] == "pm" else 0), minute, True
    return hour, minute, not 1 <= hour <= 12


def is_time(text):
    """Is this nothing but a time ('tomorrow at 9'), rather than new words for a reminder?"""
    words = re.sub(DURATION, " 1 ", plain(text)).split()
    rest = [w for w in words if w not in TIME_FILLER]
    return bool(rest) and all(TIME_WORDS.fullmatch(w) for w in rest)


# A new reminder that starts like one. (In the quick bar, "write to Bob: can you remind me ..." isn't one.)
_ASKS_FOR_REMINDER = re.compile(_LEAD + r"(?:" + REMIND.pattern + r")", re.I)
_PART = re.compile(r"\b(?:in the |this )?(morning|afternoon|evening)\b|\bat (night)\b", re.I)
# Left over after the time was taken out, these mean that there's more to it: '... next Friday', 'before 4'
_MORE_TIME = re.compile(r"\b(?:next|this|every|each|week\w*|months?|year\w*|noon|midday|midnight|morning|afternoon|evening|night|"
                        r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?|today|tonight|tomorrow|half past|quarter (?:past|to))\b|"
                        r"\b(?:at|by|before|after|until|till|from|in|on|or|and|between|the|past|to|for|around|about)$", re.I)


def split_time(text, now):
    """(when, what) from 'at 4 pm to call mum' or 'to call mum tomorrow at 9', worked out here: that's instant,
    and small models get dates wrong. None if there's more to the time than a clock time and a day."""
    rest = re.sub(r"\b([ap])\.?\s?m\b\.?", r"\1m", text.replace("\u2019", "'"), flags=re.I).strip(" ,.!?")
    rest = re.sub(r"[\s,]+(?:please|thanks|thank you)$", "", rest, flags=re.I)
    found = {}

    def take(at_start):
        """Takes a day, a clock time or a part of the day off the start or the end."""
        nonlocal rest
        for kind, pattern in (("clock", CLOCK), ("day", DAY), ("part", _PART)):
            for m in pattern.finditer(rest.lower()):
                if kind in found or (m.start() if at_start else len(rest) - m.end()):
                    continue
                if kind == "clock" and not at_start and m["h3"] and not m[0].startswith("at"):
                    continue  # 'buy cake for eight'
                found[kind] = m
                rest = (rest[m.end():] if at_start else rest[:m.start()]).strip(" ,.")
                return True
        return False
    while take(at_start=True):
        pass
    while take(at_start=False):
        pass
    if "clock" not in found or not (what := re.match(r"to\s+(\S.*)$", rest, re.I | re.S)):
        return None
    what = what[1]
    if _MORE_TIME.search(what) or CLOCK.search(what.lower()) or re.search(DURATION, what, re.I):
        return None
    if not (clock := read_clock(found["clock"])):
        return None
    hour, minute, sure = clock
    day = found["day"][1] if "day" in found else None
    part = (found["part"][1] or found["part"][2]).lower() if "part" in found else "night" if day == "tonight" else None
    if part and not sure:
        if part in ("evening", "night") and not 5 <= hour <= 11 or part == "morning" and hour == 12:
            return None  # 'tonight at 1' is tomorrow already
        hour, sure = hour % 12 + (0 if part == "morning" else 12), True
    elif part and not (hour < 12 if part == "morning" else hour >= 12):
        return None
    date = day_of(day, now.date()) if day else now.date()

    def on(date, hour):
        return datetime.combine(date, time(hour, minute))
    if sure:
        when = on(date, hour)
        if when <= now and not day and not part:
            when += timedelta(days=1)
    elif 1 <= hour <= 7 or hour == 12:  # nobody means 4 in the morning
        when = on(date, hour % 12 + 12)
        if when <= now and not day:
            when += timedelta(days=1)
    elif day and date > now.date():
        when = on(date, hour)
    else:  # '9' is the next one to come
        when = next((t for t in (on(date, hour), on(date, hour + 12)) if t > now), on(date + timedelta(days=1), hour))
        if day and when.date() != date:
            return None
    return (when, what) if when > now else None


def reminder_request(text):
    """What's asked of a sentence that asks for a reminder: 'at 4 pm to call mum', also from 'at 4 pm, remind me to
    call mum'. None if it doesn't start like that."""
    if m := _ASKS_FOR_REMINDER.match(text):
        return text[m.end():]
    if (m := REMIND.search(text)) and is_time(text[:m.start()]):
        return text[:m.start()].strip(" ,") + text[m.end():]
    return None


def day_of(word, today):
    if word in ("today", "tonight"):
        return today
    if word == "tomorrow":
        return today + timedelta(days=1)
    return next_weekday(word, today)


def reminder_time(r):
    return datetime.strptime(r["when"], "%Y-%m-%d %H:%M")


def spoken_when(when, now=None):
    """'today at 3:00 PM', 'Friday at 9:00 AM', and with the date when it's a week or more away."""
    now = now or datetime.now()
    days = (when.date() - now.date()).days
    day = "today" if days == 0 else f"{when:%A}" if 0 < days < 7 else f"{when:%A, %B} {when.day}"
    return f"{day} at {when:%I:%M %p}".replace(" 0", " ")


class Reminders:
    waiting = OpenQuestion(ANSWER_WITHIN, clock=lambda self: self.now)   # about a reminder (see _ask)

    def __init__(self, home, model):
        self.path, self.model = home.reminders_path, model
        self.file = JsonStore(self.path, kind=list)
        self.lock = self.file.lock
        self.now = datetime.min  # when you said what it's dealing with
        self.latest = None  # the one set or changed last, for 'cancel that reminder'

    def pending(self):
        return self.file.load()

    @staticmethod
    def exact(text, now=None):
        """(when, what) when the sentence is surely for later and code can work out the time: 'in 20 minutes', or 'at 4 to
        call mum'. Otherwise None: it may be a question ('remind me what we decided on Monday'), which the model judges."""
        now = now or datetime.now()
        m = RELATIVE.search(text)
        if m and re.search(r"hour|hr|min|sec", m.group(0), re.I):
            # 'in 20 minutes' is done exactly, without the model ('in 2 days at 9' is not)
            delta = parse_duration(m.group(1) or m.group(2))
            rest = (text[:m.start()] + " " + text[m.end():])
            rest = re.sub(r".*?(?:" + REMIND.pattern + r")\s*(?:to\s+)?", "", rest, count=1,
                          flags=re.I).strip(" ,.")
            if what := re.sub(r"^(to|that|about|for)\s+", "", rest, flags=re.I).strip(" ,."):
                return now + delta, what
        asked = reminder_request(text)
        return split_time(asked, now) if asked else None

    def parse(self, text, now=None):
        """Returns (when: datetime, what: str) or None. Only for what's known to be a reminder."""
        now = now or datetime.now()
        if done := self.exact(text, now):
            return done
        days = ", ".join(f"{now + timedelta(days=n):%A %Y-%m-%d}" for n in range(1, 8))  # small models count wrong
        prompt = (
            f"Current local date and time: {now:%A %Y-%m-%d %H:%M}. The next days: {days}.\n"
            f"The user said: \"{text}\"\n\n"
            "Extract the reminder. 'when' is the absolute local date and time as YYYY-MM-DD HH:MM. "
            "Resolve relative phrases ('tomorrow at 9', 'tonight', 'at 3' = the next 3 o'clock still "
            "in the future, assume PM for 1 to 7 if unclear). If they gave only a day, the time is 09:00. If they said no time or day at all, 'when' is empty. 'what' is what to remind them of, as a "
            "short instruction like 'call the vendor'."
        )
        schema = {"type": "object", "required": ["when", "what"],
                  "properties": {"when": {"type": "string"}, "what": {"type": "string"}}}
        try:
            out = ollama_json(self.model, prompt, schema)
            when = datetime.strptime(out["when"].strip()[:16], "%Y-%m-%d %H:%M")
            what = out["what"].strip()
            if when <= now and when.date() == now.date() and not DAY.search(plain(text)):
                when += timedelta(days=1)  # 'at half past 4', said at five
            if when <= now or not what:
                return None
            return when, what
        except requests.RequestException:
            raise  # not understanding the time isn't the problem then
        except Exception:
            return None

    def add(self, when, what):
        with self.lock:
            items = self.file.load()
            self.latest = {"when": when.strftime("%Y-%m-%d %H:%M"), "what": what}
            items.append(self.latest)
            items.sort(key=lambda r: r["when"])
            self.file.save(items)

    def remove(self, gone):
        """Drops these reminders. Returns the ones that were still pending."""
        with self.lock:
            items, removed = self.file.load(), []
            for r in gone:
                if r in items:
                    items.remove(r)
                    removed.append(r)
            if removed:
                self.file.save(items)
            return removed

    def update(self, old, when=None, what=None):
        """Changes a reminder's time or text. Returns the new one, or None if it's no longer pending."""
        with self.lock:
            items = self.file.load()
            if old not in items:
                return None
            new = dict(old, what=what or old["what"])
            if when:
                new["when"] = when.strftime("%Y-%m-%d %H:%M")
            items[items.index(old)] = self.latest = new
            items.sort(key=lambda r: r["when"])
            self.file.save(items)
            return new

    # ------------------------------------------------------ cancelling and changing by voice
    def find(self, target, now=None):
        """The pending reminders that 'the 3 pm reminder', 'my reminder to stretch' or 'my next
        reminder' could mean, as (reminders, True). If none fits, those that come close, and False."""
        now = now or datetime.now()
        pending = self.pending()

        def matching(words, among, how=all):
            return [r for r in among
                    if how(any(similar_word(w, v) for v in reminder_words(r["what"])) for w in words)]

        words = reminder_words(target)
        if words and (hits := matching(words, pending)):  # first the reminder's own words, which can
            return hits, True                             # include a time ('join the 3 pm call')
        text, hits = plain(target), pending
        if (m := CLOCK.search(text)) and (clock := read_clock(m)):
            hour, minute, sure = clock
            hours = (hour,) if sure else (hour % 12, hour % 12 + 12)
            hits = [r for r in hits if (t := reminder_time(r)).hour in hours and t.minute == minute]
            text = text[:m.start()] + " " + text[m.end():]
        if m := DAY.search(text):
            day = day_of(m.group(1), now.date())
            days = {day, now.date()} if m.group(1) == f"{now:%A}".lower() else {day}
            hits = [r for r in hits if reminder_time(r).date() in days
                    and (m.group(1) != "tonight" or reminder_time(r).hour >= 17)]
            text = text[:m.start()] + " " + text[m.end():]
        if m := re.search(r"\b(?:in the )?(" + "|".join(PART_OF_DAY) + r")\b", text):
            start, end = PART_OF_DAY[m.group(1)]
            hits = [r for r in hits if start <= reminder_time(r).hour < end]
            text = text[:m.start()] + " " + text[m.end():]
        words = reminder_words(text)
        order = [w for w in words if w in ("next", "first", "upcoming", "last", "latest")]
        words = [w for w in words if w not in order]
        found = matching(words, hits)
        if order and order[0] in ("next", "first", "upcoming"):
            found = found[:1]
        elif not words and self.latest in found and (order or re.search(r"\b(?:that|just)\b", text)):
            found = [self.latest]
        if found or not words:
            return found, True
        return matching(words, pending, any), False

    def command(self, text, now=None):
        """Carries out a request to cancel or change a reminder, or the answer to a question about
        one. Returns what to say, or None if the sentence is about something else."""
        self.now, text = now or datetime.now(), heard_reminder(text)
        now = self.now
        return self._answer(text, now) or self.cancel(text, now) or self.change(text, now)

    def _ask(self, question, now, hits=(), verb="", act=None, time_for=None, new=None):
        """Asks something and remembers it, so the next sentence can be the answer: which of the
        hits to do act(reminder) on, the new time for the reminder time_for, or the time for a new reminder that says `new`."""
        self.now = now
        self.waiting = {"question": question, "hits": list(hits), "verb": verb, "act": act,
                        "time_for": time_for, "new": new}
        if len(hits) == 1:
            self.latest = hits[0]  # 'cancel that reminder' means the one just asked about
        return question

    def _answer(self, text, now):
        w, self.waiting = self.waiting, None
        if not w:
            return None
        cancelling = w["verb"] == "cancel"
        verbs = {"cancel", "delete", "remove"} if cancelling else {"change", "move", "update", "modify", w["verb"]}
        text = heard_reminder(text)
        rest = "" if said_no(text, verbs=verbs, about=("reminder",)) else after_no(text)
        if rest == "":
            return "Okay, I left it as it is."
        said = plain(rest or text)
        if w["time_for"] or w["new"]:
            said = re.sub(r"^(?:(?:yes|yeah|okay|ok|please|make it|(?:change|move|set) it|to|for)\s+)+", "", said)
            if not is_time(said):
                return None
            if w["new"]:
                return self._new_at(w["new"], said, now)
            return self._set_time(w["time_for"], said, now)
        if said_yes(rest or text, verbs, ("reminder",)):
            if len(w["hits"]) == 1:
                return w["act"](w["hits"][0])
            self.waiting = w  # 'yes' doesn't say which
            return w["question"]
        words = [x for x in reminder_words(said) if x not in YES_WORDS | verbs]
        if not words or len(said.split()) > 12:
            return None
        if len(words) == 1 and words[0] in ORDINALS:  # 'the second one', of those that were read out
            shown, n = w["hits"][:5], ORDINALS[words[0]]
            return w["act"](shown[n]) if n < len(shown) else None
        found, exact = self.find(" ".join(x for x in said.split() if x not in YES_WORDS | verbs), now)
        found = [r for r in found if r in w["hits"]]
        return w["act"](found[0]) if exact and len(found) == 1 else None

    def _choose(self, target, now, verb, act):
        """Does act(reminder) on the one that's meant, or asks when that isn't clear."""
        hits, exact = self.find(target, now)
        if exact and hits and all(r == hits[0] for r in hits):
            return act(hits[0])
        return self._which(hits, exact, now, verb, act)

    def _which(self, hits, exact, now, verb, act=None):
        if not self.pending():
            return "You don't have any reminders right now."
        if not hits:
            return "I couldn't find that reminder. You can ask me, what are my reminders?"
        times = [spoken_when(reminder_time(r), now) for r in hits[:5]]
        if act and not exact and len(hits) == 1:
            return self._ask(f"I couldn't find exactly that one. The closest I have is {times[0]}, "
                             f"{hits[0]['what']}. Should I {verb} that one?", now, hits, verb, act)
        listed = ". ".join(f"{t[0].upper()}{t[1:]}, {r['what']}" for t, r in zip(times, hits))
        if not act:
            return f"I couldn't find exactly that, so I left everything as it is. The closest I have: {listed}."
        start = f"You have {len(hits)} reminders like that." if exact else "I couldn't find exactly that one. I have:"
        return self._ask(f"{start} {listed}. Which one should I {verb}?", now, hits, verb, act)

    @property
    def tools(self):
        when = "in the user's own words, like 'today at 10 pm', 'tomorrow at 9' or 'in 2 hours'"
        number = ("integer", "The number of the reminder in the list", True)
        return [
            Tool("set_reminder", "Set a new reminder. Not for one that is already in the list.", self._tool_set, {
                "what": ("string", "What to remind them of, like 'call the vendor'", True),
                "when": ("string", f"When, {when}. Empty if they didn't say.", True)}),
            Tool("change_reminder", "Move a reminder in the list to another time, or change its text.",
                 self._tool_change, {
                     "number": number,
                     "new_time": ("string", f"The new time, {when}", False),
                     "new_text": ("string", "The new text, only if they want it to say something else", False)}),
            Tool("cancel_reminder", "Cancel, remove or delete a reminder, or take it off the list.", self._tool_cancel,
                 {"number": number}),
            Tool("answer_now", "The user wants to know something now, like 'remind me what we agreed' or 'remind me which calls I have'. "
                 "Not for what they want to be reminded of later.", lambda: None, {}),
            Tool("list_reminders", "Read out the reminders, when the user asks which reminders there are. Not for tasks, meetings or anything else.", lambda: self.read_out(self.asked[1]), {}),
        ]

    sounds_like = ("remind me at four to call the bank", "let me know when it's time to leave", "tell me in ten minutes to take the bread out",
                   "don't let me forget this at noon")

    def about(self, text):
        """Could this be about a reminder: does it say so, or name something that's pending?"""
        text = heard_reminder(text)
        words = [w for w in reminder_words(text) if len(w) > 3]
        return bool(REMINDER_TALK.search(text)) or any(
            similar_word(w, v) for r in self.pending() for v in reminder_words(r["what"]) if len(v) > 3 for w in words)

    def context(self, text, now):
        self.asked = (heard_reminder(text), now, self.pending()[:20])  # what the tools' numbers refer to
        return "The user's reminders:\n" + ("\n".join(
            f"{n}. {r['what']} ({spoken_when(reminder_time(r), now)})"
            for n, r in enumerate(self.asked[2], 1)) or "(none)")

    def drop_question(self):
        self.waiting = None

    def _numbered(self, number):
        try:
            n = int(number)
        except (TypeError, ValueError):
            n = 0
        return self.asked[2][n - 1] if 1 <= n <= len(self.asked[2]) else None

    def _tool_set(self, what, when=""):
        now, what = self.asked[1], str(what).strip(" .")
        if not what:
            return None
        at = self._first_time(str(when), now) if str(when).strip() else None
        for r in self.asked[2]:  # the model may set a second one where you meant to move the first
            if at and set(map(stem, reminder_words(what))) == set(map(stem, reminder_words(r["what"]))):
                return self._ask(f"You already have a reminder for {spoken_when(reminder_time(r), now)}, {r['what']}. "
                                 f"Should I move it to {spoken_when(at, now)}?", now, [r], "move",
                                 lambda r: self._move(r, at, now))
        return self._new_at(what, when, now)

    def _new_at(self, what, when, now):
        at = self._first_time(str(when), now) if str(when).strip() else None
        if not at:
            return self._ask(f"When should I remind you to {what}?", now, new=what)
        self.add(at, what)
        return f"Okay, I'll remind you {spoken_when(at, now)} to {what}."

    def _tool_cancel(self, number):
        text, now, pending = self.asked
        r = self._numbered(number)
        if not r:
            return self._which(pending, True, now, "cancel", lambda r: self._cancel_one(r, now))
        return self._ask(f"Do you want me to cancel your reminder for {spoken_when(reminder_time(r), now)}, "  # can't be undone
                         f"{r['what']}?", now, [r], "cancel", lambda r: self._cancel_one(r, now))

    def _tool_change(self, number, new_time="", new_text=""):
        text, now, pending = self.asked
        new_time, new_text, r = str(new_time).strip(" ."), str(new_text).strip(" ."), self._numbered(number)
        if r and plain(new_text) == plain(r["what"]):
            new_text = ""
        if new_time:
            def act(r):
                return self._set_time(r, new_time, now)
        elif new_text:
            def act(r):
                return self._reword(r, new_text, now)
        else:
            def act(r):
                return self._ask(f"When should I remind you to {r['what']} instead?", now, time_for=r)
        if not r:
            return self._which(pending, True, now, "change", act)
        # done at once if it's clear which one was meant; otherwise the model may have guessed
        if len(pending) == 1 or r in self.find(text, now)[0]:
            return act(r)
        to = f" to {new_time}" if new_time else f" to say {new_text}" if new_text else ""
        return self._ask(f"Do you want me to change your reminder for {spoken_when(reminder_time(r), now)}, "
                         f"{r['what']},{to}?", now, [r], "change", act)

    def read(self, text):
        """What to say to a 'remind me' that is no question, but that the model called no function for: small models like to
        ask for a time themselves, also when it was said. None if it isn't clear what the reminder is."""
        if parsed := self.parse(text, self.now):
            self.add(*parsed)
            return f"Okay, I'll remind you {spoken_when(parsed[0], self.now)} to {parsed[1]}."
        what = re.match(r"\s*to\s+(\S.*)", reminder_request(text) or "", re.I | re.S)
        return self._new_at(what[1].strip(" ,.!?"), "", self.now) if what else None

    def _first_time(self, said, now):
        """When a new reminder is for, from words like 'today at 10 pm'."""
        text = plain(said)
        if re.search(DURATION, text) or CLOCK.search("at " + text):
            # '9' is the one in the daytime, unless that has passed; without a clock time, it's the time it is now
            usual = now.replace(hour=13, minute=0) if CLOCK.search("at " + text) else now
            when = self._new_time(said, usual, now)
            if when and when <= now and not DAY.search(text):
                when += timedelta(days=1)  # 'at 9 am', said at noon
            return when if when and when > now else None
        if m := re.fullmatch(rf"(?:(?:on|for) )?(tomorrow|(?:next )?{WEEKDAY})", text):  # only a day: at nine, as for routines
            return datetime.combine(parse_due(m[1], now.date()), time(9))
        parsed = self.parse(f"remind me {said} to do it", now)
        return parsed and parsed[0]

    def read_out(self, now=None):
        pending = self.pending()
        if not pending:
            return "You don't have any reminders right now."
        return "Here's what's coming up. " + ". ".join(
            f"{reminder_time(r):%A at %I:%M %p}, {r['what']}" for r in pending[:5]) + "."

    def cancel(self, text, now=None):
        """Carries out 'cancel my reminder to ...' and returns what to say, or None if the sentence
        isn't about a reminder after all."""
        m = CANCEL_REMINDER.match(text)
        if not m:
            return None
        now = now or datetime.now()
        target = m["rest"] or m["dont"]
        if m["dont"] and not reminder_words(target):
            return None  # 'ugh, don't remind me!'
        if (m["verb"] or "").lower() == "forget" and not (self.pending() and self.find(target, now)[0]):
            return None  # 'forget that I like reminders' is about memory
        head = plain(target)
        both = re.match(r"both\b", head)
        every = re.match(r"(?:all|every)\b", head)
        if both or every or re.match(r"(?:my|the|these|those)\b.*?\breminders\b", head):
            hits, exact = self.find(re.sub(r"^\s*(?:all|every|both)\b", "", target, flags=re.I), now)
            if not exact or not hits or (both and len(hits) != 2):
                return self._which(hits, exact, now, "cancel")
            gone = self.remove(hits)
            if len(gone) > 1:
                return f"Okay, I've cancelled {len(gone)} reminders."
        else:
            return self._choose(target, now, "cancel", lambda r: self._cancel_one(r, now))
        return self._cancelled(gone, now)

    def _cancel_one(self, r, now):
        return self._cancelled(self.remove([r]), now)

    @staticmethod
    def _cancelled(gone, now):
        if not gone:
            return "That reminder has just gone off."
        return f"Okay, I've cancelled your reminder for {spoken_when(reminder_time(gone[0]), now)}, {gone[0]['what']}."

    def change(self, text, now=None):
        """Carries out 'move my 3 pm reminder to 4 pm', 'postpone ... by an hour' or 'change ... to
        call the client', and returns what to say, or None if the sentence isn't about a reminder."""
        m = CHANGE_REMINDER.match(text)
        if not m:
            return None
        now, verb, rest = now or datetime.now(), m["verb"].lower(), m["rest"].strip()
        # 'by half an hour', 'an hour later'
        s = SHIFT.search(rest)
        if s and (verb in PUT_OFF or s[3] or re.search(r"\b(?:by|back|up|forward)\b", s[1], re.I)):
            target = re.sub(r"\b(?:forward|up)\b", "", rest[:s.start()], flags=re.I)
            direction = rest[s.start():] + " " + rest.split()[0]
            if verb != "bring" and re.search(r"\bforward\b", direction, re.I):
                return "Do you want it earlier or later? Say, for example, move the reminder an hour later."
            earlier = verb == "bring" or re.search(r"\b(?:earlier|sooner|up)\b", direction, re.I)
            by = parse_duration(s[2]) * (-1 if earlier else 1)
            return self._choose(target, now, verb, lambda r: self._move(r, reminder_time(r) + by, now))
        # 'to 4 pm', 'to tomorrow at 9', 'for Friday': the first place from which it's all a time
        for sep in re.finditer(r"\b(?:to|for|until|till|at|on)\s+", rest, re.I):
            if is_time(rest[sep.end():]):
                return self._choose(rest[:sep.start()], now, verb,
                                    lambda r: self._set_time(r, rest[sep.end():], now))
        # otherwise new words: 'change the reminder to stretch to take a walk'
        splits = [(rest[:p.start()], rest[p.end():].strip(" ,.!?"))
                  for p in re.finditer(r"\bto\s+(?:say\s+)?", rest, re.I)]
        named = []
        for target, what in splits:
            hits, exact = self.find(target, now)
            if what and exact and len(hits) == 1 and reminder_words(target):
                mine = set(reminder_words(target)) == set(reminder_words(hits[0]["what"]))
                named.append((not mine, len(named), hits[0], what))
        if named:  # best where the words before 'to' are exactly the reminder's
            _, _, r, what = min(named, key=lambda n: n[:2])
            return self._reword(r, what, now)
        if splits and splits[0][1] and not reminder_words(splits[0][0]) and not all(self.find(rest, now)):
            return self._choose(splits[0][0], now, verb,  # 'change my reminder to call Bob'
                                lambda r: self._reword(r, splits[0][1], now))
        return self._choose(rest, now, verb, lambda r: self._ask(
            f"When should I remind you to {r['what']} instead? Say, for example, 4 PM.", now, time_for=r))

    def _reword(self, r, what, now):
        new = self.update(r, what=what)
        if not new:
            return "That reminder has just gone off."
        return f"Okay, I'll remind you {spoken_when(reminder_time(new), now)} to {new['what']} instead."

    def _set_time(self, r, said, now):
        when = self._new_time(said, reminder_time(r), now)
        if not when:
            return self._ask("Sorry, I didn't catch the new time. Say, for example, 4 PM.", now, time_for=r)
        return self._move(r, when, now)

    def _move(self, r, when, now):
        if when <= now:
            return self._ask(f"That would be {spoken_when(when, now)}, which has already passed, so I left it as "
                             "it is. What time do you want?", now, time_for=r)
        new = self.update(r, when=when)
        if not new:
            return "That reminder has just gone off."
        return f"Okay, I moved it. I'll remind you {spoken_when(when, now)} to {new['what']}."

    def _new_time(self, text, old, now):
        """The new time for a reminder that was set for `old`. What isn't said stays as it was:
        'to 4' keeps the day, 'to Friday' keeps the time. The model is asked only for the rest."""
        said = plain(text)
        if m := re.fullmatch(rf"(?:in )?({DURATION})(?: from now)?(?: instead| please)*", said):
            when = now + parse_duration(m[1])
            return when if re.search(r"hour|hr|min|sec", m[1]) else datetime.combine(when.date(), old.time())
        said, clock, day = "at " + said, None, None
        if m := CLOCK.search(said):
            clock, said = read_clock(m), said[:m.start()] + " " + said[m.end():]
            if not clock:
                return None
        if m := re.search(rf"\bnext {WEEKDAY}\b", said):  # small models take it for this week's
            day, said = m[0], said[:m.start()] + " " + said[m.end():]
        elif m := DAY.search(said):
            day, said = m.group(1), said[:m.start()] + " " + said[m.end():]
        if (clock or (day and day != "tonight")) and not set(said.split()) - TIME_FILLER:
            as_was = datetime.combine((parse_due(day, now.date()) if day.startswith("next ") else day_of(day, now.date())) if day else old.date(), old.time())
            hour, minute, sure = clock or (old.hour, old.minute, True)
            if day == "tonight" and 5 <= hour <= 11:
                hour += 12  # the model sometimes makes 'ten tonight' into 'tonight at 10 AM'
            hours = [hour] if sure else [hour % 12 + 12] if day == "tonight" else [hour % 12 + 12, hour % 12]
            times = [as_was.replace(hour=h, minute=minute) for h in hours]
            # am or pm wasn't said: the one still ahead that's closest to the old time
            return min([t for t in times if t > now] or times, key=lambda t: abs(t - as_was))
        prompt = (
            f"Current local date and time: {now:%A %Y-%m-%d %H:%M}.\n"
            f"A reminder is set for {old:%A %Y-%m-%d %H:%M}. The user wants to move it to: \"{text}\"\n\n"
            "'when' is its new absolute local date and time as YYYY-MM-DD HH:MM, in the future. If "
            "they gave only a day, keep the time of day. If they gave only a time, keep the day."
        )
        schema = {"type": "object", "required": ["when"], "properties": {"when": {"type": "string"}}}
        try:
            out = ollama_json(self.model, prompt, schema)
            return datetime.strptime(out["when"].strip()[:16], "%Y-%m-%d %H:%M")
        except requests.RequestException:
            raise
        except Exception:
            return None

    def due(self, now=None):
        """The reminders whose time has come. They stay in the list until they've been said."""
        now = now or datetime.now()
        return [r for r in self.pending() if reminder_time(r) <= now]
