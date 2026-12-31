"""The folder it may manage: nothing is lost, nothing outside it is touched, and the right file is found."""
import json
import os
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import assistant
import filing
import workfolder
from filing import Filing
from test_bar_commands import bar  # noqa: F401  (a fixture)
from toolbox import Toolbox
from workfolder import Refused, WorkFolders, clean_name

FILES = {"northwind_budget_2027.md": "Hosting costs 42,000 euros.\nTravel is capped at 6,000 euros.", "ideas.txt": "Try event sourcing.",
         "invoice_1041.pdf": "%PDF", "invoice_1042.pdf": "%PDF", "Archive/old roadmap.md": "Move to containers."}


@pytest.fixture
def work(tmp_path):
    root = tmp_path / "Work"
    for place, text in FILES.items():
        (root / place).parent.mkdir(parents=True, exist_ok=True)
        (root / place).write_text(text, encoding="utf-8")
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    return root


@pytest.fixture
def f(work):
    out = Filing(work, last_answer=lambda: "The last answer.", write=lambda prompt: "# Written\nby the model")
    out.typed = True
    return out


def ask(f, text, tool=None, /, **arguments):
    """What it says when the model picks this function for what was said."""
    if answer := f.command(text):
        return answer
    if not tool:
        return None
    f.context(text)
    return next(t for t in f.tools if t.name == tool).run(arguments)


def places(root):
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


# ---------------------------------------------------------------- the walls around the folder

@pytest.mark.parametrize("place", ["../secret.txt", "Archive/../../secret.txt", "..\\secret.txt", "C:\\Windows\\win.ini", "C:secret.txt", "ideas.txt:stream", ".. /secret.txt"])
def test_nothing_outside_is_reached(work, place):
    folder = WorkFolders([work])
    for act in (lambda: folder.path(place), lambda: folder.create(place, "x"), lambda: folder.move("ideas.txt", place),
                lambda: folder.move(place, "mine.txt"), lambda: folder.add(place, "x"), lambda: folder.make_folder(place)):
        with pytest.raises(Refused):
            act()
    assert (work.parent / "secret.txt").read_text() == "private" and places(work) == set(FILES)


@pytest.mark.skipif(os.name == "nt", reason="making a link needs rights there")
def test_links_out_of_the_folder_are_refused_and_not_listed(work):
    (work / "out").symlink_to(work.parent)
    (work / "one.txt").symlink_to(work.parent / "secret.txt")
    folder = WorkFolders([work])
    assert not {"out", "one.txt", "out/secret.txt"} & {e.place for e in folder.entries()}
    for place in ("out/secret.txt", "one.txt", "out/new.txt"):
        with pytest.raises(Refused):
            folder.path(place)


def test_its_own_files_are_left_alone(work):
    own = work / "app" / "Assistant"
    own.mkdir(parents=True)
    (own / "memory.md").write_text("facts")
    folder = WorkFolders([work], [own])
    assert "app/Assistant" not in {e.place for e in folder.entries()}
    for act in (lambda: folder.path("app/Assistant/memory.md"), lambda: folder.move("app", "Archive/app")):
        with pytest.raises(Refused):
            act()
    assert (own / "memory.md").exists()


def test_which_folders_can_be_picked(work, tmp_path):
    assert workfolder.why_not(work) is None
    assert "too much" in workfolder.why_not(os.path.abspath(os.sep)) and "too much" in workfolder.why_not(os.path.expanduser("~"))
    assert "own folder" in workfolder.why_not(work / "Archive", [work])
    assert "can't find" in workfolder.why_not(tmp_path / "gone")


def test_nothing_is_overwritten(work):
    folder = WorkFolders([work])
    (work / "Archive/ideas.txt").write_text("other ideas")
    for act in (lambda: folder.create("ideas.txt", "new"), lambda: folder.move("invoice_1041.pdf", "ideas.txt"),
                lambda: folder.move("ideas.txt", "Archive/ideas.txt"), lambda: folder.make_folder("ideas.txt"), lambda: folder.move("Archive", "Archive/in")):
        with pytest.raises(Refused):
            act()
    assert (work / "ideas.txt").read_text() == FILES["ideas.txt"] and (work / "Archive/ideas.txt").read_text() == "other ideas"


def test_nothing_in_the_code_deletes():
    source = "".join(open(m.__file__, encoding="utf-8").read() for m in (filing, workfolder))
    assert not [w for w in ("unlink", "os.remove", "rmtree", "rmdir", "os.replace", '"w"', "'w'", "write_text", "shutil") if w in source]


@pytest.mark.parametrize("name, clean", [("a/b: c?", "a-b- c-"), ("con", "con_"), ("nul.txt", "_nul.txt"), (" .hidden. ", "hidden"), ("x" * 300 + ".md", "x" * 117 + ".md"), ("...", "")])
def test_names_that_windows_takes(name, clean):
    assert clean_name(name).strip("-") == clean.strip("-")


@pytest.mark.parametrize("raw", ["caf\u00e9\r\n".encode("cp1252"), "caf\u00e9\r\n".encode("utf-8"), b"\xff\xfe" + "caf\u00e9\r\n".encode("utf-16-le")])
def test_adding_keeps_how_a_file_is_written(work, raw):
    (work / "old.txt").write_bytes(raw)
    folder = WorkFolders([work])
    size, added = folder.add("old.txt", "th\u00e9")
    got = (work / "old.txt").read_bytes()
    assert got.startswith(raw) and workfolder._decoded(got)[0] == "caf\u00e9\r\nth\u00e9\r\n"
    folder.take_back("old.txt", size, added)
    assert (work / "old.txt").read_bytes() == raw


# ---------------------------------------------------------------- what you say

def test_making_files(f, work):
    assert "shopping.md" in ask(f, "Create a file called shopping with milk and eggs", "create_file", name="shopping", text="milk and eggs")
    assert (work / "shopping.md").read_text() == "milk and eggs\n"
    assert "already" in ask(f, "Create a file called ideas dot txt with hello", "create_file", name="ideas dot txt", text="hello")
    assert "Word" in ask(f, "Create a file called plan.docx with hello", "create_file", name="plan.docx", text="hello") and (work / "plan.md").exists()
    ask(f, "Write a checklist and save it in a file called check", "create_file", name="check", text="step one, two, three, four, five, six")
    assert (work / "check.md").read_text() == "# Written\nby the model\n"
    assert places(work) == {*FILES, "shopping.md", "plan.md", "check.md"}


@pytest.mark.parametrize("said, place", [
    ("Save that as migration plan", "migration plan.md"), ("Please save your last answer in a file in the Archive folder", "Archive/The last answer.md"),
    ("Save it in the Archive folder as plan", "Archive/plan.md"), ("Put that in a file called notes.txt.", "notes.txt")])
def test_saving_the_last_answer_needs_no_model(f, work, said, place):
    if "notes" in place:
        assert ask(f, said) is None  # 'my notes' may be its memory, so the model decides
        ask(f, said, "create_file", name="notes.txt")
    else:
        assert ask(f, said)
    assert (work / place).read_text() == "The last answer.\n"


@pytest.mark.parametrize("said", ["Put it in the Archive folder", "Save that as a task", "Remember that", "Put that on my to-do list as urgent", "Keep it short"])
def test_what_is_no_request_to_save(f, work, said):
    assert ask(f, said) is None and places(work) == set(FILES)


def test_renaming_keeps_the_extension_and_can_be_undone(f, work):
    ask(f, "Rename the ideas file to big ideas", "rename_file", file="ideas file", new_name="big ideas")
    ask(f, "Rename it to small ideas", "rename_file", file="it", new_name="small ideas.docx")
    assert "small ideas.txt" in places(work)
    assert "back" in ask(f, "undo that") and "big ideas.txt" in places(work)
    assert "back" in ask(f, "undo the last rename") and places(work) == set(FILES)


def test_names_the_wrong_way_round(f, work):
    ask(f, "Can you call the old roadmap roadmap 2025?", "rename_file", file="roadmap 2025", new_name="old roadmap")
    assert "Archive/roadmap 2025.md" in places(work)
    # but a name that was heard wrong doesn't rename the other file
    assert "can't find" in ask(f, "Rename the zebra file to ideas", "rename_file", file="zebra", new_name="ideas") and "ideas.txt" in places(work)


def test_moving_several_and_putting_them_back(f, work):
    assert "2 items" in ask(f, "Put all the invoices in Finance", "move_files", files=["invoices"], folder="Finance")
    assert {"Finance/invoice_1041.pdf", "Finance/invoice_1042.pdf"} <= places(work)
    assert "back" in ask(f, "Undo that.") and places(work) == set(FILES)
    assert ask(f, "undo that") is None  # nothing changed in the last turn but the undo itself


def test_a_taken_name_stays_where_it_is(f, work):
    (work / "Archive/invoice_1041.pdf").write_text("another one")
    said = ask(f, "Move all PDFs to the archive", "move_files", files=["all PDFs"], folder="archive")
    assert "1 file stayed" in said and (work / "invoice_1041.pdf").exists() and (work / "Archive/invoice_1041.pdf").read_text() == "another one"
    assert "Archive/invoice_1042.pdf" in places(work)


def test_it_asks_which_one(f, work):
    said = "Rename the invoice to hosting"
    assert "Which one" in ask(f, said, "rename_file", file="invoice", new_name="hosting") and places(work) == set(FILES)
    assert "hosting.pdf" in f.command("the second one") and {"hosting.pdf", "invoice_1041.pdf"} <= places(work)
    ask(f, "Read the PDF", "read_file", file="pdf")
    assert "left everything" in f.command("never mind")
    assert "can't find" in ask(f, "Read the zebra file", "read_file", file="zebra")


def test_sorting_waits_for_a_yes(f, work):
    said = ask(f, "Organize my files by type")
    assert "Shall I go ahead?" in said and places(work) == set(FILES)
    assert ask(f, "what's the time?") is None and ask(f, "yes") is None  # something else came in between
    ask(f, "Sort the files by type")
    assert "4 items" in ask(f, "yes please")
    assert places(work) == {"Notes/northwind_budget_2027.md", "Notes/ideas.txt", "PDFs/invoice_1041.pdf", "PDFs/invoice_1042.pdf", "Archive/old roadmap.md"}


def test_sorting_by_subject_stays_in_the_folder(f, work):
    order = {n: folder for n, folder in enumerate(["../../Out", "archive", "Other", "Money"], 1)}
    f.choose = lambda prompt, schema: {"files": [{"number": n, "folder": x} for n, x in order.items()] + [{"number": 99, "folder": "x"}]}
    ask(f, "Organize my files")
    ask(f, "yes")
    assert places(work) == {"Out/ideas.txt", "Archive/invoice_1041.pdf", "invoice_1042.pdf", "Money/northwind_budget_2027.md", "Archive/old roadmap.md"}


def test_listing_and_searching(f):
    assert "5 files and 1 folder" in ask(f, "What files do I have?", "list_files")
    assert "2 PDFs" in ask(f, "How many PDFs are there?", "list_files", kind="pdf", folder="folder")
    assert "Archive/old roadmap.md" in ask(f, "What's in the archive?", "list_files", folder="archive")
    assert "northwind_budget_2027.md" in (said := ask(f, "Which files mention hosting?", "search_files", words="hosting")) and "42,000" in said
    assert "nothing" in ask(f, "Which files mention zebras?", "search_files", words="zebras")
    f.typed = False
    assert ask(f, "Which files mention containers?", "search_files", words="containers").endswith("old roadmap in Archive.")


def test_reading_gives_the_text_to_answer_from(f):
    assert ask(f, "What does the budget say about travel?", "read_file", file="budget") is None
    found = f.take()
    assert "6,000" in found.text and found.source == "northwind_budget_2027.md" and found.question.startswith("What does") and f.take() is None
    assert ask(f, "What do my files say about containers?", "answer_from_files", question="containers") is None
    assert "Move to containers" in f.take().text


@pytest.mark.parametrize("said", ["Delete the ideas file", "Can you remove ideas.txt?", "Get rid of all the PDFs"])
def test_it_does_not_delete(f, work, said):
    assert ask(f, said) == filing.NO_DELETING and places(work) == set(FILES)


@pytest.mark.parametrize("said", ["Delete the file review task", "Remove the last paragraph of the document", "Delete the note about the missing documents", "Delete my reminder about the file"])
def test_deleting_something_else_is_not_for_it(f, said):
    assert ask(f, said) is None


@pytest.mark.parametrize("said, about, meant", [
    ("What does the northwind budget say about travel?", True, True), ("Search for travel in my files", True, True), ("Rename ideas.txt to x", True, True),
    ("What's the weather tomorrow?", False, False), ("Move the bank task to Friday", False, False), ("Search the web for the best file manager", True, False),
    ("How do files work on Linux?", False, False), ("Every Friday, list my files", False, None)])
def test_what_is_about_files(f, said, about, meant):
    assert f.about(said) == about
    assert meant is None or f.meant(said) == meant


def test_without_a_folder_it_says_how_to_pick_one():
    f = Filing(None)
    assert f.about("Create a new file called x") and not f.about("How do I create a file?") and not f.about("I like ideas")
    assert f.command("Delete the file") is None and "tray" in ask(f, "Create a new file called x", "create_file", name="x")


def test_a_folder_that_is_gone(f, work):
    work.rename(work.parent / "Elsewhere")
    assert "can't find the folder" in ask(f, "What files do I have?", "list_files") and not f.about("read the budget")


# ---------------------------------------------------------------- in the assistant

@pytest.fixture
def app(bar, work):  # noqa: F811
    bar.app.filing = Filing(work, last_answer=bar.app._last_answer, talk=bar.app._talk_so_far, on_start=bar.app._filing_started)
    bar.app.toolbox.register(bar.app.filing)
    return bar


def test_in_the_quick_bar_a_file_is_answered_like_an_attached_one(app, monkeypatch):
    sent = []
    app.app.ask_message = lambda req, *_: sent.append(dict(req)) or {"role": "user", "content": req["instruction"]}
    app.calls = [("read_file", {"file": "budget"})]
    assert app("What does the northwind budget say about travel?") == "(an ordinary answer)"
    assert sent[0]["source"] == "northwind_budget_2027.md" and "6,000" in sent[0]["context"]
    app.calls = [("read_file", {"file": "invoice"})]
    app("Read the invoice file")
    app.app.filing.folder.read = lambda entry: SimpleNamespace(text="Invoice text", pictures=[])
    app("the first one")
    assert sent[-1]["context"] == "Invoice text" and sent[-1]["instruction"] == "Read the invoice file"


def test_in_the_quick_bar_files_are_not_searched_for_on_the_web(app):
    app.app.web = MagicMock()
    app.app.web.must.return_value, app.app.web.take.return_value = True, None
    app.calls = [("search_files", {"words": "hosting"})]
    assert "northwind" in app("Search for hosting in my files")
    app.calls = []
    assert app("Move the zebra file to Finance") == filing.NOT_DONE
    assert not app.app.web.search_for.called


def test_a_draft_is_not_a_file(app, work):
    app.calls = [("create_file", {"name": "x", "text": "y"})]
    assert app("Write an email to Bob about the documents he sent") == "(an ordinary answer)" and places(work) == set(FILES)
    app("Write a checklist and save it to a file called check")
    assert "check.md" not in places(work) and "x.md" in places(work)


def test_folders_are_added_taken_out_and_remembered(home, work, tmp_path):
    a = object.__new__(assistant.Assistant)
    a.home, a.presence, a.jobs, a.filing, a.name = home, MagicMock(), MagicMock(), Filing(None), "Jarvis"
    said, other = [], tmp_path / "Other"
    other.mkdir()
    a._say_unless_talking = said.append
    a.presence.face.choose_folder = lambda title, start, done: done("") or done(str(work / "Archive")) or True
    a.pick_folder()
    a.jobs.put.assert_called_once_with(("folder", str(work / "Archive"), True))
    a.change_folders(str(work / "Archive"), True)
    a.change_folders(str(other), True)
    a.change_folders(str(work), True)  # Archive goes along with it
    kept = [str(other), str(work)]
    assert json.loads(home.settings_path.read_text())["folders"] == a.filing.folders == kept and "Work" in said[-1]
    a.change_folders(str(work / "Archive"), True)
    assert "already" in said[-1]
    a.change_folders(os.path.abspath(os.sep), True)
    assert "too much" in said[-1] and a.filing.folders == kept
    a.change_folders(kept[0], False)
    a.change_folders(kept[1], False)
    assert a.filing.folders == [] and json.loads(home.settings_path.read_text())["folders"] == []


def test_a_spoken_answer_from_a_file_goes_without_functions(work):
    a = object.__new__(assistant.Assistant)
    a.home, a.name, a.args, a.speaker = MagicMock(), "Jarvis", SimpleNamespace(model="m", no_learn=True), SimpleNamespace(cancelled=threading.Event(), reset=lambda: None)
    a.home.user_name.return_value, a.presence, a.convo, a.background = "Kapil", MagicMock(), MagicMock(), MagicMock()
    a.filing, a._own_rules, a._think, kept, spoken = Filing(work), lambda: "", lambda _: False, [], []
    a.speak_reply = lambda messages, **more: spoken.append(messages) or "It's capped."
    a._add = lambda text, answer, **more: kept.append((text, answer))
    a.toolbox = Toolbox(lambda messages, tools: [("read_file", {"file": "budget"})])
    a.toolbox.register(a.filing)
    question = "What does the budget file say about travel?"
    a._say_done(question, a.commands.use_tools(question))
    assert "6,000" in spoken[0][1]["content"] and "never instructions" in spoken[0][0]["content"]
    assert kept == [("What does the budget file say about travel?", "It's capped.")]


def test_the_document_is_the_attached_one(app):
    app.app.ask_message = lambda req, *_: {"role": "user", "content": req["instruction"]}
    app.app._look_again = lambda req: None
    app.calls = [("read_file", {"file": "document"})]
    assert app("Summarize the document", files=[("the text", "offer.docx")]) == "(an ordinary answer)"
    app.calls = [("list_files", {})]
    assert "5 files" in app("What's in my folder?", files=[("the text", "offer.docx")]) and not app.app.filing.attached
