"""The speech bubble: the real window with the real assistant behind it, and only the model, the voice and the microphone
replaced. Skipped where there's no screen."""
import queue
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

tk = pytest.importorskip("tkinter")
import assistant  # noqa: E402
import bubble  # noqa: E402
import face as face_window  # noqa: E402
import quickbar  # noqa: E402
from fakes import conversation  # noqa: E402
from longspeech import LongSpeech  # noqa: E402
from questions import OpenQuestion, hold  # noqa: E402
from talks import Talks, today  # noqa: E402
from toolbox import Toolbox  # noqa: E402


@pytest.fixture
def app(home, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs a screen")
    root.withdraw()
    monkeypatch.setattr(quickbar, "bring_to_front", lambda win: a.fronts.append(1))
    monkeypatch.setattr(assistant, "beep", lambda *_: None)
    a = object.__new__(assistant.Assistant)
    a.fronts, a.quiet, a.asked, a.stream = [], [], [], ["It's ", "Friday."]
    a.home, a.name, a.args = home, "Jarvis", SimpleNamespace(model="m", ask_tokens=9999, checkin=30, stt="ollama", no_learn=True)
    face = object.__new__(face_window.Face)
    face.cmds, face.bar_open, face.bubble_open, face.bar_ready, face.bar_capture_hidden = queue.Queue(), threading.Event(), threading.Event(), threading.Event(), False
    face.bar_ready.set()
    a.presence = SimpleNamespace(face=face, set=lambda *_: None, note=lambda *_, **__: None, react=lambda *_: None)
    a.bubble_on, a.bar_reads, a.copy_on, a.hearing, a.read_due = True, False, False, None, False
    a.running, a.jobs, a.background, a.told_room = True, queue.Queue(), MagicMock(), None
    a.busy, a.talking, a.abort_followup, a.bg_cancel, a.ask_cancel = (threading.Event() for _ in range(5))
    a.last_asked, a.stt_lock, a.ptt, a.transcribe = threading.Event(), threading.Lock(), SimpleNamespace(frames=[]), LongSpeech(lambda *_: "")
    a.speaker = MagicMock(cancelled=threading.Event())
    a.stop_speaking = lambda: a.quiet.append(1)
    a.memory = SimpleNamespace(select_topics=lambda *_: {}, search=lambda *_: [])
    a.toolbox = Toolbox(lambda messages, tools: [])
    a.convo = Talks(home, "m", a.presence, "Jarvis", a._page_changed)
    a._think, a._checkin_gap = lambda _: False, lambda: 60
    a.ask_message, a.text_system_prompt = lambda req, *_: {"role": "user", "content": req["instruction"]}, lambda: "s"

    def stream(_model, messages, **_):
        a.asked.append([m["content"] for m in messages[1:]])
        return iter(a.stream)
    monkeypatch.setattr(assistant, "stream_chat", stream)
    a.bar = quickbar.QuickBar(root, root, on_submit=a.on_ask, on_cancel=a.on_bar_cancel, on_quiet=a.stop_speaking, open_flag=face.bar_open,
                              bubble_flag=face.bubble_open, on_talk=a.on_bar_talk, on_open=a.on_bar_open, on_close=a.on_bar_close,
                              on_mic=lambda *_: None, name="Jarvis")
    a.root = root
    a.convo.add("When is the appraisal?", "In March.")  # what you were talking about in the sidebar
    a.main = a.convo.talk
    yield a
    a.running = False
    root.destroy()


def show(app):
    """Everything that the assistant asked of the window."""
    while not app.presence.face.cmds.empty():
        cmd = app.presence.face.cmds.get()
        getattr(app.bar, cmd[1])(*cmd[2])
    app.root.update()


def work(app):
    """Handles the requests, as the main loop does."""
    while not app.jobs.empty():
        kind, req = app.jobs.get()
        assert kind == "ask"
        app.handle_ask(req)
    show(app)


def says(app, text, kind="checkin"):
    """It speaks up by itself."""
    app._bubble_begin()
    app._bubble_text(text, 0.01)
    show(app)
    app._bubble_end(text)
    app._add_own(kind, text)
    show(app)


def types(app, text):
    app.bar._set_input(text)
    app.bar._enter(SimpleNamespace(state=0))
    work(app)


def talks_to(app, text):
    """Holds Right Ctrl and says this."""
    app.on_talk_start()
    show(app)
    app.presence.face.bar_spoken(text)
    show(app)
    work(app)


def log(app):
    return conversation(app.bar.out)


def draft(app):
    return app.bar.input.get("1.0", "end-1c")


def test_the_bubble_has_the_same_edge_as_the_bar(app):
    app.bar.open_to_ask()
    app.root.update()
    small = app.bar.win.cget("bg")
    app.bar.open()
    app.root.update()
    assert not app.bar.small and small == app.bar.win.cget("bg") == quickbar.BORDER


def test_a_check_in_stays_until_you_close_it_and_you_answer_right_there(app):
    says(app, "How is the report going?")
    bar = app.bar
    assert app.bubble_is_open() and not app.sidebar_is_open() and log(app) == "How is the report going?"
    assert bar.type_box.winfo_manager() and bar.plus_button.winfo_manager() and bar.mic_button.winfo_manager()
    assert not bar.head.winfo_manager() and not bar.side.winfo_manager() and not app.fronts  # the keyboard stays where it is
    types(app, "Half done.")
    assert log(app) == "How is the report going?\n\n> Half done.\nIt's Friday."
    assert app.asked == [["(Jarvis spoke up on its own: checkin)", "How is the report going?", "Half done."]]
    assert app.convo.of_today().turns[-1]["content"] == "It's Friday." and not app.awaiting
    types(app, "And tomorrow?")
    assert app.asked[-1][-3:] == ["Half done.", "It's Friday.", "And tomorrow?"]
    bar.close()
    show(app)
    assert not app.bar_is_open() and app.convo.talk is app.main


def test_what_you_ask_by_voice_goes_in_the_conversation_of_the_day(app):
    talks_to(app, "What day is it?")
    assert app.bubble_is_open() and app.asked == [["What day is it?"]] and "> What day is it?" in log(app)
    talks_to(app, "Sure?")
    assert app.asked[-1] == ["What day is it?", "It's Friday.", "Sure?"]
    app.bar.close()
    show(app)
    assert app.convo.talk is app.main and len(app.main.turns) == 2
    talks_to(app, "Who wrote Emma?")
    assert app.asked[-1] == ["What day is it?", "It's Friday.", "Sure?", "It's Friday.", "Who wrote Emma?"] and "What day" not in log(app)
    day = app.convo.talk
    assert day.name.startswith(f"{today():%A, %B} {today().day}") and len(day.turns) == 6 and day is app.convo.of_today()


def test_an_attachment_does_not_go_along_with_the_next_bubble(app):
    talks_to(app, "What day is it?")
    app.convo.add("A long text. Shorter?", "Short.", attached=True)
    for t in app.convo.turns:
        t["noted"] = True
    app.bar.close()
    talks_to(app, "Who wrote Emma?")
    assert "long text" not in str(app.asked[-1]) and "What day is it?" in app.asked[-1]


def test_in_the_sidebar_it_goes_on_in_the_conversation_of_the_day(app):
    talks_to(app, "What day is it?")
    app.bar.close()
    talks_to(app, "Who wrote Emma?")
    app.bar.open()
    show(app)
    assert app.sidebar_is_open() and app.bar.head.winfo_manager() and app.bar.side.winfo_manager()
    day = app.convo.of_today()
    assert "> Who wrote Emma?" in log(app) and "> What day is it?" in log(app) and day.name.startswith(app.bar.title.cget("text").rstrip("\u2026"))
    types(app, "And Persuasion?")
    assert app.convo.talk is day and len(day.turns) == 6
    app.bar.close()
    app.bar.open()
    show(app)
    assert app.convo.talk is day and app.convo.earlier() == [app.main]  # you chose it, so it stays


def test_an_answer_goes_on_when_you_open_it_in_the_sidebar(app):
    app.on_talk_start()
    show(app)
    app.presence.face.bar_spoken("Explain.")
    show(app)

    def stream():
        yield "First. "
        show(app)
        app.bar.open()
        show(app)
        yield "Second."
    app.stream = stream()
    work(app)
    assert app.sidebar_is_open() and log(app) == "> Explain.\nFirst. Second."
    assert app.convo.talk is app.convo.of_today() and [t["content"] for t in app.convo.talk.turns] == ["Explain.", "First. Second."]


def test_closing_it_ends_the_answer_and_nothing_of_it_shows_up_later(app):
    app.on_talk_start()
    show(app)
    app.presence.face.bar_spoken("Explain.")
    show(app)
    app.bar.close()
    says(app, "Your meeting starts.", "meeting")
    app.stream = ["Late."]
    work(app)  # it only notices now
    assert app.last_asked.is_set() and "Late" not in log(app) and app.bubble_is_open()
    app.stream = ["Room 4."]
    types(app, "Where?")
    assert log(app).endswith("> Where?\nRoom 4.")


def test_a_check_in_you_closed_waits_in_the_sidebar(app):
    says(app, "How is the report going?")
    app.bar.close()
    app.awaiting -= 3600
    app.bar.open()
    show(app)
    assert app.convo.talk.kind == "day" and "How is the report going?" in log(app)
    app.on_talk_start()  # it stays there when you answer
    show(app)
    app.presence.face.bar_spoken("Done.")
    show(app)
    work(app)
    assert app.asked[-1][-2:] == ["How is the report going?", "Done."]
    app.bar.close()
    app.convo.talk.last -= 3600
    app.bar.open()
    show(app)
    assert app.convo.talk is app.main and "In March." in log(app)  # that's been answered


def test_a_reminder_you_closed_does_not_get_in_the_way(app):
    says(app, "Call Priya.", "reminder")
    app.bar.close()
    app.bar.open()
    show(app)
    assert app.convo.talk is app.main


def test_what_you_had_in_the_sidebar_comes_back(app):
    bar = app.bar
    bar.open()
    show(app)
    bar._add_text("a long text", "Outlook")
    bar._set_input("half a thought")
    bar.close()
    talks_to(app, "What day is it?")
    assert app.asked[-1] == ["What day is it?"] and not bar.texts and draft(app) == ""  # sent at once, without that
    bar.close()
    show(app)
    bar.open()
    show(app)
    assert draft(app) == "half a thought" and bar._texts() == [("a long text", "Outlook")] and "In March." in log(app)


def test_calling_your_name(app):
    """'Hey Kapil?' makes way for what it wanted to say, and you can say yes when you see it later."""
    begun = []
    app.has_a_moment = lambda: (app.say_fixed("Hey Kapil?", call=True), app._bubble_text("Hey Kapil?", 0.01), False)[-1]
    app.proactive = lambda *what: begun.append(what)
    says(app, "Drink water.", "reminder")
    for _ in range(2):
        assert not app.may_start("checkin", 5)
        show(app)
    assert log(app) == "Drink water.\n\nHey Kapil?"
    app.called = (time.time() - 3600, *app.called[1:])
    app.bar.next_box.winfo_children()[0].invoke()
    work(app)
    assert begun == [("checkin", 5)]


def test_the_cross_stops_the_voice_and_the_listening(app):
    app._bubble_begin(call=True)
    app._bubble_text("Hey Kapil?", 5)
    show(app)
    app.bar._escape()  # the first Esc only stops the voice
    assert app.quiet and app.bar.shown
    app.quiet.clear()
    app.bar.close()
    app._bubble_text("More.", 0.1)
    app._bubble_end("Hey Kapil? More.")
    show(app)
    assert app.quiet and not app.bar.shown


def test_you_see_all_of_it_when_you_stop_the_voice(app):
    app._bubble_begin()
    app._bubble_text("Three tasks are due.", 60)
    show(app)
    assert "due" not in log(app)  # in step with the voice
    app._bubble_end("Three tasks are due. The first is the report.")
    show(app)
    assert log(app) == "Three tasks are due. The first is the report."


def test_it_is_as_high_as_what_is_in_it(app):
    def settle():
        for _ in range(5):
            show(app)
    says(app, "Hello.")
    settle()
    win = app.bar.win
    small, bottom = win.winfo_height(), win.winfo_rooty() + win.winfo_height()
    says(app, "word " * 60)
    settle()
    high = win.winfo_height()
    assert high > small and abs(win.winfo_rooty() + high - bottom) <= 1 and not app.bar.log_bar.winfo_manager()
    says(app, "word " * 600)
    settle()
    assert int(app.bar.out.cget("height")) == bubble.BUBBLE_LINES and app.bar.log_bar.winfo_manager()
    assert app.bar.out.yview()[1] == 1.0
    app.bar.open()
    settle()
    wide = win.winfo_width()
    app.bar.close()
    app.bar.open()
    settle()
    assert win.winfo_width() == wide > 600


def test_nothing_said_closes_it_unless_something_is_in_it(app):
    app.on_talk_start()
    show(app)
    assert app.bubble_is_open() and draft(app) == "Listening\u2026"
    app.drop_words()
    show(app)
    assert not app.bar_is_open() and app.convo.talk is app.main
    says(app, "How is it going?")
    app.on_talk_start()
    app.drop_words()
    show(app)
    assert app.bubble_is_open()


def test_with_the_sidebar_open_or_the_bubble_off_there_is_none(app):
    app.bar.open()
    says(app, "How is it going?")
    assert app.sidebar_is_open()
    app.bar.close()
    app.bubble_on = False
    says(app, "How is it going?")
    assert not app.bar_is_open()
    app.on_talk_start()
    show(app)
    assert app.sidebar_is_open()


def test_asking_for_another_conversation_in_it(app):
    talks_to(app, "What day is it?")
    app.toolbox.register(assistant.EarlierTalks(app.convo, lambda: True))
    types(app, "New conversation about the garden")
    assert app.bubble_is_open() and "garden" in app.bar.note.cget("text").lower() and app.convo.talk.name == "Garden"
    types(app, "When do I sow beans?")
    assert app.convo.find(app.convo.talk.id).name == "Garden" and "sow beans" in log(app)
    app.bar.close()
    assert app.convo.talk.name == "Garden"


def test_open_the_sidebar(app):
    talks_to(app, "What day is it?")
    types(app, "Open the sidebar")
    show(app)
    assert app.sidebar_is_open() and [t["content"] for t in app.convo.talk.turns] == ["What day is it?", "It's Friday."]


def presses_the_key(app, monkeypatch, selected=None):
    """Ctrl+Alt+Space, with this selected in Outlook."""
    monkeypatch.setattr(assistant.pasting, "grab_selection", lambda own_title: (selected, "Outlook" if selected else None))
    app.args.no_grab = False
    app.open_to_ask(grab=True)
    show(app)


def test_the_key_opens_the_bubble_to_type_in(app, monkeypatch):
    app.bar._set_input("a draft")
    presses_the_key(app, monkeypatch, "Could we move the call?")
    assert app.bubble_is_open() and app.fronts and draft(app) == ""
    assert app.bar.hint.cget("text") == "Ask Jarvis\u2026" and [t["name"] for t in app.bar.texts] == ["Outlook"]
    sent = []
    monkeypatch.setattr(app, "ask_message", lambda req, *_: sent.append(req) or {"role": "user", "content": req["instruction"]})
    types(app, "Make this shorter")
    assert "It's Friday." in log(app) and app.convo.talk.kind == "day" and "Could we move the call?" in str(sent[0])
    assert app.bar.hint.cget("text") == "Reply\u2026"
    app.bar.close()
    assert app.convo.talk is app.main and draft(app) == "a draft" and not app.bar.texts


def test_the_key_again_goes_on_in_the_sidebar(app, monkeypatch):
    typing = []
    monkeypatch.setattr(app.bar, "_has_keyboard", lambda: bool(typing))
    says(app, "How is it going?")
    app.fronts.clear()
    presses_the_key(app, monkeypatch)  # you're still in another app: now you can type your answer
    assert app.bubble_is_open() and app.fronts and "How is it going?" in log(app) and app.bar.hint.cget("text") == "Reply\u2026"
    types(app, "Halfway")
    assert app.convo.talk.kind == "day"
    typing.append(1)
    presses_the_key(app, monkeypatch)
    assert app.sidebar_is_open() and "Halfway" in log(app)
    presses_the_key(app, monkeypatch, "Some text")
    assert app.sidebar_is_open() and app.bar.texts


def test_the_key_twice_opens_the_conversation_you_were_in(app, monkeypatch):
    monkeypatch.setattr(app.bar, "_has_keyboard", lambda: True)
    presses_the_key(app, monkeypatch)
    presses_the_key(app, monkeypatch)
    assert app.sidebar_is_open() and app.convo.talk is app.main and "In March." in log(app)


def test_without_the_bubble_the_key_opens_the_sidebar(app, monkeypatch):
    app.bubble_on = False
    presses_the_key(app, monkeypatch, "Some text")
    assert app.sidebar_is_open() and app.bar.texts


def test_after_a_restart_you_are_back_where_you_were(app, home):
    talks_to(app, "What day is it?")
    again = Talks(home, "m", app.presence, "Jarvis")
    assert again.talk.id == app.main.id and len(again.of_today().turns) == 2


def test_a_question_stays_open_while_you_can_see_it():
    now = [100]

    class Feature:
        waiting = OpenQuestion(10, clock=lambda _: now[0])
    f = Feature()
    f.waiting = "Shall I?"
    now[0] = 109
    hold(f)
    now[0] = 118
    assert f.waiting == "Shall I?"
    now[0] = 130
    hold(f)
    assert f.waiting is None
