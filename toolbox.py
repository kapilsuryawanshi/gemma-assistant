"""Function calling, shared by the parts of the assistant that do things (reminders, tasks, ...).

Each part is a module object that is registered once, in Assistant.__init__:

    self.toolbox.register(self.reminders)

and has these four things:

    tools                 a list of Tool: what the model can call, and the method that does it
    about(text)           could this sentence be for this module? Broad on purpose: when it says yes,
                          the model decides; when every module says no, no model call is made
    context(text, now)    what the model should know, such as a numbered list of what there is. It's
                          called right before the model is, so the module can keep that list and look
                          up the numbers the model answers with
    command(text, now)    what to say, if this can be done without the model (an exact command, or
                          the answer to a question the module just asked); otherwise None

and may have:

    instead_of(text)      names of other modules' functions to leave out for this sentence, because this
                          module has a better one ('remind me every day' isn't a reminder for once)
    drop_question()       forget a question that's still open, because another module took over

A tool's handler gets the arguments as keywords, and returns the sentence to speak. The model can be
wrong, so the handler checks what it gets: when it isn't clear what was meant, it changes nothing and
asks. Returning None means "this wasn't for me", and the assistant answers in conversation instead.

This file imports nothing from assistant.py, so modules can import it freely.
"""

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


class Toolbox:
    def __init__(self, call_model):
        """call_model(messages, schemas) returns the functions the model called: [(name, arguments)]."""
        self.call_model = call_model
        self.modules = []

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
                return answer
        return None

    def about(self, text):
        return any(m.about(text) for m in self.modules)

    def use_tools(self, text, now=None, history=(), only=None):
        """Lets the model pick a function for what was said, in any wording, and carries it out.
        Returns what to say, or None if it's just conversation. history: the messages before this.
        only: the modules to choose from, instead of all."""
        now = now or datetime.now()
        # the fewer functions a small model has to choose from, the better it chooses
        said = " ".join([text, *(m["content"] for m in history)])
        modules = [m for m in (self.modules if only is None else only) if m.about(said)]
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
        for name, arguments in self.call_model(messages, [t.schema() for _, t in tools.values()]):
            if name in tools:  # only the first: small models like to add calls nobody asked for
                module, tool = tools[name]
                answer = tool.run(arguments if isinstance(arguments, dict) else {})
                if answer:
                    self._took(module)
                return answer
        return None

    def drop_questions(self):
        self._took(None)

    def _took(self, module):
        for other in self.modules:
            if other is not module and hasattr(other, "drop_question"):
                other.drop_question()
