"""Each conversation as a page: how it's kept up to date, and choosing, moving and merging conversations."""
import json
import queue
import threading
import types

import pytest

import assistant
import talks
from commands import Done
from document import Document, about_it, grouped, shorten, update
from ollama_client import Interrupted
from talks import EarlierTalks, Talks, together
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
        answer = answers.pop(0) if answers else {"title": "Trip", "new": [{"section": "Notes", "text": f"fact {len(prompts)}"}]}
        if isinstance(answer, BaseException):
            raise answer
        return answer
    monkeypatch.setattr(talks, "ollama_json", model)
    monkeypatch.setattr(talks, "context_room", lambda _model: None)
    monkeypatch.setattr("talks.ollama_json", model)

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
    assert "fact 1" in convo.so_far() and convo.page_file().read_text(encoding="utf-8").startswith("# Trip\n\n_Started ")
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


def files(c):
    return sorted(p.name[11:] for p in c.home.pages.glob("*.md"))


def test_a_long_pause_does_not_end_a_conversation(convo):
    say(convo, "a", "b")
    work(convo)
    convo.now[0] += 3 * 86400
    work(convo)
    assert "fact 1" in convo.so_far() and len(convo.messages()) == 4
    say(convo, "c", "d")
    work(convo)
    assert len(convo.all) == 1 and files(convo) == ["Trip.md"]


def test_only_so_many_messages_are_kept(convo):
    for i in range(60):
        say(convo, f"n{i}")
        work(convo)
    assert talks.SHOWN <= len(convo.turns) <= talks.SHOWN + 10 and len(convo.exchanges()) >= talks.SHOWN / 2


def test_two_talks_with_the_same_title_are_two_files(convo):
    for word in "ab":
        say(convo, word)
        convo.new()
        work(convo)
    assert files(convo) == ["Trip (2).md", "Trip.md"]


def test_small_talk_leaves_no_page(convo):
    convo.answers += [{"title": "Greeting", "new": []}]
    say(convo, "hello")
    convo.new()
    work(convo)
    assert not files(convo) and convo.all[0].name == "Greeting"


def test_nothing_is_lost_when_it_is_started_again(convo):
    say(convo, "a", "b")
    work(convo)
    say(convo, "c")
    again = convo.make()
    assert again.messages() == convo.messages() and again.so_far() == convo.so_far() and again.talk.id == convo.talk.id
    convo.new()
    again = convo.make()
    assert len(again.all) == 1 and not again.messages()
    work(again)
    assert not again.all[0].waiting() and "fact" in again.all[0].markdown()


def test_what_you_change_in_the_file_counts(convo):
    say(convo, "a", "b")
    work(convo)
    convo.page_file().write_text("# My trip\n\n## Notes\n\n- mine\n", encoding="utf-8")
    again = convo.make()
    assert "- mine" in again.so_far() and again.talk.name == "My trip"


def test_the_files_from_before_become_conversations(convo):
    (convo.home.pages / "2026-12-28 Appraisal Plan.md").write_text(
        "# Appraisal Plan\n\n_Started December 28, 2026 at 09:30. Last updated December 28, 2026 at 10:05._\n\n## Goals\n\n- Two\n", encoding="utf-8")
    turn = {"time": "Mon 10:00", "date": "2026-12-28"}
    old = {"summary": "All of it.", "turns": [{"role": "user", "content": "q", "bar": True, **turn}, {"role": "assistant", "content": "x", "bar": True, **turn}],
           "page": PAGE, "file": None, "started": 1_798_000_000.0, "last": 1_798_000_100.0, "lists": [], "closing": []}
    convo.home.conversation_path.write_text(json.dumps(old), encoding="utf-8")
    convo.home.page_path.write_text(PAGE, encoding="utf-8")
    for c in (convo.make(), convo.make()):  # once, also when it's started again
        assert sorted(t.name for t in c.all) == ["Appraisal Plan", "Earlier conversations", "Trip to Portugal"]
        assert c.talk.name == "Trip to Portugal" and c.messages()[0]["content"] == "q"
        assert not c.home.page_path.exists() and len(files(c)) == 3
        plan = next(t for t in c.all if t.name == "Appraisal Plan")
        assert f"{assistant.datetime.fromtimestamp(plan.last):%H:%M}" == "10:05"


def test_a_conversation_from_before_there_were_pages(convo):
    old = [{"role": "user", "content": "old", "time": "Mon 10:00", "date": "2026-12-21"}, {"role": "assistant", "content": "x"}]
    convo.home.conversation_path.write_text(json.dumps({"summary": "All of it.", "turns": old}), encoding="utf-8")
    for c in (convo.make(), convo.make()):  # the summary there was is a page of its own, once
        assert c.messages()[0]["content"] == "old" and c.talk.name == "old"
        earlier, = [t for t in c.all if t.name == "Earlier conversations"]
        assert "- All of it." in earlier.doc.markdown() and c.listing()[-1] is earlier


def test_a_broken_file_does_not_stop_the_rest(convo):
    say(convo, "a", "b")
    work(convo)
    (convo.folder / "x.json").write_text("{", encoding="utf-8")
    assert len(convo.make().all) == 1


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
    convo.new()
    convo.answers += [ValueError("not JSON")] * 3
    for _ in range(3):
        convo.compact()
        assert not convo.needs_compaction()
        convo.now[0] += 61
    work(convo)
    assert convo.all[0].waiting() and len(files(convo)) == 1
    convo.select(convo.all[0].id)  # and when you go on with it, it's tried again
    convo.now[0] += 61
    work(convo)
    assert not convo.all[0].waiting()


def test_what_it_brings_up_itself_does_not_go_on_the_page_without_an_answer(convo):
    for _ in range(6):
        convo.add("(Jarvis spoke up on its own: checkin)", "How's the greenhouse?")
    convo.now[0] += 61
    assert not convo.needs_compaction()
    say(convo, "Fine, the tomatoes are in.")
    convo.now[0] += 61
    work(convo)
    page = [p for p in convo.prompts]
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
    """A conversation about a trip, and one about a laptop going on."""
    convo.answers += [{"title": "Trip to Portugal", "new": [{"section": "Dates", "text": "May 11"}]},
                      {"title": "Slow laptop", "new": [{"section": "Memory", "text": "32 GB"}]}]
    say(convo, "a", "b")
    work(convo)
    convo.new()
    convo.now[0] += 5
    say(convo, "c", "d")
    work(convo)
    return convo


def test_going_on_with_an_earlier_talk(two):
    tool = EarlierTalks(two, lambda: True)
    assert tool.about("Let's continue about the trip") and not tool.about("What's the capital of Peru?")
    assert "1. Trip to Portugal (from " in tool.context() and "is about: Slow laptop" in tool.context()
    assert tool.tools[0].handler(number=1).startswith("Okay, back to Trip to Portugal") and two.handled
    assert "May 11" in two.so_far() and [m["content"] for m in two.messages()][::2] == ["a", "b"]
    say(two, "e", "f")
    work(two)
    assert files(two) == ["Slow laptop.md", "Trip to Portugal.md"]  # the same file, not a third one


def test_an_earlier_talk_about_the_same_does_not_replace_this_one(two):
    EarlierTalks(two, None).context()
    two.talk.doc.title = "Trip to Portugal"
    assert two.go_on_with(1) is None and "32 GB" in two.so_far()


# ---- choosing, naming, deleting, merging and moving

def names(c):
    return [t.name for t in c.listing()]


def test_the_one_you_used_last_is_at_the_top(two):
    assert names(two) == ["Slow laptop", "Trip to Portugal"]
    two.now[0] += 5
    two.select(two.listing()[1].id)
    say(two, "e")
    assert names(two) == ["Trip to Portugal", "Slow laptop"]
    two.new()
    assert names(two)[0] == "New conversation" and two.talk.id is None
    two.new()  # it's empty still, so it stays
    assert len(two.listing()) == 3 and not two.select("nothing")


def test_renaming_also_renames_the_file_and_the_model_does_not_change_it_back(two):
    two.rename(two.talk.id, "  My  laptop ")
    assert files(two) == ["My laptop.md", "Trip to Portugal.md"]
    two.rename(two.talk.id, "My laptop!")
    assert files(two) == ["My laptop.md", "Trip to Portugal.md"]
    say(two, "e", "f")
    work(two)
    assert two.talk.name == "My laptop!" and two.page_file().read_text(encoding="utf-8").startswith("# My laptop!\n")
    assert two.make().talk.name == "My laptop!"


def test_deleting_keeps_the_files_for_a_while(two):
    gone = two.talk
    two.delete(gone.id)
    assert names(two) == ["New conversation", "Trip to Portugal"] and files(two) == ["Trip to Portugal.md"]
    assert {p.suffix for p in two.deleted.iterdir()} == {".md", ".json"}
    two.add("late", "answer", talk=gone)  # an answer that was still being written
    assert len(two.all) == 1 and names(two.make()) == ["New conversation", "Trip to Portugal"]
    two.now[0] += 400 * 86400
    two.make()
    assert not list(two.deleted.iterdir())


def test_merging_keeps_every_line_and_all_messages(two):
    trip, laptop = two.listing()[1], two.talk
    laptop.doc.sections.append(("Dates", ["May 11", "May 18"]))
    two.merge(laptop.id, trip.id)
    assert two.talk is trip and trip.doc.sections == [("Dates", ["May 11", "May 18"]), ("Memory", ["32 GB"])]
    assert [m["content"] for m in two.messages()][::2] == ["b", "c", "d"]
    assert files(two) == ["Trip to Portugal.md"] and names(two.make()) == ["Trip to Portugal"]
    assert trip.untidy
    work(two)
    assert not trip.untidy and not two.merge(trip.id, trip.id)


def test_pages_that_are_put_together_have_one_introduction():
    a = Document("A", [("", ["\u00b6 About a."]), ("Slides", ["**Slide 1:** x", "  deep"])], ["Slides"])
    b = Document("B", [("", ["\u00b6 About b."]), ("slides", ["**Slide 1:** x", "  deep", "**Slide 2:** y"]), ("More", ["z"])], ["More"])
    both = together(a, b)
    assert both.sections == [("", ["\u00b6 About a."]), ("Slides", ["**Slide 1:** x", "  deep", "**Slide 2:** y"]), ("More", ["z"])]
    assert both.title == "A" and both.lists == {"Slides", "More"} and len(a.sections) == 2
    assert together(Document(), b).title == "B" and together(Document(), b).intro() == "About b."


def test_a_question_that_is_not_on_the_page_yet_can_be_moved(two):
    say(two, "What about Lisbon?")
    laptop, before = two.talk, two.so_far()
    assert two.move_last()
    assert two.talk is not laptop and [m["content"] for m in two.messages()] == ["What about Lisbon?", "re What about Lisbon?"]
    assert len(laptop.turns) == 4 and laptop.doc.markdown() == before and two.talk.name == "What about Lisbon?"


def test_a_question_that_is_on_the_page_already_leaves_it_again(two):
    laptop, trip = two.talk, two.listing()[1]
    two.answers += [{"title": "Slow laptop and Lisbon", "new": [{"section": "Memory", "text": "a fan"}, {"section": "Lisbon", "text": "trams"}]}]
    say(two, "And the fan?", "What about Lisbon?")
    work(two)
    assert "trams" in two.so_far()
    two = two.make()  # (also after it was started again)
    laptop, trip = two.talk, two.listing()[1]
    assert two.move_last(trip.id) and two.talk is trip
    assert "trams" not in laptop.doc.markdown() and laptop.name == "Slow laptop" and "32 GB" in laptop.doc.markdown()
    assert [t["content"] for t in laptop.waiting()] == ["And the fan?", "re And the fan?"]  # that's done again
    assert [t["content"] for t in trip.waiting()] == ["What about Lisbon?", "re What about Lisbon?"]


def test_moving_the_only_question_leaves_no_empty_conversation(convo):
    assert not convo.move_last()
    say(convo, "a")
    convo.move_last()
    assert len(convo.all) == 1


# ---- commands, and what it says by itself

def test_a_command_is_not_on_the_page_but_goes_along_for_a_while(convo):
    say(convo, "a", "b")
    convo.add("Remind me at 5", "Okay.", aside=True)
    work(convo)
    assert not any("Remind me" in p for p in convo.prompts)
    assert convo.messages()[-1]["content"] == "Okay." and convo.last_exchange()[0]["content"] == "b"
    convo.new()
    convo.add("Remind me at 6", "Okay.", aside=True)
    assert convo.talk.name == "New conversation"


def test_what_it_says_by_itself_has_its_own_conversation(two):
    laptop = two.talk
    two.add_own("checkin", "How is the report going?")
    assert two.talk is laptop and "report" not in str(two.messages())
    assert not two.leave_checkins(0) and two.answer_checkins()
    assert two.talk.name == "Check-ins" and two.exchanges() == [("", "How is the report going?")]
    say(two, "It's done.")
    assert not two.leave_checkins(180)
    two.now[0] += 181
    assert two.leave_checkins(180) and two.talk is laptop
    two.select(two.checkins().id)  # you chose it, so it stays
    two.now[0] += 9999
    assert not two.leave_checkins(180)
    assert two.earlier() == [t for t in two.listing() if not t.kind]


def test_the_page_of_the_check_ins_has_the_question_with_your_answer(convo):
    convo.add_own("checkin", "How is the report going?")
    work(convo)
    convo.answer_checkins()
    say(convo, "It's done.")
    convo.now[0] += 61
    work(convo)
    page, = [p for p in convo.prompts]
    assert "How is the report going?" in page and "It's done." in page


def test_check_ins_without_an_answer_do_not_pile_up(convo):
    for i in range(50):
        convo.add_own("checkin", f"Question {i}?")
        convo.now[0] += 700
        work(convo)
    assert len(convo.checkins().turns) <= talks.SHOWN + 4 and not convo.prompts


@pytest.mark.parametrize("text, name", [
    ("New conversation", "New conversation"), ("Please start a new chat.", "New conversation"), ("Jarvis, start a new conversation about the garden", "Garden"),
    ("Open another conversation called Tax return, please", "Tax return"), ("Can you start a new thread?", "New conversation")])
def test_starting_a_new_one_by_voice(two, text, name):
    tool = EarlierTalks(two, None)
    assert tool.command(text).startswith("Okay") and two.talk.name == name and two.handled
    assert tool.command("What's a thread?") is None and not two.handled


@pytest.mark.parametrize("text", ["Write a new conversation between two pirates", "How do I start a new conversation with my boss?", "Move the meeting to Friday"])
def test_other_things_start_nothing(two, text):
    assert EarlierTalks(two, None).command(text) is None and two.talk.name == "Slow laptop"


def test_moving_and_renaming_by_voice(two):
    tool = EarlierTalks(two, None)
    tool.command("Rename this conversation to my new laptop")
    assert two.talk.name == "New laptop"
    tool.command("Move that to a new conversation")
    assert two.talk.name == "d" and len(two.all) == 3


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
    a.home, a.name, a.convo, a.goals, a.web = convo.home, "Jarvis", convo, None, None
    a.args = types.SimpleNamespace(model="m")
    a.memory = types.SimpleNamespace(core_block=lambda: "core", care=types.SimpleNamespace(
        not_closed=lambda texts: [t for t in texts if "flu" not in t]))
    a.presence = types.SimpleNamespace(note=lambda *_: None, face=None)
    convo.on_change, a.read_due = a._page_changed, False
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


def test_voice_and_the_quick_bar_share_one_conversation(app):
    app.args.no_learn = True
    for i, word in enumerate("abcdef"):
        bar_says(app, word, attached=i == 0)
    assert len(app._bar_history("")) == 12 == len(app.convo.messages())
    work(app.convo)
    assert "User: a\n" in app.convo.prompts[0] and "[note]" not in app.convo.prompts[0]
    # what was attached, and the last three exchanges
    assert [m["content"][-1] for m in app._bar_history("")[::2]] == ["a", "d", "e", "f"]


def test_only_the_newest_picture_goes_along_and_none_is_saved(app):
    for word in "ab":
        app._bar_messages({"role": "user", "content": word, "images": ["x"]}, {"role": "assistant", "content": "re"}, True)
    sent = app._bar_history("")
    assert "images" not in sent[0] and "picture was attached" in sent[0]["content"] and sent[2]["images"] == ["x"]
    assert "images" not in app.convo.messages()[2]
    again = app.convo.make()
    assert "picture was attached" in again.messages()[2]["content"] and "images" not in again.turns[2]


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
    app.presence.set = lambda *_: None
    app.ask_cancel, app.speaker = threading.Event(), types.SimpleNamespace(cancelled=threading.Event())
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
    assert online.commands.from_this_talk(text) == here
    online.commands.use_tools(text)
    assert online.picked_from == [[] if here else [online.web]]
    if here:
        assert not online.searched and online.commands.search(text, typed=True) is None and len(online.picked_from) == 1


def test_go_search_the_web_is_about_what_you_were_just_talking_about(online):
    recent = online.convo.just_now()
    assert online.web.must("Go search the web", recent) and "the trams in Porto" in [m["content"] for m in recent]
    online.convo.new()
    assert online.convo.just_now() == [] and not online.commands.from_this_talk("When is Tomas away?")


def test_a_question_about_a_search_result_goes_to_the_web(online):
    online.web.used = assistant.datetime.now()
    assert not online.commands.from_this_talk("What does the second one say about flights to Lisbon?")


# ---- what the quick bar shows

@pytest.fixture
def shown(app):
    """app.shown: what the quick bar was sent."""
    app.shown = []
    app.presence.face = types.SimpleNamespace(bar_open=threading.Event(), bubble_open=threading.Event(), bar_ready=threading.Event(), bar_capture_hidden=False, bar_check_room=lambda: None,
                                              bar_conversations=lambda state, log: app.shown.append((state, log)))
    app.convo.answers.append({"title": "Trip", "new": [{"section": "S", "text": "x"}]})
    say(app.convo, "a", "b")
    work(app.convo)
    app.suggest_lock, app.suggest_count, app.suggesting = threading.Lock(), 0, threading.Event()
    return app


def test_the_log_is_only_loaded_for_another_conversation(shown):
    trip = shown.convo.talk
    shown._show_talks()
    state, log = shown.shown[-1]
    assert state["name"] == "Trip" and state["movable"] and state["page"] == shown.convo.page_file()
    bar_says(shown, "c")
    assert shown.shown[-1][1] is None
    shown.on_bar_talk("new")
    assert shown.shown[-2][1] == [] or shown.shown[-1][1] == []
    shown.shown.clear()
    shown.on_bar_talk("select", trip.id)
    assert [q for q, _ in shown.shown[0][1]] == ["a", "b", "c"] and shown.shown[0][0]["current"] == trip.id
    shown.on_bar_talk("rename", trip.id, "Lisbon")
    assert shown.shown[-1][0]["name"] == "Lisbon" and shown.shown[-1][1] is None


def test_an_answer_stays_with_its_question_when_you_pick_another_conversation(shown):
    trip = shown.ask_talk = shown.convo.talk
    shown.on_bar_talk("new")
    shown._bar_messages({"role": "user", "content": "q"}, {"role": "assistant", "content": "late"}, talk=shown.ask_talk)
    assert trip.turns[-1]["content"] == "late" and not shown.convo.turns


def test_the_answer_to_a_check_in_goes_with_the_check_ins(shown):
    trip = shown.convo.talk
    shown._add_own("reminder", "Call Priya?")
    shown._choose_talk()
    assert shown.convo.talk is trip  # a reminder needs no answer
    shown._add_own("checkin", "How is the report going?")
    shown._choose_talk()
    assert shown.convo.talk.kind == "checkins" and shown.shown[-1][1] == [("", "Call Priya?"), ("", "How is the report going?")]
    shown.on_bar_talk("select", trip.id)  # no, I want to ask something else
    shown._choose_talk()
    assert shown.convo.talk is trip


def test_talking_opens_the_bar(shown):
    face, opened = shown.presence.face, []
    face.bar_open_for_voice = opened.append
    assert not shown._open_for_voice() and not opened  # there's no quick bar yet
    face.bar_ready.set()
    assert shown._open_for_voice() and opened == [False] and shown.voice_opens and not shown.convo.talk.kind
    shown.bubble_on = True
    assert shown._open_for_voice() and opened == [False, True] and shown.convo.talk.kind == "quick"


def test_the_screenshot_is_taken_before_the_bar_opens(shown):
    face, order, done = shown.presence.face, [], threading.Event()
    face.bar_ready.set()
    face.bar_open_for_voice = lambda _small: (order.append("open"), done.set())
    shown.screen_on = True
    shown._start_screen_grab = lambda: order.append("picture")
    shown._open_for_voice()
    assert done.wait(2) and order == ["picture", "open"]


def test_a_command_about_conversations_is_not_kept(shown):
    trip, n = shown.convo.talk, len(shown.convo.talk.turns)
    said, streamed = [], []
    face = shown.presence.face
    face.bar_said, face.bar_stream, face.bar_done = said.append, streamed.append, lambda _s: None
    shown._read = shown._checkin_gap = lambda *_: 0
    shown.presence.set = lambda *_: None
    shown.ask_talk = trip
    shown._done_in_bar({"instruction": "New conversation"}, Done(EarlierTalks(shown.convo, None).command("New conversation")))
    assert said == ["Okay, this is a new conversation."] and not streamed and shown.shown[-1][1] == []
    assert len(trip.turns) == n and not shown.convo.turns
    shown._done_in_bar({"instruction": "Remind me at 5"}, Done("Okay, at 5."))
    assert streamed == ["Okay, at 5."] and trip.turns[-1].get("aside")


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


@pytest.mark.parametrize("text, asks", [
    ("Let's get back to the tomatoes.", False), ("Let's continue about the trip.", True),
    ("Resume the previous conversation about my computer.", True), ("Back to the budget.", True)])
def test_what_is_only_on_this_page_does_not_go_to_another_conversation(two, text, asks):
    """asks: the model may pick one of the others."""
    two.new("Garden")
    two.talk.doc = Document("Garden", [("Tomatoes", ["**Budget:** 20 euros."])])
    next(t for t in two.all if t is not two.talk).doc = Document("Trip", [("Money", ["**Budget:** 900 euros."])])
    assert EarlierTalks(two, None).about(text) is asks


# ---- pins, folders and search

def test_pins_and_folders_are_kept(two):
    trip, laptop = (next(t for t in two.all if t.name == n) for n in ("Trip to Portugal", "Slow laptop"))
    assert two.pin(trip.id) and two.put_in(trip.id, " Home ") and two.put_in(laptop.id, "home") and not two.pin("nope")
    again = two.make()
    assert {(t.name, t.pinned, t.folder) for t in again.all} == {("Trip to Portugal", True, "Home"), ("Slow laptop", False, "Home")}
    assert again.rename_folder("Home", "House") and {t.folder for t in again.all} == {"House"}
    assert again.rename_folder("House", "") and not again.rename_folder("House", "") and {t.folder for t in two.make().all} == {""}
    assert len(two.make().all) == 2


def test_merging_keeps_the_pin_and_the_folder(two):
    trip, laptop = (next(t for t in two.all if t.name == n) for n in ("Trip to Portugal", "Slow laptop"))
    two.pin(trip.id)
    two.put_in(trip.id, "Home")
    two.merge(trip.id, laptop.id)
    assert two.talk is laptop and laptop.pinned and laptop.folder == "Home"


def test_a_new_one_in_a_folder(two):
    two.new(folder="Home")
    assert two.talk.folder == "Home" and not two.talk
    say(two, "e")
    assert two.make().talk.folder == "Home"
    two.new()
    assert two.talk.folder == ""


def test_searching_names_pages_and_messages(two):
    trip, laptop = (next(t for t in two.all if t.name == n) for n in ("Trip to Portugal", "Slow laptop"))
    say(two, "Is the caf\u00e9 near the station in Porto open?")
    two.checkins()
    two.add_own("checkin", "How is Porto?")
    assert two.search("portugal") == [(trip.id, "")]
    assert two.search("MAY 11") == [(trip.id, "May 11")]
    assert two.search("cafe porto") == [(laptop.id, "Is the caf\u00e9 near the station in Porto open?")]
    assert {id for id, _ in two.search("porto")} == {laptop.id, two.checkins().id}
    assert two.search("station")[0][1] == "\u2026near the station in Porto open?"
    assert two.search("  ") == [] and two.search("porto zebra") == []
    two.rename(laptop.id, "Portugal, later")
    trip.last += 99
    assert [id for id, _ in two.search("portugal")] == [trip.id, laptop.id]


def test_the_list_in_the_bar_can_search_and_file(shown):
    say(shown.convo, "Where is Porto?")
    id, picked = shown.convo.talk.id, shown.picked
    assert shown.on_bar_talk("search", None, "porto") == [(id, "Where is Porto?")]
    shown.on_bar_talk("pin", id, True)
    shown.on_bar_talk("folder", id, "Home")
    shown.on_bar_talk("rename_folder", "Home", "House")
    assert shown.convo.talk.pinned and shown.convo.talk.folder == "House" and shown.picked == picked  # you're still in the same one
    shown.on_bar_talk("new", None, "House")
    assert shown.convo.talk.folder == "House" and not shown.convo.talk
