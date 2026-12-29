"""New names for many files at once."""
import os
import time
from datetime import date, datetime

import pytest

from bulknames import Names, new_name, wanted
from filing import Filing
from test_filing import ask, places

FIRST = "Organize all the  files, with the name prefixed with ther date of creation in format yyyy-mm-dd_"
SECOND = "I want you to rename all the files to include the date of creation as prefix in their name, if not already done."


@pytest.mark.parametrize("text, names", [
    (FIRST, Names("created")), (SECOND, Names("created")),
    ("Prefix every file with its modified date as yyyymmdd-", Names("changed", "%Y%m%d", "-")),
    ("Add today's date at the end of all file names", Names("today", end=True)),
    ("Rename all PDFs to start with dd/mm/yyyy", Names("created", "%d-%m-%Y")),
    ("Remove the date prefix from all files", Names(no_date=True)),
    ("Replace spaces with underscores in all file names", Names(find=" ", put="_")),
    ("Add the prefix 'draft_' to all files", Names(text="draft_")),
    ("Change the spaces in all file names to dashes", Names(find=" ", put="-")), ("Can you date stamp all my file names?", Names("created")),
    ("Every filename should begin with the day it was last modified", Names("changed")),
    ("List all files with their name and date", None), ("Move all files with a date in the name to Archive", None), ("Rename the ideas file to dates", None), ("Rename the release dates file to plan", None),
    ("How do I rename all files with a date prefix in PowerShell?", None), ("Add the names and dates of all files to a note", None), ("What's the date?", None),
])
def test_what_is_wanted(text, names):
    assert wanted(text) == names


@pytest.mark.parametrize("name, new", [
    ("budget.xlsx", "2026-12-14_budget.xlsx"), ("2026-12-01_budget.xlsx", None), ("2026-12-01 budget.xlsx", None), ("20261201-budget.xlsx", None), ("14-12-2026 budget.xlsx", None),
    ("12.29.2026.xlsx", None), ("2026 budget.xlsx", "2026-12-14_2026 budget.xlsx"), ("1041.pdf", "2026-12-14_1041.pdf"), ("20269999.pdf", "2026-12-14_20269999.pdf"),
    ("notes 2026-12-01.md", "2026-12-14_notes 2026-12-01.md"), ("Makefile", "2026-12-14_Makefile"), ("x" * 199 + ".md", None)])
def test_dates_in_front(name, new):
    assert new_name(name, os.path.splitext(name)[1], Names("created"), date(2026, 12, 14)) == (new or name)


def test_other_changes():
    assert new_name("a b.md", ".md", Names(find=" ", put="_")) == "a_b.md"
    assert new_name("2026-12-14_a.md", ".md", Names(no_date=True)) == "a.md" and new_name("2026-12-14.md", ".md", Names(no_date=True)) == "2026-12-14.md"
    assert new_name("a.md", ".md", Names("created", end=True), date(2026, 12, 14)) == "a_2026-12-14.md"
    assert new_name("a_2026-12-14.md", ".md", Names("created", end=True), date(2026, 1, 1)) == "a_2026-12-14.md"
    assert new_name("a_2026-12-14.md", ".md", Names(no_date=True, end=True)) == "a.md"


@pytest.fixture
def root(tmp_path):
    out = tmp_path / "2026"
    for i, place in enumerate(("12/29/PackagingEBOM.txt", "12/28/notes.md", "12/28/scan.pdf", "11/2026-11-03_plan.md", "11/plan.md")):
        path = out / place
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(place)
        at = datetime(2026, 12, 10 + i, 12).timestamp()
        os.utime(path, (at, at))
    return out


@pytest.fixture
def f(root):
    out = Filing([root])
    out.typed = True
    return out


def day(root, place):
    info = os.stat(root / place)
    made = getattr(info, "st_birthtime", info.st_ctime if os.name == "nt" else info.st_mtime)
    return f"{datetime.fromtimestamp(made):%Y-%m-%d}"


@pytest.mark.parametrize("text", [FIRST, SECOND])
def test_what_was_asked_on_the_screenshot(f, root, text):
    before, on = places(root), {p: day(root, p) for p in places(root)}
    said = f.command(text)
    assert "rename 4 files and leave 1 as it is" in said and "Shall I go ahead?" in said and places(root) == before
    assert "renamed 4 files" in f.command("Yes, go ahead")
    want = {p if "_plan" in p else f"{p.rpartition('/')[0]}/{on[p]}_{p.rpartition('/')[2]}" for p in before}
    assert places(root) == want and all((root / p).read_text() for p in want)
    assert "nothing to change" in f.command(text)


def test_undo_and_no(f, root):
    before = places(root)
    f.command(SECOND)
    assert "left everything" in f.command("No") and places(root) == before
    f.command(SECOND)
    f.command("yes")
    assert places(root) != before and "4 items are back" in f.command("Undo that") and places(root) == before


def test_only_some_files(f, root):
    assert "scan.pdf" in f.command("Rename all PDFs to start with the creation date") and "scan" in str(places(root))
    said = f.command("Prefix all files in 12/28 with the modified date")
    assert "PackagingEBOM" not in said and "2026-12-11_notes.md" in said
    assert "scan.pdf" not in f.command("Prefix all files with the modified date except PDFs")
    assert "11/plan" not in f.command("Prefix all files with the modified date except the folder 11")
    assert "leave out" in f.command("Prefix all files with the modified date except the boring ones")
    assert "no folder called" in f.command("Prefix all files in the Travel folder with the date")


def test_when_the_model_picks_the_function(f, root):
    assert "Shall I" in ask(f, "Put the creation date before the name of my plan and notes files", "rename_files", files="notes, plan", add="creation date")
    assert "I've renamed 12/28/notes.md to 2026-12-11_notes.md" in ask(f, "Prefix the notes file with its modified date", "rename_file", file="notes", new_name="date_notes")
    assert "draft_scan.pdf" in ask(f, "Put draft_ in front of the scan", "rename_files", files="scan", add="draft_", position="front")
    assert (root / "12/28/draft_scan.pdf").exists()


def test_a_name_that_is_taken(f, root):
    (root / "12/28/a b.md").write_text("1")
    (root / "12/28/a_b.md").write_text("2")
    f.folder = type(f.folder)([root])
    f.command("Replace spaces with underscores in all file names")
    assert (root / "12/28/a b.md").read_text() == "1" and (root / "12/28/a_b.md").read_text() == "2"


def test_many_files_are_quick(tmp_path):
    root = tmp_path / "many"
    for i in range(3000):
        path = root / str(i % 50) / f"file {i}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(i))
    from filehistory import FileHistory
    f = Filing([root], history=FileHistory(tmp_path / "h.json"))
    started = time.time()
    f.command(SECOND)
    assert "3000 files" in f.command("yes").replace(",", "")
    assert time.time() - started < 20 and len(f.folder.entries()) == 3050
