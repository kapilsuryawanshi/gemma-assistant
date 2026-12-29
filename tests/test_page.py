"""The window with the page about the conversation, and the link to it in the quick bar. Needs a screen."""
import pytest

tk = pytest.importorskip("tkinter")

import page  # noqa: E402
import quickbar  # noqa: E402


@pytest.fixture
def bar(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs a screen")
    root.withdraw()
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)
    b = quickbar.QuickBar(root, root, on_submit=lambda _r: None, on_talk=lambda *a: b.did.append(a), page_path=tmp_path / "conversation.md")
    b.did = []
    b.open()
    yield b
    root.destroy()


def text(bar):
    return bar.page.out.get("1.0", "end-1c")


def test_the_page_follows_along(bar):
    bar.show_page()
    assert page.EMPTY in text(bar) and not bar.page.file_link.winfo_manager()
    bar.page_path.write_text("# Trip\n\n_Started today._\n\n## Dates\n\n- **Leaving:** May 11\n- Back later\n\n## Food\n\n- None\n", encoding="utf-8")
    bar.page.look()
    assert text(bar) == "Trip\nStarted today.\nDates\n\u2022  Leaving: May 11\n\u2022  Back later\n\nFood\n\u2022  None"
    assert "title" in bar.page.out.tag_names("1.0") and "b" in bar.page.out.tag_names("4.4")
    bar.page.follow(None)  # another conversation, without a page yet
    assert page.EMPTY in text(bar) and not bar.page.file_link.winfo_manager()
    bar.page.follow(bar.page_path)
    assert "May 11" in text(bar)


def test_points_under_another_one_are_indented(bar):
    bar.page_path.write_text("# T\n\n## Slides\n\n- **Slide 1**\n  - Picture\n    - Blue\n- **Slide 2**\n\n  About people.\n\n  - Monday\n", encoding="utf-8")
    bar.show_page()
    out = bar.page.out
    where = {word: next(t for t in out.tag_names(out.search(word, "1.0")) if t.startswith("bullet")) for word in ("Slide 1", "Picture", "Blue", "Slide 2", "Monday")}
    assert where == {"Slide 1": "bullet", "Picture": "bullet2", "Blue": "bullet3", "Slide 2": "bullet", "Monday": "bullet2"}


def test_a_closed_window_stops_looking(bar):
    bar.show_page()
    bar.page.close()
    assert bar.page.job is None and bar.page.win.state() == "withdrawn"


def test_only_pressing_new_starts_a_conversation(bar):
    bar.close()
    bar.last_used = -99999
    bar.open()
    assert not bar.did
    bar._new_pressed()
    assert bar.did == [("new", None, None)]


def test_no_link_without_pages(bar):
    b = quickbar.QuickBar(bar.root, bar.root, on_submit=lambda _r: None)
    assert not hasattr(b, "page_link")
    b.show_page()
    assert b.page is None
