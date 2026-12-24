"""The quick bar's voice-first controls and the speech bubble, in real (but unseen) windows.
Skipped where there's no screen."""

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
    monkeypatch.setattr(quickbar.time, "time", lambda: now[0])
    b = quickbar.QuickBar(root, root, on_submit=lambda r: b.sent.append(r["instruction"]),
                          on_mic=lambda on: b.mic.append(on))
    b.sent, b.mic, b.now = [], [], now
    b.open()
    return b


def showing(widget):
    return bool(widget.winfo_manager())


def test_the_text_box_is_hidden_until_asked_for(bar):
    assert not showing(bar.type_box) and not showing(bar.send_button)
    assert showing(bar.talk_box)
    bar.show_typing()
    assert showing(bar.type_box) and showing(bar.send_button)
    bar.close()
    bar.open()
    assert not showing(bar.type_box)


def test_a_draft_is_not_hidden(bar):
    bar.show_typing()
    bar._set_input("half a thought")
    bar.close()
    bar.open()
    assert showing(bar.type_box)


def test_without_a_mic_the_box_is_there(root):
    assert showing(quickbar.QuickBar(root, root, on_submit=None).type_box)


def test_it_records_only_while_the_button_is_held(bar):
    bar._mic_press()
    assert bar.mic == [True]
    bar.now[0] += 2
    bar._mic_release()
    assert bar.mic == [True, False]
    assert not showing(bar.note)


def test_a_click_does_not_keep_recording(bar):
    bar._mic_press()
    bar.now[0] += 0.1
    bar._mic_release()
    assert bar.mic == [True, False]
    assert "held down" in bar.note.cget("text")


def test_your_words_show_while_you_talk_then_are_sent(bar):
    bar.listening(True)
    assert bar.heard.cget("text") == "Listening\u2026"
    bar.partial("summarize th")
    assert bar.heard.cget("text") == "summarize th" and showing(bar.heard)
    bar.spoken("Summarize this.")
    assert bar.sent == ["Summarize this."]
    assert not showing(bar.heard)


def test_with_the_box_showing_your_words_wait_in_it(bar):
    bar.show_typing()
    bar.listening(True)
    bar.partial("summarize th")
    bar.spoken("Summarize this.")
    assert bar.sent == []
    assert bar.input.get("1.0", "end").strip() == "Summarize this."


def test_words_said_while_it_is_answering_are_kept(bar):
    bar.spoken("First.")
    bar.spoken("Second.")
    assert bar.sent == ["First."]
    assert showing(bar.type_box) and bar.input.get("1.0", "end").strip() == "Second."


def test_nothing_heard_leaves_nothing_behind(bar):
    bar.listening(True)
    bar.listening(False)
    assert not showing(bar.heard) and not bar.input.get("1.0", "end").strip()


# ---------------------------------------------------------------- the speech bubble
@pytest.fixture
def bubble(root):
    return face.SpeechBubble(root, lambda: (400, 400, 200, 200), lambda: (0, 0, 1200, 900))


def test_the_bubble_shows_your_words_until_the_reply_starts(bubble):
    bubble.heard("")
    assert bubble.visible and bubble.last == "Listening\u2026"
    bubble.done(stopped=True)  # the reply you interrupted ends now: your words stay
    bubble.heard("what's due")
    assert bubble.visible and bubble.last == "You: what's due"
    bubble.heard("What's due today?", final=True)
    bubble.begin()             # it's thinking
    assert bubble.visible
    bubble.say("Two tasks.", 0.01)
    bubble.cur = ("Two tasks.", 0, 1)  # long since spoken
    bubble._tick()
    assert bubble.last == "Two tasks." and bubble.edge == face.BUBBLE_EDGE


def test_a_reply_that_never_comes_takes_your_words_away(bubble):
    bubble.heard("Hello?", final=True)
    bubble.begin()
    bubble.done()
    assert not bubble.visible


def test_clicked_away_words_stay_away_until_the_next_recording(bubble):
    bubble.heard("")
    bubble.close()
    bubble.heard("still talking")
    assert not bubble.visible
    bubble.heard("")
    assert bubble.visible
    bubble.unheard()
    assert not bubble.visible
