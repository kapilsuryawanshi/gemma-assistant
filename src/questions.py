"""A question that a feature asked you, which stays open for a few minutes: 'Shall I remove it?'

    class Tasks:
        waiting = OpenQuestion(timedelta(minutes=3))

    self.waiting = (task, act)     asks: from now on what you say may be the answer
    self.waiting                   the question, or None when there's none or its time is over
    self.waiting = None            closes it

So no feature has to check the time itself, and an old question can't be answered by accident. Setting it again
starts its time again. toolbox.py says when a question is dropped because another feature took over.
"""

from datetime import datetime


class OpenQuestion:
    def __init__(self, within, clock=None):
        """within: how long it stays open, as a timedelta, or a function that gives this for a question. clock(feature):
        the time for this feature, if it isn't simply now."""
        self.within, self.clock = within, clock or (lambda feature: datetime.now())

    def __set_name__(self, owner, name):
        self.name = f"_{name}_asked"

    def __get__(self, feature, owner=None):
        if feature is None:
            return self
        question, until = feature.__dict__.get(self.name) or (None, None)
        return question if question is not None and self.clock(feature) <= until else None

    def __set__(self, feature, question):
        if question is None:
            feature.__dict__[self.name] = None
        else:
            within = self.within(question) if callable(self.within) else self.within
            feature.__dict__[self.name] = (question, self.clock(feature) + within)


def hold(feature):
    """What it asked is still in sight: the time to answer a question that's open starts again. (It doesn't open one
    whose time was over.)"""
    for name, kind in vars(type(feature)).items():
        if isinstance(kind, OpenQuestion) and (question := getattr(feature, name)) is not None:
            setattr(feature, name, question)
