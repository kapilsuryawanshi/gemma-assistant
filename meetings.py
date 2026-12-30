"""Your Outlook calendar: what's on it, when you're free, and a briefing before a meeting.

outlook.py reads the calendar; this file knows what to do with it. The code here works out the days, the free time
and the words, because a small model gets dates wrong. The model only picks the function (see toolbox.py).

It only reads: nothing here can add, move or answer a meeting. What was read stays in memory and is never saved to a
file. It's read again every five minutes while Outlook is open, and when you ask something.

Nothing in here needs the microphone, the voice, the model or assistant.py.
"""

import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import outlook
from planning import hours_in
from tasks import _content, _count, _given, _join, _same_word, parse_due, spoken_day
from toolbox import Tool

AHEAD_DAYS = 14                      # how far ahead it reads without being asked
READ_AGAIN = timedelta(minutes=5)
READ_LATER = timedelta(hours=1)      # ... when Outlook can't be read at all on this computer
FRESH = timedelta(seconds=60)        # what was read this short ago answers a question
STILL_GOOD = timedelta(hours=12)     # with Outlook closed, what was read before answers it, and it says so
WORK_HOURS = (8, 17)                 # where it looks for free time, unless you name a part of the day
SHORTEST = 30                        # minutes: free time shorter than this isn't worth mentioning
MOST_SAID = 8                        # most entries read out for one day
LONGEST_PERIOD = 62                  # days
BRIEF_BEFORE = timedelta(minutes=10)
BRIEF_TRIES = 2                      # how often it calls you for one meeting
LONGEST_MEETING = timedelta(hours=4)  # one that's longer doesn't keep the assistant quiet
FOLLOW_UP = timedelta(minutes=3)     # 'and tomorrow?' is still about the calendar

# ---- what Outlook's numbers mean
FREE, TENTATIVE, BUSY, AWAY = range(4)             # how you're shown (4: working somewhere else)
CANCELLED = (5, 7)
UNSURE, DECLINED, NOT_ANSWERED = 2, 4, 5           # your answer to the invitation

PARTS = {"morning": (6, 12), "afternoon": (12, 17), "evening": (17, 22), "tonight": (17, 22)}

_ABOUT = re.compile(
    r"\b(?:calendars?|meetings?|appointments?|agenda|availab\w+|outlook|double[- ]booked|invit(?:e|es|ed|ation|ations)|free (?:time|slots?|hours?|stretch\w*)|time slots?)\b|"
    r"\bmy (?:\w+ )?(?:schedule|day|week)\b|\b(?:schedule|book|reschedule)\b|"
    r"\b(?:i|me|we|i'm|i am) (?:\w+ ){0,3}(?:free|busy|booked)\b|\bfree (?:today|tomorrow|this|next|on|at|between|from|for|to)\b|"
    r"\b(?:do|did|will|have) (?:i|we) (?:have |got )?(?:\w+ ){0,3}?(?:anything|something|nothing|plans?|time)\b|\bwhat(?:'s| is| do i have| have i got|'s there| is there)? (?:\w+ ){0,2}?(?:on (?:for |at )?(?:today|tomorrow|\w+day|this|next)|"
    r"(?:next|coming up|planned|happening|scheduled|going on)|today|tomorrow|this (?:morning|afternoon|evening|week)|(?:on |next )?\w+day)\b|"
    r"\b(?:attend|squeeze in|fit in)\b|\bplans? for (?:today|tomorrow|this|next|\w+day)\b|\b(?:minute|hour|quick) call\b|"
    r"\bnext (?:call|session|sync)\b|\b(?:find|block|make|got|is there) (?:me )?(?:\w+ ){0,3}?(?:hours?|minutes|time|slot|room) (?:for|to|today|tomorrow|this|on)\b|"
    r"\b(?:when|where|what time|move|cancel|shift|push|postpone|join)\b.*\b(?:call|sync|review|stand-?up|session|demo|workshop|training|interview)\b", re.I)
# ... and these, together with the title of something in the calendar: 'move the budget sync to 4'
_ENTRY = re.compile(r"\b(?:move|cancel|shift|push|postpone|accept|decline|reschedule|join|when|where|what time|how long)\b", re.I)
# 'I spent the whole day in meetings' tells something and asks nothing
_TELLS = re.compile(r"^\W*(?:(?:well|so|oh|yeah|and)[\s,]+)*(?:i|we)(?:'ve| have)? (?:just |also |already )?(?:had|spent|was|were|went|been|attended|came)\b[^?]*$", re.I)
_ELSEWHERE = re.compile(r"\b(?:to|on|off|from) (?:my|the) (?:[\w-]+ )?(?:tasks?|to-?dos?|(?:to-?do |to do |task )?list)\b|\bremind me\b", re.I)  # the task list, reminders
# What's worth telling the model in conversation
_CUE = re.compile(r"\b(?:today|tonight|tomorrow|meetings?|calendar|schedule|agenda|busy|free|focus|my day|time for|this (?:morning|afternoon|evening|week))\b", re.I)
_POLITE = r"^\W*(?:(?:hey|ok|okay|so|and|please|can you|could you|tell me|show me|read(?: me)?|give me|list)[\s,]+)*"
_WHEN = r"(?:(?:for |on )?(?:today|tomorrow|yesterday|(?:this|next|last) week|(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|this (?:morning|afternoon|evening)))"
# Said just like this, there's nothing for the model to work out
_PLAIN_SHOW = re.compile(_POLITE + r"(?:(?:what's|what is|what are) (?:on )?|what (?=(?:meetings|appointments) ))?(?:my |the )?(?:calendar|agenda|schedule|meetings|appointments)(?: do i have)?"
                         rf"(?: look(?:s)? like)?(?: {_WHEN})?(?: please)?[\s.?!]*$|" + _POLITE + rf"(?:do i have any|what) (?:meetings|appointments)(?: do i have)? {_WHEN}[\s.?!]*$", re.I)
_PLAIN_NEXT = re.compile(_POLITE + r"(?:(?:what's|what is|when's|when is|where's|where is) )?my next (?:meeting|appointment|call)(?: today)?(?: please)?[\s.?!]*$", re.I)
_GOES_ON = re.compile(r"^\W*(?:and|what about|how about|then|also)\b(?:[\s,]+[\w']+){1,6}[\s.?!]*$", re.I)
_FOR_WORK = re.compile(r"\b(?:goals?|objectives?|focus\w*|deep work|tasks?|work on|get .* done|concentrate)\b", re.I)

_HOUR = r"(\d{1,2})(?:[:.](\d\d))?\s*([ap]\.?\s?m\b\.?)?"
_BETWEEN = re.compile(rf"\b(?:between|from)\s+{_HOUR}\s*(?:and|to|until|till|-)\s*{_HOUR}", re.I)
_AT = re.compile(rf"\b(?:at|by|around)\s+(?:about\s+)?(?:{_HOUR}(?!\s*(?:%|percent|minutes?|hours?|days?))|(noon|midday))|\b(\d{{1,2}})(?:[:.](\d\d))?\s*([ap]\.?\s?m)\b", re.I)
_MONTHS = "january february march april may june july august september october november december".split()
_MONTH = re.compile(r"\b(?:in|for|during|of) (" + "|".join(_MONTHS) + r")\b(?! \d)|\b(this|next) month\b", re.I)
_WEEKDAY = r"((?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# Words in a title that don't say what the meeting is about
_VAGUE = frozenset("""meeting meetings call calls sync review reviews weekly biweekly daily monthly quarterly status team teams update updates
    catch catchup up discussion discuss session sessions project projects standup stand-up check check-in vs and with 1:1 1 one training design output
    architecture customer client planning plan demo workshop kickoff kick-off prep preparation prepare alignment internal external follow follow-up time new
    work working group call block hold focus lunch appointment appointments invitation office ooo monday tuesday wednesday thursday friday today
    tomorrow next first last calendar event thing things upcoming other more all day week when where write send make finish create get go do
    call report read talk ask about user kapil""".split())
# ... of which these can still be what you ask for: 'what time is the workshop?'
_KINDS = frozenset("""sync syncs review reviews catchup session sessions standup stand-up check-in training design architecture planning demo demos
    workshop workshops kickoff kick-off alignment status interview lunch budget weekly monthly quarterly""".split())
_NOISE = re.compile(r"^(?:(?:updated )?invitation|accepted|tentative|cance(?:l)?led|fwd?|re)\s*:\s*", re.I)
_GOOGLE = re.compile(r"\s+@\s+(?:mon|tue|wed|thu|fri|sat|sun)\w*\b.*$", re.I)  # ' @ Mon Jan 4, 2027 9am - 10am (CST) (...)'
READ_ONLY = ("I can only read your calendar, so I haven't changed anything there. That has to be done in Outlook. "
             "I can remind you of it or put it on your task list.")


@dataclass(frozen=True)
class Event:
    start: datetime
    end: datetime
    title: str
    place: str = ""
    all_day: bool = False
    busy: int = BUSY
    meeting: bool = False   # with others, not just a block in your calendar
    answer: int = 0
    calendar: str = ""      # "" is your main one

    @property
    def takes_time(self):
        """Does it keep you from doing something else? All-day entries are mentioned, but don't fill the day."""
        return not self.all_day and self.busy in (TENTATIVE, BUSY, AWAY) and self.end > self.start


def _attended(e):
    """A meeting with others that you probably go to. Not a block that you made yourself, or one you haven't accepted."""
    return (e.meeting and e.takes_time and not e.calendar and e.busy != TENTATIVE and e.answer not in (UNSURE, NOT_ANSWERED)
            and e.end - e.start <= LONGEST_MEETING)


def make_event(raw):
    """What outlook.py read, as an Event. None for one that's cancelled or that you declined."""
    if raw["meeting"] in CANCELLED or raw["answer"] == DECLINED:
        return None
    title = re.sub(r"\s+", " ", raw["title"]).strip()
    while (shorter := _NOISE.sub("", title)) != title:
        title = shorter
    title = _GOOGLE.sub("", title).strip(" .")[:100] or "something without a title"
    return Event(datetime.fromisoformat(raw["start"]), datetime.fromisoformat(raw["end"]), title, _place(raw["place"]),
                 raw["all_day"], raw["busy"], raw["meeting"] in (1, 3), raw["answer"], raw["calendar"])


def _place(text):
    """Where it is, short enough to say: 'on Teams', 'in Room 4'. An address is cut to its first part."""
    text = re.sub(r"\s+", " ", text).strip()
    for name, words in (("Teams", r"teams\b"), ("Zoom", r"\bzoom\b"), ("Google Meet", r"google meet|meet\.google"), ("Webex", r"\bwebex\b")):
        if re.search(words, text, re.I):
            return f"on {name}"
    text = re.sub(r"https?://\S+", "", text).split(";")[0].split(",")[0].strip()[:50]
    return ("in " if re.match(r"(?:meeting |conference )?room\b|conf\b|building\b", text, re.I) else "at ") + text if text else ""


# ================================================================ saying times

def clock(at, part=True):
    """'9 AM', '1:30 PM', 'noon'"""
    if (at.hour, at.minute) == (12, 0) and part:
        return "noon"
    return f"{at.hour % 12 or 12}" + (f":{at.minute:02}" if at.minute else "") + ((" AM" if at.hour < 12 else " PM") if part else "")


def span(start, end, both="from {} to {}"):
    """'from 9 to 10:30 AM', 'from 11 AM to 1 PM'"""
    same = (start.hour < 12) == (end.hour < 12) and start.date() == end.date() and "noon" not in (clock(start), clock(end))
    return both.format(clock(start, not same), clock(end))


def length(minutes):
    """'45 minutes', '2 hours', '2 and a half hours'"""
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return _count(rest, "minute")
    if rest == 30:
        return "an hour and a half" if hours == 1 else f"{hours} and a half hours"
    return _count(hours, "hour") + (f" and {_count(rest, 'minute')}" if rest else "")


def _on(day, today):
    """The day in a sentence: 'today', 'on Friday'."""
    said = spoken_day(day, today)
    return said if said in ("today", "tomorrow", "yesterday") else f"on {said}"


def _cap(text):
    return text[:1].upper() + text[1:]


# ================================================================ which days and hours are meant

@dataclass
class Period:
    first: date
    last: date
    name: str              # 'today', 'on Friday', 'next week'
    named: bool = True     # False: no day was said


def period(text, today):
    """The days that a sentence is about, or None when it names none. Also in the past."""
    t = text.lower().replace("\u2019", "'")
    monday = today - timedelta(days=today.weekday())
    if m := re.search(r"\b(last|next) (?:work ?)?week\b", t):
        first = monday + timedelta(days=7 if m[1] == "next" else -7)
        return Period(first, first + timedelta(days=6), f"{m[1]} week")
    if re.search(r"\bweekend\b", t):
        saturday = monday + timedelta(days=12 if re.search(r"\bnext weekend\b", t) else 5)
        return Period(max(saturday, today), saturday + timedelta(days=1), "next weekend" if "next weekend" in t else "this weekend")
    if re.search(r"\b(?:this|the|my|rest of the) (?:\w+ )?week\b", t) and not re.search(r"\bin (?:a|the) week\b", t):
        return Period(today, monday + timedelta(days=6), "this week")
    if m := re.search(r"\b(?:next|coming|following) (\d{1,2}|two|three|four|five|six|seven|ten|few) days\b", t):
        n = {"two": 2, "three": 3, "few": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}.get(m[1]) or int(m[1])
        return Period(today, today + timedelta(days=min(n, LONGEST_PERIOD)), f"in the next {n} days")
    if m := _MONTH.search(t):
        month = _MONTHS.index(m[1]) + 1 if m[1] else today.month % 12 + 1 if m[2] == "next" else today.month
        year = today.year + (month < today.month)
        last = (date(year, month, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return Period(max(today, date(year, month, 1)), last, f"in {_cap(_MONTHS[month - 1])}" if m[1] else f"{m[2]} month")
    day = None
    if m := re.search(rf"\blast {_WEEKDAY}\b", t):
        day = today - timedelta(days=(today.weekday() - _DAY_NAMES.index(m[1])) % 7 or 7)
    elif m := re.search(rf"\bthis {_WEEKDAY}\b", t):
        day = today + timedelta(days=(_DAY_NAMES.index(m[1]) - today.weekday()) % 7)
    elif not re.search(r"\b(?:tomorrow|today|\w+day)\b", t) and (m := re.search(r"\bon the (\d{1,2})(?:st|nd|rd|th)\b(?! of)", t)):
        for n in range(62):
            if (today + timedelta(days=n)).day == int(m[1]):
                day = today + timedelta(days=n)
                break
    day = day or parse_due(t, today)
    return Period(day, day, _on(day, today)) if day else None


def _hour(hour, minute, part, after=None):
    """A time as it's said about a working day: 3 is in the afternoon, 9 in the morning. after: the start, for an end."""
    hour, minute = int(hour), int(minute or 0)
    if hour > 23 or minute > 59:
        return None
    if part:
        hour = hour % 12 + (12 if part.lower().startswith("p") else 0)
    elif hour < 7 or (after is not None and hour < 12 and time(hour, minute) <= after):
        hour += 12
    return time(hour, minute) if hour < 24 else None


def hours_said(text):
    """(from, to) as named in a sentence: 'between 2 and 4', and 'at 3' as (15:00, None). None when there are none."""
    if m := _BETWEEN.search(text):
        start = _hour(m[1], m[2], m[3] or (m[6] if m[6] and int(m[1]) <= int(m[4]) < 12 else None))
        end = start and _hour(m[4], m[5], m[6], start)
        return (start, end) if start and end and end > start else None
    if m := _AT.search(text):
        at = time(12) if m[4] else _hour(m[1], m[2], m[3]) if m[1] else _hour(m[5], m[6], m[7])
        return (at, None) if at else None
    return None


def part_said(text):
    return next((p for p in PARTS if re.search(rf"\b{p}\b", text, re.I)), None)


def free_slots(events, start, end, shortest=SHORTEST):
    """The free time between two moments of a day: [(from, to)]."""
    out, at = [], start
    for e in sorted((e for e in events if e.takes_time), key=lambda e: e.start):
        if e.start > at and at < end:
            out.append((at, min(e.start, end)))
        at = max(at, e.end)
    if at < end:
        out.append((at, end))
    return [(a, b) for a, b in out if b - a >= timedelta(minutes=shortest)]


def _soon(now):
    """Now, rounded up to five minutes, so that it can be said."""
    now = now.replace(second=0, microsecond=0)
    return now + timedelta(minutes=-now.minute % 5)


# ================================================================ the feature

class Meetings:
    def __init__(self, read=outlook.read, settings=None, save=None, hours=WORK_HOURS, next_task=None, related=None, note=print):
        """read: see outlook.read. settings: {"calendars": the other ones to read, "briefings": bool}, which save(settings) keeps.
        next_task() gives a sentence about what to use free time for, or "". related(title) gives lines about what a
        meeting has to do with: open tasks and notes. note(text) writes to the console."""
        settings = settings if isinstance(settings, dict) else {}
        self.read, self.save, self.hours, self.note = read, save or (lambda s: None), hours, note
        self.also = [c for c in settings.get("calendars") or [] if isinstance(c, dict) and {"name", "store", "id"} <= c.keys()]
        self.briefings = bool(settings.get("briefings", True))
        self.next_task, self.related = next_task or (lambda: ""), related or (lambda title: [])
        self.lock = threading.Lock()       # one reading at a time
        self.known = None                  # (when it was read, first day, last day, [Event])
        self.next_read = datetime.min      # when to read again by itself
        self.trouble = ""                  # what's wrong, so that the console says it once
        self.gone = set()                  # calendars that weren't there, which was said
        self.heard, self.now = "", None    # what was said, and when
        self.last = None                   # (the function that answered, when): for 'and tomorrow?'
        self.called = {}                   # meeting: how often it called you for it

    # ================================================================ reading
    def _fetch(self, first, last, now, names=False):
        """Reads the calendar, and keeps what it read. Returns ([Event], the names of the other calendars)."""
        with self.lock:
            got = self.read(first, last, self.also, names)
            events = sorted(filter(None, map(make_event, got["events"])), key=lambda e: (e.start, e.end, e.title))
            if first <= now.date() and last >= now.date() + timedelta(days=AHEAD_DAYS):
                self.known = (now, first, last, events)
            for name in set(got["gone"]) - self.gone:
                self.note(f"[calendar] I can't find the calendar {name} any more")
            self.gone = set(got["gone"])
        if self.trouble:
            self.note("[calendar] reading Outlook works again")
        self.trouble = ""
        return events, got["calendars"]

    def _failed(self, e):
        if self.trouble != e.why:
            self.note(f"[calendar] {e}" + (f" ({e.detail})" if e.detail else ""))
        self.trouble = e.why

    def keep_fresh(self, now=None):
        """Reads again when it's time to, on a thread of its own. Called every few seconds."""
        now = now or datetime.now()
        if now < self.next_read:
            return False
        self.next_read = now + READ_AGAIN

        def work():
            try:
                self._fetch(now.date(), now.date() + timedelta(days=AHEAD_DAYS), now)
            except outlook.OutlookError as e:
                self._failed(e)
                if e.why not in ("closed", "busy"):  # that doesn't change by itself
                    self.next_read = datetime.now() + READ_LATER
            except Exception as e:
                self.note(f"[calendar] {type(e).__name__}: {e}")
                self.next_read = datetime.now() + READ_LATER
        threading.Thread(target=work, daemon=True).start()
        return True

    def _events(self, first, last):
        """The entries from one day to another, and what to say first when they aren't fresh. Raises OutlookError."""
        now = self.now
        today = now.date()
        reads = (min(first, today), max(last, today + timedelta(days=AHEAD_DAYS)))
        known, before = self.known, ""
        covers = known and known[1] <= first and known[2] >= last
        if covers and now - known[0] < FRESH:
            events = known[3]
        else:
            try:
                events, _ = self._fetch(*reads, now)
            except outlook.OutlookError as e:
                self._failed(e)
                if not covers or now - known[0] > STILL_GOOD:
                    raise
                events, before = known[3], f"I can't read Outlook right now, so this is from {clock(known[0])}. "
        return self._between(events, first, last), before

    @staticmethod
    def _between(events, first, last):
        opens, closes = datetime.combine(first, time()), datetime.combine(last + timedelta(days=1), time())
        return [e for e in events if e.start < closes and (e.end > opens or e.start >= opens)]

    def _known_today(self, now):
        """Today's entries as read before, without reading: for what it says by itself. [] when that's too long ago."""
        known = self.known
        if not known or now - known[0] > STILL_GOOD or not known[1] <= now.date() <= known[2]:
            return []
        return self._between(known[3], now.date(), now.date())

    # ================================================================ the answers
    def _period(self, day=None):
        """The days that are meant: from your own words, else from what the model made of them, else today."""
        today = self.now.date()
        given = _given(day)
        found = period(self.heard, today) or (given and period(given, today))
        if not found:
            return Period(today, today, "today", False)
        found.last = min(found.last, found.first + timedelta(days=LONGEST_PERIOD))
        return found

    def _entry(self, e, day, place=False, times=span):
        """'Design review from 9 to 10 AM'"""
        opens = datetime.combine(day, time())
        if e.start < opens and e.end >= opens + timedelta(days=1):
            said = f"{e.title}, all day"
        elif e.start < opens:
            said = f"{e.title} until {clock(e.end)}"
        elif e.end.date() > day and e.end != opens + timedelta(days=1):
            said = f"{e.title} from {clock(e.start)}"
        elif e.end == e.start:
            said = f"{e.title} at {clock(e.start)}"
        else:
            said = f"{e.title} {times(e.start, e.end)}"
        return said + (f" {e.place}" if place and e.place else "") + (", which you haven't answered" if e.answer == NOT_ANSWERED else
                                                                      ", tentatively" if e.busy == TENTATIVE or e.answer == UNSURE else "")

    def show_meetings(self, day=None, about=None):
        p, today = self._period(day), self.now.date()
        words = [w for w in _content(_given(about) or "") if any(_same_word(w, h) for h in _content(self.heard))]
        if telling := [w for w in words if w not in _VAGUE]:
            words = telling  # 'the Contoso call' isn't every call
        else:  # 'the workshop', but not 'my meetings today'
            words = [w for w in words if w in _KINDS]
        if not words and not p.named:  # 'when is the design sync?': all its words are vague, but together they may be a title
            words = self._title_words()
        if words and not p.named:
            p = Period(today, today + timedelta(days=AHEAD_DAYS), "in the next two weeks", False)
        events, before = self._events(p.first, p.last)
        if words:
            return before + self._found(events, words, p)
        if p.first != p.last:
            return before + self._days(events, p)
        part, day = part_said(self.heard), p.first
        if part and "good " + part not in self.heard.lower():
            a, b = (datetime.combine(day, time(h)) for h in PARTS[part])
            events = [e for e in events if e.all_day or e.start < b and e.end > a]
            p.name = {"today": "tonight" if part == "tonight" else f"this {part}"}.get(p.name, f"{p.name} {part}")
        elif (said := hours_said(self.heard)) and said[1] is None:
            return before + self._at(self._between(events, day, day), datetime.combine(day, said[0]), p.name, None, asked=False)
        return before + self._day(events, day, p.name)

    def _title_words(self, text=None):
        """The words you said that a title in the calendar has too: at least two of them, or one that's telling."""
        said = _content(text or self.heard)
        for e in (self.known[3] if self.known else []):
            hits = [w for w in dict.fromkeys(_content(e.title)) if any(_same_word(w, s) for s in said)]
            if len(hits) >= 2 or hits and hits[0] not in _VAGUE:
                return hits
        return []

    def _day(self, events, day, name):
        whole = [e for e in events if e.all_day]
        timed = [e for e in events if not e.all_day]
        over = [e for e in timed if e.end <= self.now and e.end > e.start] if day == self.now.date() else []
        left = [e for e in timed if e not in over]
        said = []
        if left:
            few = len(left) <= 2
            more = f", and {len(left) - MOST_SAID} more" if len(left) > MOST_SAID else ""
            there = "still have" if over else "have" if day >= self.now.date() else "had"
            said.append(f"You {there} {_count(len(left), 'thing')} on your calendar {name}: "
                        + (_join(self._entry(e, day, few) for e in left) if len(left) <= MOST_SAID and not any("," in self._entry(e, day, few) for e in left)
                           else "; ".join(self._entry(e, day, few) for e in left[:MOST_SAID])) + f"{more}.")
        elif over:
            said.append(f"There's nothing left on your calendar {name}. " + ("One entry is" if len(over) == 1 else f"{len(over)} entries are") + " over.")
        else:
            said.append(f"There's nothing {'with a time ' if whole else ''}on your calendar {name}.")
        if whole:
            said.append(f"All day: {_join(e.title for e in whole)}.")
        return " ".join(said)

    def _days(self, events, p):
        """More than one day: only when each thing starts, day by day."""
        said, today, left = [], self.now.date(), 0
        for n in range((p.last - p.first).days + 1):
            day = p.first + timedelta(days=n)
            here = [e for e in self._between(events, day, day) if not e.all_day and e.start.date() == day and (e.end > self.now or p.last < today)]
            if not here:
                continue
            if len(said) == 7:
                left += len(here)
                continue
            more = f" and {len(here) - 5} more" if len(here) > 5 else ""
            said.append(f"{_cap(_on(day, today))}: " + (", ".join if more else _join)([f"{e.title} at {clock(e.start)}" for e in here[:5]]) + more + ".")
        whole = list(dict.fromkeys(e.title for e in events if e.all_day))
        if left:
            said.append(f"After that there are {left} more.")
        if whole:
            said.append(f"All day, on one or more days: {_join(whole[:4])}.")
        return " ".join(said) or f"There's nothing on your calendar {p.name}."

    def _found(self, events, words, p):
        def fits(e):
            return sum(any(_same_word(w, t) for t in _content(e.title)) for w in words)
        best = max(map(fits, events), default=0)
        if best < len(words) and all(w in _VAGUE for w in words):
            best = 0  # a design review isn't a budget review
        hits = [e for e in events if fits(e) == best and (e.end > self.now or p.last < self.now.date() or p.named)] if best else []
        if not hits:
            said = ' '.join(w for w in re.findall(r"[^\s?.!,]+", self.heard) if any(_same_word(w.lower(), v) for v in words))
            return f"I can't find {said} on your calendar {p.name}."
        e, today = hits[0], self.now.date()
        when = "all day" if e.all_day else span(e.start, e.end)
        be = "was" if e.end <= self.now else "is"
        said = f"{e.title} {be} {_on(e.start.date(), today)}, {when}" + (f", {e.place}" if e.place else "") + "."
        others = [h for h in hits[1:] if h.title != e.title or h.start.date() != e.start.date()][:3]
        if others:
            said += " There's also " + _join(f"{h.title} {_on(h.start.date(), today)}" + ("" if h.all_day else f" at {clock(h.start)}") for h in others) + "."
        return said

    def next_meeting(self):
        today = self.now.date()
        events, before = self._events(today, today + timedelta(days=AHEAD_DAYS))
        timed = [e for e in events if not e.all_day]
        if re.search(r"\b(?:meeting|call)\b", self.heard, re.I) and any(e.meeting and e.start > self.now for e in timed):
            timed = [e for e in timed if e.meeting]  # not the block for the gym
        running = [e for e in timed if e.start <= self.now < e.end]
        coming = [e for e in timed if e.start > self.now]
        said = [f"You're in {running[0].title} until {clock(running[0].end)}."] if running else []
        if not coming:
            return before + " ".join(said + ["There's nothing after that in the next two weeks." if said else "There's nothing on your calendar in the next two weeks."])
        e = coming[0]
        same = [o for o in coming[1:] if o.start == e.start]
        minutes = -(-(e.start - self.now).total_seconds() // 60)
        when = f"{_on(e.start.date(), today)} {span(e.start, e.end)}" + (f", in {length(minutes)}" if minutes < 600 else "")
        said.append(f"{'After that, ' if said else ''}{e.title} is {when}" + (f", {e.place}" if e.place else "") + "."
                    + (" You haven't answered the invitation." if e.answer == NOT_ANSWERED else ""))
        if same:
            said.append(f"At the same time there's {_join(o.title for o in same)}.")
        return before + " ".join(said)

    def find_free_time(self, day=None, minutes=None):
        p, now = self._period(day), self.now
        if p.last < now.date():
            return "That day is over. I can look for free time today or later."
        events, before = self._events(p.first, p.last)
        asked = hours_in(self.heard)
        shortest = round(asked * 60) if asked else SHORTEST
        if p.first != p.last:
            return before + self._free_days(events, p, shortest, bool(asked))
        day, name = p.first, p.name
        said, part = hours_said(self.heard), part_said(self.heard)
        away = [e.title for e in events if e.all_day and e.busy == AWAY]
        after = f" You're marked as out of office that day: {_join(away)}." if away else ""
        if said and said[1] is None:
            return before + self._at(events, datetime.combine(day, said[0]), name, asked) + after
        hours = PARTS[part] if part else self.hours
        if part == "morning":
            hours = (min(max(hours[0], self.hours[0]), 11), 12)  # not from 6 AM on
        a, b = said or map(time, hours)
        start, end = datetime.combine(day, a), datetime.combine(day, b)
        if part and name in ("today", "tomorrow"):
            name = ("tonight" if part == "tonight" else f"this {part}") if name == "today" else f"tomorrow {part}"
        if day == now.date():
            if now >= end and not said and not part:
                end = datetime.combine(day, time(PARTS["evening"][1]))  # asked after work: the evening
            start = max(start, _soon(now))
            if start >= end:
                return "That time is over for today."
        slots = free_slots(events, start, end, shortest)
        if not slots:
            what = f"{length(shortest)} free" if asked else "any free time"
            return before + f"You don't have {what} {name} {span(start, end, 'between {} and {}')}." + after
        if slots == [(start, end)]:
            text = f"You're free {name} {span(start, end, 'from {} to {}')}."
        else:
            text = f"You're free {name} {_join(span(*s) for s in slots)}."
            longest = max(slots, key=lambda s: s[1] - s[0])
            if len(slots) > 1:
                text += f" The longest stretch is {length((longest[1] - longest[0]).total_seconds() // 60)}, from {clock(longest[0])}."
        if (day - now.date()).days <= 1 and _FOR_WORK.search(self.heard) and (task := self.next_task()):
            text += f" {task}"
        return before + text + after

    def _at(self, events, at, name, hours, asked=True):
        """Are you free at this time? asked: just like that, so with a yes or no."""
        until = at + timedelta(hours=hours or 0.5)
        clash = [e for e in events if e.takes_time and e.start < until and e.end > at]
        if not clash:
            later = [e for e in events if e.takes_time and e.start >= until]
            return f"{'Yes, you' if asked else 'You'}'re free at {clock(at)} {name}" + (f", until {later[0].title} at {clock(later[0].start)}." if later else ".")
        end, last = max(e.end for e in clash), None
        while last != end:  # what follows right after it counts too
            last, end = end, max([end, *(e.end for e in events if e.takes_time and e.start <= end)])
        return (f"{'No, at' if asked else 'At'} {clock(at)} {name} you have {_join(self._entry(e, at.date()).split(', ')[0] for e in clash)}."
                + (f" You're free again from {clock(end)}." if end.date() == at.date() else ""))

    def _free_days(self, events, p, shortest, asked):
        """The longest free stretch of each working day."""
        out, whole, one_week = [], [], (p.last - p.first).days < 7
        for n in range((p.last - p.first).days + 1):
            day = p.first + timedelta(days=n)
            if day < self.now.date() or day.weekday() > 4 and p.last - p.first > timedelta(days=1) or len(out) + len(whole) == 5:
                continue
            here = self._between(events, day, day)
            start, end = (datetime.combine(day, time(h)) for h in self.hours)
            if day == self.now.date():
                start = max(start, _soon(self.now))
            if any(e.all_day and e.busy == AWAY for e in here):
                out.append((None, day))
            elif (slots := free_slots(here, start, end, shortest)) == [(start, end)] and day != self.now.date():
                whole.append(day)
            elif slots:
                out.append((max(slots, key=lambda s: s[1] - s[0]), day))
        free = [(s, d) for s, d in out if s]
        away = [d for s, d in out if not s]
        today = self.now.date()

        def on(day):
            said = _on(day, today)
            return said.split(",")[0] if one_week else said
        text = f"You're free all day {_join(map(on, whole))} {p.name}." if whole else ""
        if free:
            text += (f" {'Otherwise, your' if whole else 'Your'} longest free {'stretch' if len(free) == 1 else 'stretches'}{'' if whole else ' ' + p.name}: "
                     + _join(f"{on(d)} {span(*s)}" for s, d in free) + ".")
        text = (text.strip() or f"I can't find {length(shortest) + ' free' if asked else 'free time'} {p.name}.")
        if away:
            text += f" You're marked as out of office {_join(map(on, away))}."
        return text

    # ================================================================ settings
    def use_calendar(self, name=None, use=None):
        """Reads another calendar along with the main one, or stops doing so."""
        _, others = self._fetch(self.now.date(), self.now.date() + timedelta(days=AHEAD_DAYS), self.now, names=True)
        off = str(use).lower() in ("false", "no", "off", "0") or bool(re.search(r"\b(?:stop|don'?t|do not|no longer|remove|without|only|leave out|ignore|exclude)\b", self.heard, re.I))
        said = [w for w in _content(self.heard) if w not in ("calendar", "calendars")]
        among = self.also if off else others
        hits = [c for c in among if (words := _content(c["name"])) and any(_same_word(w, s) for w in words for s in said)]
        most = max((sum(any(_same_word(w, s) for w in _content(c["name"])) for s in said) for c in hits), default=0)
        hits = [c for c in hits if sum(any(_same_word(w, s) for w in _content(c["name"])) for s in said) == most]
        reading = f" I read your main calendar{' and ' + _join(c['name'] for c in self.also) if self.also else ' only'} now."
        if len(hits) != 1:
            if len(hits) > 1:
                return f"Which one do you mean: {_join(c['name'] for c in hits)}?"
            rest = [c["name"] for c in others if c["id"] not in {a["id"] for a in self.also}]
            return ("There are no other calendars in your Outlook." if not others else
                    (f"The other calendars in your Outlook are {_join(rest)}." if rest else "") + reading).strip()
        pick = hits[0]
        self.also = [c for c in self.also if c["id"] != pick["id"]] + ([] if off else [pick])
        self.known, self.next_read = None, datetime.min  # read it all again
        self._keep()
        return f"Okay, I no longer look at the calendar {pick['name']}." if off else f"Okay, from now on I look at the calendar {pick['name']} too."

    def meeting_briefings(self, on=None):
        off = str(on).lower() in ("false", "no", "off", "0") or bool(re.search(r"\b(?:stop|don'?t|do not|no more|never|quit|turn off)\b", self.heard, re.I))
        self.briefings = not off
        self._keep()
        return "Okay, no more briefings before meetings." if off else "Okay, I'll brief you about ten minutes before each meeting with others."

    def _keep(self):
        self.save({"calendars": self.also, "briefings": self.briefings})

    @staticmethod
    def change_calendar():
        return READ_ONLY

    # ================================================================ what it uses by itself
    def in_meeting(self, now=None):
        """Are you in a meeting with others now? Not a block that you made yourself, or one you haven't accepted."""
        now = now or datetime.now()
        return any(_attended(e) and e.start <= now < e.end for e in self._known_today(now))

    def today(self, now=None):
        """Today's entries with a time, as read before."""
        return [e for e in self._known_today(now or datetime.now()) if not e.all_day]

    def over(self, now, within):
        """The meetings with others that ended today, at most this long ago, the last one last (see debrief.py)."""
        return sorted((e for e in self._known_today(now) if _attended(e) and e.end <= now <= e.end + within), key=lambda e: e.end)

    def attended(self, now):
        """The meetings with others that are over today."""
        return self.over(now, timedelta(days=1))

    def known_on(self, day, now=None):
        """The entries of a day as read before, without reading. None when that isn't known (see wrapup.py)."""
        known = self.known
        if not known or (now or datetime.now()) - known[0] > STILL_GOOD or not known[1] <= day <= known[2]:
            return None
        return self._between(known[3], day, day)

    def between(self, first, last, now=None):
        """The entries of some days, also past ones, read from Outlook now if need be: ([Event], "" or why they aren't there).
        See workfacts.py."""
        self.now = now or datetime.now()
        try:
            return self._events(first, last)[0], ""
        except outlook.OutlookError as e:
            self._failed(e)
            return [], str(e)

    def longest_free(self, day):
        """The longest free time of at least an hour in the working hours of a day, as (start, end), or None."""
        start, end = (datetime.combine(day, time(h)) for h in self.hours)
        return max(free_slots(self.known_on(day) or [], start, end, 60), key=lambda s: s[1] - s[0], default=None)

    def soon(self, now, within):
        """Does a meeting with others start that soon, or is one going on?"""
        return any(_attended(e) and e.start <= now + within and e.end > now for e in self._known_today(now))

    @staticmethod
    def _key(e):
        return (e.title, e.start)

    def to_brief(self, now=None):
        """The meetings that start within ten minutes, all at the same time, if it's to say something about them now."""
        now = now or datetime.now()
        if not self.briefings or self.in_meeting(now):
            return []
        soon = [e for e in self._known_today(now) if e.meeting and e.takes_time and now < e.start <= now + BRIEF_BEFORE
                and self.called.get(self._key(e), 0) < BRIEF_TRIES]
        return [e for e in soon if e.start == soon[0].start]

    def calling(self, events):
        """It's about to call you for these."""
        self.called = {k: n for k, n in self.called.items() if k[1].date() >= events[0].start.date()}
        for e in events:
            self.called[self._key(e)] = self.called.get(self._key(e), 0) + 1

    def briefed(self, events):
        for e in events:
            self.called[self._key(e)] = BRIEF_TRIES

    def still_on(self, events, now=None):
        """Those that weren't moved or cancelled meanwhile, and aren't long under way."""
        now = now or datetime.now()
        there = {self._key(e): e for e in self._known_today(now)}
        return [there[self._key(e)] for e in events if self._key(e) in there and now < e.start + timedelta(minutes=5)]

    def briefing(self, events, now=None):
        """What to say before these meetings start."""
        now = now or datetime.now()
        e = events[0]
        minutes = -(-(e.start - now).total_seconds() // 60)
        when = f"in {_count(int(minutes), 'minute')}, at {clock(e.start)}" if minutes >= 1 else "now"
        if len(events) > 1:
            return f"You have {len(events)} meetings that start {when}: {_join(o.title + (' ' + o.place if o.place else '') for o in events)}."
        said = [f"{_cap(e.title)} starts {when}" + (f", {e.place}" if e.place else "") + "."]
        if e.answer == NOT_ANSWERED:
            said.append("You haven't answered the invitation.")
        return " ".join(said + list(self.related(e.title)))

    def day_line(self, now=None):
        """The calendar in the first check-in of the day, or ''."""
        now = now or datetime.now()
        events = self._known_today(now)
        left = [e for e in events if not e.all_day and e.end > now and e.busy != FREE]
        if not left:
            return ""
        first = [f"{e.title} at {clock(e.start)}" for e in left[:4] if e.start > now] or [f"{left[0].title} until {clock(left[0].end)}"]
        said = f"On your calendar today: {_join(first)}" + (f", and {len(left) - 4} more" if len(left) > 4 else "") + "."
        start, end = (datetime.combine(now.date(), time(h)) for h in self.hours)
        slots = free_slots(events, max(start, _soon(now)), end, 60)
        if slots:
            said += f" Your longest free stretch is {span(*max(slots, key=lambda s: s[1] - s[0]))}."
        return said

    def room_today(self, minutes, now=None):
        """The first free time today that's long enough, in a sentence, or ''. From what was read before."""
        now = now or datetime.now()
        if not self.known or now - self.known[0] > STILL_GOOD:
            return ""
        start, end = (datetime.combine(now.date(), time(h)) for h in self.hours)
        slot = next(iter(free_slots(self._known_today(now), max(start, _soon(now)), end, minutes)), None)
        return f"You have time for that today {span(*slot)}." if slot else ""

    def lines(self, first, last, now=None):
        """The calendar as plain lines for the model, from what was read before."""
        now, known = now or datetime.now(), self.known
        if not known or now - known[0] > STILL_GOOD:
            return []
        out = []
        for n in range((last - first).days + 1):
            day = first + timedelta(days=n)
            here = [e for e in self._between(known[3], day, day) if e.all_day or e.end > now]
            out.append(f"{spoken_day(day, now.date())}: " + ("; ".join(f"{e.title} (all day)" if e.all_day else self._entry(e, day) for e in here[:10]) or "nothing"))
        return out

    def block(self, said, now=None):
        """What goes along with a question in conversation, when it's about your day."""
        now = now or datetime.now()
        if not _CUE.search(said):
            return ""
        p = period(said, now.date())
        first = max(p.first, now.date()) if p else now.date()
        last = min(p.last, first + timedelta(days=4)) if p else first
        lines = self.lines(first, last, now) if last >= first else []
        return "Their Outlook calendar, still to come (you can read it, not change it): " + " / ".join(lines) if lines else ""

    # ================================================================ for the toolbox (toolbox.py says what each of these is for)
    def _run(self, function, *args, **kwargs):
        try:
            answer = function(*args, **kwargs)
        except outlook.OutlookError as e:
            self._failed(e)
            return str(e)
        self.last = (function, datetime.now())
        return answer

    def _says(self, function):
        def handler(**arguments):
            return self._run(function, **arguments)
        return handler

    def command(self, text, now=None):
        self._hear(text, now)
        last, self.last = self.last, None
        if _PLAIN_SHOW.match(text):
            return self._run(self.show_meetings)
        if _PLAIN_NEXT.match(text):
            return self._run(self.next_meeting)
        if last and datetime.now() - last[1] <= FOLLOW_UP and _GOES_ON.match(text) and (period(text, self.now.date()) or hours_said(text)):
            return self._run(last[0] if last[0] in (self.show_meetings, self.find_free_time) else self.show_meetings)
        return None

    def _hear(self, text, now=None):
        self.heard, self.now = text.replace("\u2019", "'"), now or datetime.now()

    def drop_question(self):
        self.last = None

    def about(self, text):
        text = text.replace("\u2019", "'")
        if _TELLS.match(text) or _ELSEWHERE.search(text) and not re.search(r"\bcalendar\b", text, re.I):
            return False
        return bool(_ABOUT.search(text)) or bool(_ENTRY.search(text)) and bool(self._title_words(text))

    def instead_of(self, text):
        """'What's on my agenda today?' is about the calendar, also when the tasks have an answer."""
        return {"todays_focus"} if re.search(r"\b(?:calendar|agenda|meetings?|appointments?)\b", text, re.I) else set()

    def context(self, text="", now=None):
        self._hear(text, now)
        return ("The user's Outlook calendar holds their meetings and appointments. You can look things up in it with functions, but not "
                "change it. Call these only when the user asks about their own calendar or time, not when they tell you something or "
                "want advice. The to-do list and reminders are something else.")

    @property
    def tools(self):
        day = ("string", "The day or days in the user's own words, like 'tomorrow', 'Friday' or 'next week'. Empty if they said none", False)
        return [
            Tool("show_meetings", "Tell the user what's on their calendar: the meetings and appointments of a day or week, or when a certain "
                 "meeting is.", self._says(self.show_meetings), {
                     "day": day, "about": ("string", "Only if they ask about a certain meeting: words from its title", False)}),
            Tool("next_meeting", "Tell the user what their next meeting is, or what comes next on their calendar.", self._says(self.next_meeting), {}),
            Tool("find_free_time", "Tell the user when they're free, whether they're free or busy at some time, or where there's room for "
                 "focused work.", self._says(self.find_free_time), {"day": day}),
            Tool("change_calendar", "Call this when the user wants to add, book, move, cancel, accept or decline a meeting or appointment.",
                 self.change_calendar, {}),
            *([Tool("use_calendar", "Choose which calendars you read: tell which other calendars there are, such as a personal one, or start or "
                    "stop reading one of them.", self._says(self.use_calendar), {
                        "name": ("string", "The name of the calendar, if they said one", False),
                        "use": ("boolean", "False to stop reading it", False)})] if re.search(r"\bcalendars?\b", self.heard, re.I) else []),
            *([Tool("meeting_briefings", "Turn the short briefing before each meeting on or off.", self._says(self.meeting_briefings), {
                "on": ("boolean", "False to turn it off", True)})] if re.search(r"\b(?:brief\w*|before (?:my |each |every |a )?meetings?)\b", self.heard, re.I) else [])]


def related_to(title, tasks, notes, today, say=lambda text: text):
    """What the open tasks and the notes have to do with a meeting: at most two sentences. tasks: as in the task
    list. notes: [(when, text)], the newest last. say(text) puts a note in the second person.
    One telling word in common is enough, but 'review' or 'design' alone isn't."""
    words = [w for w in dict.fromkeys(_content(title)) if len(w) > 1 and not w.isdigit()]

    def fits(text):
        theirs = _content(text)
        hits = [w for w in words if any(_same_word(w, t) for t in theirs)]
        telling = [w for w in hits if w not in _VAGUE and len(w) > 2]
        return bool(telling) and (len(telling) > 1 or len([w for w in words if w not in _VAGUE]) <= 2)
    out = []
    due = sorted((t for t in tasks if t["status"] != "done" and fits(f"{t['title']} {t['project'] or ''}")), key=lambda t: t["due"] or "9999")[:2]
    if due:
        def line(t):
            if not t["due"]:
                return t["title"]
            day = date.fromisoformat(t["due"])
            return f"{t['title']}, {'which was due' if day < today else 'due'} {spoken_day(day, today)}"
        out.append(f"Still open on your task list: {'; '.join(map(line, due))}.")
    if note := next((n for _, n in reversed(notes) if fits(n)), None):
        out.append(f"From my notes: {say(note).rstrip('.')}.")
    return out
