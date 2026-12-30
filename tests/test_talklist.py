"""The list of conversations in the quick bar, in a real (but unseen) window. Skipped where there's no screen."""
import json
from datetime import datetime

import pytest

tk = pytest.importorskip("tkinter")
import quickbar  # noqa: E402
from fakes import conversation  # noqa: E402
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
    return conversation(bar.out)


def labels(menu):
    return [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)]


def under(menu, label):
    return menu.nametowidget(menu.entrycget(labels(menu).index(label), "menu"))


def order(bar):
    """The names in the list from top to bottom, with the headings."""
    out = []
    for w in bar.side.inside.pack_slaves():
        out.append(w.title.cget("text") if hasattr(w, "title") and not callable(w.title) else w.cget("text"))
    return out


FILED = [("a", "Appraisal", 1000.0, "", False, ""), ("b", "Trip", 900.0, "", False, "Home"), ("c", "Check-ins", 800.0, "checkins", False, ""),
         ("d", "Budget", 700.0, "", True, ""), ("e", "Garden", 600.0, "", False, "Home"), ("f", "Kafka", 500.0, "", False, "Courses")]


def file(bar, current="a"):
    bar.conversations({"list": FILED, "current": current, "name": "x", "page": None, "movable": False}, [])
    bar.root.update()


def test_it_shows_what_was_said_in_the_conversation_you_pick(bar):
    assert text(bar) == "> How do I start?\nWith the goals.\n\nHow is it going?"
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
    into = under(side.options("a"), "Merge into")
    assert into.entrycget(0, "label") == "Trip to Portugal" and into.index("end") == 0
    assert labels(side.options("c")) == ["Pin", "Rename", "Move to folder", "Delete"]  # the check-ins can't be merged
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
    with open(bar.file.path, encoding="utf-8") as fh:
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


def test_pinned_ones_and_folders_come_first(bar):
    assert order(bar) == ["Appraisal", "Trip to Portugal", "Check-ins"]  # nothing to see of it until you use it
    file(bar)
    assert order(bar) == ["PINNED", "Budget", "FOLDERS", "Courses", "Kafka", "Home", "Trip", "Garden", "CONVERSATIONS", "Appraisal", "Check-ins"]


def test_a_folder_folds_and_stays_folded(bar):
    file(bar)
    bar.side.fold("Home")
    assert "Trip" not in order(bar) and "Home" in order(bar) and bar.make().closed == {"Home"}
    file(bar, "b")
    assert "Trip" in order(bar) and "Garden" not in order(bar)  # you see the one that's going on
    under(bar.side.options("a"), "Move to folder").invoke(1)
    assert bar.did == [("folder", "a", "Home")] and "Garden" in order(bar) and bar.make().closed == set()


def test_pinning_and_filing(bar):
    file(bar)
    bar.side.options("a").invoke(0)
    bar.side.options("d").invoke(0)
    assert bar.did == [("pin", "a", True), ("pin", "d", False)]
    assert labels(under(bar.side.options("b"), "Move to folder")) == ["Courses", "New folder\u2026", "No folder"]
    under(bar.side.options("b"), "Move to folder").invoke(2)
    under(bar.side.options("a"), "Move to folder").invoke(2)
    bar.root.update()
    bar.side.entry.insert(0, "Work")
    bar.side.entry.event_generate("<Return>")
    assert bar.did[2:] == [("folder", "b", ""), ("folder", "a", "Work")]


def test_the_menu_of_a_folder(bar):
    file(bar)
    bar.side.fold("Home")
    menu = bar.side.folder_options("Home")
    menu.invoke(0)
    menu.invoke(1)
    bar.root.update()
    bar.side.entry.delete(0, "end")
    bar.side.entry.insert(0, "House")
    bar.side.entry.event_generate("<Return>")
    menu.invoke(2)
    assert bar.did == [("new", None, "Home"), ("rename_folder", "Home", "House"), ("rename_folder", "Home", "")]


def test_filing_works_while_it_is_answering(bar):
    file(bar)
    bar.submit("Go on")
    bar.side.options("a").invoke(0)
    assert bar.did == [("pin", "a", True)]


def test_searching(bar):
    file(bar)
    asked, did = [], bar.did
    bar.on_talk = lambda *a: (asked.append(a[2]), [("f", "two courses by March"), ("b", "")])[1] if a[0] == "search" else did.append(a)
    bar._search()
    bar.root.update()
    side = bar.side
    side.search_box.insert(0, "march")
    side.search()
    assert asked == ["march"] and list(side.rows) == ["f", "b"]
    assert side.search_box.event_generate("<Escape>") is None and bar.shown and len(side.rows) == 6  # the first Esc only clears it
    side.search_box.insert(0, "march")
    side.search_box.event_generate("<Return>")
    assert did == [("select", "f", None)]
    file(bar, "f")
    assert side.query.get() == "" and len(side.rows) == 6
    bar.on_talk = lambda *a: []
    side.search_box.insert(0, "xyz")
    side.search()
    assert order(bar) == ["Nothing found"]
    bar.close()
    assert not side.query.get()


def test_it_scrolls_to_the_one_that_is_going_on(bar):
    many = [(str(i), f"Number {i}", 1000.0 - i, "", False, "") for i in range(60)]
    bar.conversations({"list": many, "current": "50", "name": "x", "page": None, "movable": False}, [])
    bar.root.update()
    y, canvas = bar.side.rows["50"].winfo_y(), bar.side.canvas
    assert canvas.canvasy(0) <= y < canvas.canvasy(0) + canvas.winfo_height()


def test_a_longer_list_scrolls_and_you_see_what_you_type(bar):
    bar.root.update()
    size = bar.win.winfo_reqheight()
    many = [(str(i), f"Number {i}", 1000.0 - i, "", False, "") for i in range(60)]
    bar.conversations({"list": many, "current": "0", "name": "x", "page": None, "movable": False}, [])
    bar.root.update()
    side = bar.side
    assert bar.win.winfo_reqheight() == size
    side._start("editing", "40", for_folder=True)
    bar.root.update()
    row, top = side.rows["40"], side.canvas.canvasy(0)
    assert top <= row.winfo_y() and row.winfo_y() + row.winfo_height() <= top + side.canvas.winfo_height()
