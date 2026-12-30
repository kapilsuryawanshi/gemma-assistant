"""Function calling, shared by the parts of the assistant that do things (reminders, tasks, ...).

Each part is a module object that is registered once, in Assistant.__init__:

    self.toolbox.register(self.reminders)

and has these four things:

    tools                 a list of Tool: what the model can call, and the method that does it
    about(text)           could this sentence be for this module, by its words? When it says yes, the model
                          decides. What's put differently is found by its meaning (see choosing.py). When
                          neither finds a module, no model call is made
    context(text, now)    what the model should know, such as a numbered list of what there is. It's
                          called right before the model is, so the module can keep that list and look
                          up the numbers the model answers with
    command(text, now)    what to say, if this can be done without the model (an exact command, or
                          the answer to a question the module just asked); otherwise None

and may have:

    for_skills            functions that only a skill can use (see skills.py), as in tools

    sounds_like           a few examples of what people say to it, for choosing by meaning (see choosing.py)

    rules_out(text)       this can't be for this module, whatever it means: its goals or folder aren't there yet, say. Then
                          it isn't chosen by meaning either

    instead_of(text)      names of other modules' functions to leave out for this sentence, because this
                          module has a better one ('remind me every day' isn't a reminder for once)
    drop_question()       forget a question that's still open, because another module took over

A tool's handler gets the arguments as keywords, and returns the sentence to speak. The model can be
wrong, so the handler checks what it gets: when it isn't clear what was meant, it changes nothing and
asks. Returning None means "this wasn't for me", and the assistant answers in conversation instead.

This file imports nothing from assistant.py, so modules can import it freely.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable


@dataclass
class Tool:
    """parameters: {name: (JSON type or schema, description, required)}"""
    name: str
    description: str
    handler: Callable
    parameters: dict
    simple: str = ""     # "change", "change several" (it takes a list) or "tell": it does one simple thing with files or tasks, so more than that is for steps.py

    def schema(self):
        properties = {name: {**(kind if isinstance(kind, dict) else {"type": kind}), "description": text}
                      for name, (kind, text, _) in self.parameters.items()}
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": properties,
                           "required": [n for n, (_, _, required) in self.parameters.items() if required]}}}

    def run(self, arguments):
        """Calls the handler with the arguments it knows; the model sometimes makes up others."""
        known = {k: v for k, v in arguments.items() if k in self.parameters and v is not None}
        missing = {k: "" for k, (_, _, required) in self.parameters.items() if required and k not in known}
        return self.handler(**known, **missing)


# How a request sounds that takes more than one simple function: it's about several items, compares or calculates
SEVERAL = re.compile(r"\b(?:all|every|each|everything|both|these|those|them|except|the (?:first|last|next|other) (?:\d+|two|three|four|five|ones|few))\b", re.I)
COMPARES = re.compile(r"\b(?:(?:older|newer|earlier|later|larger|bigger|smaller|longer|shorter|more|less|fewer|higher|lower) than|at (?:least|most)|(?:the )?(?:most|least|fewest|biggest|largest|smallest|oldest|longest|shortest)|"
                      r"average|in total|total|(?:al)?together(?=\W*$)|percent\w*|grouped by|per|duplicates?|but not|without|no|not|(?:in|of) (?:its|their|the) names?)\b|\w+n't\b|\bhow (?:much|large|big|long)\b", re.I)
ORDERS = re.compile(r"^\W*(?:(?:please|ok|okay|hey|and|also|now|can you|could you|would you|will you|i want you to|i'd like you to)\W+)*(?:rename|move|put|add|make|give(?! me\b)|set|mark|change|replace|remove|take|delete|close|"
                    r"finish|complete|create|sort|organi[sz]e|assign|postpone|push|swap|convert|merge|split|flatten|number|label|tag|clean|tidy|copy|turn|write|append|insert|drop|strip|shorten|collect|gather|archive)\b", re.I)


def too_much(simple, text):
    """Does this ask for more than a simple function does, going by how it's put? simple: see Tool."""
    return bool(COMPARES.search(text) or SEVERAL.search(text) and simple == "change" or re.search(r"\bexcept\b", text, re.I) and simple.startswith("change") or ORDERS.match(text) and simple == "tell")


class Unable(str):
    """An answer that says that it didn't work, such as "I can't find that file". Then steps.py may try it in another way."""


class Toolbox:
    def __init__(self, call_model):
        """call_model(messages, schemas) returns the functions the model called: [(name, arguments)]."""
        self.call_model = call_model
        self.modules = []
        self.by_meaning = lambda text: []   # the modules that this could be for by what it means (Choosing.near)
        self.steps = None   # steps.Steps, for what no single function can do
        self.called = None  # the function that was called last, or "command" when it was done without the model (for choosing.py)

    def register(self, module):
        taken = {t.name for m in self.modules for t in m.tools}
        if clash := taken & {t.name for t in module.tools}:
            raise ValueError(f"two modules have a tool called {', '.join(sorted(clash))}")
        self.modules.append(module)

    def command(self, text, now=None):
        """What to say if a module can do this without the model, or None."""
        now = now or datetime.now()
        for module in self.modules:
            if answer := module.command(text, now):
                self._took(module)
                self.called = "command"
                return answer
        return None

    def about(self, text):
        return any(m.about(text) for m in self.modules)

    def offered(self, text, only=None, history=()):
        """The modules that this could be for, by their words or by what it means."""
        said = " ".join([text, *(m["content"] for m in history)])
        near = [] if history else self.by_meaning(text)  # (an answer such as 'yes, please' means nothing by itself)
        return [m for m in (self.modules if only is None else only) if m.about(said) or m in near and not (hasattr(m, "rules_out") and m.rules_out(text))]

    def use_tools(self, text, now=None, history=(), only=None):
        """Lets the model pick a function for what was said, in any wording, and carries it out.
        Returns what to say, or None if it's just conversation. history: the messages before this.
        only: the modules to choose from, instead of all."""
        now = now or datetime.now()
        # the fewer functions a small model has to choose from, the better it chooses
        modules = self.offered(text, only, history)
        if not modules:
            return None
        system = "\n\n".join([
            "You carry out the user's requests by calling functions. Call a function only when the user "
            "asks for something to be done or looked up that it does. For other questions, and for "
            f"conversation, call no function.\nNow: {now:%A, %B %d, %Y, %I:%M %p}",
            *filter(None, (m.context(text, now) for m in modules))])
        messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": text}]
        left_out = {name for m in modules if hasattr(m, "instead_of") for name in m.instead_of(text)}
        tools = {t.name: (m, t) for m in modules for t in m.tools if t.name not in left_out}
        calls = self.call_model(messages, [t.schema() for _, t in tools.values()])
        for name, arguments in calls:
            if name in tools:  # only the first: small models like to add calls nobody asked for
                module, tool = tools[name]
                several = tool.simple.startswith("change") and any(n == name and a != arguments for n, a in calls)   # 'invoices to Finance, scans to Scans'
                if tool.simple and self.steps and self.steps in modules and (several or too_much(tool.simple, text)):
                    module, tool, arguments = self.steps, self.steps.tools[0], {"request": text}
                self.called = tool.name
                answer = tool.run(arguments if isinstance(arguments, dict) else {})
                if isinstance(answer, Unable) and self.steps and module is not self.steps:
                    better = self.steps.instead(text, answer)
                    module, answer = (module if better is answer else self.steps), better
                if answer:
                    self._took(module)
                return answer
        return None

    def drop_questions(self):
        self._took(None)

    def _took(self, module):
        for other in self.modules:
            if other is not module and hasattr(other, "drop_question") and not (module and module is self.steps and other in module.changed) and other is not getattr(module, "kept", None):  # 'undo that' is about it
                other.drop_question()
