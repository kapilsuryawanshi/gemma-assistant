"""The conversation as a page: how it's kept up to date, when a talk is over, and going on with an earlier one."""
import json
import queue
import threading
import types

import pytest

import assistant
import talks
from document import Document, about_it, grouped, shorten, update
from ollama_client import Interrupted
from talks import EarlierTalks, Talks
from web import Web

PAGE = """# Trip to Portugal

## Dates

- **Leaving:** May 9.
- **Back:** May 16.

## Food

- **Meera:** no peanuts.
"""


# ---- the page

def test_only_the_lines_that_changed_are_different():
    doc = Document.parse(PAGE).edited("", [{"line": 1, "text": "**Leaving:** May 11."}],
                                      [{"section": "food", "text": "- **Kapil:** eats all."}, {"section": "Money", "text": "[4] **Budget:** 1800."}])
    assert doc.markdown() == PAGE.replace("May 9", "May 11").replace(
        "peanuts.\n", "peanuts.\n- **Kapil:** Eats all.\n\n## Money\n\n- **Budget:** 1800.\n")


def test_something_new_is_not_written_over_another_line():
    doc = Document("T", [("Trip", ["**Budget:** 1800 euros for both", "**Back:** May 16"])]).edited("", [
        {"line": 1, "text": "**Remaining Budget:** 790 for food and trains"}, {"line": 2, "text": "**Return Date:** May 18"}], [])
    assert doc.lines() == ["**Budget:** 1800 euros for both", "**Return Date:** May 18", "**Remaining Budget:** 790 for food and trains"]


def test_a_new_line_with_only_another_date_takes_the_place_of_the_old_one():
    doc = Document("T", [("Trip", ["**Days:** Eight days, from May 9 to May 16.", "**Stick:** 16 GB costs 35 euros."])]).edited("", [], [
        {"section": "Dates", "text": "**Days:** Eight days, from May 11 to May 18."}, {"section": "Trip", "text": "**Stick:** 32 GB costs 60 euros."}])
    assert doc.lines() == ["**Days:** Eight days, from May 11 to May 18.", "**Stick:**", "  16 GB costs 35 euros.", "  32 GB costs 60 euros."]


def test_nonsense_changes_nothing():
    doc = Document.parse(PAGE)
    assert doc.edited(None, [{"line": 9, "text": "x"}, {"line": 1, "text": ""}, {}],
                      [{"section": "Food", "text": "**Meera:** no peanuts"}, {"text": ""}, {}]).markdown() == PAGE


def test_a_page_you_changed_yourself_can_be_read():
    doc = Document.parse("loose line\n# Title\n_Started then._\n### Part\n* one\ntwo\n")
    assert doc.title == "Title" and doc.sections == [("", ["\u00b6 loose line"]), ("Part", ["one", "\u00b6 two"])]


def test_the_conversation_itself_is_not_copied():
    doc = update(lambda *_: {"title": "T", "new": [{"section": "S", "text": "**Kapil:** And please? **Jarvis:** Por favor."},
                                                   {"section": "S", "text": "**Kapil:** And good morning?"},
                                                   {"section": "S", "text": "**Please:** por favor"}]}, Document(), [], "Kapil", "Jarvis")
    assert doc.lines() == ["**Please:** Por favor"]


def test_a_page_that_is_too_long_gets_its_longest_section_shortened():
    doc = Document("T", [("Long", ["x" * 100, "y" * 100, "z" * 100]), ("Short", ["keep"])])
    assert shorten(None, doc, 1000) is doc
    assert shorten(lambda *_: {"lines": ["- xyz"]}, doc, 200).sections == [("Long", ["xyz"]), ("Short", ["keep"])]
    assert shorten(lambda *_: {"lines": ["w" * 400]}, doc, 200) is doc and shorten(lambda *_: {}, doc, 200) is doc


def test_shortening_keeps_the_lines_with_names_and_numbers_that_would_get_lost():
    doc = Document("T", [("S", ["**Code:** it is QX7R2P", "**Plants:** ask Daniel", "**Seats:** by the window " + "x" * 200, "**Cost:** about 1,800 euros"])])
    assert shorten(lambda *_: {"lines": ["**Cost:** 1,800"]}, doc, 100).lines() == ["**Cost:** 1,800", "**Code:** it is QX7R2P", "**Plants:** ask Daniel"]


def test_too_many_headings_are_grouped_without_touching_a_line():
    doc = Document("T", [(f"H{i}", [f"line {i}"]) for i in range(1, 9)])
    new = grouped(lambda *_: {"sections": [{"heading": "Trip", "lines": [3, 1, 99, 1]}, {"heading": "PC", "lines": [1, 2, 4, 5, 6]}, {"heading": "", "lines": [8]}]}, doc)
    assert new.sections == [("Trip", ["line 1", "line 3"]), ("PC", ["line 2", "line 4", "line 5", "line 6"]), ("H7", ["line 7"]), ("H8", ["line 8"])]
    again = grouped(lambda *_: {"sections": [{"heading": "h1", "lines": [2, 3, 4, 5, 6, 7, 8]}]}, doc)
    assert [h for h, _ in again.sections] == ["h1"] and again.lines()[-1] == "line 1"
    assert grouped(lambda *_: {}, doc) is doc and grouped(None, Document("T", doc.sections[:6])).sections == doc.sections[:6]


def test_a_label_is_always_bold():
    assert Document().edited("", [], [{"section": "S", "text": "Demo scope: two suppliers"}, {"section": "S", "text": "At 9:30 it starts"}]).lines() == [
        "**Demo scope:** Two suppliers", "At 9:30 it starts"]


def test_the_same_sentence_under_another_label_is_not_added_but_a_date_is():
    doc = Document("T", [("S", ["**Food:** Essencia is a good place in Porto.", "**Back:** May 9"])]).edited(
        "", [], [{"section": "S", "text": "**Porto:** Essencia is a good place in Porto"}, {"section": "S", "text": "**Leaving:** May 9"}])
    assert len(doc.lines()) == 3


# ---- a talk

@pytest.fixture
def convo(home, monkeypatch):
    home.user_name = lambda: "Kapil"
    now = [1_800_000_000.0]
    monkeypatch.setattr(talks, "time", types.SimpleNamespace(time=lambda: now[0]))
    prompts, answers = [], []

    def model(_model, prompt, schema, _cancel=None):
        if list(schema["properties"]) == ["about"]:
            return {}  # (see test_written.py)
        prompts.append(prompt)
        if "entries" in schema["properties"]:
            return {"entries": []}
        answer = answers.pop(0) if answers else {"title": "Trip", "new": [{"section": "Notes", "text": f"fact {len(prompts)}"}]}
        if isinstance(answer, BaseException):
            raise answer
        return answer
    monkeypatch.setattr(talks, "ollama_json", model)
    monkeypatch.setattr(talks, "context_room", lambda _model: None)
    monkeypatch.setattr("conversation.ollama_json", model)

    def make():
        c = Talks(home, "m", types.SimpleNamespace(note=lambda *_: None), "Jarvis")
        c.now, c.prompts, c.answers = now, prompts, answers
        return c
    make().make = make
    c = make()
    c.make = make
    return c


def say(c, *words, **how):
    for w in words:
        c.add(w, f"re {w}", **how)


def work(c, most=20):
    for _ in range(most):
        if not c.needs_compaction():
            return
        c.compact()
    pytest.fail("it never finishes")


def test_the_last_messages_stay_and_older_ones_are_only_on_the_page(convo):
    say(convo, "a")
    assert not convo.needs_compaction()  # one exchange waits for more, or for a minute of quiet
    say(convo, "b", "c", "d", "e")
    assert len(convo.messages()) == 10 and not convo.so_far()
    work(convo)
    assert [m["content"] for m in convo.messages()] == ["c", "re c", "d", "re d", "e", "re e"]
    assert "fact 1" in convo.so_far() and convo.home.page_path.read_text(encoding="utf-8").startswith("# Trip\n\n_Started ")
    first = convo.messages()[0]
    say(convo, "f")
    assert convo.messages()[0] == first  # nothing moves until the page changes, so Ollama can reuse it


def test_the_page_is_shorter_in_a_small_context_window(convo, monkeypatch):
    long = [{"section": "S", "text": f"it's about {letter * 400}"} for letter in "abcdefghijkl"]
    monkeypatch.setattr(talks, "context_room", lambda _model: 4096)
    convo.answers += [{"title": "T", "new": long}, {"lines": ["short"]}]
    say(convo, "a", "b")
    work(convo)
    assert convo.talk.doc.lines() == ["short"]


def test_a_minute_of_quiet_is_enough_for_one_exchange(convo):
    say(convo, "a")
    convo.now[0] += 61
    work(convo)
    assert len(convo.prompts) == 1 and convo.so_far()


def test_what_leaves_the_messages_goes_in_the_journal_and_until_then_can_be_asked_about(convo):
    say(convo, *"abcdef")
    day = convo.turns[0]["date"]
    work(convo)
    journaled = [p for p in convo.prompts if "daily journal" in p]
    assert len(journaled) == 1 and "Kapil: a" in journaled[0] and "Kapil: d" not in journaled[0]
    assert [t["content"] for t in convo.not_journaled(day)][::2] == ["d", "e", "f"]


def test_a_talk_ends_after_ten_quiet_minutes(convo):
    say(convo, "a", "b")
    work(convo)
    say(convo, "c")
    convo.now[0] += 599
    assert not convo.rest()
    convo.now[0] += 2
    assert convo.rest() and not convo.rest()
    assert convo.messages() == [] and not convo.so_far() and not convo.home.page_path.exists()
    page, = convo.home.pages.iterdir()  # there at once, and what it was behind with is added later
    assert page.name.endswith(" Trip.md") and "fact 2" not in page.read_text(encoding="utf-8")
    work(convo)
    assert "fact 2" in page.read_text(encoding="utf-8") and not convo.closing
    assert any("daily journal" in p and "Kapil: c" in p for p in convo.prompts)


def test_two_talks_with_the_same_title_are_two_files(convo):
    for word in "ab":
        say(convo, word)
        convo.rest(now=True)
        work(convo)
    assert len(list(convo.home.pages.iterdir())) == 2


def test_small_talk_leaves_no_file(convo):
    convo.answers += [{"title": "Greeting", "new": []}]
    say(convo, "hello")
    convo.rest(now=True)
    work(convo)
    assert not list(convo.home.pages.iterdir())


def test_nothing_is_lost_when_it_is_started_again(convo):
    say(convo, "a", "b")
    work(convo)
    say(convo, "c")
    again = convo.make()
    assert again.messages() == convo.messages() and again.so_far() == convo.so_far()
    convo.rest(now=True)
    again = convo.make()
    assert len(again.closing) == 1 and not again.messages()
    work(again)
    assert not again.closing


def test_a_conversation_from_before_there_were_pages(convo):
    old = [{"role": "user", "content": "old", "time": "Mon 10:00", "date": "2026-12-21"}, {"role": "assistant", "content": "x"}]
    convo.home.conversation_path.write_text(json.dumps({"summary": "All of it.", "turns": old}), encoding="utf-8")
    c = convo.make()
    assert c.messages()[0]["content"] == "old" and c.rest()  # it's over, but still gets its journal
    assert json.loads(convo.home.conversation_path.read_text(encoding="utf-8"))["summary"] == "All of it."


def test_an_interruption_changes_nothing(convo):
    say(convo, "a", "b")
    convo.answers.append(Interrupted())
    with pytest.raises(Interrupted):
        convo.compact()
    assert len(convo.waiting()) == 4 and convo.needs_compaction()


def test_a_failure_is_tried_again_later_but_not_forever(convo):
    say(convo, "a", "b")
    work(convo)
    say(convo, "c")
    convo.rest(now=True)
    convo.answers += [ValueError("not JSON")] * 3
    for _ in range(2):
        convo.compact()
        assert not convo.needs_compaction() and convo.closing
        convo.now[0] += 61
    convo.compact()
    assert not convo.closing and len(list(convo.home.pages.iterdir())) == 1


def test_what_it_brings_up_itself_does_not_go_on_the_page_without_an_answer(convo):
    for _ in range(6):
        convo.add("(Jarvis spoke up on its own: checkin)", "How's the greenhouse?")
    convo.now[0] += 61
    assert not convo.needs_compaction()
    say(convo, "Fine, the tomatoes are in.")
    convo.now[0] += 61
    work(convo)
    page = [p for p in convo.prompts if "daily journal" not in p]
    assert len(page) == 1 and "tomatoes" in page[0] and "spoke up" not in page[0]


def test_what_is_forgotten_goes_and_an_update_does_not_bring_it_back(convo, monkeypatch):
    convo.answers.append({"title": "T", "new": [{"section": "S", "text": "the dentist"}, {"section": "S", "text": "the trip"}]})
    say(convo, "dentist", "trip")
    work(convo)
    say(convo, "dentist again", "hotel")
    first = [True]

    def model(_model, prompt, _schema, _cancel=None):
        if first.pop() if first else False:
            convo.forget(lambda text: "dentist" in text)
        return {"title": "T", "new": [{"section": "S", "text": "the dentist"}] if "dentist" in prompt else []}
    monkeypatch.setattr(talks, "ollama_json", model)
    work(convo)
    assert "dentist" not in convo.so_far() + str(convo.messages()) and "trip" in convo.so_far()


# ---- going on with an earlier one

@pytest.fixture
def two(convo):
    """A talk about a trip that's put away, and one about a laptop going on."""
    convo.answers += [{"title": "Trip to Portugal", "new": [{"section": "Dates", "text": "May 11"}]},
                      {"title": "Slow laptop", "new": [{"section": "Memory", "text": "32 GB"}]}]
    say(convo, "a", "b")
    convo.rest(now=True)
    work(convo)
    say(convo, "c", "d")
    work(convo)
    return convo


def test_going_on_with_an_earlier_talk(two):
    tool = EarlierTalks(two, lambda: True)
    assert tool.about("Let's continue about the trip") and not tool.about("What's the capital of Peru?")
    assert "1. Trip to Portugal (from " in tool.context() and "is about: Slow laptop" in tool.context()
    assert tool.tools[0].handler(number=1).startswith("Okay, back to Trip to Portugal")
    assert "May 11" in two.so_far() and len(two.closing) == 1  # the laptop is put away
    say(two, "e", "f")
    work(two)
    two.rest(now=True)
    work(two)
    assert len(list(two.home.pages.iterdir())) == 2  # the same file, not a third one


def test_going_on_right_away_brings_back_the_messages_too(convo):
    say(convo, "a", "b")
    work(convo)
    convo.rest(now=True)
    EarlierTalks(convo, None).context()
    convo.go_on_with(1)
    assert len(convo.messages()) == 4 and not convo.closing


def test_an_earlier_talk_about_the_same_does_not_replace_this_one(two):
    EarlierTalks(two, None).context()
    two.talk.doc.title = "Trip to Portugal"
    assert two.go_on_with(1) is None and "32 GB" in two.so_far()


@pytest.mark.parametrize("number", [0, -1, 7, "trip", None])
def test_a_number_that_is_not_in_the_list_does_nothing(two, number):
    EarlierTalks(two, None).context()
    assert two.go_on_with(number) is None and "32 GB" in two.so_far()


@pytest.mark.parametrize("text, yes", [("Show me the conversation document", True), ("open the conversation page", True),
                                       ("Open the chat", False), ("Show me the document about taxes", False)])
def test_asking_for_the_page(two, text, yes):
    assert bool(EarlierTalks(two, lambda: True).command(text)) is yes


# ---- in the assistant

@pytest.fixture
def app(convo):
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.convo, a.ask_history, a.goals, a.web = convo.home, "Jarvis", convo, [], None, None
    a.args = types.SimpleNamespace(model="m")
    a.memory = types.SimpleNamespace(core_block=lambda: "core", care=types.SimpleNamespace(
        not_closed=lambda texts: [t for t in texts if "flu" not in t]))
    a.presence = types.SimpleNamespace(note=lambda *_: None, face=None)
    convo.on_change, convo.on_over = a._page_changed, a._talk_over
    return a


def bar_says(a, question, attached=False):
    a._bar_messages({"role": "user", "content": f"[note]\n\n{question}"}, {"role": "assistant", "content": f"re {question}"}, attached)


def test_the_page_comes_last_and_leaves_out_what_you_closed(app):
    assert "This conversation so far" not in app.system_prompt()
    app.convo.answers.append({"title": "T", "new": [{"section": "S", "text": "the flu"}, {"section": "S", "text": "the trip"}]})
    say(app.convo, "a", "b")
    work(app.convo)
    for prompt in (app.system_prompt(), app.text_system_prompt()):
        assert prompt.endswith("## S\n\n- the trip\n") and "the flu" not in prompt


def test_the_quick_bar_shares_the_page_but_not_the_messages(app):
    for i, word in enumerate("abcdef"):
        bar_says(app, word, attached=i == 0)
    assert len(app._bar_history("")) == 12 and app.convo.messages() == []
    work(app.convo)
    assert "User: a\n" in app.convo.prompts[0] and "[note]" not in app.convo.prompts[0]
    sent = app._bar_history("")
    # what was attached, and the last three exchanges
    assert [m["content"][-1] for m in sent[::2]] == ["a", "d", "e", "f"] and set(sent[0]) == {"role", "content"}
    assert app.convo.turns == []  # the bar has its own journal
    app.convo.rest(now=True)
    assert len(app._bar_history("")) == 12  # its page is gone, so all of it goes along again


def test_new_in_the_quick_bar_ends_the_talk(app):
    say(app.convo, "a")
    app.on_bar_new()
    assert app.convo.messages() == [] and len(app.convo.closing) == 1


def test_words_can_be_added_while_the_page_is_being_written(app, monkeypatch):
    say(app.convo, "a", "b")

    def slow(*_):
        t = threading.Thread(target=say, args=(app.convo, "c"))
        t.start()
        t.join(2)
        assert not t.is_alive()  # the lock isn't held during a model call
        return {"title": "T", "new": [{"section": "S", "text": "x"}]}
    monkeypatch.setattr(talks, "ollama_json", slow)
    app.convo.compact()
    assert [t["content"] for t in app.convo.waiting()] == ["c", "re c"]


# ---- together with searching the web by itself (see web.py)

@pytest.fixture
def online(app):
    """After a talk about the trip that's only on the page by now, and one last exchange about trams."""
    app.web, app.searched, app.picked_from = Web(note=lambda *_: None), [], []
    app.web.search_for = lambda text, history=(): app.searched.append((text, [m["content"] for m in history])) or "found"
    app.toolbox = types.SimpleNamespace(modules=[app.web], use_tools=lambda text, only=None, **_: app.picked_from.append(only))
    app._for_the_web, app.ask_cancel = (lambda req: True), threading.Event()
    app.convo.answers.append({"title": "Trip", "new": [{"section": "Trip", "text": t} for t in (
        "**Meera:** can't have peanuts", "**Flights:** cost 640 euros, to Lisbon", "**Tomas:** away until June 3")]})
    say(app.convo, "a", "b", "c")
    work(app.convo)
    say(app.convo, "the trams in Porto")
    return app


@pytest.mark.parametrize("text, here", [
    ("What food can't Meera have?", True), ("When is Tomas away?", True), ("How much did the flights cost?", True),
    ("How much do flights to Lisbon cost now?", False), ("What's the weather in Lisbon today?", False),
    ("Who is the president of France?", False), ("Search the web for flights to Lisbon", False)])
def test_what_is_on_the_page_is_not_searched_for(online, text, here):
    assert online._from_this_talk(text) == here
    online._pick_tool(text)
    assert online.picked_from == [[] if here else None]
    if here:
        assert not online.searched and online._web_in_bar({"instruction": text}) is None and len(online.picked_from) == 1


def test_go_search_the_web_is_about_what_you_were_just_talking_about(online):
    recent = online.convo.just_now()
    assert online.web.must("Go search the web", recent) and "the trams in Porto" in [m["content"] for m in recent]
    online.convo.now[0] += 11 * 60  # the talk is over
    online.convo.rest()
    assert online.convo.just_now() == [] and not online._from_this_talk("When is Tomas away?")


def test_a_question_about_a_search_result_goes_to_the_web(online):
    online.web.used = assistant.datetime.now()
    assert not online._from_this_talk("What does the second one say about flights to Lisbon?")


def test_the_bar_counts_its_room_again_when_the_page_is_put_away(app):
    asked = []
    app.presence.face = types.SimpleNamespace(bar_open=types.SimpleNamespace(is_set=lambda: True),
                                              bar_check_room=lambda: asked.append(len(app._bar_history(""))))
    bar_says(app, "hello")
    app.ask_history[0]["old"] = True  # it's on the page
    assert app.convo.rest(now=True)
    assert asked[-1] == 2  # without the page, it goes along word for word again


# ---- talking on without a pause

@pytest.fixture
def busy(app):
    """In the middle of a turn, with three exchanges that aren't on the page yet."""
    app.busy, app.talking, app.wake_listening, app.suggesting, app.bg_cancel = (threading.Event() for _ in range(5))
    app.jobs, app.reading_out, app.read_due = queue.Queue(), False, False
    app.busy.set()
    say(app.convo, "a", "b", "c")
    return app


def test_the_page_catches_up_while_an_answer_is_read_out(busy):
    busy._catch_up()
    assert len(busy.convo.waiting()) == 6  # the model is still busy with the answer
    busy.speaker = types.SimpleNamespace(wait=busy._catch_up)
    busy._read_out()
    assert not busy.convo.waiting() and busy.convo.so_far() and busy.read_due and not busy.reading_out
    assert [m["content"] for m in busy.convo.messages()][::2] == ["a", "b", "c"]


def test_it_also_catches_up_right_after_an_answer(busy):
    busy.busy.clear()
    busy._catch_up()
    assert not busy.convo.waiting()


@pytest.mark.parametrize("what", ["talking", "wake_listening", "suggesting", "jobs"])
def test_you_go_first(busy, what):
    busy.reading_out = True
    busy.jobs.put(("ask", {})) if what == "jobs" else getattr(busy, what).set()
    busy._catch_up()
    assert len(busy.convo.waiting()) == 6


def test_two_exchanges_wait_for_a_quiet_moment(busy):
    busy.convo.talk.turns = busy.convo.talk.turns[:4]
    busy.reading_out = True
    busy._catch_up()
    assert len(busy.convo.waiting()) == 4 and busy.convo.needs_compaction()


def test_talking_stops_it_and_it_is_done_later(busy):
    busy.reading_out = True
    busy.convo.answers.append(Interrupted())
    busy._catch_up()
    assert len(busy.convo.waiting()) == 6 and not busy.convo.so_far()
    busy._catch_up()
    assert not busy.convo.waiting()


def test_a_long_talk_without_a_pause_leaves_nothing_out(busy):
    busy.speaker = types.SimpleNamespace(wait=busy._catch_up)
    for i in range(30):
        said = {t["content"] for t in busy.convo.turns if t["role"] == "user" and not t.get("noted")}
        assert said <= {m["content"] for m in busy.convo.messages()} and len(busy.convo.messages()) <= 12
        busy._read_out()
        say(busy.convo, f"n{i}")


# ---- what the page says, not who said it

@pytest.mark.parametrize("line, page", [
    ("**Hotels:** The AI suggested that about 100 euros a night is enough.", "**Hotels:** About 100 euros a night is enough."),
    ("**Memory:** Jarvis recommended two sticks of 16 GB.", "**Memory:** Two sticks of 16 GB."),
    ("**Memory:** The user decided to get two 16 GB sticks.", "**Memory:** Get two 16 GB sticks."),
    ("**AI:** Use the error table.", "Use the error table."),
    ("**Kapil:** How do you say good morning?", ""),
    ("**Hotels:** The user asked about hotels.", ""),
    ("**Activity:** A question about who would water the plants was raised.", ""),
    ("**Roles:** Kapil does the architecture, Jarvis the notes.", "**Roles:** Kapil does the architecture, AI the notes."),
    ("**Wake word:** it's 'Hey Jarvis'.", "**Wake word:** it's 'Hey Jarvis'."),
    ("**Kapil:** needs a visa.", "**Kapil:** needs a visa."),
    ("**Budget:** 900 euros.", "**Budget:** 900 euros.")])
def test_a_line_says_what_is_so_and_not_who_said_it(line, page):
    assert about_it(line, "Kapil", "Jarvis") == page


def test_the_model_does_not_see_the_name_of_the_assistant(convo):
    say(convo, "a", "b")
    work(convo)
    assert "User: a\nAI: re a" in convo.prompts[0] and "Jarvis" not in convo.prompts[0]
