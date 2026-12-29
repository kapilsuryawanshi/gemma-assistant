"""New names for many files at once: a date or a text in front or at the end, or other characters in them.

It works out from your sentence what has to change in the names ('prefix all files with the date of creation in format
yyyy-mm-dd_'), and what a file is called after that. Which files, and the renaming itself, is up to filing.py.

Nothing in here needs a window, the model or assistant.py. It never touches a file.
"""

import re
from dataclasses import dataclass
from datetime import date

LONGEST = 200            # a longer name than this isn't made: Windows refuses very long paths

_START = r"^\W*(?:(?:please|ok|okay|hey|and|also|now|can you|could you|would you|will you|i want you to|i need you to|i'd like you to)\W+)*"
# these ask for something else, also with names and dates in them
_OTHER = re.compile(_START + r"(?:list|show|find|search|which|what|how|where|when|why|who|move|read|is|are|do|does|did|tell|sort|create|write|save|copy|summari[sz]e|make an? |i(?:'ve)? (?:have )?(?:re)?named)\b", re.I)
_NAMING = re.compile(r"\b(?:rename|(?:file ?)?names?|filenames?|prefix\w*|suffix\w*|in front of)\b", re.I)
_VERB = re.compile(r"\b(?:rename|prefix(?:ed)?|suffix(?:ed)?|put|add|include|insert|give|have|start|begin|end|append|prepend|organi[sz]e|name|change|update|make|replace|remove|drop|strip|take|get rid|should|date[ -]?stamp)\b", re.I)
_BOTH = re.compile(r"\bnames?,? (?:and|or) (?:the |their )?dates?\b|\bdates? (?:and|or) (?:the |their )?names?\b", re.I)
_TAKE_OUT = re.compile(r"\b(?:remove|drop|strip|take (?:out|away|off)|take|get rid of)\b(?! .*\badd\b)", re.I)
_DAY_IT_WAS = r"\b(?:day|date) (?:when |that )?(?:it|they) (?:was|were|got)\b"
_DATE = re.compile(rf"\bdates?\b|\b(?:date|time)[ -]?stamps?\b|{_DAY_IT_WAS}", re.I)
_FORMAT = re.compile(r"(?<![a-z])((?:yyyy|yy|mmm?|dd)(?:[-_. /]?(?:yyyy|yy|mmm?|dd)){1,2})(?![a-z])([-_]*)", re.I)
# ... and not only 'rename the release dates file to plan'
_ADDS = re.compile(r"\b(?:prefix\w*|suffix\w*|in front of)\b|\b(?:start|begin|end|include|add|put|insert|with|have|append|prepend|give)\b.*\b(?:dates?|day|time ?stamps?)\b|\b(?:date|time)[ -]?stamp\b", re.I)
_CHANGED = re.compile(r"\b(?:modif\w+|last (?:changed?|edit\w*|updat\w*|saved?)|(?:changed|edited|updated) (?:date|on|at)|date (?:of (?:the )?(?:last )?)?(?:change|edit|update)\w*|of (?:last )?(?:change|update|edit))\b", re.I)
_TODAY = re.compile(r"\b(?:today'?s? date|date of today|current date)\b", re.I)
_AT_END = re.compile(r"\b(?:suffix\w*|append|at the end|end (?:with|in)|after (?:the|their|its) names?|behind)\b", re.I)
_QUOTE = "\"'\u201c\u201d\u2018\u2019"
_QUOTED = re.compile(rf"(?:^|(?<=\s))[{_QUOTE}]([^{_QUOTE}]+)[{_QUOTE}]")
_SIGNS = {"space": " ", "spaces": " ", "underscore": "_", "underscores": "_", "dash": "-", "dashes": "-", "hyphen": "-", "hyphens": "-", "dot": ".", "dots": ".", "nothing": ""}
_SIGN = rf"(?:[{_QUOTE}][^{_QUOTE}]*[{_QUOTE}]|(?:{'|'.join(_SIGNS)})\b)"
_REPLACE = re.compile(rf"\b(?:replace|change|turn|swap|convert) (?:all |the |any )*({_SIGN})(?: (?:in|of) [\w ]+?)? (?:with|by|to|into|for) (?:an? )?({_SIGN})", re.I)
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_MONTH, _DAY = r"(?:0?[1-9]|1[0-2])", r"(?:0?[1-9]|[12]\d|3[01])"
_ONE_DATE = (rf"(?:(?:19|20)\d\d(?:([-_. ]){_MONTH}\1{_DAY}|(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))|{_DAY}([-_. ]){_MONTH}\2(?:19|20)\d\d|"
             rf"{_MONTH}([-_. ]){_DAY}\3(?:19|20)\d\d)")
_DATE_FIRST = re.compile(rf"{_ONE_DATE}(?!\d)[-_. ]*")
_DATE_LAST = re.compile(rf"[-_. ]*(?<!\d){_ONE_DATE}$")


@dataclass
class Names:
    """What has to change in the names."""
    date: str = ""           # "created", "changed" or "today": that date is added
    form: str = "%Y-%m-%d"
    gap: str = "_"           # between the date and the name
    text: str = ""           # ... or this text
    end: bool = False        # added at the end instead of in front
    no_date: bool = False    # the date in front (or at the end) is taken out
    find: str = ""           # this is replaced by the next
    put: str = ""

    def __bool__(self):
        return bool(self.date or self.text or self.no_date or self.find)


def wanted(text):
    """What this sentence wants changed in names, or None if it's about something else, or the model has to work it out."""
    t = " ".join(text.replace("\u2019", "'").split())
    if _OTHER.match(t) or not (_NAMING.search(t) and _VERB.search(t)) or _BOTH.search(t):
        return None
    if m := _REPLACE.search(t):
        find, put = (_SIGNS[s.lower()] if s.lower() in _SIGNS else s[1:-1] for s in m.groups())
        return Names(find=find, put=_BAD.sub("-", put)) if find else None
    form, end = _FORMAT.search(t), bool(_AT_END.search(t))
    if form or _DATE.search(t):
        if _TAKE_OUT.search(t):
            return Names(no_date=True, end=end)
        if not (form or _ADDS.search(t)):
            return None
        out = Names(date="today" if _TODAY.search(t) else "changed" if _CHANGED.search(t) else "created", end=end)
        if form:
            signs = {"yyyy": "%Y", "yy": "%y", "mmm": "%b", "mm": "%m", "dd": "%d"}
            out.form = re.sub(r"yyyy|yy|mmm|mm|dd", lambda m: signs[m[0]], form[1].lower()).replace("/", "-")
            out.gap = form[2] or "_"
        return out
    if re.search(r"\b(?:prefix|suffix|in front of)", t, re.I) and (m := _QUOTED.search(t)) and not _TAKE_OUT.search(t):
        return Names(text=_BAD.sub("-", m[1]), end=end)
    return None


def about(text):
    """Is this about changing names of files, also when wanted() can't tell what has to change?"""
    return bool(_NAMING.search(text) and _VERB.search(text) and not _OTHER.match(text))


def new_name(name, kind, names, day=None):
    """What this file is called after the change; the same name when there's nothing to change. kind: its extension. day: the date for it."""
    stem = name[:len(name) - len(kind)] if kind else name
    old = stem
    has = (_DATE_LAST.search if names.end else _DATE_FIRST.match)(stem)
    if names.no_date:
        stem = stem[:has.start()] if has and names.end else stem[has.end():] if has else stem
    elif names.find:
        stem = re.sub(re.escape(names.find), lambda m: names.put, stem, flags=re.I)
    elif names.date:
        if not has:
            said = f"{day or date.today():{names.form}}"
            if not (stem.endswith if names.end else stem.startswith)(said):
                stem = f"{stem}{names.gap}{said}" if names.end else f"{said}{names.gap}{stem}"
    elif names.text and not (stem.lower().endswith if names.end else stem.lower().startswith)(names.text.lower().strip()):
        stem = stem + names.text if names.end else names.text + stem
    stem = stem.strip() if stem != old else stem
    return stem.rstrip(". ") + kind if stem and stem != old and len(stem + kind) <= LONGEST else name
