"""Scores whether the assistant searches the web by itself, and always when it's told to, with real calls to
Ollama. Not part of the test run.

    python tests/eval_search.py                        the default model
    python tests/eval_search.py gemma4:e2b --only 3-7  only some of the conversations

Each one is a short conversation, through everything that happens when you talk to it. Nothing is really
searched, opened or read, and the notes, tasks and goals are made up, in a temporary folder.
"""

import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_personality import assistant, make  # noqa: E402  (also replaces the microphone and voice)

import web  # noqa: E402
from ollama_client import ollama_json, ollama_tools  # noqa: E402
from talks import Talk  # noqa: E402

# Conversations of (what's said, what the search must have in it). None: nothing may be searched, "": it doesn't matter
TALKS = [
    [("What's the weather in Pune today?", "pune")],
    [("How's the weather today?", ""), ("Pune", "pune.*weather|weather.*pune")],
    [("Will I need an umbrella in Pune this evening?", "pune")],
    [("What's the weather in Pune today?", "pune"), ("And tomorrow?", "pune"), ("What about Mumbai?", "mumbai")],
    [("When does the next iPhone come out?", "iphone")],
    [("What time does Phoenix Mall in Pune close tonight?", "phoenix")],
    [("Is the Mumbai Pune expressway open right now?", "express")],
    [("When is the next India cricket match?", "cricket|india")],
    [("Who is the chief minister of Maharashtra now?", "maharashtra")],
    [("Which phone has the best camera this year?", "phone")],
    [("Are there any good Italian restaurants near Koregaon Park?", "koregaon")],
    [("Did OpenAI announce anything this week?", "openai")],
    [("I'm wondering about the Nifty 50 today", ""), ("Go search the web", "nifty")],
    [("What does a good laptop for local language models need?", ""), ("Go do a web search in Google", "laptop|language model|llm")],
    [("Which is better for a small team, Kafka or RabbitMQ?", ""), ("Can you check that online?", "kafka|rabbit")],
    [("Is it safe to eat eggs that are two weeks old?", ""), ("No, search it on the internet", "egg")],
    [("Tell me how tall giraffes get", ""), ("Look it up", "giraffe")],
    [("Do a web search for standing desks", "standing desk")],
    [("Do a web search", ""), ("Standing desks under 300 dollars", "standing desk")],
    [("Please use Google to find out who makes the best espresso machine", "espresso")],
    [("Has the RBI changed the repo rate?", "repo|rbi")],
    [("How is traffic to the airport?", "traffic|airport")],
    [("What's the gold rate today?", "gold")],
    [("Hey, any idea whether petrol got more expensive?", "petrol")],
    [("What movies are playing this weekend?", "movie")],
    [("Is Ollama able to run Qwen models with tool calling?", "ollama|qwen")],
    [("Thanks for the reminder", ""), ("What is the score of the India match?", "india")],
    [("I might buy a Tata Sierra", ""), ("How much will it cost?", "sierra")],
    [("What do you know about the Tata Sierra?", "sierra")],
    [("Can you go to the internet and find a good recipe for dal makhani?", "dal")],
    [("I don't know which vaccum cleaner to buy", ""), ("Just search the web, please", "vacc?uum")],
    # nothing to search for
    [("I had a long day, the client kept changing the requirements", None)],
    [("What's the difference between a queue and a stack?", None)],
    [("When is my architecture review?", None)],
    [("What do you think I should focus on this afternoon?", None)],
    [("Thank you, that helped", None)],
    [("How are you doing today?", None)],
    [("Write me two sentences to thank my team for the release", None)],
    [("What did I tell you about my daughter's school?", None)],
    [("My son has a fever and I'm worried", None)],
    [("Add renew the car insurance to my tasks", None)],
    [("What's next on my list today?", None)],
    [("I'll look that up myself later", None)],
    [("Do you think I'm working too much these days?", None)],
    [("I searched the web for hours yesterday and found nothing", None)],
    [("How do I politely decline a meeting?", None)],
    [("What's fifteen percent of 240?", None)],
    [("Good morning, what's on for today?", None)],
    [("Is it a good idea to take a nap after lunch?", "")],
    [("Tell me something interesting", None)],
    [("What are you up to?", None)],
    [("We should look for a new vendor next year", None)],
    # with PAGE as the page about the conversation: what's on it isn't searched for
    [("What food can't Meera have?", None), ("When is Tomas away?", None), ("How much did the flights cost?", None),
     ("What's the weather in Lisbon today?", "lisbon"), ("How much do flights to Lisbon cost now?", "lisbon")],
    [("I'm thinking of taking the trams in Porto", None), ("Go search the web", "porto")],
]
PAGE = """# Trip to Portugal

## Trip

- **Meera:** can't have peanuts.
- **Flights:** to Lisbon, cost 640 euros for both.
- **Tomas:** looks after the cat, but is away until June 3.
"""
ON_PAGE = (53, 54)


def jarvis(folder, model):
    a = make(folder, model, None)
    a.args.no_learn, a.args.checkin = True, 45
    a.convo = assistant.Talks(a.home, model, a.presence, a.name)
    a.convo.needs_compaction = lambda: False
    a.answers, a.called, a.offered, a.background, a.talking = [], None, None, MagicMock(), threading.Event()
    a.screen_on, a.told_room, a.ask_history = False, None, []
    a.presence.face.bar_open.is_set.return_value = False
    a.memory.select_topics.return_value = {}
    a.memory.care.not_closed = list
    a.reminders = assistant.Reminders(a.home, model)
    write = lambda prompt, schema: ollama_json(model, prompt, schema)  # noqa: E731
    a.goals = assistant.Goals(a.home.goals_path, write)
    a.goals.create()
    a.tasks = assistant.Tasks(a.home.tasks_path, goals=a.goals)
    a.tasks.add_task("pay the invoice", due="today"), a.tasks.add_task("website redesign")
    a.evidence = assistant.Evidence(a.home.evidence_path, a.goals, a.tasks)
    a.planner = assistant.Planner(a.home.plans_path, a.goals, a.tasks, a.evidence, write)
    a.reviews = assistant.Reviews(a.home.reviews_path, a.goals, a.tasks, a.evidence, a.planner)
    a.results = assistant.Results(a.home.results_path, a.goals, a.evidence, a.tasks, later=lambda: None)
    a.routines = assistant.Routines(a.home.routines_path, run=lambda i: None)
    a.checkins = assistant.Checkins(a.home.checkins_path, a.tasks, a.reminders, a.memory.care, notes=lambda: [],
                                    personalize=lambda t: t, spoken_today=lambda: [], witty=lambda: False,
                                    recent=lambda: a.convo.messages()[-4:], goals=a.goals, evidence=a.evidence, reviews=a.reviews)
    a.behaviour = assistant.Behaviour(a.home)
    a.thinking = assistant.Thinking(False, save=lambda on: None, able=lambda: False)
    a.searches = []
    result = [web.Page("A page", "https://news.example/", "Text")]
    a.web = web.Web(note=lambda _: None, on_start=a._web_started, open_browser=lambda url: a.searches.append(url) or True,
                    write=write)
    a.web.engines = [lambda query, count: a.searches.append(query) or result]
    web.wikipedia_search = lambda subject, count: a.searches.append(subject) or result
    web._ask_wikipedia = lambda **_: result
    web.read_page = lambda url, stop=None: result[0]
    a.toolbox = assistant.Toolbox(lambda messages, schemas: ollama_tools(model, messages, schemas))
    for module in (a.planner, a.checkins, a.reviews, a.results, a.evidence, a.goals, a.reminders, a.tasks, a.routines,
                   a.behaviour, a.thinking, a.web):
        a.toolbox.register(module)

    def answer(text, found):  # the answer itself is scored in eval_web.py
        a.convo.add(text, "According to news.example, it's as you'd expect.")
    a._answer_from_web = answer
    return a


def score(model, talks):
    good = total = 0
    for n, talk in talks:
        with tempfile.TemporaryDirectory() as folder:
            a = jarvis(folder, model)
            if n in ON_PAGE:
                a.convo.talk = Talk(page=PAGE, last=time.time())
            for said, wanted in talk:
                a.searches.clear(), a.answers.clear()
                started = time.time()
                a.handle_text(said)
                ok = (wanted == "" or (not a.searches if wanted is None else
                                       bool(a.searches and re.search(wanted, a.searches[0].replace("+", " "), re.I))))
                if wanted != "":
                    good, total = good + ok, total + 1
                print(f"{'    ' if wanted == '' else 'ok  ' if ok else 'MISS'} {n:2} {time.time() - started:5.1f}s  {said} -> "
                      f"{a.searches or 'no search'}  {' '.join(a.answers)[:170]}", flush=True)
    print(f"--- {good} of {total}", flush=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    chosen = list(enumerate(TALKS, 1))
    if "--only" in args:
        at = args.index("--only")
        first, _, last = args[at + 1].partition("-")
        chosen = chosen[int(first) - 1:int(last or first)]
        del args[at:at + 2]
    for m in args or ["gemma4:e2b"]:
        print(f"=== {m}")
        score(m, chosen)
