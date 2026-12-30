"""Programs that the model writes for files and tasks (steps.py): what they can and can't do, and how you agree to them."""
import os
import time
from datetime import date, datetime, timedelta

import pytest

import steps
from filekit import FileKit
from filing import Filing
from steps import Cannot, Interpreter, Item, Steps, Wrong, program_in, work_out
from taskkit import TaskKit
from tasks import Tasks
from toolbox import Toolbox, too_much


def result(program, **names):
    out = []
    Interpreter({"out": out.append, **names}).run(program)
    return out


# ---------------------------------------------------------------- the small part of Python

@pytest.mark.parametrize("program, want", [
    ("out([x * 2 for x in range(4) if x % 2])", [[2, 6]]),
    ("a, *b = 1, 2\nout(a)", Wrong), ("a, b = (1, 2)\na += b\nout(a)", [3]),
    ("n = {}\nfor w in ['a', 'b', 'a']:\n    n[w] = n.get(w, 0) + 1\nout(sorted(n.items(), key=lambda p: -p[1])[0])", [("a", 2)]),
    ("def f(x, y=1):\n    if x > 2:\n        return x + y\n    return 0\nout(f(3)); out(f(1, y=5))", [4, 0]),
    ("out(f'{3:03d} {datetime(2026, 1, 5):%Y-%m} {\"a\"!r}')", ["003 2026-01 'a'"]),
    ("i = 0\nwhile True:\n    i += 1\n    if i < 3:\n        continue\n    break\nout(i)", [3]),
    ("import re\nfrom datetime import timedelta\nm = re.match(r'(\\w+)-(\\d+)', 'ab-12')\nout(m.group(2)); out(re.sub('b', 'c', 'ab'))", ["12", "ac"]),
    ("out(date(2026, 1, 1) < datetime(2026, 1, 2, 5)); out((date(2026, 1, 3) - datetime(2026, 1, 1, 9)).days)", [True, 2]),
    ("out(max({'a': 1, 'b': 3}.items(), key=lambda p: p[1])[0]); out(Counter('aab').most_common(1))", ["b", [("a", 2)]]),
    ("try:\n    int('x')\nexcept ValueError:\n    out('no')", ["no"]), ("from collections import defaultdict\nd = defaultdict(list)\nd['a'].append(1)\nout(dict(d))", [{"a": [1]}]),
])
def test_programs(program, want):
    if want is Wrong:
        with pytest.raises(Wrong):
            result(program)
    else:
        assert result(program) == want


@pytest.mark.parametrize("program", [
    "import os", "from os import path", "__import__('os')", "open('x')", "eval('1')", "exec('1')", "().__class__", "''.__class__.__mro__", "str.mro()", "out.__globals__", "out.__self__",
    "(lambda: 0).__code__", "'{0.__class__}'.format(1)", "'{x}'.format_map({})", "getattr('', 'x')", "globals()", "vars()", "type('')", "re.sys", "re.compile('a').__class__", "datetime.__subclasses__()",
    "f = (x for x in [1])\nf.gi_frame", "class A: pass", "with x: pass", "del out", "global a", "x = files[0]\nx.name = 'b'", "files = []", "files[0]._entry", "files[0]['name']", "(i for i in []).throw(ValueError)",
    "raise ValueError", "async def f(): pass", "files[0].__init__", "repr.__self__", "defaultdict.mro()", "str.format('{}', 1)"])
def test_nothing_else_is_reached(program):
    with pytest.raises(Wrong):
        result(program, files=[Item("file", name="a")])


@pytest.mark.parametrize("program", ["while True:\n    pass", "'a' * 10 ** 9", "x = 'a'\nwhile True:\n    x += x", "9 ** 9 ** 9", "x = 9\nwhile True:\n    x = x * x", "f'{1:>999999999}'", "'%999999999d' % 1", "'a'.ljust(10 ** 9)",
                                     "def f():\n    return f()\nf()", "list(range(10 ** 12))"])
def test_it_always_ends(program, monkeypatch):
    monkeypatch.setattr(steps, "LONGEST_RUN", 1)
    started = time.time()
    with pytest.raises(Wrong):
        result(program)
    assert time.time() - started < 8


def test_the_program_in_an_answer():
    assert program_in("Sure:\n```python\nsay('a')\n```\nDone") == "say('a')" and program_in("say('a')") == "say('a')" and program_in("```py\nsay('a')") == "say('a')"


def test_mistakes_go_back_to_the_model():
    heard, answers = [], ["for f in files:\n    out(f.nam)", "out(files[0].name)"]

    def write(messages, again):
        heard.append((messages[-1]["content"], again))
        return answers.pop(0)
    out = []

    def start():
        return {"files": [Item("file", name="a.md")], "out": out.append, "changes": lambda: True, "check": lambda program: None}
    plan, _ = work_out("Do it", write, "", "", start)
    assert out == ["a.md"] and plan.tries == 2 and "line 2" in heard[1][0] and "has no .nam" in heard[1][0] and heard[1][1]
    with pytest.raises(Wrong):
        work_out("Do it", lambda m, again: "nonsense(", "", "", start)
    with pytest.raises(Cannot, match="print"):
        work_out("Print it", lambda m, again: "cannot(\"I can't print.\")", "", "", start)


# ---------------------------------------------------------------- with real files and tasks

TODAY = date.today()


@pytest.fixture
def root(tmp_path):
    out = tmp_path / "Work"
    for place, days in {"Inbox/scan 1.pdf": 3, "Inbox/invoice 41.PDF": 40, "Projects/Atlas/plan.md": 0, "Projects/Atlas/old plan.md": 400, "ideas.txt": 2}.items():
        path = out / place
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"about {place}")
        at = (datetime.combine(TODAY - timedelta(days=days), datetime.min.time()) + timedelta(minutes=1)).timestamp()
        os.utime(path, (at, at))
    return out


class Box:
    """The toolbox with files and tasks, and a model that answers with these programs."""

    def __init__(self, root, tmp_path):
        self.programs, self.asked, self.call = [], [], ("work_out", {"request": ""})
        self.box = Toolbox(lambda messages, tools: [self.call] if self.call else [])
        self.filing, self.tasks = Filing([root]), Tasks(tmp_path / "tasks.json")
        self.steps = self.box.steps = Steps(self._write)
        self.steps.kits = [FileKit(self.filing), TaskKit(self.tasks, {"m1": {"who": "Priya Nair", "subject": "Diagram"}}.get)]
        for m in (self.filing, self.tasks, self.steps):
            m.typed = True
        for m in (self.tasks, self.filing, self.steps):
            self.box.register(m)

    def _write(self, messages, again):
        self.asked.append(messages)
        return f"```python\n{self.programs.pop(0)}\n```"

    def say(self, text, *programs):
        self.programs = list(programs)
        return self.box.command(text) or self.box.use_tools(text) or self.steps.last_resort(text)


@pytest.fixture
def box(root, tmp_path):
    return Box(root, tmp_path)


def places(root):
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


DATED = """# All files that don't start with the date of their last change yet.
# Example: Inbox/scan 1.pdf -> Inbox/{day}_scan 1.pdf
for f in files:
    rename(f, f"{{f.modified:%Y-%m-%d}}_{{f.name}}")""".format(day=f"{TODAY - timedelta(days=3)}")


def test_several_files_after_one_yes_and_back(box, root):
    before = places(root)
    said = box.say("Prefix all files with their date", DATED)
    assert "I'd rename 5 files" in said and "How I understood it: All files that don't" in said and said.endswith("Shall I go ahead?") and places(root) == before
    assert "Done: 5 changes" in box.say("Yes please")
    assert f"Projects/Atlas/{TODAY}_plan.md" in places(root) and any(p.endswith("_invoice 41.PDF") for p in places(root))
    assert "nothing" in box.say("Prefix all files with their date", DATED, DATED, DATED)  # they have it already
    assert "as it was" in box.box.command("Undo the renaming of the files") or places(root) == before


def test_undo_right_after(box, root):
    before = places(root)
    box.say("Move all files to one folder", "for f in files:\n    move(f, 'Everything')")
    box.say("yes")
    assert all(p.startswith("Everything/") for p in places(root))
    assert "back as they were" in box.say("undo that").replace("are back as it was", "are back as they were") and places(root) == before


def test_no_and_corrections(box, root):
    before = places(root)
    box.say("Move all PDFs to Scans", "for f in files:\n    if f.kind == 'pdf':\n        move(f, 'Scans')")
    assert "I'd move 1 file" in box.say("only the ones with scan in the name", "for f in files:\n    if 'scan' in f.name:\n        move(f, 'Scans')")
    assert "Move all PDFs" in str(box.asked[-1])  # it knows what 'the ones' are
    assert "left everything" in box.say("No, thanks") and places(root) == before
    assert box.box.command("yes") is None


def test_files_stay_inside_and_nothing_is_overwritten(box, root):
    before = places(root)
    for program in ("move(files[0], '../../outside')", "rename(files[0], '../x.md')", "create_file('../x.md', 'a')", "create_file('ideas.txt', 'a')", "for f in files:\n    rename(f, 'same.md')"):
        box.say("Do something with all files", *[program] * 3)
        box.say("yes")
    kept = {p.read_text() for p in root.rglob("*") if p.is_file()}
    assert {f"about {p}" for p in before} <= kept and not (root.parent / "x.md").exists() and not (root.parent / "outside").exists() and not (root.parent.parent / "outside").exists()


def test_what_the_operations_put_right(box, root):
    box.say("Change all file names", "for f in files:\n    if f.stem == 'ideas':\n        rename(f, 'best  ideas')\n    if f.stem == 'plan':\n        rename(f, 'plan.md_v2.md')\n    if 'scan' in f.name:\n"
            "        move(f, 'projects/atlas/scan 1.pdf')\n    if 'invoice' in f.name:\n        rename(f, 'invoice_41')")
    box.say("yes")
    assert {"best ideas.txt", "Projects/Atlas/plan_v2.md", "Projects/Atlas/scan 1.pdf", "Inbox/invoice_41.PDF"} <= places(root)


def test_a_chain_of_names(box, root):
    for n in (1, 2, 3):
        (root / f"{n}.txt").write_text(str(n))
    box.say("Raise the numbers of all files by one", "for f in files:\n    if f.stem in ('1', '2', '3'):\n        rename(f, f'{int(f.stem) + 1}.txt')")
    box.say("yes")
    assert [(root / f"{n}.txt").read_text() for n in (2, 3, 4)] == ["1", "2", "3"]


def test_the_example_is_checked(box):
    wrong = "# All PDFs: PDF in front.\n# Example: Inbox/scan 1.pdf -> Inbox/PDF_scan 1.pdf\nfor f in files:\n    if f.kind == 'pdf':\n        rename(f, 'PDF' + f.name)"
    said = box.say("Put PDF in front of the names of all PDFs", wrong, wrong.replace("'PDF' + ", "'PDF_' + "))
    assert "PDF_scan 1.pdf" in said and "your example says" in box.asked[-1][-1]["content"]


def test_an_added_word_is_set_apart(box):
    kit = box.steps.kits[0]
    for added, stuck in (("DRAFT", True), ("DRAFT_", False), ("DRAFT ", False), ("2026-01-01_", False), ("2026", True)):
        copy = kit.copy()
        copy.names["rename"](copy.names["files"][0], added + copy.names["files"][0]._fields["name"])
        assert ("stuck" in (kit.check(copy, "") or "")) == stuck


def test_a_second_date_goes_back_to_the_model(box, root):
    (root / "2020-05-04_plan.txt").write_text("x")
    copy = box.steps.kits[0].copy()
    for f in copy.names["files"]:
        copy.names["rename"](f, f"2026-01-01_{f._fields['name']}")
    assert "date_in(f.name)" in box.steps.kits[0].check(copy, "")


def test_why_nothing_changed_is_said(box):
    kit = box.steps.kits[0]

    def why(program):
        copy = kit.copy()
        steps.Interpreter(dict(copy.names)).run(program)
        assert not copy.changes()
        return kit.why_nothing(copy, program)
    assert "what it has already" in why("for f in files:\n    rename(f, f.name)")
    assert "inside(f, 'Folder')" in why("for f in files:\n    if f.folder == 'nowhere':\n        move(f, 'X')")
    assert "put _ there" in why("for f in files:\n    rename(f, f'{f.folder}/{f.name}')")
    assert why("for f in files:\n    if f.size < 0:\n        move(f, 'X')") is None


@pytest.mark.parametrize("program", ["rename(files[0], files[0].stem + '.zip')", "create_file('a.pdf', 'x')", "move(tasks[0], 'X')"])
def test_a_name_converts_nothing(box, program):
    copy, task = box.steps.kits[0].copy(), steps.Item("task", title="x")
    with pytest.raises(steps.Wrong):
        steps.Interpreter({**copy.names, "tasks": [task]}).run(program)


def test_questions_change_nothing(box):
    assert box.say("How large are all files together?", "say(f'{sum(f.size for f in files)} bytes')").endswith("bytes")
    assert "ideas.txt" in box.say("Which files mention ideas, but not plans?", "say('\\n'.join(f.path for f in files if 'ideas' in text(f)))")
    assert "can't delete" in box.say("Delete each file that's older than a year from Inbox", "cannot(\"I can't delete files.\")") and not box.steps.waiting


def test_what_can_be_asked_about_files(box):
    said = box.say("Compare all files", "say(len(find('plan')), len([f for f in files if inside(f, 'Projects')]), len([f for f in files if inside(f, 'Atlas')]), same_content(files[0], files[0]), same_content(files[0], files[1]))")
    assert said == "2 2 2 True False"
    said = box.say("Check the names of all files", "say(*[date_in(x) for x in ('2026-12-01_a', '20261201', 'a 31.12.2026', '12-31-2026', 'v1.2', '20269999')])")
    assert said == "2026-12-01 2026-12-01 2026-12-31 2026-12-31 None None"


def add(box, title, **more):
    box.tasks.store.add_quietly({"title": title, "project": None, "priority": "normal", "status": "todo", "due": None, "created": TODAY.isoformat(), "done_on": None, "goal": None, **more})


def test_several_tasks(box):
    add(box, "Read a book")
    add(box, "Review the diagram", email="m1")
    add(box, "Fix the login", project="Atlas", due=(TODAY - timedelta(days=2)).isoformat())
    box.call = ("list_tasks", {})
    box.say("What's on my to-do list?")
    box.call = ("complete_task", {"task": "Read a book"})
    said = box.say("Mark all these tasks complete.", "# All tasks shown.\nfor t in shown:\n    complete(t)")
    assert "Mark as done** (3 tasks)" in said and "<task Fix the login>" in box.asked[-1][0]["content"]
    said = box.say("only the ones from my emails", "for t in tasks:\n    if t.from_email and 'priya' in t.sender.lower():\n        complete(t)")
    assert "(1 task)" in said and "1 task changed. 2 open tasks left" in box.say("yes")
    assert [t["title"] for t in box.tasks.store.load() if t["status"] == "done"] == ["Review the diagram"] and box.tasks.store.load()[1]["done_on"]
    box.say("undo that")
    assert all(t["status"] == "todo" for t in box.tasks.store.load())


def test_other_changes_to_tasks_are_one_step(box):
    add(box, "Fix the login", project="Atlas")
    add(box, "Read a book")
    before = box.tasks.store.load()
    box.say("Give all tasks a new date and more", "for t in tasks:\n    set_due(t, date.today())\n    set_project(t, 'atlas')\nremove_task(tasks[1])\nadd_task('buy milk', due='tomorrow')")
    box.say("yes")
    now = {t["title"]: t for t in box.tasks.store.load()}
    assert set(now) == {"Fix the login", "buy milk"} or set(now) == {"Read a book", "buy milk"}
    assert all(t["project"] == "Atlas" for t in now.values() if t["title"] != "buy milk") and now["buy milk"]["due"] == (TODAY + timedelta(days=1)).isoformat()
    box.say("undo that")
    assert box.tasks.store.load() == before


def test_files_and_tasks_together(box):
    box.say("Make a task to review each PDF file", "for f in files:\n    if f.kind == 'pdf':\n        add_task(f'review {f.name}')")
    box.say("yes")
    assert {t["title"] for t in box.tasks.store.load()} == {"review scan 1.pdf", "review invoice 41.PDF"}


def test_when_it_is_too_much_for_a_simple_function():
    for text in ("I've finished all my tasks except the diagram", "Move the files older than a month to Archive", "Give each file a number"):
        assert too_much("change", text)
    for text in ("Show me all my tasks", "What files do I have?"):
        assert not too_much("tell", text)
    for text in ("Collect all the invoices in a folder named Billing", "Put the invoices and the budget together in Money"):
        assert not too_much("change several", text)
    assert too_much("change several", "Move everything except the invoices to Archive") and not too_much("tell", "Give me a list of my files")
    assert too_much("tell", "Give all Atlas tasks high priority") and not too_much("change", "Mark the diagram task as done")


def test_what_a_function_could_not_do_is_tried_in_steps(box):
    box.call = ("rename_file", {"file": "the first one", "new_name": "x"})
    said = box.say("Rename the pdf file from Inbox to x", "cannot('no idea')")
    assert said and "no idea" not in said  # what the function said is clearer
    box.call = None
    assert "I'd move 5 files" in box.say("Move my files to Box", "for f in files:\n    move(f, 'Box')")
    assert box.say("How do I rename many files in PowerShell?") is None


def test_with_several_folders(tmp_path):
    for place in ("A/one.md", "B/two.md", "B/Sub/three.md"):
        (tmp_path / place).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / place).write_text(place)
    filing = Filing([tmp_path / "A", tmp_path / "B"])
    copy = FileKit(filing).copy()
    for f in copy.names["files"]:
        copy.names["move"](f, "Done")
    assert sorted(t for _, t in copy.moves()) == ["A/Done/one.md", "B/Done/three.md", "B/Done/two.md"]


def test_many_files_are_quick(tmp_path):
    root = tmp_path / "many"
    for i in range(3000):
        path = root / str(i % 50) / f"file {i}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(i))
    from filehistory import FileHistory
    filing = Filing([root], history=FileHistory(tmp_path / "h.json"))
    kit, started = FileKit(filing), time.time()
    copy = kit.copy()
    Interpreter(copy.names).run("for f in files:\n    rename(f, f'{f.modified:%Y-%m-%d}_{f.name}')")
    assert "3000" in kit.carry_out(copy).replace(",", "") and time.time() - started < (90 if os.name == "nt" else 20) and len(filing.folder.entries()) == 3050
