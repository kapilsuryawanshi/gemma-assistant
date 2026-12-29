"""Three things you could ask next, shown under the newest answer in the quick bar. A click sends one.

They come from a short model call of their own, once the answer is written, so the answer never waits for them.
They're only shown: no conversation, page, journal or memory gets them, until you click one. Then it's a question
like any other.

Nothing in here needs the window or assistant.py.
"""

import re

from ollama_client import Interrupted, ollama_chat, read_ahead
from wording import ANSWERED, without_question

COUNT = 3
MAX_WORDS = 14           # a longer one doesn't fit on a button, and isn't something you'd ask
ASKED_CHARS, ANSWER_CHARS = 400, 1600  # of the question and the answer; the rest isn't needed for this
SCHEMA = {"type": "object", "properties": {"messages": {"type": "array", "items": {"type": "string"}, "maxItems": COUNT}},
          "required": ["messages"]}
PROMPT = """Here is the end of a chat between a user and their AI assistant.

{earlier}User: {question}
AI: {answer}

Write {count} short messages the user could send next to go on with this.
- Each is written as the user, to the AI, and makes sense when it is sent as it is: a question to the AI, or a request for the next step.
- Each asks the AI for something new. The user never gives the AI an answer or information.
- Never ask for something the answer already says, and never ask the user anything ("Would you like...").
- Three different directions, about what is in this chat. At most 10 words each.
- Nothing about the AI itself."""
# for a text it wrote: with the other one, the model writes what the user could send to Tom
CHANGES = """An AI assistant wrote this for a user, who asked: {question}

{answer}

Write {count} short instructions the user could give the AI next to change this text.
- Each is something else: its tone, its length, or something from this text to add or say differently.
- Each is an order to the AI that makes sense when it is sent as it is. At most 10 words each."""
# "Okay, I'll remind you at 18:00 to call mum.": that's done, and there's nothing to go on with
_CONFIRMS = re.compile(r"\W*(?:okay|ok|done|got it|nice|great|sorry)\b[^?]*$", re.I)
# "Please provide the details of the drive": it's waiting for something only you know
_ASKS_BACK = re.compile(r"\bplease (?:provide|specify|tell me|share|clarify|give me|let me know)\b", re.I)
_BY_THE_AI = re.compile(r"\b(?:would|do|did|are|have|could|can) you (?:like|want|need|prefer|interested|considered|tell me your)\b|"
                        r"\b(?:shall|should|may|can) I help\b|\bhelp you\b", re.I)


def _cut(text, size):
    """The start and the end: a long answer often ends with what's next."""
    text = text.strip()
    return text if len(text) <= size else f"{text[:size * 2 // 3].rstrip()} [...] {text[-size // 3:].lstrip()}"


def _plain(text):
    return re.sub(r"\W+", " ", text.lower()).strip()


def tidy(messages, question=""):
    """The ones worth showing: short, different, and not what you've just asked."""
    out, seen = [], {_plain(question)}
    for text in messages if isinstance(messages, list) else ():
        text = " ".join(str(text).split())
        text = re.sub(r"^(?:\d+[.)]|[-*\u2022])\s+|^user:\s*", "", text, flags=re.I).strip("\"\u201c\u201d*` ")
        if not _plain(text) or _plain(text) in seen or len(text.split()) > MAX_WORDS or _BY_THE_AI.search(text):
            continue
        seen.add(_plain(text))
        out.append(text[0].upper() + text[1:])
    return out[:COUNT]


def confirms(answer):
    """Does this only say that something was done (or wasn't)?"""
    return len(answer.split()) <= 30 and bool(_CONFIRMS.match(answer))


def answered(answer):
    """The answer without a question to you at its end, or "" if it's still waiting for you to say something. What
    you'd say to that is yours to know, so there's nothing to suggest then."""
    answer, asks = without_question(answer)
    words = len(answer.split())
    return "" if asks and words < ANSWERED or words < 40 and _ASKS_BACK.search(answer) else answer


def suggestions(model, question, answer, earlier="", stop=None, wrote=False):
    """What you could ask after this answer, or [] if there's nothing. earlier: your question before this one.
    wrote: the answer is a text you asked for. stop(): you're doing something else, so it isn't needed any more. Raises Interrupted then."""
    answer = answer if wrote else answered(answer)
    if not answer.strip():
        return []
    prompt = (CHANGES if wrote else PROMPT).format(count=COUNT, question=_cut(question, ASKED_CHARS), answer=_cut(answer, ANSWER_CHARS),
                           earlier=f"User, before that: {_cut(earlier, ASKED_CHARS // 2)}\n" if earlier else "")
    messages = [{"role": "user", "content": prompt}]

    class Stop:
        @staticmethod
        def is_set():
            return bool(stop and stop())
    # First only read: that can be stopped at any moment, and a chat call not until its first word.
    if Stop.is_set() or not read_ahead(model, messages, Stop.is_set):
        raise Interrupted()
    return tidy(ollama_chat(model, messages, schema=SCHEMA, cancel=Stop).get("messages"), question)
