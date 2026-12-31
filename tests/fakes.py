"""Stand-ins that several test files share."""

from talks import Talk


class FakeTalks:
    """The conversations (talks.py), for a test that's about something else. added: what was kept, [(question, answer)].
    What it said by itself is there with None as the question."""
    handled = False

    def __init__(self, messages=lambda: []):
        self.added, self.talk = [], Talk()
        self._messages = messages

    def add(self, user, assistant, **_more):
        self.added.append((user, assistant))

    def add_own(self, _kind, text, _sources=""):
        self.added.append((None, text))

    def messages(self, _talk=None, pictures=False):
        return list(self._messages())

    def of_today(self):
        return None

    def learn_later(self, *_):
        pass

    def new_day(self):
        pass

    def answer_checkins(self):
        return False

    def leave_checkins(self, _after):
        return False

    def so_far(self, _keep=None):
        return ""

    def needs_compaction(self):
        return False

    def just_now(self):
        return []

    def day(self, _day):
        return []

    def not_logged(self, _day):
        return []

    def forget(self, _about):
        pass


def conversation(log):
    """The text in the quick bar's log. What you said is in bubbles there: here it's a line that starts with "> "."""
    out = []
    for kind, value, _at in log.dump("1.0", "end-1c", text=True, window=True):
        if kind == "window":
            bubble = log.nametowidget(value)
            value = "> " + bubble.itemcget(bubble.words, "text")
        out.append(value)
    return "".join(out)
