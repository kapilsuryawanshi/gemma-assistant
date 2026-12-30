"""Scores how requests find the feature they're for: by the words each feature listens for, and by meaning (choosing.py),
with real calls to Ollama. Not part of the test run.

    python tests/eval_choosing.py                       which features are offered
    python tests/eval_choosing.py --call gemma4:e4b     also which function the model then calls: up to an hour without a graphics card

It uses made-up goals and files in a temporary folder, never your own.
"""

import argparse
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
for _name in ("sounddevice", "piper", "pynput"):
    sys.modules[_name] = MagicMock()

import assistant  # noqa: E402
from choosing import name  # noqa: E402
from meetings import Meetings  # noqa: E402
from ollama_client import ollama_tools  # noqa: E402
from reminders import REMIND, heard_reminder  # noqa: E402
from workfolder import WorkFolders  # noqa: E402

# Put as a person would, not taken from the tests or the examples. FIRST and CHAT were used to choose the score that
# counts, SECOND and MORE_CHAT to check it. Move a request you tune to into FIRST, and write new ones for SECOND.
FIRST = {
    "Tasks": ["I owe Priya the slides by Thursday, keep track of that for me",
        "What's still on my plate?",
        "The invoice thing is sorted",
        "Push everything from today to Monday",
        "What should I tackle first?",
        "Jot down that I have to renew my passport"],
    "Reminders": ["Ping me at five about the laundry",
        "Make sure I don't miss the parcel at 3",
        "Give me a shout in twenty minutes",
        "At noon, tell me to take my pills",
        "Wake me up at 7"],
    "Routines": ["Every Friday afternoon, give me a rundown of the news",
        "Do that each weekday at 8 from now on",
        "Stop the Friday rundown"],
    "Goals": ["How am I doing on what I promised for this year?",
        "What did my boss and I agree I'd deliver this year?",
        "Am I on track for my appraisal?"],
    "Evidence": ["I just closed the migration, that should count for something",
        "Put it on record that the client praised our release",
        "What have I achieved so far this quarter?"],
    "Planner": ["Break the certification down into something I can do each week",
        "How do I get the certification finished in time?"],
    "Reviews": ["How did last week go?",
        "Did I spend my time on the right things this week?"],
    "Emails": ["Has Tom got back to me yet?",
        "Did anything important come in overnight?",
        "Who still owes me something?",
        "Bring up what Marta wrote"],
    "Sorter": ["What are people asking of me?",
        "Help me get through the stuff others want",
        "Tell Tom politely that I can't do it"],
    "Debriefs": ["The call with the vendor is over, here's what came out of it",
        "Let me tell you what we agreed with Contoso"],
    "Focus": ["Have I done anything for my goals yet today?",
        "I keep getting pulled into other stuff, how bad is it today?"],
    "WrapUp": ["I'm calling it a day",
        "What matters most tomorrow?",
        "Let's close out today"],
    "Filing": ["Where did I leave the contract from Acme?",
        "Tidy up my downloads",
        "Which version of the budget is the latest?",
        "What does the statement of work say about penalties?"],
    "Meetings": ["Am I tied up at three?",
        "Who am I seeing tomorrow?",
        "Can I squeeze in an hour for the report this afternoon?",
        "When am I talking to Contoso?"],
    "Web": ["Did India win yesterday?",
        "Do I need an umbrella tonight?",
        "Who runs Microsoft these days?",
        "Is the new Pixel out?"],
    "EarlierTalks": ["Let's get back to what we discussed about the wedding speech",
        "Remember that architecture chat from Monday? Pick it up"],
    "Reports": ["Fill in my hours for this week",
        "Write up what I did this week for my manager",
        "I spent three hours on Northwind yesterday"],
    "Behaviour": ["Stop being so wordy",
        "Call me Sir from now on"],
    "Thinking": ["Take your time with this one"],
    "Steps": ["Rename all the pictures from May so the date comes first"],
}
SECOND = {
    "Tasks": ["I promised Nadia a draft, put that down somewhere",
        "Cross off the training form",
        "How long is my list?",
        "The printer order can wait until next week"],
    "Reminders": ["Tap me on the shoulder at half past two for the pharmacy",
        "I have to leave at ten to six, warn me",
        "In an hour I should check the oven"],
    "Routines": ["Give me the headlines first thing each morning",
        "I no longer want the Monday summary",
        "Which things do you do for me automatically?"],
    "Goals": ["What are my objectives again?",
        "How far along am I with the second objective?"],
    "Evidence": ["We finally got the certificate, keep that for my appraisal",
        "Log that I trained two new colleagues"],
    "Planner": ["I'm behind on my objective, spread the rest out again",
        "Give me a roadmap for reaching the first objective"],
    "Reviews": ["Let's look back at the week",
        "Was this a good week?"],
    "Emails": ["Is there anything new from the client in my inbox?",
        "I'm still expecting numbers from Ravi, did they arrive?"],
    "Sorter": ["Someone wants me to join a panel, should I?",
        "Go through the requests I got with me"],
    "Debriefs": ["Just got out of the steering committee, we decided to postpone the launch",
        "What did we settle on in the budget review?"],
    "Focus": ["Is my afternoon going to the right things?",
        "Leave me alone about my goals during the day"],
    "WrapUp": ["I'm done for the day",
        "Set me up for tomorrow"],
    "Filing": ["Find me the presentation I made for Fabrikam",
        "What's in the folder with invoices?",
        "Save that as a document"],
    "Meetings": ["Do I have anything on Thursday?",
        "When's my next gap?"],
    "Web": ["What's the dollar worth right now?",
        "Any delays on the trains today?",
        "Who won the election in Canada?"],
    "EarlierTalks": ["Go back to the talk we had about the kitchen"],
    "Reports": ["Make the weekly update for my boss",
        "Put four hours on Fabrikam for Tuesday"],
    "Behaviour": ["From here on, answer in one sentence",
        "You don't have to say my name every time"],
    "Thinking": ["Think hard before you answer"],
    "Steps": ["Give every invoice a name with its month in it"],
}
CHAT = [
    "What's a good way to start a presentation?",
    "How do volcanoes work?",
    "I'm a bit tired today",
    "Tell me about microservices versus a monolith",
    "That was a long meeting, honestly",
    "What's the difference between a list and a tuple?",
    "My sister loves tasks like that",
    "Write a haiku about autumn",
    "How do people usually set goals?",
    "I like the calendar on the wall",
    "Explain event sourcing",
    "Which plan is better, A or B, in general?",
    "Thanks, that helps",
    "Is it normal to forget names?",
    "Draft a thank you note to my neighbour",
    "Why do cats purr?",
    "My day was fine",
    "Give me three names for a dog",
    "Files in Linux have permissions, right?",
    "I read a review of that film",
    "What does idempotent mean?",
    "I had pasta for lunch",
    "How would you explain Kafka to a child?",
    "Interesting, I didn't know that",
    "Which is healthier, tea or coffee?",
    "Rewrite this in a friendlier tone: we can't come",
    "What makes a good team lead?",
    "I'm nervous about the interview",
    "Compare REST and GraphQL",
    "Tell me a story about a fox",
    "What are common reasons for projects to fail?",
    "You're right",
    "My brother works in a bank",
    "How do I write a good email?",
    "Suggest a title for my talk on caching",
    "Reminders on phones are so annoying",
    "Translate 'good evening' to French",
    "What's 15 percent of 240?",
    "I should read more",
    "Pros and cons of working from home",
]
MORE_CHAT = [
    "What's the best way to learn a language?",
    "I think it's going to be a long winter",
    "Is a hot dog a sandwich?",
    "Summarize the idea behind domain-driven design",
    "How does a heat pump work?",
    "My daughter started school",
    "Give me a synonym for 'important'",
    "Who wrote Hamlet?",
    "That movie was too long",
    "Help me phrase a birthday wish for a colleague",
    "Why is the sky blue?",
    "Do you ever get bored?",
    "When would I use a queue instead of a topic?",
    "I don't like Mondays",
    "What should I look for in a used car?",
    "Convert 30 miles to kilometres",
    "People always plan too much",
    "Meetings are the worst part of my job",
    "Good morning",
    "Name five famous bridges",
]
ALSO = {"Steps": {"Filing"}, "Sorter": {"Emails"}}   # who else can do it

# What word patterns of these features listened for until choosing by meaning took over. Check it before removing more of them.
THIRD = {
    "Behaviour": ["In the future, skip the greetings",
        "Your answers are far too long",
        "Your tone was a bit harsh yesterday, soften it",
        "You shouldn't use so many exclamation marks",
        "You always repeat my question, drop that",
        "You need to be quicker to the point",
        "You are being too chatty",
        "More humour would be fine by me",
        "You must call me by my first name",
        "Your voice messages have too much detail",
        "Your replies sound like a robot, loosen up",
        "Your greeting is annoying",
        "I find your jokes tiring",
        "You sound grumpy lately, be warmer",
        "Your summaries leave out too much",
        "Shorter sentences would help me",
        "You explain things I already know",
        "Your language is too formal for me",
        "You could be a bit more encouraging",
        "Less enthusiasm please",
        "Your explanations are hard to follow",
        "You talk too fast for me",
        "Your comments come across as rude",
        "You are too cheerful in the morning",
        "Your replies need fewer numbers",
        "You keep apologising, no need for that",
        "Your wording is very stiff",
        "I would like you warmer",
        "You interrupt me a lot",
        "Your answers lack examples"],
    "Checkins": ["What did I do today?",
        "What have I been working on this afternoon?",
        "What did I get done this morning?",
        "What is important for today?",
        "What had I done by noon?"],
    "Debriefs": ["In the call with Contoso we agreed to delay the rollout",
        "The workshop outcome was that Lena takes over testing",
        "We decided in the sync to drop the old API",
        "What did we agree on with the vendor?",
        "Give me the action items from the interview",
        "The review meeting concluded that we need more budget",
        "What have we decided about hosting?",
        "Notes from the session: Omar will send the figures",
        "In the budget meeting we settled on a freeze until June",
        "The call ended with Mia promising the contract by Friday",
        "At the sync they chose the second design",
        "We came out of the workshop with four tasks",
        "The interview went well, they will send an offer",
        "Our session decided that Ben owns the release",
        "What was the outcome of the steering call?",
        "Which decisions came from Tuesday's review?",
        "After the demo the client asked for a new export",
        "The team agreed to skip the pilot",
        "During the kickoff we chose Postgres",
        "The client call ended with a yes from their side",
        "In the stand-up Kim offered to fix the login",
        "We left the meeting without a decision on pricing",
        "The board said no to the extra budget",
        "At the retro we agreed on shorter sprints",
        "The negotiation finished with a two percent discount",
        "In our talk with legal, they asked for a new clause",
        "The planning session gave me two jobs",
        "The team decided against the migration"],
    "Meetings": ["Am I free on Thursday afternoon?",
        "Are we busy tomorrow morning?",
        "Is there a free hour between two and five?",
        "Do I have anything on Friday?",
        "Can I fit in a dentist visit tomorrow?",
        "Which sessions do I attend this week?",
        "Any plans for Tuesday?",
        "I need a quick call with Sam, when would that work?",
        "When does my next sync start?",
        "Did I have something at noon?",
        "Will I have time for lunch on Monday?",
        "Is anyone free from three to four?",
        "When am I free tomorrow?",
        "How long until my next call?",
        "Anything I should attend this afternoon?",
        "What's the plan for tomorrow?"],
    "Routines": ["From now on, read me the headlines at eight",
        "Monitor the exchange rate and tell me each evening",
        "Watch my inbox every hour",
        "Stop asking me about lunch every day",
        "Stop checking the stock price each morning",
        "Watch out for new job postings every day"],
}


def build():
    """The assistant with everything in it, but without a voice."""
    got = []

    class Stop(Exception):
        pass

    def grab(args):
        got.append(args)
        raise Stop
    folder = Path(tempfile.mkdtemp())
    sys.argv = ["assistant.py", "--home", str(folder / "Assistant"), "--no-face"]
    with patch.object(assistant, "Assistant", grab):
        try:
            assistant.main()
        except Stop:
            pass
    a = assistant.Assistant(got[0])
    a.goals.path.write_text("1. [G1] Delivery excellence (60%)\n   a. [G1.1] Finish the migration\n2. [G2] Pass the cloud certification (40%)\n", encoding="utf-8")
    a.goals.confirm_goals()
    if not a.meetings:
        a.meetings = Meetings(read=lambda *_, **__: {"events": [], "calendars": [], "gone": []})
        a.toolbox.register(a.meetings)
    work = folder / "Work"
    work.mkdir()
    for file in ("Budget v2.xlsx", "Acme contract.docx"):
        (work / file).write_text("x")
    a.filing.folder = WorkFolders([str(work)], a.filing.off_limits)
    a.emails.reads = True
    a.earlier.talks.earlier = lambda *_: [MagicMock(started=time.time(), doc=MagicMock(sections=[]))]
    a.memory.search.ready = True
    a.choosing.prepare()
    return a


def by_words(a, text):
    """The features that get this request now: by about(), or one of the ways around it in assistant.py."""
    found = {name(m) for m in a.toolbox.modules if m.about(text)}
    if a.web.maybe(text):
        found.add("Web")
    if REMIND.search(heard_reminder(text)):
        found.add("Reminders")
    return found


def call(a, model, text, features):
    """The feature whose function the model calls when it can choose from these, and that function. Nothing is carried out."""
    modules, got = [m for m in a.toolbox.modules if name(m) in features], []
    owner = {}

    def ask(messages, tools):
        owner.update({t.name: name(m) for m in modules for t in m.tools})
        got.extend(ollama_tools(model, messages, tools))
        return []
    a.toolbox.call_model = ask
    with patch.multiple(a.toolbox, modules=modules):
        for m in modules:
            m.about = lambda text: True
        try:
            a.toolbox.use_tools(text)
        finally:
            for m in modules:
                del m.about
    return (owner.get(got[0][0]), got[0][0]) if got else (None, None)


def score(a, title, requests, chat, model):
    asked = [(text, {feature} | ALSO.get(feature, set())) for feature, texts in requests.items() for text in texts]
    found = [(text, right, by_words(a, text), {name(m) for m, _ in a.choosing.fits(text)}) for text, right in asked + [(text, set()) for text in chat]]
    mine, talk = [f for f in found if f[1]], [f for f in found if not f[1]]
    for text, right, words, meaning in mine:
        if not (words | meaning) & right:
            print(f"  not offered: {text}  (found {', '.join(sorted(words | meaning)) or 'nothing'})")
    print(f"{title}: offered to the right feature by words {sum(bool(w & right) for _, right, w, _ in mine)}, by words and meaning "
          f"{sum(bool((w | m) & right) for _, right, w, m in mine)} of {len(mine)}. Conversation with a feature added: {sum(bool(m - w) for _, _, w, m in talk)} of {len(talk)}", flush=True)
    if model:
        calls(a, model, mine, talk)


def calls(a, model, mine, talk):
    """Only what the meaning changes: the rest is called as it is now."""
    gained, tried, lost, kept, wrong, before, added = 0, 0, 0, 0, 0, 0, 0
    for text, right, words, meaning in mine + talk:
        if not meaning - words:
            continue
        both = call(a, model, text, words | meaning)
        now = call(a, model, text, words) if words and (not right or words & right) else (None, None)
        if not right:
            added += 1
            before += now[0] is not None
            wrong += both[0] is not None
        elif words & right:
            kept += now[0] in right
            lost += now[0] in right and both[0] not in right
        else:
            tried += 1
            gained += both[0] in right
        mark = "chat" if not right else "ok" if both[0] in right else "WRONG"
        print(f"    {mark:5} {text}: now {now[1]}, with meaning {both[1]}", flush=True)
    print(f"  {model}: of {tried} requests that the words miss, {gained} get the right function. Of {kept} that are right now, {lost} go wrong.\n"
          f"  Of {added} remarks with a feature added, a function is called for {before} now and {wrong} with meaning.", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--call", metavar="MODEL", help="also let this model call the functions")
    model = p.parse_args().call
    a = build()
    score(a, "FIRST", FIRST, CHAT, model)
    score(a, "SECOND", SECOND, MORE_CHAT, model)
    score(a, "THIRD", THIRD, [], model)


if __name__ == "__main__":
    main()
