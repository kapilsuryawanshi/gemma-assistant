"""What's attached stays with its conversation: the quick bar and the conversations together, in a real (but unseen) window."""
import types

import pytest

import assistant
import talks

tk = pytest.importorskip("tkinter")
import quickbar  # noqa: E402

SHOT = "pasted picture"


@pytest.fixture
def app(home, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs a screen")
    root.withdraw()
    monkeypatch.setattr(quickbar, "bring_to_front", lambda _win: None)
    home.user_name = lambda: "Kapil"

    def start():
        """The assistant, started (again)."""
        a = object.__new__(assistant.Assistant)
        a.home, a.name, a.awaiting, a.picked, a.called, a.shown_talk, a.read_due = home, "Jarvis", 0.0, 0.0, None, None, False
        a._no_suggestions = lambda: None
        a.presence = types.SimpleNamespace(note=print, face=None)
        a.convo = talks.Talks(home, "m", a.presence, "Jarvis", on_change=a._page_changed)
        a.bar = quickbar.QuickBar(root, root, on_submit=lambda r: a.requests.append(r), on_talk=a.on_bar_talk, on_open=lambda *_: a._show_talks(reload=True))
        a.requests = []
        a.presence.face = types.SimpleNamespace(bar_conversations=a.bar.conversations, bar_check_room=lambda: None, bar_open=types.SimpleNamespace(is_set=lambda: False))
        a.bar.open()
        return a
    a = start()
    a.start = start
    yield a
    root.destroy()


def ask(a, question):
    a.bar.submit(question)
    a.bar.stream("An answer.")
    a.bar.done()
    r = a.requests[-1]
    a._bar_messages({"role": "user", "content": f"[note]\n\n{question}\n--- Text from {r['source']} ---\n{r['context'] or ''}", "images": r["images"]},
                    {"role": "assistant", "content": "An answer."}, bool(r["context"] or r["images"]), talk=a.convo.talk, shown=question)
    return r


def has(a):
    return [(t["name"], t["sent"]) for t in a.bar.texts], [bool(im[2]) for im in a.bar.images]


def attach(a):
    from PIL import Image
    a.bar._add_text("The offer", "Offer.pdf", "3 pages")
    a.bar._add_text("The plan", "Plan.docx", "")
    a.bar._add_image(Image.new("RGB", (9, 9)), SHOT)


ALL = ([("Offer.pdf", True), ("Plan.docx", True)], [True])


def test_they_are_there_after_closing_the_bar(app):
    attach(app)
    ask(app, "Compare")   # the first question of a new conversation
    app.bar.close()
    app.bar.open()
    assert has(app) == ALL and len(app.bar.attach_box.winfo_children()) == 3


def test_each_conversation_has_its_own(app):
    attach(app)
    ask(app, "Compare")
    first = app.convo.talk.id
    app.bar._new_pressed()
    assert has(app) == ([], [])
    app.bar._add_text("Notes", "Notes.txt", "")
    ask(app, "Summarize")
    app.on_bar_talk("select", first)
    assert has(app) == ALL
    follow_up = ask(app, "And the price?")
    assert not follow_up["context"] and not follow_up["images"] and follow_up["files"][0] == ("The offer", "Offer.pdf")


def test_they_are_there_after_a_restart(app):
    attach(app)
    ask(app, "Compare")
    again = app.start()
    assert has(again) == (ALL[0], [False])   # the model doesn't have the picture any more, so it goes along again
    r = ask(again, "What's on the picture?")
    assert len(r["images"]) == 1 and not r["context"] and has(again) == ALL


def test_taking_one_off_and_what_was_not_sent(app):
    attach(app)
    ask(app, "Compare")
    first = app.convo.talk.id
    app.bar._remove_text(app.bar.texts[0])
    app.bar._add_text("New", "New.txt", "")
    app.bar._new_pressed()
    assert has(app) == ([("New.txt", False)], [])   # not sent yet: it comes along
    app.on_bar_talk("select", first)
    assert has(app)[0] == [("Plan.docx", True), ("New.txt", False)]


def test_moving_merging_and_deleting(app):
    app.bar._add_text("Notes", "Notes.txt", "")
    ask(app, "Summarize")
    first = app.convo.talk.id
    app.bar._add_text("The offer", "Offer.pdf", "3 pages")
    ask(app, "What does it cost?")
    app.on_bar_talk("move")
    second = app.convo.talk.id
    assert second != first and has(app)[0] == [("Offer.pdf", True)]
    app.on_bar_talk("merge", second, first)
    assert app.convo.talk.id == first and {n for n, _ in has(app)[0]} == {"Notes.txt", "Offer.pdf"}
    assert not (app.convo.attachments / f"{second}.attached.json").exists()
    app.on_bar_talk("delete", first)
    assert has(app) == ([], []) and not list(app.convo.attachments.iterdir()) and (app.convo.deleted / f"{first}.attached.json").exists()
