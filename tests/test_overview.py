"""The overview in the quick bar, in a real (but unseen) window. Skipped where there's no screen."""

import pytest

tk = pytest.importorskip("tkinter")
import quickbar  # noqa: E402
from fakes import conversation  # noqa: E402
from tracked import Action, Item, Section  # noqa: E402

TASK = Item("Send it", "Northwind", "Friday", tick=Action("Done", lambda: "Done."), actions=(Action("Change\u2026", fill="Change \u201cSend it\u201d: "), Action("Remove", lambda: ("Removed: Send it", lambda: "It's back."))))
PAGES = {"overview": [Section("What I keep track of", [Item("Tasks", right="1 open", tab="tasks")])], "tasks": [Section("Today", [TASK]), Section("Finished", [Item("Old one", off=True)], folded=True)]}


@pytest.fixture
def bar(monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs a screen")
    root.withdraw()
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)

    def act(run):
        said = run()
        b.track_said(*(said if isinstance(said, tuple) else (said, None)))
    b = quickbar.QuickBar(root, root, on_submit=lambda r: b.sent.append(r["instruction"]), on_talk=lambda *a: b.did.append(a), name="Jarvis",
                          on_overview=lambda tab: b.looked.append(tab) or b.tracked(tab, b.pages.get(tab, [])), on_track=act)
    b.sent, b.did, b.looked, b.pages = [], [], [], dict(PAGES)
    b.open()
    talk(b, "a", [("Hi", "Hello.")])
    yield b
    root.destroy()


def talk(bar, id, log=None):
    bar.conversations({"list": [("a", "Appraisal", 1000.0, ""), ("b", "Trip", 900.0, "")], "current": id, "name": {"a": "Appraisal", "b": "Trip"}[id], "page": None, "movable": True}, log)
    bar.root.update()


def titles(bar):
    bar.root.update()
    return [r.item.title for r in bar.overview.rows]


def click(bar, widget):
    bar.root.update()
    widget.event_generate("<ButtonRelease-1>")
    bar.root.update()


def test_the_icon_opens_it_in_the_place_of_the_conversation_and_closes_it(bar):
    size = bar.win.winfo_reqwidth(), bar.win.winfo_reqheight()
    bar.toggle_overview()
    assert titles(bar) == ["Tasks"] and bar.title.cget("text") == "Overview" and (bar.win.winfo_reqwidth(), bar.win.winfo_reqheight()) == size
    bar.toggle_overview()
    assert not bar._in_overview() and bar.title.cget("text") == "Appraisal" and "Hello." in bar.out.get("1.0", "end") and bar.overview.job is None


def test_the_icon_counts_what_waits_for_you(bar):
    button = bar.overview_button
    shown = lambda: [button.itemcget(i, "text") for i in button.find_withtag("count") if button.type(i) == "text"]  # noqa: E731
    bar.set_waiting(2)
    assert shown() == ["2"]
    bar.toggle_overview()  # it stays while the overview is open
    assert shown() == ["2"]
    bar.set_waiting(12)
    assert shown() == ["9+"]
    bar.set_waiting(0)
    assert shown() == []


def test_a_count_opens_its_tab(bar):
    bar.open_overview()
    titles(bar)
    click(bar, bar.overview.rows[0])
    assert bar.overview.tab == "tasks" and titles(bar) == ["Send it"]


def test_a_folded_section_opens_with_a_click_and_stays_open(bar):
    bar.open_overview("tasks")
    titles(bar)
    click(bar, bar.overview.heads["Finished"])
    assert titles(bar) == ["Send it", "Old one"]
    bar.pages["tasks"] = [*PAGES["tasks"], Section("New", [Item("Another")])]
    bar.overview._look()
    assert titles(bar) == ["Send it", "Old one", "Another"]


def test_it_draws_only_when_something_changed(bar):
    bar.open_overview("tasks")
    titles(bar)
    rows = bar.overview.rows
    bar.overview._look()
    assert bar.overview.rows is rows


def test_doing_something_says_what_came_of_it_and_offers_undo(bar):
    bar.open_overview("tasks")
    titles(bar)
    click(bar, bar.overview.rows[0].tick)
    assert bar.overview.told.cget("text") == "Done." and not bar.overview.undo.winfo_manager()
    bar.overview._do(TASK.actions[1])
    assert bar.overview.told.cget("text") == "Removed: Send it" and bar.overview.undo.winfo_manager()
    click(bar, bar.overview.undo)
    assert bar.overview.told.cget("text") == "It's back." and not bar.overview.undo.winfo_manager()


def test_the_email_and_the_choices_of_a_suggestion(bar):
    say = lambda text: lambda: text  # noqa: E731
    bar.pages["tasks"] = [Section("Suggested", [Item("Reply", "one\ntwo", link=Action("Email from Priya: " + "Kick-off " * 40, say("Opened.")), buttons=(Action("Accept", say("Added.")), Action("Dismiss", say("Gone."))))])]
    bar.open_overview("tasks")
    titles(bar)
    row = bar.overview.rows[0]
    assert row.link.cget("text").startswith("Email from Priya") and row.link.winfo_reqwidth() <= bar.overview.width
    for widget, said in ((row.link, "Opened."), (row.buttons[0], "Added."), (row.buttons[1], "Gone.")):
        click(bar, widget)
        assert bar.overview.told.cget("text") == said


def test_what_takes_a_while_says_so_at_once(bar):
    bar.pages["tasks"] = [Section("Today", [Item("Reply", link=Action("Email", lambda: done.append(bar.overview.told.cget("text")) or "It's open.", wait="Opening it\u2026"))])]
    done = []
    bar.open_overview("tasks")
    titles(bar)
    click(bar, bar.overview.rows[0].link)
    assert done == ["Opening it\u2026"] and bar.overview.told.cget("text") == "It's open."


def test_the_menu_of_an_entry(bar):
    bar.open_overview("tasks")
    menu = bar.overview.options(TASK)
    assert [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)] == ["Change\u2026", "Remove"]
    menu.invoke(0)
    assert bar.input.get("1.0", "end-1c") == "Change \u201cSend it\u201d: " and bar._in_overview()


def test_what_you_send_goes_to_the_conversation(bar):
    bar.open_overview("tasks")
    bar._set_input("And now?")
    bar.submit()
    assert bar.sent == ["And now?"] and not bar._in_overview() and "> And now?" in conversation(bar.out)


def test_esc_goes_back_first_and_then_closes_the_bar(bar):
    bar.open_overview()
    bar._escape()
    assert bar.shown and not bar._in_overview()
    bar._escape()
    assert not bar.shown


def test_picking_a_conversation_shows_it(bar):
    bar.open_overview()
    bar.side.pick("a")  # the one that's selected already
    assert not bar._in_overview() and bar.did == []
    bar.open_overview()
    talk(bar, "a", [("Hi", "Hello."), ("", "By the way.")])  # it said something by itself
    assert bar._in_overview()
    talk(bar, "b", [])  # the first list after the start, for example
    assert bar._in_overview()
    bar.side.pick("a")
    assert not bar._in_overview() and bar.did == [("select", "a", None)]


def test_a_bubble_grows_into_the_bar_for_it(bar):
    bar.close()
    bar.open_for_voice(small=True)
    assert bar.small
    bar.open_overview("tasks")
    assert titles(bar) == ["Send it"] and not bar.small and bar._in_overview()


def test_a_new_bubble_is_as_low_as_whats_in_it(bar):
    bar.close()
    bar._show(small=True)
    bar.root.update()
    empty = bar.win.winfo_reqheight()
    for _ in range(2):
        bar.tell_begin()
        bar.tell("One sentence after another. " * 30, 1)
        bar.tell_done("One sentence after another. " * 30)
        bar.root.update()
        assert bar.win.winfo_reqheight() > empty
        bar.close()
        bar._show(small=True)
        bar.root.update()
        assert bar.win.winfo_reqheight() == empty


def test_it_opens_the_bar_and_closes_with_it(bar):
    bar.close()
    bar.open_overview("tasks")
    assert bar.shown and bar._in_overview()
    bar.close()
    bar.open()
    assert not bar._in_overview()


def test_the_tabs_fit_in_the_smallest_sidebar(bar):
    bar.cols = 40
    bar._fit_size()
    bar.open_overview()
    titles(bar)
    last = bar.overview.tabs["soul"]
    assert last.winfo_x() + last.winfo_reqwidth() <= bar.overview.winfo_width()
