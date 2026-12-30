"""Finding files at any depth, by their dates and names, in several folders, and keeping up with what changes."""
import ctypes
import os
import sys
import time
from datetime import date, datetime, timedelta

import pytest

import filedates
import fileindex
from filehistory import FileHistory
from fileindex import FileIndex
from filing import Filing
from test_filing import ask, places
from workfolder import Refused, WorkFolders, labels

NOW = datetime(2026, 12, 29, 14, 45)  # a Tuesday


def made_at(path, when):
    """Windows also knows when a file was made, and Python can't set that."""
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.SetFileTime.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 3
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    ticks = int((when + 11644473600) * 10_000_000)   # 0.1 microseconds since 1601
    handle = kernel.CreateFileW(str(path), 0x100, 7, None, 3, 0, None)   # 0x100: to change its dates. 3: it's there already
    ok = kernel.SetFileTime(handle, wintypes.FILETIME(ticks & 0xFFFFFFFF, ticks >> 32), None, None)
    kernel.CloseHandle(handle)
    assert ok, ctypes.get_last_error()


def put(root, place, text="x", days_ago=0.0):
    path = root / place
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if days_ago:
        noon = datetime.combine(date.today(), datetime.min.time()) + timedelta(hours=12)
        when = (noon - timedelta(days=days_ago)).timestamp()
        os.utime(path, (when, when))
        if sys.platform == "win32":
            made_at(path, when)
    return path


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "2026"
    put(root, "12/29/PackagingEBOMv2.txt", "alpha")
    put(root, "12/28/deep/er/budget review.md", "costs", 1)
    put(root, "11/old plan.md", "zebra", 40)
    return root


@pytest.fixture
def f(tree):
    out = Filing([tree])
    out.typed = True
    return out


# ---------------------------------------------------------------- which days

@pytest.mark.parametrize("text, start, end", [
    ("Which files are created or modified today?", "2026-12-29", "2026-12-30"), ("Show me files from yesterday instead.", "2026-12-28", "2026-12-29"),
    ("List all modified files from last week.", "2026-12-21", "2026-12-28"), ("files changed this week", "2026-12-28", "2026-12-30"),
    ("what did I change in the last 3 days", "2026-12-27", "2026-12-30"), ("files from two weeks ago", "2026-12-14", "2026-12-21"),
    ("files modified since Friday", "2026-12-25", "2026-12-30"), ("files changed on December 20", "2026-12-20", "2026-12-21"),
    ("files created in November", "2026-11-01", "2026-12-01"), ("files changed last month", "2026-11-01", "2026-12-01"),
    ("documents edited on Tuesday", "2026-12-22", "2026-12-23"), ("files created on 2026-12-01", "2026-12-01", "2026-12-02")])
def test_days(text, start, end):
    got = filedates.asked(text, NOW)
    assert [f"{d:%Y-%m-%d}" for d in got[:2]] == [start, end]


def test_hours_and_what_is_no_date():
    assert filedates.asked("files changed in the last two hours", NOW)[0] == NOW - timedelta(hours=2)
    for text in ("What's in the 2026 folder?", "open the December folder", "the marketing plan", "Rename it to Monday notes", "What's inside the 12/ folder?"):
        assert filedates.asked(text, NOW) is None


# ---------------------------------------------------------------- what you ask

def test_the_question_from_the_screenshot(f):
    said = ask(f, "Which files are created or modified today?", "list_files")
    assert "12/29/PackagingEBOMv2.txt" in said and "budget" not in said and "today" in said
    # the model may also take the day for a folder, or for something to search for
    assert "PackagingEBOMv2" in ask(f, "Which files were changed today?", "list_files", folder="today")
    assert "PackagingEBOMv2" in ask(f, "Which files were changed today?", "search_files", words="files changed today")
    said = ask(f, "Show me files from yesterday instead.", "list_files")
    assert "12/28/deep/er/budget review.md" in said and "EBOM" not in said
    assert "budget" in f.command("and yesterday?") and "EBOM" in f.command("what about today?") and f.command("and the weather today?") is None
    assert "No files" in ask(f, "Which files were changed three days ago?", "list_files") and f.meant("Show me files from yesterday instead.")


def test_everything_below_a_folder_is_listed(f):
    said = ask(f, "What files do I have?", "list_files")
    assert "3 files" in said and "12/28/deep/er/budget review.md" in said
    said = ask(f, "What's inside the 12/ folder?", "list_files", folder="12/")
    assert "2 files" in said and "old plan" not in said
    assert "PackagingEBOMv2" in ask(f, "What's my latest file?", "list_files").split("\n")[1]


def test_many_files_are_summed_up(f, tree):
    for n in range(60):
        put(tree, f"10/part{n % 3}/note {n}.md", days_ago=50)
    said = ask(f, "What files do I have?", "list_files")
    assert "63 files" in said and "10/ (60 files)" in said and said.count("\n") < 20 and "PackagingEBOMv2" in said.split("The latest ones")[1]
    f.typed = False
    assert len(ask(f, "What files do I have?", "list_files")) < 250


def test_finding_by_a_part_of_the_name(f):
    f.folder.read = lambda entry: pytest.fail("a name is enough")
    for text, words in (("Find the ebom file", "ebom"), ("Which files have packaging in their name?", "packaging"), ("Where is my budget review?", "budget review"), ("Find files with EBOMv in the name", "EBOMv")):
        assert "in the name" in ask(f, text, "search_files", words=words)
    assert "No file has" in ask(f, "Any file called zebra?", "search_files", words="zebra")


def test_searching_text_goes_all_the_way_down(f):
    assert "11/old plan.md" in ask(f, "Which files mention zebra?", "search_files", words="zebra")
    assert "budget review" in ask(f, "Which files from yesterday mention costs?", "search_files", words="costs")
    assert "nothing" in ask(f, "Which files from today mention costs?", "search_files", words="costs")


def test_folders_with_the_same_name_are_asked_about(f, tree):
    put(tree, "11/29/x.txt")
    assert "Which one" in ask(f, "What's in the 29 folder?", "list_files", folder="29")
    assert "PackagingEBOMv2" in f.command("12/29")
    ask(f, "Move the old plan to the 29 folder", "move_files", files=["old plan"], folder="29")
    f.command("the first one")
    assert {"11/29/old plan.md", "12/29/old plan.md"} & places(tree)


# ---------------------------------------------------------------- several folders

@pytest.fixture
def two(tree, tmp_path):
    put(tmp_path / "Notes", "ideas.txt", "gamma")
    out = Filing([tree, tmp_path / "Notes"])
    out.typed = True
    return out


def test_several_folders(two, tree, tmp_path):
    said = ask(two, "What files do I have?", "list_files")
    assert "4 files" in said and "2026/12/29/PackagingEBOMv2.txt" in said and "Notes/ideas.txt" in said
    assert "1 file" in ask(two, "What's in Notes?", "list_files", folder="Notes")
    assert "Notes/ideas.txt" in ask(two, "Which files mention gamma?", "search_files", words="gamma")
    ask(two, "Move the ideas to 2026", "move_files", files=["ideas"], folder="2026")
    assert "ideas.txt" in places(tree)
    ask(two, "undo that")
    ask(two, "Move the ideas to Drafts", "move_files", files=["ideas"], folder="Drafts")  # a new folder comes where the file is
    assert places(tmp_path / "Notes") == {"Drafts/ideas.txt"}
    ask(two, "Create a file called x in Notes", "create_file", name="x", folder="Notes")
    assert (tmp_path / "Notes/x.md").exists()


def test_the_picked_folders_stay_where_they_are(two, tree):
    assert "leave those" in ask(two, "Rename Notes to Old", "rename_file", file="Notes", new_name="Old")
    for place in ("Elsewhere/x.txt", "../2026/12", "Notes/../2026/x", "", "Notes/../../secret"):
        with pytest.raises(Refused):
            two.folder.path(place)


def test_two_folders_with_the_same_name(tmp_path):
    assert list(labels([tmp_path / "a/Docs", tmp_path / "b/Docs"])) == ["Docs", "Docs (b)"] and list(labels([tmp_path / "Docs"])) == [""]


# ---------------------------------------------------------------- the index

def test_its_own_changes_are_known_at_once(tree):
    f = Filing([tree])
    f.folder.index = index = FileIndex(f.folder, watch=False)
    index.look()
    index.look = lambda: None
    ask(f, "Create a file called x in New/Deep", "create_file", name="x", folder="New/Deep")
    ask(f, "Rename the 12 folder to December", "rename_file", file="12", new_name="December")
    known = {e.place for e in index.entries()}
    assert known ^ {e.place for e in f.folder.scan()} == set()
    assert "December/28/deep/er/budget review.md" in known
    assert "New/Deep/x.md" in known, " ".join(known)
    ask(f, "undo that")
    assert {e.place for e in index.entries()} == {e.place for e in f.folder.scan()} and "budget review" in index.all_names()


def test_what_changes_during_a_look_is_not_lost(tree):
    folders = WorkFolders([tree])
    index = FileIndex(folders, watch=False)
    scan = folders.scan

    def slow(below=None, **more):
        out = scan(below, **more)
        if below is None:
            put(tree, "late.txt")
            index.refresh("late.txt")
        return out
    folders.scan = slow
    index.look()
    assert "late.txt" in index.found


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows tells what changes")
def test_windows_tells_what_changes(tree, tmp_path, monkeypatch):
    pytest.importorskip("win32file")
    f = Filing([tree], history=FileHistory(tmp_path / "h.json"), watch=True)
    index = f.folder.index
    index.entries()
    until = time.time() + 10
    while not index._told() and time.time() < until:
        time.sleep(0.05)
    assert index._told()
    monkeypatch.setattr(index, "look", lambda: None)

    def settles(check):
        end = time.time() + 10
        while not check({e.place for e in index.entries()}) and time.time() < end:
            time.sleep(0.05)
        assert check({e.place for e in index.entries()})
    # (all in new folders: Wine, where this can be tried without Windows, says nothing about ones that were there)
    put(tree, "13/30/new.txt")
    settles(lambda p: "13/30/new.txt" in p)
    os.rename(tree / "13/30/new.txt", tree / "13/30/newer.txt")
    settles(lambda p: "13/30/newer.txt" in p and "13/30/new.txt" not in p)
    put(tree, "13/30/more.txt")
    settles(lambda p: "13/30/more.txt" in p)
    os.remove(tree / "13/30/newer.txt")
    settles(lambda p: "13/30/newer.txt" not in p)
    os.rename(tree / "13", tree / "Dec")
    settles(lambda p: "Dec/30/more.txt" in p and "13/30/more.txt" not in p)
    f.close()
    time.sleep(1.5)
    os.rename(tree, tmp_path / "gone")  # it let go of the folder


def test_it_looks_again_when_nothing_was_told_for_a_while(tree):
    folders = WorkFolders([tree])
    index = FileIndex(folders, watch=False)
    index.watched = set(folders.roots)
    index.look()
    put(tree, "12/untold.txt")
    assert "12/untold.txt" not in {e.place for e in index.entries()}
    index.looked -= fileindex.SURE + 1
    assert "12/untold.txt" in {e.place for e in index.entries()}


# ---------------------------------------------------------------- on which days a file changed

def with_history(tree, tmp_path):
    return Filing([tree], history=FileHistory(tmp_path / "history.json"))


def test_days_before_the_last_change_are_kept(tree, tmp_path):
    f, today = with_history(tree, tmp_path), date.today()
    put(tree, "12/28/deep/er/budget review.md", "more costs")  # it was changed yesterday, and is again today
    f.folder.index.look()
    os.rename(tree / "12/28/deep/er/budget review.md", tree / "11/final.md")  # by hand, in Explorer
    f.folder.index.look()
    f.close()
    f = with_history(tree, tmp_path)  # after a restart
    got = {c.place: c for c in f.changes(today - timedelta(days=14))}
    assert set(got) == {"11/final.md", "12/29/PackagingEBOMv2.txt"}
    assert got["11/final.md"].days[-2:] == [today - timedelta(days=1), today] and got["11/final.md"].root == str(tree)
    assert f.text_of(got["11/final.md"]) == "more costs" and not got["11/final.md"].at_once
    assert [c.place for c in f.changes(today - timedelta(days=1), today - timedelta(days=1))] == ["11/final.md"]
    f.typed = True
    assert "final.md" in ask(f, "Which files were changed yesterday?", "list_files")
    assert Filing(None).changes(today) == []


def test_an_archive_is_no_work(tree, tmp_path):
    for n in range(25):
        put(tree, f"unpacked/{n}.txt", days_ago=2)
    f = with_history(tree, tmp_path)
    got = {c.place: c.at_once for c in f.changes(date.today() - timedelta(days=2), date.today() - timedelta(days=1))}
    assert got.pop("12/28/deep/er/budget review.md") is False and len(got) == 25 and all(got.values())


def test_a_copy_does_not_take_over_the_days(tree, tmp_path):
    f = with_history(tree, tmp_path)
    old = tree / "12/28/deep/er/budget review.md"
    put(tree, "copy.md", "costs", 1)
    f.folder.index.look()
    assert f.history.of(old) and f.history.of(tree / "copy.md")


def test_a_broken_history_starts_again(tmp_path):
    (tmp_path / "history.json").write_text("[oops")
    assert FileHistory(tmp_path / "history.json").files == {}


def test_a_large_folder_stays_quick(tmp_path):
    folders = WorkFolders([tmp_path])
    from workfolder import Entry
    index = folders.index = FileIndex(folders, watch=False)
    index._set({p: Entry(p, False, 1.0, 1) for p in (f"dir{n % 500}/project report {n} draft.docx" for n in range(100_000))} | {"dir1/EBOM packaging.docx": Entry("dir1/EBOM packaging.docx", False, 2.0, 1)})
    index.ready.set()
    index.looked, index.took = time.time(), 100
    f = Filing(None)
    f.folder, f.typed = folders, True
    f.about("warm up the list")
    started = time.time()
    f.about("How should I prepare the packaging review tomorrow?")
    assert "EBOM packaging" in ask(f, "Find the packaging file", "search_files", words="packaging")
    assert time.time() - started < 3 and fileindex.AGAIN_AFTER


def test_what_the_model_adds_does_not_count(f, tree):
    assert "PackagingEBOM" in ask(f, "Did I edit any documents today?", "list_files", kind="word documents")
    put(tree, "notes 2026-12-14.txt", "minutes", 90)
    assert "notes 2026-12-14" in ask(f, "Find my notes from December 14", "search_files", words="notes December 14") or date.today().year != 2026
    assert ask(f, "What's in my old plan file?", "list_files", folder="old plan") is None and f.take().text == "zebra"
    f.choose = lambda *a, **k: {"files": [{"number": 1, "folder": "Meetings"}]}
    assert "Shall I go ahead" in f.command("My folder is a mess, please sort it out")
    assert "4 files" in f.command("How many files are in there?")


def test_questions_about_dates_alone_need_no_model(f, tree):
    for text in ("Which files are created or modified today?", "Anything new in my files today?", "Show everything I edited today", "What are the latest files?"):
        assert "PackagingEBOMv2.txt" in f.command(text), text
    assert "budget review" in f.command("Show me files from yesterday instead.")
    assert "budget review" in f.command("List all modified files from last week.") or date.today().weekday() != 0
    for text in ("Make a new file today", "Create a file for today", "What did I do yesterday?", "Which files mention the budget since Monday?", "What changed in the plan today?",
                 "Read the latest file", "Move the files from yesterday to Archive"):
        assert f.command(text) is None, text
    f.listed = (0, "", "")
    assert f.command("Anything new today?") is None
