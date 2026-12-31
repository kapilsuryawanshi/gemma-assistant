"""What you ask for that isn't answered in conversation: a reminder, a task, a file, a search, "forget about ...".

    handle(text)    does it, by voice or in the quick bar, and returns
                        Done    what to say: it was one of those
                        Found   what a file or the web says, for the model to answer from (filing.Found, web.Found)
                        None    it's for the conversation
    search(text)    the same for only the web, which comes later in the quick bar

Both ways of asking go through the same steps, in the same order: what needs no model at all, then an answer to
something it asked, then functions (toolbox.py). `typed` marks where they differ, because what you type may be a
long text, or be about one. Raises Interrupted when you stop it.

assistant.py hands itself over, and shows or says what comes back.
"""

import re
import time
from dataclasses import dataclass

import filing
from memory import fact_text, forget_words
from ollama_client import Interrupted
from phrases import after_no, said_no, said_yes
from reminders import CHANGE_REMINDER, REMIND, heard_reminder, reminder_request, spoken_when
from routines import REPEATS
from wording import is_question, personalize

ANSWER_SECONDS = 180     # a yes this soon after it offered or asked something is the answer to that
LONG = 300               # characters: what you type is a text from here on, and not a command
LONG_SEARCH = 500        # and not something to search for

# Asked for in the quick bar, this is about a text, also when it mentions a task or a reminder
WRITING = re.compile(r"(?:^\W*|[.,;:!?]\s*|\b(?:can|could|would|will) you (?:please )?|\bplease |\bhelp me (?:to )?)"
                     r"(?:write|draft|compose|rewrite|reword|rephrase|translate|proofread|summari[sz]e|shorten|correct|fix|reply|make it)\b",
                     re.I)
# 'I finished the slides, how should I open the talk?' wants an answer more than a tick on the to-do list
THEN_ASKS = re.compile(r"[.,;!]\s*(?:so |and |but |now )?(?:how|what|why|which|where|who|when|should|could|can|would|do|does|is|are)\b"
                       r"[^.!]*\?\s*$", re.I)
# Asks for a change that only a function can make. If none was called, the model would say that it did it all the
# same, and telling it not to in its instructions doesn't help (gemma4:e2b; it only makes its drafts worse).
WANTS_CHANGE = re.compile(r"^\W*(?:(?:please|ok|okay|hey|and|also|now|can you|could you|would you|will you)\W+)*"
                          r"(?:add|put|mark|tick|check|move|remove|delete|take|cancel|change|set|create|make|schedule)\b.*"
                          r"\b(?:my (?:\w+ )?list|to-?do|tasks?|reminders?|routines?|as done)\b", re.I)
NOT_DONE = ("Sorry, I couldn't do that, so nothing has changed. Try one short sentence, like, add buy milk to my list, or, "
            "remind me at 4 PM to call the bank.")


def claims_a_change(text):
    """Would the model's own answer to this say that something changed, although no function was called?"""
    return bool(WANTS_CHANGE.search(text)) and not (WRITING.search(text) or THEN_ASKS.search(text))


# A rule for how it behaves, rather than a wish about the text in the quick bar ('be less formal')
LASTING = re.compile(r"\b(?:from now on|in (?:the )?future|always|never|rules?|every time)\b", re.I)


REMEMBER = re.compile(r"^\s*(?:please\s+)?remember(?:\s+that)?\s+(.+)", re.I)
_ASKING = r"^\W*(?:(?:please|ok|okay|hey|now|and|so|can you|could you|would you|will you|i want you to|i'd like you to)\W+)*"
FORGET = re.compile(_ASKING + r"(?:forget(?:\s+that|\s+about)?|don'?t remember(?:\s+that)?(?=.*\banymore\b|.*\bany more\b))\s+(.+)", re.I)
# "Delete the note about the dentist", "remove my uncle's sleeping time from your memory"
FORGET_NOTE = re.compile(_ASKING + r"(?:delete|remove|erase|clear|drop)\s+(?:(?:the|that|this|your|my|any|all|all the)\s+)?(?:"
                         r"(?:notes?|memory|memories|facts?)\s+(?:that\s+)?(?:about|of|on)\s+(?P<a>.+)|"
                         r"(?P<b>.+?)\s+from\s+(?:your|the)\s+(?:memory|memories|notes?))[\s.!?]*$", re.I)
# In the quick bar, "forget the last paragraph" may be about a text. These are about its memory.
SURELY_MEMORY = re.compile(_ASKING + r"(?:(?:delete|remove|erase|clear|drop)\b|\w+\s+(?:about|that|my|our|what (?:i|you))\b)", re.I)
# "What do you remember about my uncle?" is answered from the notes, whatever else is in the sentence ('schedule')
ASKS_MEMORY = re.compile(r"\b(?:do|did|can|could) you (?:still )?(?:remember|recall|have noted|have (?:any |some )?(?:notes?|memor(?:y|ies)))\b|"
                         r"\b(?:what|which|any|your|the|show|tell)\b.*\b(?:memor(?:y|ies)|notes?) (?:do you have |you have |are there )?"
                         r"(?:about|of|on)\b|\bwhat do you know about (?:my|our)\b|\bwhat (?:have|did) you (?:noted?|remember(?:ed)?)\b", re.I)
ABOUT_WHAT = re.compile(r"^[^.?!]*?\b(?:about|of|on)\s+([^.?!]+)[\s.?!]*$", re.I)
OTHER_LISTS = re.compile(r"\b(?:tasks?|to-?dos?|reminders?|goals?|routines?|evidence|plan|rules?)\b", re.I)
# "Restore that memory", "bring back what you forgot": always about forgotten notes.
UNFORGET = re.compile(r"^\s*(?:please\s+)?(?:un-?forget\b|undo\s+(?:the\s+|that\s+)?forget\w*|"
                      r"(?:restore|bring\s+back)\s+(?:the|that|those|my)\s+(?:last\s+|forgotten\s+)?"
                      r"(?:memory|memories|notes?)\b|(?:restore|bring\s+back)\s+what\s+you\s+forgot\b)", re.I)
# These could be about anything, so they only count right after something was forgotten.
UNDO = re.compile(r"^\s*(?:please\s+)?(?:undo(?:\s+(?:that|it))?|(?:bring|put)\s+(?:that|it|them|those)\s+back)"
                  r"(?:,?\s+please)?\s*[.!]*\s*$", re.I)
NOT_FOUND = "I couldn't find that in my memory. You can also edit my memory folder directly."
NOT_SEARCHED = "Sorry, I don't know that, and searching the web didn't work just now."
NO_ROUTINE = ("Sorry, I couldn't set that up. Try something like, every weekday at nine, remind me to take my vitamins.")
NO_REMINDER = "Sorry, I didn't catch when. Try something like, remind me at three PM to call the vendor."
RECALL = re.compile(r"what do you (?:remember|know) about me\b", re.I)
# Only the plain question; other ways of asking go to function calling.
LIST_REMINDERS = re.compile(r"^\W*(?:(?:hey|ok|okay|so|please|can you|could you)\W+)*(?:what|which|list|read|show|tell me|"
                            r"do i have|are there|any|my)\b[^,.]*\breminders\b[^,.]*[.?!]*\s*$", re.I)


def asks_memory(text):
    """Is this a question about what it remembers (and not about the to-do list and such)?"""
    return bool(ASKS_MEMORY.search(text)) and not OTHER_LISTS.search(text)


def spoken_note(note):
    """A note as it's read out: without the date, and without the app's words around yours."""
    text = re.sub(r'^Asked to remember: "(.*)"$', r"\1", fact_text(note)).strip()
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".")


@dataclass
class Done:
    said: str
    copy: bool = False      # by voice: it's an answer to copy
    keep: bool = True       # by voice: it belongs in the conversation
    private: bool = False   # it isn't kept anywhere, because it says what you want forgotten


class Commands:
    def __init__(self, app):
        self.app = app
        self.unsure = None   # (when, phrase, notes): it asked whether to forget these

    # ---------------------------------------------------------- the steps
    def handle(self, text, typed=False):
        """See the top of this file."""
        app = self.app
        offered, app.offered = app.offered, None
        if answer := self.forget_answer(text):
            return Done(answer, keep=False, private=True)
        heard = heard_reminder(text)
        if CHANGE_REMINDER.match(heard):
            app.presence.set("thinking", "Updating your reminders")  # may need the model for the new time
        if answer := app.toolbox.command(text):
            return Done(answer)
        if app.filing and (found := app.filing.take()):  # you said which file it asked about
            return found
        if done := self.memory_command(text, sure=not typed):
            return done
        # What you say or type now may answer an offer or a check-in: with that in front, 'yes' is clear
        if offered and time.time() - offered[2] < ANSWER_SECONDS and said_yes(text):
            before = [{"role": "user", "content": offered[0]}, {"role": "assistant", "content": offered[1]}]
            if done := self.use_tools(text, history=before):
                return done
        if asks_memory(text) and not (app.web and app.web.ordered(text)):
            return None  # that's answered from the notes
        if self.may_be_online(text) and app.web.must(text, self.recent(typed)) and (done := self.search_now(text, typed)):
            return done
        if (question := app.checkins and app.checkins.question()) and (done := self.use_tools(text, history=question)):
            return done
        if done := self.reminder(heard, typed):
            return done
        return self.functions(text, heard, typed)

    def reminder(self, heard, typed):
        """What's surely a reminder, or a question for the list of them. Any other 'remind me' may be a question ('remind me
        what we decided on Monday'), so there the model chooses, in functions()."""
        if LIST_REMINDERS.search(heard) and not REMIND.search(heard):
            return Done(self.app.reminders.read_out(), copy=True, keep=False)
        if not self.asks_reminder(heard, typed) or REPEATS.search(heard):  # 'remind me every day at 9 to ...' is a routine
            return None
        if not (found := self.app.reminders.exact(heard)):
            return None
        self.app.toolbox.called = "set_reminder"
        self.app.reminders.add(*found)
        return Done(f"Okay, I'll remind you {spoken_when(found[0])} to {found[1]}.")

    @staticmethod
    def asks_reminder(heard, typed):
        return bool(reminder_request(heard) if typed else REMIND.search(heard))

    def functions(self, text, heard, typed):
        """What the model can choose a function for. When it chose none, it isn't said that it was done."""
        app = self.app
        files = bool(app.filing and app.filing.meant(text))
        if typed and app.reports and app.reports.gives_layout(text):
            return self.use_tools(text, only=[app.reports])
        if typed and len(text) >= LONG and not files:
            return None
        modules, recent = self.modules(text, typed), self.recent(typed)
        app.toolbox.called = None
        offered = app.toolbox.offered(heard, modules)
        if self.surely_looks_back(heard, offered):  # there's nothing for the model to choose
            app.look_back.look()
        elif offered and (done := self.use_tools(heard, only=modules, recent=recent)):
            return done
        if app.look_back and app.look_back.wanted:
            return None  # that's answered in conversation, from what was collected (knowledge.py)
        question = REMIND.split(heard, maxsplit=1)[-1].strip(" ,")
        if app.toolbox.called == "answer_now" and question:
            # 'which meetings I have tomorrow'. Not for the internet: it's something that came up before
            known = [m for m in self.modules(question, typed) if m is not app.web]
            return self.use_tools(question, only=known) if app.toolbox.offered(question, known) else None
        if self.asks_reminder(heard, typed) and app.toolbox.called is None:  # the model didn't say that it's a question (answer_now) either
            repeats = REPEATS.search(heard)
            if not repeats and (said := app.reminders.read(heard)):
                return Done(said)
            if is_question(question):  # 'Remind me again, what's the difference between ...?'
                return None
            return Done(NO_ROUTINE if repeats else NO_REMINDER, keep=False)
        if not typed and self.may_be_online(text) and app.web.maybe(text) and not app.web.about(text) and (done := self.use_tools(text, only=[app.web], recent=recent)):
            return done
        about_a_text = typed and (WRITING.search(text) or THEN_ASKS.search(text))
        if app.steps and not about_a_text and (answer := app.steps.last_resort(text)):
            return Done(answer)
        if app.filing and app.filing.wants_change(text):  # no function was called, and the model would say that it did it
            return Done(filing.NOT_DONE, keep=False)
        if len(text) < LONG and claims_a_change(text):
            return Done(NOT_DONE, keep=False)
        return None

    def surely_looks_back(self, text, offered):
        """Is this a question about past work by its meaning, and for nothing else by its words? That saves a call to the model."""
        app = self.app
        return bool(app.look_back in offered and is_question(text) and app.toolbox.by_meaning(text)[:1] == [app.look_back] and not any(m.about(text) for m in offered))

    def modules(self, text, typed):
        """The features this can be for. What's typed may be about a text ('make this less formal'), so then only the
        ones that surely aren't."""
        app = self.app
        if not typed:
            return app.toolbox.modules
        files, writing = bool(app.filing and app.filing.meant(text)), WRITING.search(text) or THEN_ASKS.search(text)
        about_goals = (app.skills, app.reports, app.planner, app.reviews, app.results, app.finished, app.goals, app.thinking, app.sorter)

        def fits(m):
            if m is app.web:
                return False  # that's search(), after a look at the texts you attached
            if m is app.filing and (writing or len(text) >= LONG):
                return files
            return len(text) < LONG and (m in about_goals or not writing) and (m is not app.behaviour or LASTING.search(text))
        return [m for m in app.toolbox.modules if fits(m)]

    # ---------------------------------------------------------- functions
    def use_tools(self, text, history=(), only=None, recent=(), pick=None):
        """Function calling (see toolbox.py). recent: the messages before this, to know what 'it' is in a question for
        the internet. pick: what to do instead of letting the model choose."""
        app = self.app
        app.presence.set("thinking", "Working out what to do")
        if app.web:
            app.web.stopped = app._stops().is_set
        started = time.time()
        try:
            answer = pick() if pick else self._pick(text, history, app.toolbox.modules if only is None else only, recent)
        except Interrupted:
            raise
        except Exception as e:
            app.presence.note(f"[tools] function calling failed: {e}")
            return None
        app.presence.note(f"[tools] function calling took {time.time() - started:.1f}s")
        if answer:
            return Done(answer)
        return app.filing and app.filing.take() or app.web and app.web.take() or None

    def _pick(self, text, history, modules, recent):
        app, web = self.app, self.app.web
        if web is None or web not in modules or not self.may_be_online(text) or self.from_this_talk(text):
            return app.toolbox.use_tools(text, history=history, only=[m for m in modules if m is not web])
        if recent and web.unclear(text) and not any(m.about(text) for m in modules if m is not web):
            return web.search_for(text, recent)
        answer = app.toolbox.use_tools(text, history=history, only=modules)
        if answer or web.found or app.filing and app.filing.found:
            return answer
        answer = web.follow_up(text)
        return answer or (web.search_for(text, recent) if not web.found and web.surely(text) else None)

    # ---------------------------------------------------------- the internet (see web.py)
    def may_be_online(self, text):
        """Could this be for the internet? Not what it remembers, or what's in your files."""
        app = self.app
        return bool(app.web and text and len(text) <= LONG_SEARCH and not (asks_memory(text) and not app.web.ordered(text))
                    and not (app.filing and app.filing.meant(text)))

    def recent(self, typed):
        """The messages that 'it' can be about. In the quick bar you see the conversation, so they may be older."""
        app = self.app
        return (app.convo.messages()[-4:] if typed else app.convo.just_now()) if app.web else []

    def search(self, text, typed=False):
        """Only the internet, if this can be for that."""
        web = self.app.web
        if not self.may_be_online(text) or not (web.about(text) or web.maybe(text)) or self.from_this_talk(text):
            return None
        return self.use_tools(text, only=[web], recent=self.recent(typed))

    def search_now(self, text, typed=False):
        """Searches without asking the model whether to."""
        return self.use_tools(text, pick=lambda: self.app.web.search_for(text, self.recent(typed)))

    def from_this_talk(self, text):
        """Is this a question about what you've been talking about ("when is Tomas away?")? Then the page has the
        answer, not the internet. If it doesn't after all, the model says so, and it's searched for (needs_web).
        The same goes for what was collected about your work."""
        if not is_question(text) or self.app.web.ordered(text) or self.app.web.goes_on(text):
            return False
        if self.app.knowledge and not self.app.web.surely(text) and (found := self.app.knowledge.find(text)) and found.sure:
            return True
        known = self.app.convo.came_up(text)
        if self.app.web.surely(text):  # something that changes: only what was, such as what the flights did cost
            return known == 1 and bool(re.search(r"\b(?:did|was|were)\b", text, re.I))
        return known >= 0.5

    # ---------------------------------------------------------- memory
    def memory_command(self, text, sure=True):
        """Remember, forget, bring back, and what it knows about you. Returns a Done, or None if it's none of those.
        sure=False: 'forget the last part' may also be about the text you're working on."""
        if m := REMEMBER.match(text):
            note = self.app.memory.remember(m.group(1))
            if note:
                self.app.presence.note(f"[memory] + {note}")
                self.app.background.put(("sort", note))  # under its topic, when it's quiet
            return Done("Got it, I'll remember that." if note else "I already knew that one.")
        if UNFORGET.match(text) or (UNDO.match(text) and self.app.memory.forgot_just_now()):
            restored = self.app.memory.unforget()
            if restored and self.app.knowledge:
                self.app.knowledge.unforget(self.app.memory.brought_back)
                if self.app.project_pages:
                    self.app.project_pages.unforget(self.app.memory.brought_back)
            return Done(f"Okay, I remember {self.count_notes(restored)} again." if restored
                        else "There's nothing I forgot recently that I could bring back.", keep=False)
        # "Forget it. What's the weather?" drops the subject and goes on: the rest is answered as usual.
        if m := FORGET_NOTE.match(text):
            return Done(self.forget(m["a"] or m["b"]), keep=False, private=True)
        if (m := FORGET.match(text)) and not self.drops_subject(m.group(1)):
            surely = sure or SURELY_MEMORY.match(text)
            said = self.forget(m.group(1), ask=surely)
            return None if not surely and said == NOT_FOUND else Done(said, keep=False, private=True)
        if RECALL.search(text):
            core, topics = self.app.home.read_index()
            msg = ("Here's the basics. " + " ".join(fact_text(c) for c in core) if core
                   else "I don't know much about you yet.")
            if topics:
                msg += " I also keep notes about " + ", ".join(t[:-3].replace("-", " ") for t in topics) + "."
            return Done(msg, copy=True, keep=False)
        if asks_memory(text) and (m := ABOUT_WHAT.match(text)) and len(m[1].split()) <= 8:
            found, user = self.app.memory.notes_about(m[1]), self.app.home.user_name()
            if found:
                self.app.presence.note(f"[memory] reading out {self.count_notes(found)}")
                said = [re.sub(r"\bmy\b", "your", spoken_note(n), flags=re.I) for n in found]
                said = [personalize(s, user) for s in said]
                return Done("I have this noted: " + " ".join(s[:1].upper() + s[1:] for s in said), copy=True)
            if found is not None:
                return Done("I have nothing noted about " + re.sub(r"\b(?:my|our)\b", "your", m[1].strip(), flags=re.I) + ".")
        return None

    @staticmethod
    def count_notes(notes):
        return f"{len(notes)} thing{'s' if len(notes) != 1 else ''}"

    @staticmethod
    def drops_subject(phrase):
        """'it, what's the weather?': nothing to forget, followed by something else."""
        first, _, rest = re.sub(r"[.,;!?]+", "|", phrase, count=1).partition("|")
        return not forget_words(first) and bool(forget_words(rest))

    def forget_answer(self, text):
        """Your answer to "Should I forget it?". Returns what to say, or None if this is something else."""
        asked, self.unsure = self.unsure, None
        if not asked or time.time() - asked[0] > ANSWER_SECONDS:
            return None
        if said_yes(text, also=("forget", "delete", "remove", "them", "both", "all")):
            return self.forget(asked[1], notes=asked[2])
        if said_no(text, verbs=("forget", "delete", "remove")) or after_no(text) is not None and len(text.split()) <= 6:
            return "Okay, I kept it."
        return None

    def forget_talk(self, phrase, notes):
        """What was forgotten also goes out of the conversations, or it would come back from there: in an answer,
        about a past day, or as something newly learned."""
        about = self.app.memory.mentions(phrase, notes)
        self.app.convo.forget(about)
        self.app.memory.forget_source(about)
        self.app.choosing.forget(about)
        if self.app.knowledge:
            self.app.knowledge.forget(about, phrase)
        if self.app.project_pages:
            self.app.project_pages.forget(about, phrase)
        self.app.background.put(("forget", about))

    def forget(self, phrase, ask=True, notes=None):
        """Forget what the phrase names. Returns what to say about it. ask: it may ask which note you mean.
        notes: exactly these."""
        if not forget_words(phrase):
            return ("Okay, never mind. I haven't removed any memories. To remove one, tell me what it's "
                    "about, like, forget about the dentist.")
        try:
            removed = self.app.memory.forget(phrase, notes)
        except OSError as e:
            self.app.presence.note(f"[memory] forgetting failed: {e}")
            return "Sorry, I couldn't change my memory files just now."
        stopped = self.app.memory.stopped_asking
        if stopped:
            self.app.presence.note("[care] won't ask again: " + " | ".join(stopped))
        if maybe := self.app.memory.maybe:
            if not ask:
                return NOT_FOUND
            self.unsure = (time.time(), phrase, maybe)
            self.app.toolbox.drop_questions()  # the next yes is for this
            listed = " And: ".join(spoken_note(n) for n in maybe)
            return (f"I'm not sure that I found it. The closest I have is: {listed} Should I forget that?" if len(maybe) == 1 else
                    f"I'm not sure that I found it. The closest I have are: {listed} Should I forget them?")
        if removed or stopped:
            self.forget_talk(phrase, removed)
        if not removed and stopped:
            return "Okay, I've forgotten about that, and I won't bring it up again."
        if not removed:
            return NOT_FOUND
        self.app.presence.note("[memory] - " + " | ".join(fact_text(n) for n in removed))
        what = f": {spoken_note(removed[0]).rstrip('.')}" if len(removed) == 1 else ""
        ask = " I won't bring it up again." if stopped else ""
        return f"Okay, I've forgotten {self.count_notes(removed)}{what}.{ask} Say undo that to bring it back."
