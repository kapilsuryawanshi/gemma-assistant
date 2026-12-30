"""What short answers and single words mean, the same for every feature: is this a yes, a no, an undo, a question?
Are these two the same word? And small things for wording an answer, such as 'a, b and c'.

A feature that understands more than this passes its own words along: said_yes(text, also=("log", "save")).
So 'sure, go ahead' means the same whether you're asked about a task, a reminder or a goal. tests/test_phrases.py
holds the common answers, and checks every feature against them.

The model isn't asked about these: they're needed at once, and a yes that changes something may not be a guess.
"""

import re
from functools import lru_cache

LONGEST_ANSWER = 12   # words: anything longer is more than a yes or a no

# ================================================================ yes and no

_YES = ("yes", "yeah", "yep", "yup", "sure", "correct", "right", "exactly", "absolutely", "definitely", "certainly", "of course", "please",
        "go ahead", "go for it", "agreed", "i agree", "sounds good", "looks good", "that's right", "that's correct", "that's good",
        "do it", "do that", "do this", "do so", "please do", "i do", "i will", "i would", "it is", "it does", "they do")
_FAINT = ("ok", "okay", "fine", "that's fine", "perfect")   # with a thank you these end the subject: 'okay, thanks'
_WITH_YES = ("and", "then", "now", "it", "that", "this", "the", "one", "i", "i'd", "like", "to", "want", "you", "can", "could", "would", "do", "thanks", "thank")
_NO = ("no", "nope", "nah", "never mind", "nevermind", "don't", "do not", "don't do it", "don't do that", "do not do it", "do not do that", "leave it", "leave that",
       "leave them", "keep it", "forget it", "not now", "not yet", "not today", "maybe later", "not really", "no need", "rather not")
_WITH_NO = ("thanks", "thank you", "please", "ok", "okay", "it", "that", "this", "them", "so", "for now", "as it is", "as they are", "that's fine", "it's fine", "it's okay",
            "i'd", "actually")
_ASKED_FOR = re.compile(r"\b(?:please|you)\b")


def _tidy(text):
    return re.sub(r"\s+", " ", text.lower().replace("\u2019", "'")).strip()


def _any(phrases):
    return "|".join(re.escape(p) for p in sorted(phrases, key=len, reverse=True))


@lru_cache(maxsize=None)
def _made_of(core, rest):
    """Matches a text that has nothing but these phrases, with at least one of core."""
    gap = r"(?:\b(?!')[\s,.!?;:-]*)"
    return re.compile(rf"\W*(?:(?:{_any(rest)}){gap})*(?:{_any(core)}){gap}(?:(?:{_any(core + rest)}){gap})*")


def _is(text, core, rest):
    return len(text.split()) <= LONGEST_ANSWER and bool(_made_of(core, rest).fullmatch(text))


def said_yes(text, also=(), about=()):
    """Is this a yes and nothing else ('yeah, please go ahead and do that')? also: other words that mean it here, such
    as the verb of the question. about: words that may be there too, but don't mean it, such as 'reminder'."""
    text, also = _tidy(text), tuple(also)
    if "?" in text and not _ASKED_FOR.search(text):
        return False   # 'right?' asks, but 'could you do that?' is a yes
    core = _YES + also
    if not re.search(r"\bthank", text):
        core += _FAINT
    return _is(text, core, _WITH_YES + _FAINT + tuple(about))


def said_no(text, also=(), about=(), verbs=()):
    """Is this a no and nothing else ('no thanks, leave it')? also, about: as for said_yes. verbs: what the question
    offered to do, so that 'don't cancel it' is a no."""
    text = _tidy(text)
    core = _NO + tuple(also) + tuple(f"{dont} {v}" for v in verbs for dont in ("don't", "do not"))
    return "?" not in text and _is(text, core, _WITH_NO + tuple(about) + ("the", "one"))


_STARTS_YES = re.compile(rf"\W*(?:(?:{_any(_YES + _FAINT)})\b(?!')[\s,.!]*(?:and\b\s*)?)+", re.I)
_STARTS_NO = re.compile(r"\W*(?:no|nope|nah|never ?mind|leave it|forget it|(?:don't|do not)(?=\s*[,.!]))\b(?!')[\s,.!]*(?:(?:thanks|thank you)\b[\s,.!]*)?", re.I)


def after_yes(text):
    """What follows a yes: 'the customer approved it' for 'Yes, the customer approved it'. None when it doesn't start with one."""
    m = _STARTS_YES.match(text.replace("\u2019", "'"))
    return text[m.end():] if m else None


def after_no(text):
    """What follows a no: 'the second one' for 'No, the second one', "" for just 'No', and None when it doesn't start
    with one. 'Don't cancel it' is no such start, or 'cancel it' would be left."""
    if said_no(text):
        return ""
    m = _STARTS_NO.match(text.replace("\u2019", "'"))
    return text[m.end():] if m else None


# ================================================================ other short sentences

POLITE = r"^\s*(?:(?:please|hey|okay|ok|so|and|can you|could you|would you)[\s,]+)*"   # the start of a pattern
_UNDO = re.compile(POLITE + r"(?:undo(?: (?:that|it))?|(?:bring|put) (?:that|it) back)(?:,? please)?[\s.!]*$", re.I)
_ASKS = re.compile(r"^(?:what|who|when|where|why|how|which|is|are|does|did|do|can|could|will|would)\b|\?\s*$", re.I)
ADVICE = re.compile(r"\b(?:how (?:can|do|should|could|would) (?:i|we)|should i|help me|advice|ideas?|suggest\w*|plan(?:ning)?)\b", re.I)


def says_undo(text):
    return bool(_UNDO.match(text))


def asks_something(text):
    """Does it ask, where an answer was expected? (wording.is_question is about a sentence by itself.)"""
    return bool(_ASKS.search(text))


# ================================================================ words

NUMBER_WORDS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
AMOUNTS = {**NUMBER_WORDS, "a": 1, "an": 1, "couple of": 2, "a couple of": 2, "few": 3, "a few": 3}   # in 'in a few days'
ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "last": -1}                # places in a list that was read out

# Words that don't say which task, goal or file is meant.
FILLER = frozenset("""a an the i i'm my me mine you your it its this that these those one ones of in on at to for
    with from and or is are was be been called named titled about regarding please task tasks todo todos to-do item
    items entry list have has need needs do did""".split())
# Words that many sentences and names have: one of these alone doesn't tell that two are about the same thing.
COMMON = frozenset("""call make write send check work find look tell show open read talk take give create update help
    review change prepare finish start plan think know want like good time today tomorrow week month about some
    what when where which with from more this that""".split())
# What small models put in an argument that wasn't mentioned. It counts as not given.
_NOT_GIVEN = {"", "none", "null", "n/a", "na", "unknown", "unspecified", "not specified", "undefined", "any"}


def argument(value):
    """An argument from the model as clean text, or None if it was left out or filled with a placeholder."""
    text = re.sub(r"\s+", " ", str(value)).strip() if value is not None else ""
    return None if text.lower() in _NOT_GIVEN else text


def plain_words(text):
    """The words of a text in lower case, without punctuation or a possessive 's. (The ranges keep accents and
    Indian vowel signs, which \\w leaves out, inside their word.)"""
    words = re.split(r"[^\w'\u0300-\u036f\u0900-\u0dff]+", text.lower().replace("\u2019", "'"))
    return [w for w in (re.sub(r"'s$", "", w.strip("'_")) for w in words) if w]


def content_words(text):
    """The words that say which one is meant."""
    return [w for w in plain_words(text) if w not in FILLER]


def stem(word):
    """'eating' and 'eats' -> 'eat', 'groceries' -> 'grocery', 'planning' -> 'plan'."""
    if len(word) > 4 and word.endswith(("ies", "ied")):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("ie"):
        return word[:-2] + "y"  # or 'movie' and 'movies' would differ
    for end in ("ing", "ed", "es", "s"):
        base = word[:-len(end)]
        if word.endswith(end) and len(base) >= 3 and not word.endswith("ss"):
            if end in ("ing", "ed") and len(base) > 3 and base[-1] == base[-2] and base[-1] not in "lszaeiou":
                base = base[:-1]
            return base
    return word


def same_word(a, b):
    """Allowing for endings. For finding things: what gets deleted from the memory needs memory.surely_same_word."""
    if a == b:
        return True
    a, b = stem(a), stem(b)
    # 'write'/'writing' and 'invoice'/'invoices' differ only by the final e once the ending is off
    short, long = sorted((a, b), key=len)
    return a == b or len(short) >= 3 and long == short + "e" or len(short) >= 5 and long == short + short[-1]  # 'cancelling'


# ================================================================ wording an answer

def joined(items):
    """'a, b and c'."""
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def counted(n, word="task"):
    """'1 task', '3 tasks'."""
    return f"{n} {word}{'' if n == 1 else 's'}"


def count_label(n):
    """A number that fits on an icon."""
    return str(n) if n < 10 else "9+"


def capital(text):
    return text[:1].upper() + text[1:]
