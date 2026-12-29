"""The list of conversations in the quick bar, in a real (but unseen) window. Skipped where there's no screen."""
import json
from datetime import datetime

import pytest

tk = pytest.importorskip("tkinter")
import quickbar  # noqa: E402
from talklist import cut, when  # noqa: E402

LIST = [("a", "Appraisal", 1000.0, ""), ("b", "Trip to Portugal", 900.0, ""), ("c", "Check-ins", 800.0, "checkins")]


@pytest.fixture
def bar(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs a screen")
    root.withdraw()
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)

    def make():
        b = quickbar.QuickBar(root, root, on_submit=lambda r: b.sent.append(r), on_talk=lambda *a: b.did.append(a), name="Jarvis",
                              settings_path=str(tmp_path / "quickbar.json"), on_mic=lambda *_: None)
        b.sent, b.did, b.make = [], [], make
        return b
    b = make()
    b.open()
    show(b, "a", [("How do I start?", "With the **goals**."), ("", "How is it going?")])
    yield b
    root.destroy()


def show(bar, id, log=None, movable=True):
    bar.conversations({"list": LIST, "current": id, "name": dict((t[0], t[1]) for t in LIST).get(id, "New conversation"), "page": None, "movable": movable}, log)
    bar.root.update()


def text(bar):
    return bar.out.get("1.0", "end-1c")


def test_it_shows_what_was_said_in_the_conversation_you_pick(bar):
    assert text(bar) == "YOU  How do I start?\nJARVIS\nWith the goals.\n\nJARVIS\nHow is it going?"
    assert bar.title.cget("text") == "Appraisal" and set(bar.side.rows) == {"a", "b", "c"}
    bar.side.pick("b")
    bar.side.pick("a")  # it's here already
    assert bar.did == [("select", "b", None)]
    show(bar, "b", [])
    assert text(bar) == "" and bar.title.cget("text") == "Trip to Portugal" and not bar.res.winfo_manager()


def test_the_log_stays_when_only_the_list_changes(bar):
    bar.input.insert("1.0", "And then?")
    bar.submit()
    show(bar, "a")
    bar.stream("Then you write.")
    bar.done()
    show(bar, "a", [("How do I start?", "With the **goals**."), ("And then?", "Then you write.")])
    bar.suggest(["And after that?"])
    show(bar, "a", [("And then?", "Then you write.")])  # opened again: it's all there, with the suggestions
    assert "How do I start?" in text(bar) and bar.next_box.winfo_children()


def test_you_cannot_leave_while_it_is_answering(bar):
    bar.submit("Go on")
    bar._new_pressed()
    bar.side.pick("b")
    bar._move_menu().invoke(0)
    assert not bar.did and "still answering" in bar.note.cget("text") and not bar.move_link.winfo_manager()


def test_moving_the_last_question(bar):
    assert bar.move_link.winfo_manager()
    menu = bar._move_menu()
    menu.invoke(0)
    menu.invoke(2)
    assert menu.entrycget(2, "label") == "Trip to Portugal" and menu.index("end") == 2  # not the check-ins
    assert bar.did == [("move", None, None), ("move", "b", None)]
    show(bar, "b", [], movable=False)
    assert not bar.move_link.winfo_manager()


def test_the_menu_of_a_conversation(bar):
    side = bar.side
    into = side.options("a").nametowidget(side.options("a").entrycget(1, "menu"))
    assert into.entrycget(0, "label") == "Trip to Portugal" and into.index("end") == 0
    assert side.options("c").index("end") == 1  # the check-ins can't be merged
    side._start("asking", "b")
    side._stop()
    assert not bar.did
    side._start("asking", "b")
    side._delete("b")
    assert bar.did == [("delete", "b", None)]


@pytest.mark.parametrize("key, did", [("<Return>", [("rename", "a", "My goals")]), ("<Escape>", [])])
def test_renaming_in_place(bar, key, did):
    bar.side._start("editing", "a")
    bar.root.update()
    bar.side.entry.delete(0, "end")
    bar.side.entry.insert(0, " My goals ")
    show(bar, "a")  # a page was updated meanwhile
    bar.side.entry.focus_force()
    bar.root.update()
    bar.side.entry.event_generate(key)
    assert bar.did == did and bar.side.editing is None and bar.shown


def test_the_list_can_be_hidden_and_stays_hidden(bar):
    wide = bar.win.winfo_reqwidth()
    bar.toggle_list()
    bar.root.update()
    assert bar.win.winfo_reqwidth() < wide and not bar.make().listed
    bar.sized, bar.cols = True, 60
    bar._save_size()
    with open(bar.settings_path, encoding="utf-8") as fh:
        assert json.load(fh) == {"cols": 60, "lines": 18, "list": False}
    bar.toggle_list()
    assert bar.make().listed and bar.make().cols == 60


def test_what_you_attached_goes_to_the_one_you_pick_unless_it_was_sent(bar):
    bar._add_text("a long text", "Outlook")
    show(bar, "b", [])
    assert bar._texts() == [("a long text", "Outlook")]
    bar.submit("Summarize")
    bar.stream("Short.")
    bar.done()
    show(bar, "a", [])
    assert bar.texts == []


def test_talking_opens_it_and_a_mistake_closes_it_again(bar):
    bar.close()
    bar.open_for_voice()
    assert bar.shown and bar.dictating
    bar.listening(False)
    assert not bar.shown
    bar.open_for_voice()
    bar.spoken("What's next?")
    assert bar.shown and bar.sent[-1]["voice"] and bar.sent[-1]["instruction"] == "What's next?"
    bar.stream("This.")
    bar.done()
    bar.listening(True)
    bar.listening(False)
    assert bar.shown  # it was open already


def test_the_answer_to_a_command_about_conversations(bar):
    bar.submit("New conversation")
    bar.said("Okay, this is a new conversation.")
    show(bar, None, [])
    assert bar.note.cget("text") == "Okay, this is a new conversation." and not bar.busy and text(bar) == ""


def test_the_day_and_long_names(bar):
    now = datetime(2026, 12, 29, 18, 0).timestamp()
    assert [when(now - s, now) for s in (3600, 86400, 400 * 86400)] == ["17:00", "Dec 28", "Nov 24, 2025"] and when(0) == ""
    font = bar.side.look
    assert cut("short", font, 500) == "short" and font.measure(cut("a very long name " * 9, font, 100)) <= 100


def test_an_older_one_with_only_a_page_says_so(bar, tmp_path):
    page = tmp_path / "Trip.md"
    page.write_text("# Trip\n", encoding="utf-8")
    state = {"list": LIST, "current": "b", "name": "Trip to Portugal", "page": str(page), "movable": False}
    bar.conversations(state, [])
    assert "click Document" in bar.note.cget("text") and bar.note.winfo_manager()
    bar.conversations({**state, "current": None, "name": "New conversation", "page": str(tmp_path / "none.md")}, [])
    assert not bar.note.winfo_manager()
