"""After a meeting: you talk for a minute, and it keeps what was decided, what you have to do and what others owe you.

When a meeting with others is over (meetings.py knows when) and your microphone is free again, it asks how it went. You
can also start: 'debrief the design review', or tell it in one go. It doesn't record the meeting: it only knows what you
tell it afterwards. The model sorts what you said, and the code here checks that: each item has to be made of your words,
and names and days have to be ones that you said.

    your actions          go on your task list (tasks.py), with the meeting they came from
    what others owe you   goes on the list of answers you're waiting for (emails.py)
    decisions             are kept in debriefs.json, for 'what did we decide?' and the briefing before the next one
    something achieved    can be evidence for a goal (evidence.py), after your yes

It's saved at once and read back. If something is wrong, say so: 'no, Tom does that', 'leave out the last one', 'undo
that'. Nothing in here needs the microphone, the voice or assistant.py.
"""

import re
from datetime import date, datetime, timedelta
from pathlib import Path

from dates import days_asked, on_day, parse_due, spoken_day
from emails import due_day, similar, title_of
from meetings import VAGUE, period
from phrases import argument, content_words, plain_words, said_yes, same_word
from questions import OpenQuestion
from store import JsonStore
from toolbox import Tool

ASK_WITHIN = timedelta(hours=2)       # how long after a meeting it still asks
ASK_TRIES = 2                         # how often it calls you for one meeting
SHORTEST = timedelta(minutes=20)      # it doesn't ask after a shorter one, such as a stand-up
NEXT_SOON = timedelta(minutes=5)      # nor when the next meeting starts this soon: it asks after that one
LATER = timedelta(minutes=30)         # 'later' means after this
TELL_WITHIN = timedelta(minutes=10)   # how long what you say may be the debrief it asked for
CORRECT_WITHIN = timedelta(minutes=5)
KEEP = timedelta(days=400)            # a year of decisions, for the appraisal
LEAST = 4                             # words: anything shorter isn't a debrief
AT_ONCE = 90                          # words that the model gets in one go: with more, it starts to leave things out
MOST_SAID = 6                         # most things of one kind read out
EXPLAINED = 3                         # how often it says that you can correct it

_POLITE = r"^\W*(?:(?:please|hey|ok|okay|so|and|can you|could you|can we|let's|let us|i want to|i'd like to|time (?:for|to)|start|do|begin)[\s,]+)*"
_START = re.compile(_POLITE + r"(?:(?:a|the|my|me|with) )*(?:meeting )?de-?brief(?:ing)?(?: me)?(?:,? please)?(?:\s+(?:on|of|for|about|from|after)?\s*(?P<what>[^.:,;!?]{0,60}))?[\s.!:,]*$", re.I)
_LEAD = re.compile(_POLITE + r"(?:(?:a|the|my|me|quick) )*(?:meeting )?de-?brief(?:ing)?(?: me)?\b(?:\s+(?:on|of|for|about|from|after)\b)?", re.I)
_ABOUT = re.compile(r"\bde-?brief\w*\b|\b(?:meetings?|call|sync|workshop|review|session|interview|demo)\b.{0,80}\b(?:decided?|agreed|decisions?|outcomes?|came out|action (?:items|points)|"
                    r"next steps|will|has to|have to|needs? to|is going to|concluded|promised|owes?)\b|\b(?:decided?|agreed|decisions?|outcomes?|came out of|action (?:items|points)|"
                    r"promised|(?:notes?|results?) (?:from|of))\b.{0,80}\b(?:meetings?|call|sync|workshop|review|session|interview|demo)\b|"
                    r"\b(?:which|what|any|the|our) decisions?\b|\b(?:ask\w*|remind\w*)\b.{0,30}\bafter (?:my |each |every |the |a |this )?(?:\w+ )?meetings?\b", re.I)
_SETTING = re.compile(r"\b(?:stop|don'?t|do not|never|no more|quit|start|again|always|turn (?:on|off))\b", re.I)
_OFF = re.compile(r"\b(?:stop|don'?t|do not|never|no more|quit|turn off|no longer)\b", re.I)
_LEAVE = re.compile(r"\b(?:stop|don'?t|do not|never|no need to)\b(?: \w+){0,3} (?:ask|debrief)\w*\b", re.I)
_SKIP = re.compile(r"^\W*(?:(?:no|nope|nah|nothing|none|skip|skip it|skip that|not (?:really|much)|there's nothing|there was nothing|it's fine|that's all|leave it|never ?mind|cancel|"
                   r"nothing (?:special|new|important|to (?:report|add|note|say))|no need|not needed|thanks|thank you)\b[\s,.!]*)+$|"
                   r"\b(?:i (?:wasn't there|was not there|didn't (?:go|attend|join)|did not (?:go|attend|join)|skipped (?:it|that)|missed (?:it|that))|"
                   r"(?:it|that|the meeting) (?:was|got|has been) (?:cancell?ed|moved|postponed)|it didn't happen)\b", re.I)
_LATER = re.compile(r"^\W*(?:(?:no|yes|ok|okay|maybe|please|ask me|do it|do that|let's do it|let's do that)[\s,]+)*(?:not (?:now|yet|right now)|later|in a (?:bit|moment|minute|while)|"
                    r"(?:ask me )?again later|in half an hour|give me a (?:minute|moment))(?:[\s,]+(?:please|thanks|thank you|maybe|today))*[\s.!]*$", re.I)
_QUESTION = re.compile(r"^\W*(?:what|who|when|where|why|how|which|is|are|does|did|do|can|could|would|should)\b.*\?\s*$|^\W*(?:what's|what is|what are|when's|who's|how do|can you|could you|will you)\b", re.I)
# Something it's told to do, not what came out of the meeting
_ORDER = re.compile(r"^\W*(?:(?:please|hey|ok|okay)[\s,]+)*(?:remind me|open|show|read|play|search|google|look up|write|draft|summari[sz]e|translate|tell me|set (?:a|the)|cancel (?:my|the)|"
                    r"add\b.*\b(?:tasks?|list|to-?dos?)|put\b.*\blist|mark|new conversation|start a new|take a (?:screenshot|note)|copy|undo|stop)\b", re.I)
_UNDO = re.compile(r"^\W*(?:(?:please|no|ok|okay)[\s,]+)*(?:undo(?: (?:that|it|this|the debrief))?|(?:delete|remove|scrap|discard|forget|throw away) (?:it|that|this|everything|all of (?:it|that)|the (?:whole )?debrief))(?:[\s,]+please)?[\s.!]*$", re.I)
_REMOVE = re.compile(r"^\W*(?:(?:please|no|ok|okay|and|but)[\s,]+)*(?:leave out|remove|delete|drop|take out|scrap|forget)\s+(?P<what>.+?)(?:[\s,]+please)?[\s.!]*$", re.I)
_CORRECTS = re.compile(r"^\W*(?:no|nope|not|actually|wait|sorry|wrong|that's (?:wrong|not)|that is (?:wrong|not)|that isn't|correction|i (?:meant|said|didn't say)|it's not|it is not|it should|"
                       r"also|and also|one more(?: thing)?|another thing|i forgot|oh|plus|and)\b(?=.*\w+\W+\w+)|"
                       r"^.{8,}\b(?:not|instead of) (?:me|(?-i:[A-Z]\w+))[\s.!]*$", re.I)
_MYSELF = re.compile(r"\bmyself\b|\bi(?:'m| am) (?!not\b)\w+ing\b|\bi(?:'ll| will| do| have to| need to)\b|\bthat(?:'s| is) (?:me|mine)\b", re.I)
_LAST = re.compile(r"^(?:the )?last(?: one| item| thing)?$", re.I)
_NOBODY = {"", "nobody", "no one", "someone", "somebody", "unknown", "none", "not said", "unclear", "everyone", "everybody", "they", "he", "she", "it", "who", "n/a"}
_US = {"we", "us", "our team", "the team", "team", "both", "all of us"}
_NO_DECISION = re.compile(r"\b(?:on track|went (?:well|fine|good|okay)|no (?:decisions?|news|changes)|nothing)\b", re.I)
_OPINION = re.compile(r"\b(?:thinks?|thought|maybe|perhaps|might|would like|wants?|suggest\w*|hopes?|likes?|prefers?|not (?:final|settled|decided)|no (?:decision|result))\b", re.I)
_SETTLED = re.compile(r"\b(?:decid\w+|agree\w*|settled on|chose|will|won't|going to|go with)\b", re.I)
_ACCEPTED = re.compile(r"\b(?:approved|accepted|signed off|praised)\b", re.I)
_WENT = re.compile(r"\b(?:went|was|is) (?:\w+ )?(?:well|fine|good|okay|ok|great|long|nice|useful)\b", re.I)
# What's in front of what was decided or done
_FILLER = re.compile(r"^(?:(?:oh|okay|ok|so|um|uh|well|and|but|also|then|yes|anyway|finally|by the way|we|i think|it's|it was)\b[\s,]*)+", re.I)
_DECIDED = re.compile(r"^(?:(?:we|they|it was|also|have|had|the (?:team|group))\s+)*(?:decided|agreed)(?: (?:that|to|on|upon))?\s+(?:not to )?", re.I)
# Someone else, or you, comes in: 'Alex writes the stories, Nina prepares the plan and I'll draw the diagram'
_NEXT_ONE = re.compile(r",\s+(?:(?:and|but|while)\s+)?(?=(?:I|[A-Z][\w-]+)(?:'(?:ll|m|ve)|\s+(?:is|are|am|will|has|have|needs?|must|should|also|[a-z]+s|(?<=I )[a-z]+))\b)|"
                       r"\s+and\s+(?=(?:I|[A-Z][\w-]+)(?:'(?:ll|m)|\s+(?:is|am|will|has to|have to|needs? to|must|should))\b)")
_VERBS = ("send|call|book|write|update|check|prepare|ask|tell|inform|review|draw|make|create|finish|schedule|arrange|share|order|fix|test|set up|talk|"
          "email|give|plan|follow up|find|clean|contact|confirm|organi[sz]e|invite|present|read|complete|define|document|discuss|get")
_TWO = re.compile(rf"^(?P<a>(?:{_VERBS})\b.+?),? and (?:to )?(?P<b>(?:{_VERBS})\b(?!.*\b(?:it|them|that|this)\b).+)$", re.I)
_FROM_ME = re.compile(r"\b(?:wants?|needs?|expects?|asked|is waiting|would like|gets?)\b.*\bfrom me\b", re.I)
_STARTS = re.compile(r"^(?:the|a|an|my|that|this|our|its|their|some|any|all|two|three|approval|access|feedback|confirmation)\b", re.I)
# 'No, Omar sends the template'
_DOES = re.compile(r"\b([A-Z][\w-]+)(?:'ll|\s+(?:is|will|does|has to|has|should|must|[a-z]{2,}s))\b")
_NO_NAMES = frozenset("""no not that this it he she they we i there what who the my our actually wait sorry wrong and also oh plus monday tuesday wednesday thursday friday
    saturday sunday january february march april may june july august september october november december""".split())


# ================================================================ what the model is asked

KINDS = ("decision", "to_do", "done", "other")


def ask_sorted(told, name, title=""):
    """What came out of a meeting, from the sentences that were told about it. The model labels each one, which it's better at than
    picking out the ones that matter."""
    lines = "\n".join(f"{i}. {s}" for i, s in enumerate(told, 1))
    prompt = (
        f"{name} just came out of a meeting{f' ({title})' if title else ''} and tells about it. It was spoken, so words may be missing.\n\n"
        f"{lines}\n\n"
        "Go through all the sentences, from the first to the last, and say what each one is. A sentence with two things in it, such as two people who each "
        "do something, or two tasks, gives two items with the same number. For each item give:\n"
        "- number: the number of the sentence\n"
        "- kind: 'to_do' if someone still has to do, send, check, prepare or arrange something, also when they promised it or owe it. 'decision' if it "
        f"says what was decided or agreed on, or what will or won't be done from now on. 'done' if {name}'s work was finished, approved, accepted or praised. "
        "'other' for all the rest: how it went, who was there, opinions, wishes, ideas, and what isn't settled\n"
        f"- who: for a to_do, who does it. '{name}' for 'I' or 'me'. The name or role if it's another person: 'Priya', 'the vendor'. 'we' if they only "
        "say 'we'. 'nobody' if it isn't said\n"
        "- what: for a to_do, a short task that starts with a verb and names the thing and the person: 'send Tom the price list'. Otherwise what was "
        "decided or done, in their own words, without 'we decided'\n"
        f"- result: only for a to_do of another person: the thing that {name} waits for, starting with 'the', 'a' or 'an': 'the test results', 'an answer "
        "about the budget', 'the setup of the server'. Otherwise empty\n"
        "- due: the words in it that say by when, or empty")
    return prompt, _form({"number": int, "kind": KINDS, "who": None, "what": None, "result": None, "due": None}, len(told))


def ask_corrected(items, says, name):
    """The same list, after a correction."""
    lines = "\n".join(f"{i}. {_line_for_model(item, name)}" for i, item in enumerate(items, 1))
    prompt = (
        f"This is what you noted about {name}'s meeting:\n{lines or '(nothing)'}\n\n{name} now says:\n<says>\n{says}\n</says>\n\n"
        "What has to change in the list? For each change give:\n"
        "- change: 'replace' if an item was wrong, 'remove' if it doesn't belong there, 'add' for something new\n"
        "- number: the number of the item, or 0 for something new\n"
        "- kind: 'to_do' if someone has to do it, 'decision' if it was settled on, 'done' if it was achieved\n"
        f"- who: for a to_do, who has to do it: '{name}' for 'I' or 'me', otherwise the name\n"
        "- what: for a to_do, the full task as it should be, 4 to 10 words, starting with a verb. Otherwise one short sentence\n"
        f"- result: only for a to_do of another person: the thing that {name} gets from them, starting with 'the' or 'a': 'the test results'\n"
        "- due: by when, in the words of the list or in theirs, or empty\n"
        "Only list what changes. If they don't correct or add anything, give an empty list.")
    return prompt, _form({"change": ("replace", "remove", "add"), "number": int, "kind": KINDS[:3], "who": None, "what": None, "result": None, "due": None})


def _form(fields, least=0):
    return {"type": "object", "required": ["items"], "properties": {"items": {"type": "array", "minItems": least, "maxItems": 2 * least + 6, "items": {
        "type": "object", "required": list(fields), "properties": {
            k: {"type": "integer"} if v is int else {"type": "string", **({"enum": list(v)} if v else {})} for k, v in fields.items()}}}}}


def _line_for_model(item, name):
    due = f", due {item['due_said']}" if item.get("due_said") else ""
    who = {"mine": f"to_do for {name}: ", "theirs": f"to_do for {item.get('who')}: ", "decision": "decision: ", "done": "done: "}[item["kind"]]
    return who + item["what"] + due


def sentences(told):
    """What was told, sentence by sentence, and split where someone else, or you, comes in."""
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", told.strip()):
        start = 0
        for m in _NEXT_ONE.finditer(sentence):
            if len(sentence[start:m.start()].split()) >= 4 and len(sentence[m.end():].split()) >= 3:  # 'on Monday, Priya will ...' stays whole
                out.append(sentence[start:m.start()])
                start = m.end()
        rest = sentence[start:]  # speech-to-text can leave out every comma and full stop
        out += re.split(r"\s+(?:and|but)\s+(?=(?:i|we|then|there)\b)", rest, flags=re.I) if len(rest.split()) > 25 else [rest]
    return [s for s in out if re.search(r"\w", s)]


def parts(told, most=AT_ONCE):
    """The sentences, in lists that the model can take in one go."""
    out = [[]]
    for sentence in sentences(told):
        if out[-1] and sum(len(s.split()) for s in out[-1]) + len(sentence.split()) > most:
            out.append([])
        out[-1].append(sentence)
    if len(out) > 1 and sum(len(s.split()) for s in out[-1]) < 25:  # a last scrap goes along with the list before it
        out[-2:] = [out[-2] + out[-1]]
    return [p for p in out if p]


def _said_name(who, told):
    """The name as it was said, or '' when it wasn't."""
    who = re.sub(r"\s+", " ", who).strip(" .")
    who = re.sub(r"^the\s+", "the ", who, flags=re.I)
    said = plain_words(told)
    return who[:40] if (words := content_words(who)) and all(any(same_word(w, v) for v in said) for w in words) else ""


def checked(raw, told, name, today, sentence=""):
    """One item from the model, if it's really in what was told: {"kind": mine, theirs, decision or done, "what", "who", "due"}. Otherwise None.
    told: where its words have to be. sentence: the one that it comes from. unsure: nobody was named for it."""
    waits = ""
    raw = {k: re.sub(r"\s+", " ", str(v if v is not None else "")).strip() for k, v in raw.items()}
    what, who, kind = title_of(raw.get("what", "")), raw.get("who", ""), raw.get("kind")
    if not content_words(what) or kind not in KINDS[:3]:
        return None
    said = content_words(told)
    if sum(any(same_word(w, v) for v in said) for w in content_words(what)) < 0.5 * len(content_words(what)):
        return None  # made up
    low = who.lower().strip(" .")
    if kind == "to_do" and _FROM_ME.search(sentence):
        waits = m[1] if (m := re.match(r"\W*(?:(?:and|but|also|so)\s+)*([A-Z][\w-]+)\s+(?:wants?|needs?|expects?|asked|is|would|gets?)\b", sentence)) else ""
        low = who = "me"  # 'Omar wants the estimate from me'
    if kind in ("decision", "done"):
        if _NO_DECISION.search(what) or _WENT.search(what) or kind == "decision" and _OPINION.search(sentence or what) and not _SETTLED.search(sentence):
            return None
        own = _FILLER.sub("", _DECIDED.sub(lambda m: "do not " if "not to" in m[0].lower() else "", _FILLER.sub("", sentence)))
        own = re.sub(r",?\s+so that's (?:done|good|settled)\W*$", "", own, flags=re.I).strip(" .,!")
        kind = "done" if _ACCEPTED.search(sentence) and not _SETTLED.search(sentence) else kind
        # your own words, when they're short enough: who approved it matters
        return {"kind": kind, "what": _lower(own if 3 <= len(own.split()) <= 20 else _DECIDED.sub("", what))}
    if len(content_words(what)) < 2:
        return None  # 'leads it'
    day = due_day(raw.get("due"), told, today)
    item = {"what": what, "due": day and day.isoformat(), "due_said": raw["due"] if day else ""}
    if low in ("i", "me", "you", name.lower(), "the user", "user") or low in _US | _NOBODY or not (other := _said_name(who, told)):
        return {"kind": "mine", **item, "who": "", "asked_by": waits, "unsure": low not in ("i", "me", "you", name.lower(), "the user", "user")}
    result = title_of(raw.get("result", ""))
    fits = result and _STARTS.match(result) and sum(any(same_word(w, v) for v in said + content_words(what)) for w in content_words(result)) >= 0.5 * len(content_words(result))
    return {"kind": "theirs", **item, "who": other, "result": result if fits else f"this: {what}"}


def _same_as(item):
    return item["kind"], item.get("who"), item["due"] if "due" in item else None, sorted(content_words(item["what"]))


def split(item):
    """'Call the vendor and book a room' is two tasks."""
    if item["kind"] == "mine" and (m := _TWO.match(item["what"])) and len(content_words(m["a"])) >= 2:
        return [{**item, "what": m["a"]}, {**item, "what": m["b"]}]
    return [item]


def _sentence(text):
    return text[:1].upper() + text[1:]


def asked_by(what, told, name):
    """Who waits for one of your actions: the person that it's for, when a name is in it. '' if nobody in particular."""
    for word in re.findall(r"\b[A-Z][\w'-]+", what)[:4]:
        m = re.search(rf"\b(?:send|give|tell|show|call|email|ask|help|inform|remind|answer|to|for|with)\s+{re.escape(word)}\b", what, re.I)
        if m and word.lower() != name.lower() and re.search(rf"(?<![.!?] )(?<!^)\b{re.escape(word)}\b", told):
            return word
    return ""


# ================================================================ the feature

class Debriefs:
    open = OpenQuestion(lambda o: TELL_WITHIN if o["stage"] == "tell" else CORRECT_WITHIN)   # {"stage": tell, failed or saved, "event": {title, start}, "told": what you said, "id", "items"}

    def __init__(self, path, tasks, emails, name=lambda: "the user", ask_model=None, meetings=None, evidence=None, settings=None, save=None,
                 note=print, on_start=None):
        """tasks: tasks.Tasks. emails: emails.Emails, which keeps what others owe you. name() is yours. ask_model(prompt, schema) returns
        parsed JSON. meetings: your calendar, where that can be read. settings: {"ask": bool, "never": [titles]}, which
        save(settings) keeps. on_start() is called before it starts to think about what you told."""
        settings = settings if isinstance(settings, dict) else {}
        self.path, self.tasks, self.emails, self.name, self.ask_model = Path(path), tasks, emails, name, ask_model
        self.meetings, self.evidence, self.save, self.note = meetings, evidence, save or (lambda s: None), note
        self.on_start = on_start or (lambda: None)
        self.asks = bool(settings.get("ask", True))
        self.never = [t for t in settings.get("never") or [] if isinstance(t, str)]
        self.file = JsonStore(self.path, note)
        self.lock = self.file.lock
        self.heard, self.now = "", None
        self.not_before = datetime.min   # you said 'later'
        self.known_elsewhere = lambda question: False   # assistant.py sets this: other sources have something about it too (knowledge.py)

    # ================================================================ debriefs.json
    def _load(self):
        with self.lock:
            data = self.file.load()
            for key, kind in (("debriefs", list), ("asked", dict)):
                if not isinstance(data.get(key), kind):
                    data[key] = kind()
            data["debriefs"] = [{"title": "", "start": "", "decisions": [], "mine": [], "theirs": [], "done": [], **d} for d in data["debriefs"]
                                if isinstance(d, dict) and d.get("id") and d.get("at")]
            return data

    def _change(self, change):
        """change(data) edits what's stored, and what it returns is returned."""
        with self.lock:
            data = self._load()
            out = change(data)
            self.file.save(data)
            return out

    # ================================================================ asking after a meeting
    @staticmethod
    def _key(event):
        return f"{event['start']} {event['title']}"

    def to_ask(self, now=None):
        """The meeting that's over and that you haven't told about, the last one first. None when there's none, or it's not the time."""
        now = now or datetime.now()
        if not self.asks or not self.meetings or now < self.not_before or self.open:
            return None
        if self.meetings.soon(now, NEXT_SOON):
            return None
        data = self._load()
        told = {self._key(d) for d in data["debriefs"]}
        for e in reversed(self.meetings.over(now, ASK_WITHIN)):
            event = _event(e)
            if e.end - e.start >= SHORTEST and data["asked"].get(self._key(event), 0) < ASK_TRIES and self._key(event) not in told and not any(
                    plain_words(t) == plain_words(e.title) for t in self.never):
                return event
        return None

    def _asked(self, event, times=1):
        def change(data):
            today = event["start"][:10]
            data["asked"] = {k: n for k, n in data["asked"].items() if k[:10] >= today}
            data["asked"][self._key(event)] = data["asked"].get(self._key(event), 0) + times
        self._change(change)

    def calling(self, event):
        """It's about to call you for this one."""
        self._asked(event)

    def question(self, event, now=None):
        """You have a moment: what to say. What you say next is the debrief."""
        self._asked(event, ASK_TRIES)
        return self._ask(event, now, f"{_sentence(event['title'])} is over. " if event["title"] else "")

    def _ask(self, event, now=None, before=""):
        self.open = {"stage": "tell", "event": event, "told": ""}
        return before + "What was decided, what will you do, and what do others owe you?"

    def _which(self, text, now):
        """The meeting that's meant: by the words of its title, else the one that was last, else none in the calendar."""
        today = self.meetings.today(now) if self.meetings else []
        there = [e for e in today if e.start <= now]
        words = content_words(text)

        def fits(e):
            hits = [w for w in dict.fromkeys(content_words(e.title)) if any(same_word(w, s) for s in words)]
            return (len([w for w in hits if w not in VAGUE]), len(hits))
        best = max(map(fits, there), default=(0, 0))
        if best[0] or best[1] > 1:
            return _event([e for e in there if fits(e) == best][-1])
        m = _START.match(text)
        named = re.sub(r"^(?:the|my|a|an|this|that|our|last|today's)\s+", "", (m["what"] or "").strip(), flags=re.I) if m else ""
        if [w for w in content_words(named) if w not in ("meeting", "last", "call", "one", "just", "had")]:
            return {"title": title_of(named), "start": f"{now:%Y-%m-%d %H:%M}"}
        real = [e for e in there if e.meeting and now - e.start < timedelta(hours=6)]
        return _event(max(real, key=lambda e: e.end if e.end <= now else e.start)) if real else {"title": "", "start": f"{now:%Y-%m-%d %H:%M}"}

    # ================================================================ sorting what you told
    def _sorted(self, told):
        """The items in what was told. Raises when the model doesn't work."""
        out, today = [], self.now.date()
        for part in parts(told):
            for raw in self._items(self.ask_model(*ask_sorted(part, self.name(), self.open["event"]["title"]))):
                n = raw.get("number")
                if not isinstance(n, int) or not 1 <= n <= len(part):
                    continue
                around = " ".join(part[max(0, n - 2):n + 1])  # 'I also have to book a room. Actually no, Alex does that.'
                if str(raw.get("due") or "").lower() not in part[n - 1].lower():
                    raw["due"] = ""  # that's from another sentence
                found = checked(raw, around, self.name(), today, part[n - 1])
                for item in split(found) if found else []:
                    if not any(o["kind"] == item["kind"] and similar(o["what"], item["what"]) and o.get("who") == item.get("who") for o in out):
                        out.append(item)
        return out

    @staticmethod
    def _items(answer):
        return [i for i in (answer.get("items") if isinstance(answer, dict) else None) or [] if isinstance(i, dict)]

    def _tell(self, text):
        """What you told goes to the model, and what it finds is saved. If that doesn't work, it's kept to try again."""
        o = self.open
        o["told"] = f"{o['told']}\n{text}".strip()
        self.open = o  # its time starts again: the model needs a while
        self.on_start()
        try:
            items = self._sorted(o["told"])
        except Exception as e:
            self.note(f"[debrief] couldn't sort it: {type(e).__name__}: {e}")
            o.update(stage="failed")
            self.open = o
            return "I couldn't sort that just now. I still have what you said: say, try again."
        if not items:
            self.open = o
            return "I heard no decisions and nothing to do in that, so I haven't noted anything. If there was something, say it once more."
        return self._keep(items, "Noted" + (f" for {o['event']['title']}" if o["event"]["title"] else "") + ". ")

    def _keep(self, items, before, again=False):
        """Saves the items, and says what was saved."""
        o, now = self.open, self.now
        event = o["event"]
        id = self._change(lambda data: data.update(last=1 + max([data.get("last", 0), *(d["id"] for d in data["debriefs"])])) or data["last"])
        there = [t for t in self.tasks.store.load() if t["status"] != "done"]
        had = {f["id"] for f in self.emails.follow_ups()}
        already = []
        for item in items:
            if item["kind"] == "mine":
                if any(plain_words(t["title"]) == plain_words(item["what"]) for t in there):
                    already.append(item)
                    continue
                self.tasks.add_from_meeting(item["what"], item["due"], event["title"], id, item.get("asked_by") or asked_by(item["what"], o["told"], self.name()))
            elif item["kind"] == "theirs":
                item["id"] = self.emails.add_follow_up(item["who"], item["result"], item["due"], f"the meeting {event['title']}" if event["title"] else "a meeting")
                item["own"] = item["id"] not in had  # one that was there already stays when this is undone
        record = {"id": id, "at": f"{now:%Y-%m-%d %H:%M}", **event, "decisions": [i["what"] for i in items if i["kind"] == "decision"],
                  "mine": [i["what"] for i in items if i["kind"] == "mine"],
                  "theirs": [{"id": i["id"], "who": i["who"], "what": i["result"]} for i in items if i["kind"] == "theirs"],
                  "done": [i["what"] for i in items if i["kind"] == "done"]}

        def change(data):
            first = f"{now - KEEP:%Y-%m-%d}"
            data["debriefs"] = [d for d in data["debriefs"] if d["at"] >= first] + [record]
            data["explained"] = data.get("explained", 0) + 1
            return data["explained"]
        explained = self._change(change)
        o.update(stage="saved", id=id, items=items)
        self.open = o
        said = before + self._read_back(items, already)
        for item in [i for i in items if i["kind"] == "done"][:2] if self.evidence and not again else []:
            if asks := self.evidence.offer(item["what"]):
                return f"{said} {asks}"
        return said + (" If something is wrong, tell me." if explained <= EXPLAINED else "")

    def _read_back(self, items, already=()):
        kinds = {k: [i for i in items if i["kind"] == k and i not in already] for k in ("decision", "mine", "theirs", "done")}
        today = self.now.date()

        def due(i):
            return f", due {spoken_day(date.fromisoformat(i['due']), today)}" if i["due"] else ""

        def few(texts):
            return "; ".join(texts[:MOST_SAID]) + (f"; and {len(texts) - MOST_SAID} more" if len(texts) > MOST_SAID else "")
        said = []
        if kinds["decision"]:
            said.append(f"Decided: {few([i['what'] for i in kinds['decision']])}.")
        if kinds["done"]:
            said.append(f"Achieved: {few([i['what'] for i in kinds['done']])}.")
        if kinds["mine"]:
            said.append(f"On your task list: {few([i['what'] + due(i) for i in kinds['mine']])}.")
        if kinds["theirs"]:
            said.append("Others owe you: " + few([f"{_sentence(i['who'])}, {i['result'].removeprefix('this: ')}{due(i)}" for i in kinds["theirs"]]) + ".")
        if already:
            said.append(f"Already on your list: {few([i['what'] for i in already])}.")
        if unsure := [i["what"] for i in kinds["mine"] if i.get("unsure")]:
            said.append(f"You didn't say who does this, so I made it yours: {few(unsure)}." if len(kinds["mine"]) > 1 else "You didn't say who does that, so I made it yours.")
        return " ".join(said) or "There's nothing in it now."

    # ================================================================ corrections
    def _take_back(self, id):
        """Removes what came from a debrief, apart from tasks that are done."""
        def change(data):
            d = next((d for d in data["debriefs"] if d["id"] == id), None)
            if d:
                data["debriefs"].remove(d)
            return d
        self._change(change)
        self.tasks.store.remove_quietly(lambda t: t.get("debrief") == id and t["status"] != "done")
        for i in self.open["items"]:
            if i["kind"] == "theirs" and i.get("own"):
                self.emails.close_follow_up(i["id"])

    def _replace(self, items):
        done = [t["title"] for t in self.tasks.store.load() if t.get("debrief") == self.open["id"] and t["status"] == "done"]
        self._take_back(self.open["id"])
        return self._keep([i for i in items if i["what"] not in done], "Corrected. ", again=True)

    def _undo(self):
        self._take_back(self.open["id"])
        self.open = None
        return "Okay, I removed everything I noted from that meeting."

    def _leave_out(self, what):
        """'Leave out the slides'. None when that fits nothing: then it may be about something else."""
        items = self.open["items"]
        if _LAST.match(what):
            gone = items[-1:]
        else:
            wanted = [w for w in content_words(what) if w not in ("last", "first", "one", "decision", "action")]

            def fits(i):
                theirs = content_words(f"{i['what']} {i.get('result', '')} {i.get('who', '')}")
                return sum(any(same_word(w, t) for t in theirs) for w in wanted)
            best = max(map(fits, items), default=0)
            if not best or best < 0.5 * len(wanted):
                return None
            gone = [i for i in items if fits(i) == best]
            if len(gone) > 1:
                return f"Which one do you mean: {'; '.join(i['what'] for i in gone[:4])}?"
        left = [i for i in items if i not in gone]
        if not left:
            return self._undo()
        self._replace(left)
        return f"Okay, I took out this: {gone[0]['what']}."

    def _correct(self, text):
        """'No, Tom does the slides', 'and I also have to call the vendor'. None when it changes nothing."""
        self.open = o = self.open  # its time starts again: the model needs a while
        items = list(o["items"])
        self.on_start()
        told = f"{o['told']}\n{text}"
        try:
            changes = self._items(self.ask_model(*ask_corrected(items, text, self.name())))
        except Exception as e:
            self.note(f"[debrief] couldn't correct it: {type(e).__name__}: {e}")
            return "I couldn't change that just now, so it's still as I noted it."
        new, extra = list(items), []
        for c in changes:
            n = c.get("number") if isinstance(c.get("number"), int) else 0
            old = items[n - 1] if 1 <= n <= len(items) else None
            if c.get("change") == "remove" and old:
                new = [i for i in new if i is not old]
            elif item := checked(c, told, self.name(), self.now.date()):
                item["unsure"] = False
                if not old and (there := [i for i in new if i["kind"] == item["kind"] and similar(i["what"], item["what"])]):
                    old, c = there[0], {**c, "change": "replace"}  # it called a change something new
                if old and c.get("change") == "replace":
                    self._as_said(item, old, text)
                    if item["kind"] in ("mine", "theirs") and old.get("due") and not item["due"] and similar(item["what"], old["what"]):
                        item.update(due=old["due"], due_said=old["due_said"])  # it was only about who
                    new = [item if i is old else i for i in new]
                elif not any(similar(item["what"], i["what"]) for i in new + extra):
                    extra.append(item)
        new += extra
        if not changes or [_same_as(i) for i in new] == [_same_as(i) for i in items]:
            return "I'm not sure what to change, so it's still as I noted it. Say it like this: Tom sends the slides on Friday." if changes else None
        o["told"] = told
        return self._replace(new) if new else self._undo()

    def _as_said(self, item, old, text):
        """The model likes to leave the name or the day of the old item in place, so those are taken from what you said."""
        if item["kind"] == "theirs" and _MYSELF.search(text) and not _said_name(item["who"], text):
            item.update(kind="mine", who="")
            item.pop("result", None)
        elif item["kind"] in ("mine", "theirs") and not _MYSELF.search(text) and not (item["who"] and _said_name(item["who"], text)) and (
                names := [m[1] for m in _DOES.finditer(text) if m[1].lower() not in _NO_NAMES]):
            if item["kind"] == "mine":
                item.update(kind="theirs", result=f"this: {item['what']}")
            item["who"] = names[0]
        if item["kind"] == old["kind"] == "theirs" and item["result"].startswith("this: ") and similar(item["what"], old["what"]):
            item["result"] = old["result"]
        if item["kind"] in ("mine", "theirs") and item["due"] in (None, old.get("due")) and (day := parse_due(text, self.now.date())) and day >= self.now.date():
            item.update(due=day.isoformat(), due_said=spoken_day(day, self.now.date()))

    # ================================================================ what was noted before
    def _state(self, d, now):
        """What's still open from a debrief: ([your tasks], [what others owe you])"""
        mine = [t["title"] for t in self.tasks.store.load() if t.get("debrief") == d["id"] and t["status"] != "done"]
        waiting = {f["id"] for f in self.emails.follow_ups()}
        return mine, [f"{_sentence(w['who'])} owes you {w['what']}" for w in d["theirs"] if w["id"] in waiting]

    def told_on(self, day):
        """What you told about the meetings of a day (see wrapup.py)."""
        return [d for d in self._load()["debriefs"] if (d["start"] or d["at"])[:10] == day.isoformat()]

    def last_time(self, title, now=None):
        """For the briefing before a meeting: what came out of the one before it, or ''."""
        now = now or datetime.now()
        same = [d for d in self._load()["debriefs"] if d["title"] and plain_words(d["title"]) == plain_words(title) and d["start"] < f"{now:%Y-%m-%d %H:%M}"]
        if not same:
            return ""
        d = same[-1]
        mine, theirs = self._state(d, now)
        when = on_day(date.fromisoformat(d["start"][:10]), now.date())
        said = f"Decided last time, {when}: {'; '.join(d['decisions'][:2])}." if d["decisions"] else ""
        still = mine[:2] + theirs[:2]
        return (said + (f" Still open from then: {'; '.join(still)}." if still else "")).strip()

    def _not_noted(self, answer):
        """'What did we decide on Monday?' names no meeting, so it can be about a conversation with the assistant. Then
        None: it's answered from what came up on that day."""
        return None if days_asked(self.heard, self.now.date()) and not self.about(self.heard) else answer

    def meeting_outcomes(self, about=None, day=None):
        """'What did we decide in the design review?'"""
        found, now = self._load()["debriefs"], self.now
        if not found:
            return self._not_noted("I have no notes from meetings yet. After a meeting, say debrief, and tell me what came out of it.")
        when = period(self.heard, now.date())
        if when:
            found = [d for d in found if when.first.isoformat() <= d["start"][:10] <= when.last.isoformat()]
            if not found:
                return self._not_noted(f"I have no notes from a meeting {when.name}.")
        skip = VAGUE | set("decide decided decision decisions agree agreed outcome outcomes note notes come came out action actions items points promised result results our we us last with what which who whom how exactly again tell remember latest previous most recent".split())
        said = content_words(self.heard)
        wanted = [w for w in dict.fromkeys(content_words(f"{argument(about) or ''} {self.heard}")) if any(same_word(w, s) for s in said) and w not in content_words(when.name if when else "")]
        telling = [w for w in wanted if w not in skip]

        def fits(text, words):
            theirs = content_words(text)
            return sum(any(same_word(w, t) for t in theirs) for w in words)

        def whole(d):
            return " ".join([d["title"], *d["decisions"], *d["mine"], *d["done"], *(f"{w['who']} {w['what']}" for w in d["theirs"])])
        if telling and self.known_elsewhere(self.heard):
            return None  # then it's answered from all of them together
        if telling:
            best = max((fits(whole(d), telling) for d in found), default=0)
            if not best:
                return self._not_noted(f"I have nothing noted about that. The last meeting you told me about was {self._name(found[-1])}.")
            found = [d for d in found if fits(whole(d), telling) == best]
        elif most := max((fits(d["title"], [w for w in wanted if w in VAGUE and w not in ("meeting", "meetings")]) for d in found), default=0):
            found = [d for d in found if fits(d["title"], [w for w in wanted if w in VAGUE and w not in ("meeting", "meetings")]) == most]
        only = bool(re.search(r"\b(?:decid\w+|decisions?|agreed?)\b", self.heard, re.I))
        if when and len(found) > 1:
            return " ".join(self._outcome(d, only) for d in found[-3:])
        return self._outcome(found[-1], only)

    def _name(self, d):
        return (d["title"] or "a meeting") + " " + on_day(date.fromisoformat(d["start"][:10]), self.now.date())

    def _outcome(self, d, only=False):
        mine, theirs = self._state(d, self.now)
        said = [f"decided: {'; '.join(d['decisions'][:MOST_SAID])}"] if d["decisions"] else ["no decisions noted"] if only else []
        if not only or not d["decisions"]:
            said += [f"achieved: {'; '.join(d['done'][:MOST_SAID])}"] if d["done"] else []
            said += [f"still on your list: {'; '.join(mine[:MOST_SAID])}"] if mine else []
            said += ["; ".join(theirs[:MOST_SAID])] if theirs else []
            if not mine and not theirs and (d["mine"] or d["theirs"]):
                said.append("nothing is open any more")
        return ". ".join(map(_sentence, [self._name(d), *said])) + "."

    # ================================================================ settings
    def ask_after_meetings(self, on=None):
        off = bool(_OFF.search(self.heard))
        event = self.open["event"] if self.open and self.open["stage"] == "tell" else None
        if off and event and event["title"] and not re.search(r"\bmeetings\b|\b(?:every|each|any) meeting\b", self.heard, re.I):
            self.never = [t for t in self.never if plain_words(t) != plain_words(event["title"])] + [event["title"]]
            said = f"Okay, I won't ask after {event['title']} any more."
        else:
            self.asks = not off
            self.never = self.never if off else []
            said = ("Okay, I won't ask after meetings any more. You can still say debrief." if off else
                    "Okay, I'll ask what came out of it after each meeting with others.")
        self.open = None if off else self.open
        self.save({"ask": self.asks, "never": self.never})
        return said

    # ================================================================ for the toolbox (toolbox.py says what each of these is for)
    def _begin(self, text):
        """You start a debrief yourself, with or without telling it right away."""
        event = self._which(text, self.now)
        rest = _LEAD.sub("", text)
        if len(rest.split()) >= 12 or len(re.findall(r"[.:;]\s+\w", rest)) and len(rest.split()) >= 7:
            self.open = {"stage": "tell", "event": event, "told": ""}
            return self._tell(text)
        return self._ask(event, None, f"{_sentence(event['title'])}. " if event["title"] else "")

    def command(self, text, now=None):
        self._hear(text, now)
        text, o = self.heard, self.open
        words = len(text.split())
        if _START.match(text) and not (_LEAVE.search(text) or "?" in text):
            return self._begin(text)
        if (m := _LEAD.match(text)) and len(text[m.end():].split()) >= 7 and not re.match(r"\W*(?:is|was|are|were|after)\b", text[m.end():], re.I) and not _QUESTION.match(text):
            return self._begin(text)
        if not o:
            return None
        if o["stage"] == "saved":
            if _UNDO.match(text):
                return self._undo()
            if self.evidence and self.evidence.open and re.search(r"\bgoals?\b|\bg ?\d", text, re.I) or _QUESTION.match(text) or _ORDER.match(text):
                return None
            if (m := _REMOVE.match(text)) and not re.search(r"\b(?:task|reminder|list|routine)\b", text, re.I):
                return self._leave_out(m["what"])
            return self._correct(text) if _CORRECTS.match(text) and words >= 3 else None
        if _LEAVE.search(text) and words < 15:
            return self.ask_after_meetings(False)
        if _LATER.match(text):
            self.open, self.not_before = None, self.now + LATER
            self._change(lambda data: data["asked"].pop(self._key(o["event"]), None))
            return "Okay, I'll ask again in half an hour." if self.asks and self.meetings else "Okay. Say debrief when you're ready."
        if _SKIP.search(text) and words < 12:
            self.open = None
            return "Okay, nothing noted."
        if said_yes(text, ("let's go", "let's do it", "ready", "i'm ready", "try again", "again")):
            return self._tell("") if o["stage"] == "failed" else "Go ahead."
        if words < LEAST or _QUESTION.match(text) or _ORDER.match(text) and words < 15:
            return None
        return self._tell(text)

    def _hear(self, text, now=None):
        self.heard, self.now = text.replace("\u2019", "'"), now or datetime.now()

    def drop_question(self):
        self.open = None

    sounds_like = ("the meeting is over, I'll tell you what we decided", "what came out of the meeting with them?",
                   "we agreed that they do the design", "in the meeting we decided to wait", "the call ended with a promise from them")

    def about(self, text):
        return bool(_ABOUT.search(text.replace("\u2019", "'")))

    def context(self, text="", now=None):
        self._hear(text, now)
        titles = list(dict.fromkeys(d["title"] for d in self._load()["debriefs"][::-1] if d["title"]))[:8]
        return ("After a meeting the user can tell you what came out of it: decisions, what they have to do and what others owe them. You keep that. "
                "You don't record meetings. The calendar is something else.\nMeetings you have notes from: " + ("; ".join(titles) or "(none yet)"))

    def note_meeting(self, about=None):
        if _QUESTION.match(self.heard):
            return None
        return self._begin(self.heard)

    @property
    def tools(self):
        return [
            Tool("note_meeting", "The user tells what was decided, agreed or promised in a meeting they had, or wants to tell you that now. Not for "
                 "planning a meeting, and not for a question.", self.note_meeting, {}),
            Tool("meeting_outcomes", "Tell the user what was decided or agreed in an earlier meeting, or what came out of it, when they ask.",
                 self.meeting_outcomes, {"about": ("string", "The meeting or the subject, in the user's words, if they name one", False)}),
            *([Tool("ask_after_meetings", "Turn asking the user after each meeting what came out of it on or off.", self.ask_after_meetings, {
                "on": ("boolean", "False to turn it off", True)})] if _SETTING.search(self.heard) and re.search(r"\b(?:ask\w*|debrief\w*)\b", self.heard, re.I) else [])]


def _event(e):
    return {"title": e.title if e.title != "something without a title" else "", "start": f"{e.start:%Y-%m-%d %H:%M}"}


def _lower(text):
    """A sentence in the middle of another one. Names and abbreviations keep their capital."""
    first = text.split(" ", 1)[0]
    return text[:1].lower() + text[1:] if first.lower() in _SMALL_STARTS else text


_SMALL_STARTS = frozenset("""the a an we they it our this that these no not all only both use go keep choose start stop meet move release do don't first
    every there each customer vendor team budget won't not my our new do until from for after""".split())
