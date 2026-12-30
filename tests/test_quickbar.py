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
    b = quickbar.QuickBar(root, root, on_talk=lambda *_: None, on_submit=lambda r: b.sent.append(r["instruction"]),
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
    b = quickbar.QuickBar(root, root, on_talk=lambda *_: None, on_submit=None)
    assert b.mic_button is None and showing(b.type_box)


def test_the_plus_menu(root):
    told = []
    camera = SimpleNamespace(used_by=lambda _who: False)
    b = quickbar.QuickBar(root, root, on_talk=lambda *_: None, on_submit=None, camera=camera, on_reads=told.append)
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
    b = quickbar.QuickBar(root, root, on_talk=lambda *_: None, on_submit=None, on_mic=lambda _on: None)
    b.open()
    pump(root, lambda: b.win.winfo_rooty() > 0, 1)
    assert b.win.winfo_rootx() + b.win.winfo_width() == 1000 - 12
    assert b.win.winfo_rooty() + b.win.winfo_height() == 700 - 12


def test_the_bar_keeps_its_size_and_place_whatever_is_in_it(bar):
    def now():
        bar.win.update()
        return bar.win.winfo_geometry(), bar.win.winfo_reqwidth(), bar.win.winfo_reqheight()
    empty = now()
    bar._load([("Hi.", "Hello.")], other=True)
    assert now() == empty
    bar._load([("Explain " * 60, "a long line of an answer " * 40)] * 5, other=True)
    assert now() == empty
    bar.submit("More.")
    assert now() == empty
    bar.stream("line\n" * 60)
    bar.done()
    bar.suggest(["Make it shorter", "Tell me more about " + "that " * 30, "What's next?"])
    assert now() == empty
    bar._set_input("one\ntwo\nthree\nfour")
    bar._add_text("a long text", "Outlook")
    bar.warn("Something is wrong. " * 20)
    assert now() == empty
    bar._load([], other=True)
    assert now() == empty


def test_the_end_of_the_answer_stays_in_sight_when_the_log_gets_lower(bar):
    bar.spoken("Explain.")
    bar.stream("line\n" * 60)
    bar.done()
    bar.win.update()
    high = bar.out.winfo_height()
    bar.suggest(["Make it shorter", "Tell me more"])
    assert pump(bar.win, lambda: bar.out.winfo_height() < high and bar.out.yview()[1] == 1.0)
    bar._drag_bar("moveto", 0)  # reading back: it stays there
    bar.win.update()
    bar._set_input("one\ntwo\nthree")
    bar.win.update()
    assert bar.out.yview()[0] == 0.0
    bar._load([("Explain.", "a long line of an answer " * 60)] * 6, other=True)  # another conversation starts at its end
    assert pump(bar.win, lambda: bar.out.yview()[1] == 1.0)


def test_the_scroll_bar_is_there_only_when_it_does_not_all_fit(bar):
    bar.close()
    bar.open()
    bar._load([("Move the review to Thursday and tell Sam.", "Done. I'll remind you to tell Sam.")], other=True)
    assert pump(bar.win, lambda: not showing(bar.log_bar))
    bar.spoken("Explain.")
    bar.stream("line\n" * 60)
    bar.done()
    assert pump(bar.win, lambda: showing(bar.log_bar))
    bar._load([("Hi.", "Hello.")], other=True)
    assert pump(bar.win, lambda: not showing(bar.log_bar))


def test_dragging_the_grip_changes_the_size_and_it_fits_the_screen(bar):
    bar.win.update()
    high, wide = bar.win.winfo_height(), bar.win.winfo_width()
    bar._resize_start(SimpleNamespace(x_root=500, y_root=500))
    bar._resize_drag(SimpleNamespace(x_root=400, y_root=440))
    bar._resize_end()
    bar.win.update()
    assert bar.win.winfo_height() > high and bar.win.winfo_width() > wide
    bar.lines = 80
    bar._apply_size()
    bar.win.update()
    assert bar.win.winfo_height() <= bar.win.winfo_screenheight()
    bar._resize_reset()
    bar.win.update()
    assert (bar.win.winfo_height(), bar.win.winfo_width()) == (high, wide)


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


def doing(bar):
    """What it says it's doing, under its name."""
    return bar.out.get("status", "end-1c").strip()


def test_what_it_is_doing_shows_under_its_name(bar):
    bar.spoken("Summarize these.")
    assert log(bar).endswith("ASSISTANT\nWorking on it\u2026\n")
    bar.status("Reading part 1 of 2\u2026")
    assert log(bar).endswith("ASSISTANT\nReading part 1 of 2\u2026\n")
    bar.stream("\n")
    bar.stream("**First**")
    bar.stream(" file.\nIt rained.")
    assert log(bar).endswith("ASSISTANT\n**First** file.\nIt rained.\nWriting\u2026\n")
    bar.speaking(True)
    bar.stream(" A lot.")
    assert log(bar).endswith("It rained. A lot.\n" + quickbar.SPEAKING + "\n")
    bar.speaking(False)
    assert doing(bar) == quickbar.WRITING  # you stopped the voice, and it's still writing
    bar.done()
    assert log(bar).endswith("ASSISTANT\nFirst file.\nIt rained. A lot.\n")
    bar.status("Reading the page\u2026")
    assert doing(bar) == ""  # too late
    bar.spoken("And then?")
    assert log(bar).endswith("A lot.\n\nYOU  And then?\nASSISTANT\nWorking on it\u2026\n")


def test_it_stays_on_its_own_line_when_the_answer_starts_with_a_whole_line(bar):
    bar.spoken("Explain.")
    bar.stream("One.\n")
    bar.stream("Two.")
    assert log(bar).endswith("One.\nTwo.\nWriting\u2026\n")


def test_what_it_was_doing_goes_when_it_stops_or_fails(bar):
    bar.spoken("Explain.")
    bar.done(stopped=True)
    assert log(bar).endswith("ASSISTANT\n(stopped)\n")
    bar.spoken("Explain.")
    bar.stream("Because")
    bar.done(stopped=True)
    assert log(bar).endswith("Because\nStopped\n")
    bar.spoken("Explain.")
    assert "Because\n\nYOU" in log(bar)
    bar.stream("Bec")
    bar.error("Ollama isn't running.")
    bar.speaking(False)
    assert log(bar).endswith("Ollama isn't running.\n") and doing(bar) == ""
    bar._load([], other=True)  # a new conversation
    bar.speaking(True)
    assert not log(bar).strip()  # nothing to show it under


# ---------------------------------------------------------------- reading answers aloud
def test_reading_can_be_turned_off_and_on(root):
    told = []
    b = quickbar.QuickBar(root, root, on_talk=lambda *_: None, on_submit=None, on_mic=lambda _on: None, on_reads=told.append)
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
    assert "Esc" in doing(bar)  # how to stop it stays in view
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
    b = quickbar.QuickBar(root, root, on_talk=lambda *_: None, on_submit=lambda _r: None, on_mic=lambda _on: None, on_room=asked.append)
    assert not asked  # it's closed
    b.open()
    assert asked[-1] == {"text": "", "pictures": 0}
    b.show_room(5222, 8192)
    assert showing(b.room) and b.room.cget("text") == "37% used" and "2,970 of 8,192" in b.room_tip.text and b.room.cget("fg") == quickbar.MUTED
    b.show_room(-20, 4096, True)
    assert b.room.cget("text") == "100% used" and b.room.cget("fg") == quickbar.WARN
    b.show_room(None, None)
    assert not showing(b.room)
    b._add_text("a long text", "Outlook")
    assert asked[-1]["text"] == "a long text"
    b.spoken("Shorten it")
    asks = len(asked)
    b.check_room()
    assert len(asked) == asks  # not while it's answering
    b.stream("Done.")
    b.done()
    b.check_room()
    assert asked[-1]["text"] == ""  # the conversation has it now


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
    bar.spoken("How high is it?")
    bar.stream("8,849 metres.")
    bar.done()
    bar._set_input("half a thought")
    bar.suggest(["Why?"])
    bar.next_box.winfo_children()[0].invoke()
    assert bar.sent == ["How high is it?", "Why?"] and bar.input.get("1.0", "end").strip() == "half a thought"


def test_long_speech_shows_its_newest_words(bar):
    bar._draw_partial(" ".join(f"word{i}" for i in range(2000)))
    shown = typed(bar)
    assert shown.startswith("\u2026word") and shown.endswith("word1999") and len(shown) <= quickbar.HEARD_MAX_CHARS


def cards(bar):
    """The words on each card in the text box."""
    def words(w):
        return ([w.cget("text")] if w.winfo_class() == "Label" and w.cget("text") else []) + [t for c in w.winfo_children() for t in words(c)]
    return [words(c) for c in bar.attach_box.winfo_children()] if showing(bar.attach_box) else []


def found(text="", size="", **more):
    return quickbar.filetext.FileText(text, size, **more)


def test_attachments_are_cards_in_the_text_box(bar, monkeypatch, tmp_path):
    from PIL import Image
    files = {"Offer.pdf": found("The offer in full", "3 pages", images=2), "Plan.docx": found("The plan"),
             "Scan.pdf": found(size="2 pages", pictures=[Image.new("RGB", (9, 9))] * 2)}
    monkeypatch.setattr(quickbar.filetext, "read", lambda path: files[path.rpartition("/")[2]])
    assert cards(bar) == []
    bar._open_files([str(tmp_path / "Offer.pdf"), str(tmp_path / "Plan.docx")])
    assert bar._texts() == [("The offer in full", "Offer.pdf"), ("The plan", "Plan.docx")]
    assert [c[0] for c in cards(bar)] == ["PDF", "DOCX"] and cards(bar)[0][1] == "Offer.pdf" and cards(bar)[0][2].startswith("3 pages")
    bar._open_files([str(tmp_path / "Offer.pdf")])   # the same one again
    assert [t["name"] for t in bar.texts] == ["Plan.docx", "Offer.pdf"]
    bar._open_files([str(tmp_path / "Scan.pdf")])
    assert [im[0].split(" \u00b7")[0] for im in bar.images] == ["Scan.pdf, page 1", "Scan.pdf, page 2"] and len(cards(bar)) == 4
    requests = []
    bar.on_submit = requests.append
    bar.submit("Compare them")
    assert requests[0]["context"] == "### File: Plan.docx\nThe plan\n\n### File: Offer.pdf\nThe offer in full"
    assert requests[0]["source"] == "Plan.docx and Offer.pdf" and len(requests[0]["images"]) == 2
    assert all("in the conversation" in c for c in cards(bar))
    bar.error("no")   # there's no answer, so they go along again
    assert not any("in the conversation" in c for c in cards(bar)) and not any(t["sent"] for t in bar.texts)


def test_a_new_selection_takes_the_place_of_the_last_one_but_not_of_a_file(bar):
    bar._add_text("a file", "a.txt", "")
    bar._add_text("one", "Outlook")
    bar._add_text("two", "Word")
    assert bar._texts() == [("a file", "a.txt"), ("two", "Word")]


def test_up_to_five_files_besides_the_pictures(bar, tmp_path):
    from PIL import Image
    paths = [tmp_path / f"{i}.txt" for i in range(6)]
    for path in paths:
        path.write_text("x")
    Image.new("RGB", (9, 9)).save(tmp_path / "shot.png")
    bar._open_files([*map(str, paths), str(tmp_path / "shot.png")])
    assert [t["name"] for t in bar.texts] == [f"{i}.txt" for i in range(5)] and len(cards(bar)) == 6
    assert "Up to 5 files" in bar.note.cget("text") and "5.txt" in bar.note.cget("text")


def test_what_is_wrong_with_a_file_stays_when_the_conversation_is_loaded_again(root, monkeypatch, tmp_path):
    """The bar opens again after the file dialog, and that loads the conversation. It wiped the message."""
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)
    state = {"list": [("a", "Plan", 1, "")], "current": "a", "name": "Plan", "page": None, "movable": False}
    todo = []
    b = quickbar.QuickBar(root, root, on_submit=print, on_talk=lambda *_: None, on_open=lambda: todo.append(state))
    b.open()
    b.conversations(todo.pop(), [("q", "a")])
    (tmp_path / "Note.txt").write_text("hello")
    monkeypatch.setattr(quickbar.filedialog, "askopenfilenames", lambda **_: (str(tmp_path / "Old.doc"), str(tmp_path / "Note.txt")))
    b._attach()
    b.conversations(todo.pop(), [("q", "a")])
    assert "save it as .docx" in b.note.cget("text") and showing(b.note)
    assert b._texts() == [("hello", "Note.txt")] and len(cards(b)) == 1
    b.conversations({**state, "current": "b"}, [("q", "a")])
    assert not showing(b.note) and len(cards(b)) == 1   # another conversation: what wasn't sent comes along


def test_files_can_be_dropped_on_the_bar(bar, tmp_path):
    pytest.importorskip("tkinterdnd2")
    if not bar.drops:
        pytest.skip("not for this computer")
    path = tmp_path / "my notes.txt"
    path.write_text("dropped")
    tcl, over = bar.root.tk, str(bar.input)
    x, y = bar.input.winfo_rootx() + 5, bar.input.winfo_rooty() + 5
    kinds = "text/uri-list"
    tcl.call("set", "tkdnd::generic::_dropped_data", (str(path),))
    tcl.call("tkdnd::generic::HandleEnter", over, ".", kinds, kinds, "copy", "copy")
    tcl.call("tkdnd::generic::HandlePosition", over, ".", 0, x, y)
    assert "Drop it here" in bar.hint.cget("text")
    tcl.eval(f"proc tkdnd::generic::GetDroppedData {{args}} {{ return [list {{{path}}}] }}")
    tcl.call("tkdnd::generic::HandleDrop", over, ".", 0, x, y, 0)
    assert pump(bar.win, lambda: bar.texts) and bar._texts() == [("dropped", "my notes.txt")]
    assert "Ask Assistant" in bar.hint.cget("text")


# ================================================================ skills in the plus menu

SKILLS = [("plan", "Makes a plan for a bigger request and carries it out."), ("process-emails", "Goes through your emails.")]


@pytest.fixture
def skilled(root, monkeypatch):
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)
    b = quickbar.QuickBar(root, root, on_talk=lambda *_: None, on_submit=lambda r: b.sent.append(r), skills=lambda: b.found)
    b.sent, b.found = [], list(SKILLS)
    b.open()
    return b


def skill_menu(b):
    menu = b._plus_menu()
    at = [i for i in range(menu.index("end") + 1) if menu.type(i) == "cascade"]
    return menu.nametowidget(menu.entrycget(at[0], "menu")) if at else None


def test_all_skills_found_are_in_the_plus_menu(skilled):
    menu = skill_menu(skilled)
    labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)]
    assert labels[0].startswith("Plan  \u2013  Makes a plan") and labels[1].startswith("Process emails")
    skilled.found = []
    assert skill_menu(skilled) is None


def test_a_picked_skill_is_a_card_for_one_request(skilled):
    skill_menu(skilled).invoke(0)
    assert cards(skilled)[0][:2] == ["SKILL", "Plan"]
    skilled._set_input("a proposal for the migration")
    skilled._enter(key())
    assert skilled.sent[0]["skill"] == "plan" and skilled.sent[0]["instruction"] == "a proposal for the migration"
    assert skilled.skill is None and cards(skilled) == [] and "(skill: plan)" in log(skilled)


def test_a_skill_can_be_sent_without_words_and_taken_off(skilled):
    skill_menu(skilled).invoke(1)
    skilled._pick_skill(None)
    assert cards(skilled) == []
    skilled._enter(key())
    assert skilled.sent == []
    skill_menu(skilled).invoke(1)
    skilled._enter(key())
    assert skilled.sent[0]["skill"] == "process-emails" and skilled.sent[0]["instruction"] == ""
