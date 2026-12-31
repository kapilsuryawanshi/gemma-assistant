"""Whether the model thinks before it answers. That makes hard questions come out better, but every answer
later, so it's off until you say otherwise:

    for one answer     "think carefully: should I take on this project?", or "quick answer: ..." while it's on
    from then on       "turn thinking on", "stop thinking before you answer", in any wording (function calling)

It's only for answers in conversation, spoken or in the quick bar. Reminders, tasks, picking a function and
memory work never wait for it.
"""

import re

from toolbox import Tool

_LEAD = r"^\W*(?:(?:please|hey|ok|okay|so|now|and|can you|could you|would you|will you|gemma|jarvis)\W+)*"
_NOUN = r"(?:(?:your|the) )?(?:thinking|reasoning)(?: mode)?"
_TAIL = r"(?: (?:please|now|again|from now on|for now))*[\s.!?]*$"
_ON = re.compile(rf"{_LEAD}(?:(?:turn|switch) (?:on {_NOUN}|{_NOUN} (?:back )?on)|(?:enable|activate) {_NOUN}|{_NOUN} on){_TAIL}", re.I)
_OFF = re.compile(rf"{_LEAD}(?:(?:turn|switch) (?:off {_NOUN}|{_NOUN} (?:back )?off)|(?:disable|deactivate) {_NOUN}|{_NOUN} off){_TAIL}", re.I)
_ENOUGH = re.compile(rf"{_LEAD}(?:no more|stop|quit) thinking(?: so (?:long|much|hard))?(?: before (?:you \w+|(?:your|each|every) \w+))?"
                     rf"(?:,? (?:please|now|just answer(?: me)?))*{_TAIL}", re.I)
_ASKS = re.compile(rf"{_LEAD}(?:is {_NOUN}(?: turned| switched)? (?:on|off)(?: or (?:on|off))?|do you think before you answer){_TAIL}", re.I)

# About how it always answers. The model decides whether that's really what was said.
_LASTING = re.compile(r"\b(?:turn|switch|enable|disable|activate|deactivate|start|stop|always|never|from now on|"
                      r"mode|every (?:time|answer|question)|any ?more|no more|no longer)\b", re.I)
_THINKING = re.compile(r"\b(?:thinking|reasoning|think (?:before|first|carefully|hard|harder|longer|less|more|so (?:long|much)|it through|things through))\b", re.I)

_CAREFUL = re.compile(r"\b(?:think (?:(?:about )?(?:it|this|that|about it) )?(?:very |really |more )?(?:carefully|hard|harder|deeply|twice|through|over|"
                      r"step by step|first|before (?:you )?(?:answer|reply)\w*)|think step by step|take your time|"
                      r"reason (?:it |this |that )?(?:through|step by step)|give (?:it|this|that) (?:some|a lot of) (?:\w+ )?thought)\b", re.I)
_QUICK = re.compile(r"\b(?:without (?:over)?thinking|no need to think|quick answer|answer (?:me )?(?:quickly|right away|straight away)|"
                    r"(?:don't|do not) (?:over)?think(?= (?:about (?:it|this)|too|first|long|hard|before)\b|\W*$|[,.:;!]))", re.I)
# "I need to think it through" is about you, "I want you to think it through" isn't
_SOMEONE_ELSE = re.compile(r"\b(?:i|we|he|she|they|i'm|i'll|i'd|i've|we're|we'll|my \w+)\b(?!.*\byou\b)[^.,:;!?]*$", re.I)


def _said_to_it(pattern, text):
    return any(not _SOMEONE_ELSE.search(text[:m.start()]) for m in pattern.finditer(text))


class Thinking:
    def __init__(self, on, save, able):
        """on: how it was left last time. save(on) remembers it. able() tells if the model in use can think."""
        self.on, self.save, self.able = on, save, able

    def wanted(self, text):
        """Should the model think before it answers this?"""
        text = text.replace("\u2019", "'")
        if _said_to_it(_QUICK, text):
            return False
        return (self.on or _said_to_it(_CAREFUL, text)) and self.able()

    def turn(self, on):
        on = str(on).strip().lower() in ("true", "on", "yes", "1")
        if on and not self.able():
            return "The model I'm using can't think first. In the tray menu, under Model, you can pick one that can."
        if on == self.on:
            return f"Thinking is {'on' if on else 'off'} already."
        self.on = on
        self.save(on)
        if on:
            return "Okay, from now on I'll think before I answer, so it takes me a bit longer. Turn thinking off to undo that."
        return "Okay, thinking is off, so I'll answer straight away."

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        if _ON.match(text):
            return self.turn(True)
        if _OFF.match(text) or self.on and _ENOUGH.match(text):
            return self.turn(False)
        if _ASKS.match(text):
            if self.on and not self.able():
                return "Thinking is on, but the model I'm using can't do it."
            return ("Thinking is on: I think before I answer." if self.on else
                    "Thinking is off. Say think carefully with a question, and I'll do it for that one.")
        return None

    sounds_like = ("think longer about this question", "answer quickly, without thinking")

    def about(self, text):
        return bool(_LASTING.search(text)) and _said_to_it(_THINKING, text.replace("\u2019", "'"))

    def instead_of(self, text):
        """'Always think before you answer' is this switch, not a rule for soul.md."""
        return {"add_behaviour_rule"} if self.about(text) else set()

    def context(self, text="", now=None):
        return (f"You, the assistant, can think silently before each answer. That is {'on' if self.on else 'off'} now. Call "
                "set_thinking when the user wants you to think before your answers from now on (on: true), or to stop that, think "
                "less or answer faster (on: false). Don't call it when they talk about their own thoughts, or ask you to think about one question.")

    @property
    def tools(self):
        return [Tool("set_thinking", "Turn your thinking before each answer on or off.", self.turn,
                     {"on": ("boolean", "true to think before answers, false to answer straight away", True)})]
