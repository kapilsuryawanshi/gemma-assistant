"""The quick bar's voice-first controls and the speech bubble, in real (but unseen) windows.
Skipped where there's no screen."""

import time
from types import SimpleNamespace

import pytest

tk = pytest.importorskip("tkinter")
import face  # noqa: E402
import quickbar  # noqa: E402


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("needs a screen")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def bar(root, monkeypatch):
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)  # don't take the focus
    now = [100.0]
    monkeypatch.setattr(quickbar, "time", SimpleNamespace(time=lambda: now[0]))
    b = quickbar.QuickBar(root, root, on_submit=lambda r: b.sent.append(r["instruction"]),
                          on_mic=lambda on, drop=False: b.mic.append("drop" if drop else on))
    b.sent, b.mic, b.now = [], [], now
    b.open()
    return b


def pump(root, until, seconds=3):
    """Let the timers run until something is true."""
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        root.update()
        time.sleep(0.005)
    return until()


def showing(widget):
    return bool(widget.winfo_manager())


def typed(bar):
    return bar.input.get("1.0", "end-1c")


def key(shift=False, keysym="a"):
    return SimpleNamespace(state=1 if shift else 0, keysym=keysym)


def test_enter_sends_what_you_type(bar):
    bar._set_input("Explain.")
    assert bar._enter(key(shift=True)) is None and bar.sent == []
    bar._enter(key())
    assert bar.sent == ["Explain."] and typed(bar) == ""


def test_the_hint_goes_when_you_type_and_comes_back(bar):
    assert showing(bar.hint) and "Ask Assistant" in bar.hint.cget("text")
    bar._set_input("half a thought")
    assert pump(bar.win, lambda: not showing(bar.hint))
    bar.close()
    bar.open()
    assert typed(bar) == "half a thought"  # a draft stays
    bar._set_input("")
    assert pump(bar.win, lambda: showing(bar.hint))


def test_the_box_grows_with_the_text_up_to_a_limit(bar):
    def lines():
        return int(bar.input.cget("height"))
    assert lines() == 1
    bar._set_input("one\ntwo\nthree")
    assert pump(bar.win, lambda: lines() == 3)
    bar._set_input("word " * 1000)
    assert pump(bar.win, lambda: lines() == quickbar.INPUT_MAX_LINES)
    bar._set_input("")
    assert pump(bar.win, lambda: lines() == 1)


def test_without_a_mic_there_is_no_mic_icon(root):
    b = quickbar.QuickBar(root, root, on_submit=None)
    assert b.mic_button is None and showing(b.type_box)


def test_the_plus_menu(root):
    told = []
    camera = SimpleNamespace(used_by=lambda _who: False)
    b = quickbar.QuickBar(root, root, on_submit=None, camera=camera, on_reads=told.append)
    menu = b._plus_menu()
    labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1) if menu.type(i) != "separator"]
    assert labels == ["Attach a file or picture\u2026", "Capture part of the screen", "Turn camera on",
                      "Read answers aloud"]
    menu.invoke("end")
    assert told == [False] and not b.reads_var.get()


def test_holding_the_mic_records_until_you_let_go(bar):
    bar._mic_press()
    assert bar.mic == [True] and typed(bar) == "Listening\u2026"
    bar.now[0] += 2
    bar._mic_release()
    assert bar.mic == [True, False]


def test_after_a_click_your_words_wait_to_be_edited(bar):
    bar._mic_press()
    bar.now[0] += 0.1
    bar._mic_release()
    assert bar.mic == [True] and bar.mic_on
    assert showing(bar.wave) and showing(bar.send_button)
    bar.now[0] += 5
    bar._mic_press()  # the stop button now
    bar._mic_release()
    assert bar.mic == [True, False] and not showing(bar.wave) and not showing(bar.send_button)
    bar.spoken("Summarize this.")
    assert bar.sent == [] and typed(bar) == "Summarize this."
    bar._enter(key())
    assert bar.sent == ["Summarize this."]
    bar.stream("Done.")
    bar.done()
    bar.spoken("Shorter.")  # Right Ctrl, after that: sent as always
    assert bar.sent[1:] == ["Shorter."]


def test_letting_go_of_the_mic_leaves_your_words_to_edit(bar):
    bar._mic_press()
    bar.now[0] += 2
    bar._mic_release()
    bar.spoken("Summarize this.")
    assert bar.sent == [] and typed(bar) == "Summarize this."


@pytest.mark.parametrize("draft", ["", "Reply that"])
def test_the_arrow_stops_and_sends(bar, draft):
    bar._set_input(draft)
    bar._mic_press()
    bar.partial("thursday")
    bar.send_button.command()
    assert bar.mic == [True, False] and bar.sent == []  # not the half-heard words
    bar.spoken("Thursday works.")
    assert bar.sent == [f"{draft} Thursday works.".strip()]


def test_enter_sends_while_you_talk_or_just_after(bar):
    bar._mic_press()
    bar._enter(key())
    assert bar.mic == [True, False] and bar.sent == []
    bar.spoken("One.")
    bar.done()
    bar._mic_press()
    bar._mic_stop()
    bar._enter(key())  # stopped, but the words are still being written out
    bar.spoken("Two.")
    assert bar.sent == ["One.", "Two."]


def test_esc_drops_what_you_are_saying(bar):
    bar._set_input("Reply that")
    bar._mic_press()
    bar.partial("no")
    bar._escape()
    assert bar.mic == [True, "drop"] and typed(bar) == "Reply that" and bar.shown
    bar._escape()
    assert not bar.shown


def test_closing_the_bar_drops_the_recording(bar):
    bar._mic_press()
    bar.close()
    assert bar.mic == [True, "drop"] and typed(bar) == ""


def test_your_words_show_while_you_talk_then_are_sent(bar):
    bar.listening(True)
    assert typed(bar) == "Listening\u2026"
    bar.partial("summarize the")
    assert typed(bar) == "summarize"  # one word at a time
    bar.listening(True)  # (comes along with every live transcription)
    assert pump(bar.win, lambda: typed(bar) == "summarize the")
    assert bar._key(key()) == "break"  # typing now would be overwritten
    bar.spoken("Summarize this.")
    assert bar.sent == ["Summarize this."] and typed(bar) == ""
    assert bar._key(key()) is None


def test_words_added_to_a_draft_wait_for_enter(bar):
    bar._set_input("Reply that")
    bar.listening(True)
    bar.partial("Thursday")
    bar.spoken("Thursday works.")
    assert bar.sent == [] and typed(bar) == "Reply that Thursday works."


def test_words_said_while_it_is_answering_are_kept(bar):
    bar.spoken("First.")
    bar.spoken("Second.")
    assert bar.sent == ["First."] and typed(bar) == "Second."


def test_nothing_heard_leaves_nothing_behind(bar):
    bar.listening(True)
    bar.listening(False)
    assert typed(bar) == ""


def test_it_opens_above_the_taskbar_when_the_face_is_hidden(root, monkeypatch):
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)
    monkeypatch.setattr(quickbar, "work_area", lambda _root: (0, 0, 1000, 700))
    b = quickbar.QuickBar(root, root, on_submit=None, on_mic=lambda _on: None)
    b.open()
    pump(root, lambda: b.win.winfo_rooty() > 0, 1)
    assert b.win.winfo_rootx() + b.win.winfo_width() == 1000 - 12
    assert b.win.winfo_rooty() + b.win.winfo_height() == 700 - 12


def test_the_first_request_does_not_open_a_tall_empty_log(bar):
    bar.spoken("Write a short note to Sam that the review moves to Thursday.")
    bar.win.update()
    assert int(bar.out.cget("height")) <= 4 and not showing(bar.log_bar)


def test_opening_on_a_short_spoken_answer_has_no_scroll_bar(bar):
    bar.close()
    bar.voice("Move the review to Thursday and tell Sam.", "Done. I'll remind you to tell Sam.")
    bar.open()
    bar.win.update()
    assert int(bar.out.cget("height")) <= 4 and not showing(bar.log_bar)


def test_a_long_answer_gets_a_scroll_bar(bar):
    bar.spoken("Explain.")
    bar.stream("line\n" * 60)
    bar.done()
    bar.win.update()
    assert int(bar.out.cget("height")) == bar.max_lines and showing(bar.log_bar)


# ---------------------------------------------------------------- the speech bubble
@pytest.fixture
def bubble(root):
    return face.SpeechBubble(root, lambda: (400, 400, 200, 200), lambda: (0, 0, 1200, 900))


def test_your_words_come_one_by_one_and_are_corrected_in_place(bubble, root):
    seen = []
    bubble._show = lambda text: seen.append(text) if text not in seen[-1:] else None
    bubble.heard("")
    bubble.heard("move the few")
    assert pump(root, lambda: seen[-1] == "You: move the few")
    bubble.heard("Move the review to")
    assert pump(root, lambda: seen[-1] == "You: Move the review to")
    assert seen == ["Listening\u2026", "You: move", "You: move the", "You: move the few",
                    "You: Move the review", "You: Move the review to"]


def test_after_your_words_it_works_on_it_until_the_reply_speaks(bubble, root, monkeypatch):
    monkeypatch.setattr(face, "HEARD_HOLD", 0.05)
    bubble.heard("")
    bubble.done(stopped=True)  # the reply you interrupted ends now: your words stay
    bubble.heard("what's due")
    assert bubble.visible and bubble.last.startswith("You: ")
    bubble.heard("What's due today?", final=True)
    bubble.begin()
    assert pump(root, lambda: bubble.last == "You: What's due today?")
    assert pump(root, lambda: bubble.last == "Working on it.") and bubble.visible
    assert pump(root, lambda: bubble.last == "Working on it..")
    bubble.say("Two tasks.", 0.3)
    assert pump(root, lambda: bubble.last == "Two tasks.") and bubble.edge == face.BUBBLE_EDGE
    bubble.settled()
    assert bubble.visible  # the reply stays its few seconds


@pytest.mark.parametrize("ending", ["done", "settled"])
def test_without_a_reply_the_waiting_ends(bubble, root, monkeypatch, ending):
    monkeypatch.setattr(face, "HEARD_HOLD", 0.05)
    bubble.heard("Hello?", final=True)
    assert pump(root, lambda: bubble.words == "waiting")
    getattr(bubble, ending)()
    assert not bubble.visible


def test_a_quick_end_still_shows_what_it_heard_for_a_moment(bubble, root, monkeypatch):
    monkeypatch.setattr(face, "HEARD_HOLD", 0.05)
    bubble.heard("Open the chat", final=True)
    bubble.settled()
    assert bubble.visible
    assert pump(root, lambda: not bubble.visible)
    assert not bubble.last.startswith("Working")


def test_it_says_thinking_only_for_the_request_the_model_thinks_about(bubble, root, monkeypatch):
    monkeypatch.setattr(face, "HEARD_HOLD", 0.05)
    bubble.heard("Think carefully, is it worth it?", final=True)
    assert pump(root, lambda: bubble.last == "Working on it.")
    bubble.thinking()  # known a moment later, once it's clear what kind of request it is
    assert pump(root, lambda: bubble.last.startswith("Thinking"))
    bubble.say("Yes.", 0.1)
    bubble.heard("")
    bubble.heard("Thanks, and when is it due?", final=True)
    assert pump(root, lambda: bubble.last.startswith(("Thinking", "Working")))
    assert bubble.last == "Working on it."


def test_with_the_face_hidden_the_bubble_sits_above_the_taskbar(root, monkeypatch):
    monkeypatch.setattr(face, "work_area", lambda _root: (0, 0, 1000, 700))
    b = face.SpeechBubble(root, lambda: None, lambda: (0, 0, 1000, 760))
    b.heard("")
    root.update()
    m = face.BUBBLE_MARGIN * b.k
    assert abs(b.win.winfo_rootx() + b.win.winfo_width() - (1000 - m)) <= 1
    assert abs(b.win.winfo_rooty() + b.win.winfo_height() - (700 - m)) <= 1


def test_the_face_is_hidden_until_turned_on_and_that_is_remembered(root, tmp_path, monkeypatch):
    monkeypatch.setattr(face.threading, "Thread", lambda **_: SimpleNamespace(start=lambda: None))
    settings = tmp_path / "face.json"
    assert not face.Face(settings_path=settings).visible
    settings.write_text('{"visible": true}')
    assert face.Face(settings_path=settings).visible


def test_clicked_away_words_stay_away_until_the_next_recording(bubble):
    bubble.heard("")
    bubble.close()
    bubble.heard("still talking")
    assert not bubble.visible
    bubble.heard("")
    assert bubble.visible
    bubble.unheard()
    assert not bubble.visible


# ---------------------------------------------------------------- the last spoken exchange, in the bar
def log(bar):
    return bar.out.get("1.0", "end")


def test_opening_the_bar_shows_the_last_spoken_exchange(bar):
    requests = []
    bar.on_submit = requests.append
    bar.close()
    bar.voice("Who is Ada?", "An early one.")
    bar.voice("What's a monad?", "A long story.")
    bar.open()
    assert "What's a monad?" in log(bar) and "A long story." in log(bar) and "Ada" not in log(bar)
    bar.close()
    bar.open()
    assert log(bar).count("A long story.") == 1
    bar.spoken("Shorter.")
    assert requests[0]["spoken"] == [("What's a monad?", "A long story.")]
    bar.stream("Short.")
    bar.done()
    bar.spoken("Shorter still.")
    assert requests[1]["spoken"] == []


def test_it_is_still_there_after_a_long_break_but_not_after_new(bar):
    bar.close()
    bar.voice("What's a monad?", "A long story.")
    bar.open()
    bar.close()
    bar.now[0] += quickbar.CONTINUE_SECONDS + 1
    bar.open()
    assert log(bar).count("A long story.") == 1
    bar.new()
    bar.close()
    bar.open()
    assert "A long story." not in log(bar)


def test_selected_text_opens_without_it(bar):
    bar.close()
    bar.voice("What's a monad?", "A long story.")
    bar.open("Could we move the review?", "Outlook")
    assert "A long story." not in log(bar)


# ---------------------------------------------------------------- reading answers aloud
def test_reading_can_be_turned_off_and_on(root):
    told = []
    b = quickbar.QuickBar(root, root, on_submit=None, on_mic=lambda _on: None, on_reads=told.append)
    b._toggle_reads()
    b._toggle_reads()
    assert told == [False, True]


def test_closing_the_bar_stops_the_reading(bar):
    said = []
    bar.on_quiet = lambda: said.append("quiet")
    bar.spoken("Explain.")
    bar.stream("Because.")
    bar.speaking(True)
    bar.done()
    assert "Esc" in bar.res_status.cget("text")  # how to stop it stays in view
    bar.close()
    assert said == ["quiet"]


def test_esc_stops_only_the_voice(bar):
    said, cancelled = [], []
    bar.on_quiet, bar.on_cancel = lambda: said.append("quiet"), lambda: cancelled.append(1)
    bar.spoken("Explain.")
    bar.stream("Because. ")
    bar.speaking(True)
    bar._escape()
    bar.stream("And so on.")
    assert said == ["quiet"] and not cancelled and bar.shown and "And so on." in log(bar)


def test_only_a_stop_button_and_only_while_it_writes(bar):
    bar.spoken("Explain.")
    assert showing(bar.res_buttons)
    bar.stream("Because.")
    bar.done()
    assert not showing(bar.res_buttons)
    bar.spoken("Go on.")
    assert showing(bar.res_buttons)


def test_part_of_an_answer_can_be_selected_and_copied(bar):
    bar.spoken("Explain.")
    bar.stream("Because it rained.")
    bar.done()
    at = bar.out.search("it rained", "1.0")
    bar.out.tag_add("sel", at, f"{at}+9c")
    bar.out.event_generate("<<Copy>>")
    assert bar.win.clipboard_get() == "it rained"


def test_it_shows_what_is_left_of_the_context_window(root, monkeypatch):
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)
    asked = []
    b = quickbar.QuickBar(root, root, on_submit=lambda _r: None, on_mic=lambda _on: None, on_room=asked.append)
    assert not asked  # it's closed
    b.open()
    assert asked[-1] == {"new": True, "spoken": [], "text": "", "pictures": 0}
    b.show_room(5222, 8192)
    assert showing(b.room) and b.room.cget("text") == "37% used" and "2,970 of 8,192" in b.room_tip.text and b.room.cget("fg") == quickbar.MUTED
    b.show_room(-20, 4096, True)
    assert b.room.cget("text") == "100% used" and b.room.cget("fg") == quickbar.WARN
    b.show_room(None, None)
    assert not showing(b.room)
    b._set_context("a long text", "Outlook")
    assert asked[-1]["text"] == "a long text"
    b.question = "Shorten it"
    b._begin()
    asks = len(asked)
    b.check_room()
    assert len(asked) == asks  # not while it's answering
    b.stream("Done.")
    b.done()
    b.check_room()
    b.new()
    assert asked[-1]["new"] and asked[-1]["text"] == ""


def offered(bar):
    return [b.cget("text") for b in bar.next_box.winfo_children()] if showing(bar.next_box) else []


def test_a_click_on_a_suggestion_sends_it(bar):
    bar.spoken("Explain.")
    bar.stream("Because.")
    bar.suggest(["Too early?"])
    assert not offered(bar)  # it's still being written
    bar.done()
    bar.suggest(["Why?", "Since when?"])
    assert offered(bar) == ["Why?", "Since when?"] and "Why?" not in log(bar)
    bar.next_box.winfo_children()[1].invoke()
    assert bar.sent == ["Explain.", "Since when?"] and not offered(bar)
    assert "Since when?" in log(bar) and "Why?" not in log(bar)


def test_a_suggestion_leaves_your_draft_alone(bar):
    bar.voice("How high is it?", "8,849 metres.")
    bar._set_input("half a thought")
    bar.suggest(["Why?"])
    bar.next_box.winfo_children()[0].invoke()
    assert bar.sent == ["Why?"] and bar.input.get("1.0", "end").strip() == "half a thought"


def test_suggestions_go_with_new_and_come_with_a_spoken_answer(bar):
    asked = []
    bar.on_voice = lambda *said: asked.append(said)
    bar.voice("How high is it?", "8,849 metres.")
    assert asked == [("How high is it?", "8,849 metres.")]
    bar.suggest(["Why?"])
    assert offered(bar)
    bar.new()
    assert not offered(bar)
    bar.suggest(["Why?"])  # too late
    assert not offered(bar)


def test_long_speech_shows_its_newest_words(bar):
    bar._draw_partial(" ".join(f"word{i}" for i in range(2000)))
    shown = typed(bar)
    assert shown.startswith("\u2026word") and shown.endswith("word1999") and len(shown) <= quickbar.HEARD_MAX_CHARS


def test_a_document_shows_its_size_and_a_scan_becomes_pictures(bar, monkeypatch, tmp_path):
    from PIL import Image
    found = quickbar.filetext.FileText("The offer in full", "3 pages", images=2)
    monkeypatch.setattr(quickbar.filetext, "read", lambda _: found)
    bar._open_file(str(tmp_path / "Offer.pdf"))
    card = [w.cget("text") for w in bar.attach_box.winfo_children()[0].winfo_children() if w.winfo_class() == "Label"]
    assert bar.context == "The offer in full" and card[0] == "Offer.pdf" and "3 pages \u00b7 2 pictures not read \u00b7 4 words" in card
    found = quickbar.filetext.FileText("", "2 pages", pictures=[Image.new("RGB", (9, 9))] * 2)
    bar._open_file(str(tmp_path / "Scan.pdf"))
    assert [im[0].split(" \u00b7")[0] for im in bar.images] == ["Scan.pdf, page 1", "Scan.pdf, page 2"]


def test_a_file_that_cant_be_read_says_why(bar, tmp_path):
    bar._open_file(str(tmp_path / "Old.doc"))
    assert "save it as .docx" in bar.note.cget("text") and bar.context is None
