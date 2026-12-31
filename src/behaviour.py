"""How you've asked the assistant to behave: "from now on, keep your answers short".

It writes that down as a rule, in a section of its own in soul.md, and only after you said yes to the exact
words: a joke or a misheard sentence must not change its character. Nothing here can touch the rest of soul.md.
"""

import re
from datetime import timedelta

from phrases import argument, content_words, counted, joined, said_no, said_yes, same_word, says_undo
from questions import OpenQuestion
from toolbox import Tool

MOST_RULES = 12       # a small model can't follow more, and each one goes along with every message
LONGEST_RULE = 140    # characters
ANSWER_WITHIN = timedelta(minutes=3)

_REMINDING = r"remind|reminders?|tasks?|routines?|goals?|every (?:day|morning|evening|week|hour|\w+day)"
_ABOUT_YOU = re.compile(r"\bfrom now on\b|\b(?:with|to|call|calling|at|asking|telling|teas(?:e|ing)) me\b|\bbehav\w+|"
                        r"\b(?:i want|i need|i'd like|i would like|i'd prefer|i prefer|i'd rather) (?:it if )?you\b|"
                        r"\b(?:be|sound|act) (?:a (?:bit|little) |much |even )?(?:more|less|nicer|funnier|kinder|brief\w*|direct|short\w*|serious|honest|polite|formal|casual)\b|"
                        r"^\W*(?:(?:please|gemma|jarvis|also|and|oh|ok|okay|hey|so|no)\W+)*(?:stop|don't|do not|never|always|no more|quit|speak|talk|answer|keep)\b|"
                        r"\b(?:your|the|that|my|this) rules?\b|"
                        r"\b(?:stop|fewer|less|no more|enough|more) (?:with )?(?:the |your |making )?(?:jok\w+|sarcas\w+|humou?r|teasing)", re.I)
_RULE_TALK = re.compile(r"\brules?\b|\bhow (?:have|did) i ask(?:ed)? you to (?:behave|be|talk)\b|\basked you to (?:change|behave)\b", re.I)
_LIST = re.compile(r"^\W*(?:(?:hey|ok|okay|so|and|please|can you|could you|tell me)\W+)*(?:what (?:are|were) (?:your|the|my) rules|"
                   r"(?:list|show me|read me|read|say|tell me) (?:your|the|my) rules|which rules (?:do you have|have i given you|are there)|"
                   r"(?:what|how) (?:have|did) i ask(?:ed)? you to (?:change|behave|do differently)|what rules (?:do you have|have i given you|are there))"
                   r"(?: (?:about yourself|do you have|for you|right now|so far))?[\s?.!]*$", re.I)
_DROP = re.compile(r"\b(?:forget|remove|delete|drop|cancel|scrap|undo|take (?:out|away|off)|get rid of)\b.*\brules?\b", re.I)
_ALL = re.compile(r"\b(?:all|every|everything)\b", re.I)
_UNDO_RULE = re.compile(r"^\W*(?:please )?undo (?:the |that |my )?(?:last )?(?:rule|behaviou?r)(?: change)?[\s.!]*$", re.I)
_REMEMBER = re.compile(r"^\W*(?:please )?remember (?P<rule>(?:to|not to|that you should(?:n't| not)?) .*\b(?:your (?:answers?|replies|jokes?|tone)|"
                       r"with me|(?:call|calling|talk to|speak to|tease|teasing) me)\b.*)$", re.I)
# What's in front of the rule itself: "can you please, from now on, ..."
_LEAD = re.compile(r"^(?:\W+|(?:hey|ok|okay|so|well|and|also|but|then|please|gemma|jarvis|remember|always remember)\b|from now on|in (?:the )?future|"
                   r"(?:can|could|will|would) you(?: please)?\b|i(?:'d| would) (?:like|prefer|love) (?:it if )?you(?: to)?\b|"
                   r"i (?:want|need) you to\b|i(?:'d| would) rather you\b|you (?:should|must|need to|have to)\b|that you should\b|to (?=\w)|"
                   r"(?:make|add|save|set) (?:it |this |that )?(?:as )?(?:a )?(?:new )?rule(?: that| to|:)?)\s*", re.I)
_TAIL = re.compile(r"(?:[\s,.!?]+|,? (?:from now on|in (?:the )?future|please|okay|ok|thanks|thank you)|,\s*(?:gemma|jarvis))$", re.I)
# Common words that say nothing about whether a rule is what you asked for
_WEAK = {"me", "my", "i", "you", "your", "be", "more", "less", "with", "when", "always", "never", "use", "give", "keep",
         "user", "respond", "reply", "replies", "answer", "answers", "avoid", "stop", "don't", "not", "from", "now", "on", "speak", "talk"}


def tidy_rule(text):
    """One line that can go into soul.md: 'can you please keep it short from now on?' -> 'Keep it short.'"""
    text = re.sub(r"\s+", " ", re.sub(r"[#{}<>*`\[\]]", "", text.replace("\u2019", "'"))).strip(" -\"")
    for pattern in (_LEAD, _TAIL):
        while (shorter := pattern.sub("", text, count=1)) != text:
            text = shorter
    text = re.sub(r"^not (?:to )?", "don't ", text, flags=re.I)
    return text[:1].upper() + text[1:] + "." if text else ""


class Behaviour:
    waiting = OpenQuestion(lambda _: ANSWER_WITHIN)   # (the rules before, as they'd become, what to say when it's done)

    def __init__(self, home):
        self.home = home
        self.asked = ""       # what was said
        self.undone = []      # the rules before each change since the start
        self.fresh = False    # did the last turn change a rule? Then a bare 'undo that' is about it

    # ================================================================ changing the rules
    def _ask(self, rules, question, done):
        self.waiting = (self.home.rules(), rules, done)
        return question

    def _write(self, rules, done):
        before = self.home.rules()
        try:
            self.home.save_rules(rules)
        except OSError:
            return "Sorry, I couldn't write to my soul file just now, so nothing has changed."
        self.undone.append(before)
        self.fresh = True
        return done

    def drop_rule(self, rule):
        """Drops this one, which you pointed at (tracked.py). undo() brings it back."""
        return self._write([r for r in self.home.rules() if r != rule], f"Okay, I dropped this rule: {rule}")

    def _answer(self, text):
        """The answer to 'shall I?', or None if this isn't one."""
        waiting, self.waiting = self.waiting, None
        if not waiting:
            return None
        if said_yes(text, ("save", "change", "remove", "delete")):
            if waiting[0] != self.home.rules():
                return "My rules have changed since then, so I left them as they are. Please tell me again."
            return self._write(waiting[1], waiting[2])
        if said_no(text, verbs=("save", "change", "remove", "delete")):
            return "Okay, I'll stay as I am."
        return None  # something else: the question is dropped, and nothing changes

    def undo(self):
        if not self.undone:
            return "I haven't changed any rules since I started, so there's nothing to undo."
        before = self.undone.pop()
        try:
            self.home.save_rules(before)
        except OSError:
            self.undone.append(before)
            return "Sorry, I couldn't write to my soul file just now, so nothing has changed."
        return "Okay, I took that back. " + self.list_rules()

    # ================================================================ what the model can call
    def _worded(self, rule):
        """The rule as the model worded it, if that's about what you said; otherwise your own words."""
        rule, own = tidy_rule(argument(rule) or ""), tidy_rule(self.asked)
        said = content_words(self.asked)
        if re.search(r"\bthe user\b", rule, re.I):  # in soul.md, you're "me"
            rule = own if len(own) <= LONGEST_RULE else re.sub(r"\bthe user\b", "me", re.sub(r"\bthe user's\b", "my", rule, flags=re.I), flags=re.I)
        words = [w for w in content_words(rule) if w not in _WEAK]
        if rule and len(rule) <= LONGEST_RULE and words and all(any(same_word(w, s) for s in said) for w in words) and (
                bool(_NEGATIVE.search(rule)) == bool(_NEGATIVE.search(own))):
            return rule
        return own if len(own) <= LONGEST_RULE else ""

    def add_rule(self, rule=None):
        rules, rule = self.home.rules(), self._worded(rule)
        if not rule:
            return "How should I behave? Say it in one short sentence, like, keep your answers short."
        if rule.lower() in (r.lower() for r in rules):
            return f"That's already one of my rules: {rule}"
        if (i := self._replaced(rule, rules)) is not None:
            return self._ask_change(rules, i, rule)
        if len(rules) >= MOST_RULES:
            return f"I already have {len(rules)} rules, which is the most I can keep to. Remove one first."
        return self._ask([*rules, rule], f"Shall I make this a rule? {rule}", "Okay, from now on. Say undo that if you don't like it.")

    def change_rule(self, number=None, rule=None):
        rules, rule = self.home.rules(), self._worded(rule)
        i = self._index(number, rules)
        if i is None or not rule:
            return self.add_rule(rule)
        return self._ask_change(rules, i, rule)

    def _replaced(self, rule, rules):
        """The number of the rule that this one is instead of: 'call me chief instead of boss'."""
        name = re.compile(r"^call me\b", re.I)
        if name.match(rule):
            return next((i for i, r in enumerate(rules) if name.match(r)), None)
        if m := re.search(r"\b(?:instead of|rather than)\b(.*)", self.asked, re.I):
            old = [w for w in content_words(m[1]) if w not in _WEAK]
            return next((i for i, r in enumerate(rules) if any(same_word(w, v) for w in old for v in content_words(r))), None)
        return None

    def _ask_change(self, rules, i, rule):
        return self._ask([*rules[:i], rule, *rules[i + 1:]], f"Shall I change the rule, {rules[i].rstrip('.')}, to this? {rule}",
                         "Okay, I changed it. Say undo that if you don't like it.")

    def remove_rule(self, number=None):
        rules = self.home.rules()
        i = self._index(number, rules)
        if i is None:
            return self._which(rules)
        return self._ask(rules[:i] + rules[i + 1:], f"Shall I drop this rule? {rules[i]}", "Okay, I dropped it. Say undo that to bring it back.")

    def list_rules(self):
        rules = self.home.rules()
        if not rules:
            return "You haven't given me any rules. You could say, from now on, keep your answers short."
        return f"You've given me {counted(len(rules), 'rule')}. " + " ".join(rules)

    @staticmethod
    def _index(number, rules):
        try:
            i = int(number) - 1
        except (TypeError, ValueError):
            return None
        return i if 0 <= i < len(rules) else None

    @staticmethod
    def _which(rules):
        if not rules:
            return "You haven't given me any rules, so there's none to drop."
        return f"Which rule should I drop: {joined([r.rstrip('.') for r in rules])}?"

    def _drop(self, text):
        """'Forget the rule about jokes', without the model."""
        rules = self.home.rules()
        if rules and _ALL.search(text):
            return self._ask([], f"Shall I drop all {counted(len(rules), 'rule')}?", "Okay, I dropped them all. Say undo that to bring them back.")
        words = [w for w in content_words(text) if w not in _WEAK]
        hits = [i for i, r in enumerate(rules) if any(same_word(w, v) for w in words for v in content_words(r))]
        if len(rules) == 1 and not hits:
            hits = [0]
        return self.remove_rule(hits[0] + 1) if len(hits) == 1 else self._which(rules)

    # ---- for the toolbox (toolbox.py says what each of these is for)
    def command(self, text, now=None):
        self.asked, (fresh, self.fresh) = text, (self.fresh, False)
        if answer := self._answer(text):
            return answer
        if _UNDO_RULE.match(text) or fresh and says_undo(text):
            return self.undo()
        if _LIST.match(text):
            return self.list_rules()
        if _DROP.search(text) and self.home.rules():
            return self._drop(text)
        if m := _REMEMBER.match(text):  # else it would only become a memory note
            self.asked = m["rule"]
            return self.add_rule(m["rule"])
        return None

    def drop_question(self):
        self.waiting, self.fresh = None, False

    sounds_like = ("from now on, keep your answers short", "don't call me that any more", "always answer formally",
                   "your answers have too much detail", "you sound unfriendly")

    def about(self, text):
        text = text.replace("\u2019", "'")
        if _RULE_TALK.search(text):
            return True
        return bool(_ABOUT_YOU.search(text)) and not re.search(rf"\b(?:{_REMINDING})\b", text, re.I)

    def context(self, text="", now=None):
        self.asked = text or self.asked
        rules = "\n".join(f"{i}. {r}" for i, r in enumerate(self.home.rules(), 1))
        return ("The user may tell you, their voice assistant, how to talk or behave from now on: your tone, how long your "
                "answers are, your jokes, what to call them, or something to stop saying. Then call add_behaviour_rule"
                + (", or change_behaviour_rule if it replaces one of these rules" if rules else "") + ". Don't call it for a "
                "question, for an instruction about one answer only (like 'explain that in more detail'), or when they talk "
                "about themselves or other people." + (f"\nYour rules so far:\n{rules}" if rules else ""))

    @property
    def tools(self):
        rule = ("string", "The rule in one short sentence, in the user's own words, like 'Keep your answers short'", True)
        number = ("integer", "The number of the rule", True)
        tools = [Tool("add_behaviour_rule", "Save a lasting rule for how you, the assistant, talk or behave.", self.add_rule, {"rule": rule})]
        if self.home.rules():
            tools += [
                Tool("change_behaviour_rule", "Replace one of your rules, when the user wants it different.", self.change_rule,
                     {"number": number, "rule": rule}),
                Tool("remove_behaviour_rule", "Drop one of your rules, when the user no longer wants it.", self.remove_rule, {"number": number}),
                Tool("list_behaviour_rules", "Read out your rules, when the user asks for them.", self.list_rules, {}),
            ]
        return tools


_NEGATIVE = re.compile(r"\b(?:no|not|never|stop|don't|avoid|without|quit|less|fewer|shouldn't|mustn't)\b", re.I)
