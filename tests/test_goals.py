"""Goals: how goals.md is read, that IDs stay what they are, and what's done with them."""

import re
import types
from unittest.mock import MagicMock
from datetime import date

import pytest

import assistant
from fakes import FakeTalks
import goals
import tasks
from checkins import Checkins
from goals import Goals, last_day, pieces, weights
from home import DEFAULT_SOUL, MISSION
from toolbox import Toolbox

TODAY = date(2026, 12, 24)
FORM = """Annual appraisal
Period: January 2027 to December 2027

1. Delivery excellence - Weightage: 30%, Final Weightage: 40%
   a. Finish the migration on time
   b. Review all designs
   KPI: 95% of milestones met
2. Learning (60%)
   a. Pass the cloud exam by September 30, 2027
"""


def sorter(prompt, schema):
    """Stands in for the model: '1.' is an objective, 'a.' an item, and the rest something else."""
    lines = dict(re.findall(r"^(\d+)\. (.*)$", prompt, re.M))
    return {n: "objective" if re.match(r"\s*\d+\.", lines[n]) else "item" if re.match(r"\s*(?:[a-z]\.|-) ", lines[n]) else "other"
            for n in schema["required"]}


@pytest.fixture
def g(tmp_path):
    made = Goals(tmp_path / "goals.md", sorter, today=lambda: TODAY)
    made.path.write_text(FORM, encoding="utf-8")
    return made


@pytest.fixture
def saved(g):
    g.read_goals_file()
    g.command("yes")
    return g


def ids(reading_or_goals):
    return {x["title"]: x["id"] for x in reading_or_goals}


def edit(g, old, new):
    text = g.path.read_text(encoding="utf-8")
    assert old in text
    g.path.write_text(text.replace(old, new), encoding="utf-8")


# ---------------------------------------------------------------- reading

def test_a_form_becomes_goals(g):
    said = g.read_goals_file()
    assert "2 goals in your goals file, with 3 items under them: G1, Delivery excellence; G2, Learning." in said
    assert said.endswith("Is that right?") and "adds up" not in said
    first, a, b, second, c = g.reading().goals
    assert (first["weight"], first["final_weight"], first["due"]) == (30, 40, "2027-12-31")
    assert first["measures"] == ["95% of milestones met"]
    assert (a["id"], a["parent"], b["id"]) == ("G1.1", "G1", "G1.2")
    assert (c["id"], c["due"]) == ("G2.1", "2027-09-30")
    assert not g.ready and g.index() == ""  # nothing counts before a yes


def test_yes_writes_the_ids_and_nothing_else_into_the_file(saved):
    text = saved.path.read_text(encoding="utf-8")
    assert "1. [G1] Delivery excellence - W" in text and "   a. [G1.1] Finish the migration" in text
    assert re.sub(r"\[G[\d.]+\] ", "", text) == FORM
    assert saved.path.with_name("goals.md.bak").read_text(encoding="utf-8") == FORM
    assert saved.pending() is None and [x["id"] for x in saved.objectives()] == ["G1", "G2"]


def test_no_saves_nothing(g):
    g.read_goals_file()
    assert "haven't saved" in g.command("no")
    assert not g.ready and g.path.read_text(encoding="utf-8") == FORM
    assert "saved 2 goals" in g.command("confirm my goals")


def test_yes_is_not_taken_for_a_file_that_changed_meanwhile(g):
    g.read_goals_file()
    edit(g, "2. Learning (60%)", "2. Learning (60%)\n3. Sales (10%)")
    said = g.command("yes")
    assert "changed since" in said and "Sales" in said and not g.ready


def test_a_wrong_line_can_be_corrected_and_stays_corrected(g):
    g.read_goals_file()
    said = g.correct_goal("G2", "item")
    assert "1 goal " in said and ids(g.reading().goals)["Learning"] == "G1.3"
    g.sort_lines()
    assert ids(g.reading().goals)["Learning"] == "G1.3"


def test_a_line_that_was_missed_can_be_named_by_its_words(g):
    edit(g, "   KPI: 95% of milestones met", "Write down lessons learned")
    g.read_goals_file()
    g.correct_goal("the lessons learned line", "item")
    assert "Write down lessons learned" in ids(g.reading().goals)


def test_an_empty_file_says_where_to_paste(tmp_path):
    g = Goals(tmp_path / "goals.md", lambda *_: pytest.fail("nothing to sort"), today=lambda: TODAY)
    g.create()
    assert "still empty" in g.read_goals_file() and not g.needs_sorting() and g.pending() is None


def test_the_template_keeps_role_and_goals_apart(g):
    g.path.write_text(goals.TEMPLATE.replace("responsibilities\n", "responsibilities\n- Design solutions\n") + FORM, encoding="utf-8")
    g.read_goals_file()
    assert g.reading().roles == ["Design solutions"] and len(g.reading().objectives) == 2


def test_a_failing_model_changes_nothing(g):
    g.ask_model = lambda *_: 1 / 0
    assert "couldn't read" in g.read_goals_file() and not g.ready


def test_sorting_goes_on_where_it_stopped(g, monkeypatch):
    monkeypatch.setattr(goals, "LINES_AT_ONCE", 3)
    calls = []

    def stops(prompt, schema):
        calls.append(prompt)
        if len(calls) == 2:
            raise assistant.Interrupted()
        return sorter(prompt, schema)

    with pytest.raises(assistant.Interrupted):
        g.sort_lines(stops)
    g.sort_lines(stops)
    assert not g.needs_sorting() and sum("1. Annual" in c for c in calls) == 1


def test_one_line_at_the_wrong_level_is_put_right(g):
    g.path.write_text("1. Alpha\n- one\n- two\n2. Beta\n- three\n3. Gamma\n- four\n", encoding="utf-8")
    g.sort_lines(lambda prompt, schema: {**sorter(prompt, schema), "4": "item", "2": "objective"})
    assert [x["title"] for x in g.reading().objectives] == ["Alpha", "Beta", "Gamma"]


def test_a_table_is_read_without_the_model(g):
    g.path.write_text("No\tObjective\tWeightage\tFinal Weightage\tSub Items\tKPI\tTimeline\n"
                      "1\tDelivery\t30\t45\tPhase two\tOn time > 95%\tQ3\n"
                      "\t\t\t\tAutomate deployment\tUnder 30 min\t30-Jun-2027\n"
                      "2\tGrowth\t70\t55\tFive deals\tDeals won\t31/12/2027\n", encoding="utf-8")
    g.sort_lines(lambda *_: pytest.fail("called the model"))
    first, a, b, second, c = g.reading().goals
    assert (first["weight"], first["final_weight"], second["final_weight"]) == (30, 45, 55)
    assert (a["due_text"], a["due"], b["due"], c["due"]) == ("Q3", None, "2027-06-30", "2027-12-31")
    assert (a["measures"], b["measures"]) == (["On time > 95%"], ["Under 30 min"])
    g.confirm_goals()
    assert "1\t[G1] Delivery\t30\t45\t[G1.1] Phase two\tOn" in g.path.read_text(encoding="utf-8")


def test_a_weightage_below_the_items_belongs_to_the_objective(g):
    g.path.write_text("1. Alpha\n- one\n- two\nWeightage 40\n2. Beta\n- three\nWeightage: 60%\n", encoding="utf-8")
    g.sort_lines()
    assert [x["weight"] for x in g.reading().objectives] == [40, 60]


def test_doubts_are_said(g):
    edit(g, "(60%)", "(50%)")
    edit(g, "Period: January 2027 to December 2027", "Draft")
    said = g.read_goals_file()
    assert "adds up to 90 percent, not 100" in said and "exact due date for G1" in said


@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig", "cp1252"])
def test_files_from_other_editors(g, encoding):
    g.path.write_bytes(FORM.replace("\n", "\r\n").replace("Learning", "Caf\u00e9").encode(encoding))
    g.read_goals_file()
    g.confirm_goals()
    text, now = goals.read_text(g.path)
    assert "2. [G2] Caf\u00e9" in text and "\r\n" in text and "\r\r" not in text
    assert now == {"cp1252": "utf-8"}.get(encoding, encoding)


@pytest.mark.parametrize("text, weight, final", [
    ("Delivery (25%)", 25, None), ("Delivery - 25%", 25, None), ("**Delivery (12.5%)**", 12.5, None),
    ("Weightage: 30% Final weightage: 25%", 30, 25), ("Final weightage 25", None, 25),
    ("Reduce defects by 20%", None, None), ("95% of milestones met", None, None)])
def test_weightages(text, weight, final):
    assert weights(pieces(text)[0], []) == (weight, final)


@pytest.mark.parametrize("text, day, said", [
    ("by September 30, 2027", "2027-09-30", "September 30, 2027"), ("30-Jun-2027", "2027-06-30", "30-Jun-2027"),
    ("January to December 2027", "2027-12-31", "December 2027"), ("31/12/2027", "2027-12-31", "31/12/2027"),
    ("5/6/2027", None, "5/6/2027"), ("by June", "2027-06-30", "by June"), ("Q3 2027", None, "Q3 2027"),
    ("by end of March", "2027-03-31", "by end of March"), ("Hold monthly reviews", None, None),
    ("you may do 3 of these", None, None), ("Feb 2028", "2028-02-29", "Feb 2028")])
def test_dates(text, day, said):
    found, words = last_day(text, TODAY)
    assert (found and found.isoformat(), words) == (day, said)


def test_a_day_without_a_year_falls_in_the_goals_period():
    assert last_day("by June", TODAY, date(2028, 3, 31))[0] == date(2027, 6, 30)


# ---------------------------------------------------------------- IDs

def test_new_wording_keeps_the_id_without_asking(saved):
    edit(saved, "[G2] Learning (60%)", "[G2] Growing my skills (60%)")
    assert saved.pending() is None and saved.get("G2")["title"] == "Growing my skills"


def test_pasting_the_form_again_brings_the_ids_back(saved):
    saved.path.write_text(FORM.replace("Finish the migration on time", "Finish the migration in time"), encoding="utf-8")
    saved.sort_lines()
    assert saved.pending() is None
    assert "[G1.1] Finish the migration in time" in saved.path.read_text(encoding="utf-8")


def test_an_id_is_never_used_again(saved):
    edit(saved, "2. [G2] Learning (60%)\n   a. [G2.1] Pass the cloud exam by September 30, 2027\n", "")
    said = saved.read_goals_file()
    assert "No longer in it: G2, Learning; G2.1" in said
    saved.command("yes")
    assert saved.get("G2")["gone"] and saved.find("goal 2") is None and "G2" not in saved.index()
    edit(saved, "   KPI:", "2. Sales (60%)\n   a. Win a deal\n   KPI:")
    assert "1 new goal: G3, Sales" in saved.read_goals_file()


def test_a_goal_that_returns_gets_its_id_back(saved):
    before = saved.path.read_text(encoding="utf-8")
    edit(saved, "2. [G2] Learning (60%)\n", "")
    saved.confirm_goals()
    saved.path.write_text(before.replace("[G2] ", ""), encoding="utf-8")
    saved.read_goals_file()
    saved.command("yes")
    assert ids(saved.all())["Learning"] == "G2"


def test_a_copied_line_gets_an_id_of_its_own(saved):
    edit(saved, "2. [G2] Learning (60%)", "2. [G2] Learning (30%)\n3. [G2] Teaching (30%)")
    saved.read_goals_file()
    saved.command("yes")
    text = saved.path.read_text(encoding="utf-8")
    assert "[G2] Learning" in text and "[G3] Teaching" in text


def test_ids_survive_a_lost_goals_json(saved):
    saved.store_path.unlink()
    again = Goals(saved.path, sorter, today=lambda: TODAY)
    again.read_goals_file()
    again.command("yes")
    assert ids(again.objectives()) == {"Delivery excellence": "G1", "Learning": "G2"}


def test_by_june_stays_the_june_it_meant(saved):
    edit(saved, "Pass the cloud exam by September 30, 2027", "Pass the cloud exam by June")
    edit(saved, "Period: January 2027 to December 2027", "Draft")
    saved.sort_lines()
    saved.pending()
    assert saved.get("G2.1")["due"] == "2027-06-30"
    saved.today = lambda: date(2027, 8, 1)
    edit(saved, "Learning", "Learning new things")
    saved.pending()
    assert saved.get("G2.1")["due"] == "2027-06-30"


# ---------------------------------------------------------------- knowing them

def test_the_index_is_short_and_the_block_is_full(saved):
    index = saved.index("Kapil")
    assert "- G1: Delivery excellence (counts for 40% of the appraisal, due December 31, 2027)" in index
    assert "migration" not in index
    block = saved.block("how do I start on goal one?")
    assert "G1.1: Finish the migration on time" in block and "95% of milestones" in block and "Learning" not in block
    assert saved.block("what's the weather?") == ""


@pytest.mark.parametrize("said, id", [
    ("goal two", "G2"), ("G2", "G2"), ("g 1 point 2", "G1.2"), ("G1.2", "G1.2"), ("objective number 1", "G1"),
    ("delivery excellence", "G1"), ("the migration I must finish on time", "G1.1"), ("goal 9", None), ("a nice day", None)])
def test_which_goal_is_meant(saved, said, id):
    assert saved.find(said) == id


def test_a_weightage_is_never_taken_for_progress(saved):
    saved.asked = "how much of goal 2 have I finished?"
    assert saved.goal_details("G2").startswith("I don't have anything on the progress of G2")
    saved.asked = "how can I make progress on goal 2?"
    assert saved.goal_details("G2") is None


def test_the_role_goes_along_when_something_is_asked_of_you(saved):
    edit(saved, "Annual appraisal\n", "# My role\n- Design solutions\n# Goals\n")
    saved.pending()
    assert "Their role: Design solutions" in saved.weigh("They asked me to take on support. Should I?")
    assert saved.weigh("What's the weather?") == ""


def test_every_tool_offers_only_what_its_handler_takes(g):
    import inspect
    g.read_goals_file()
    assert [t.name for t in g.tools] == ["list_goals", "goal_details", "read_goals_file", "correct_goal"]
    for tool in g.tools:
        assert set(tool.parameters) <= set(inspect.signature(tool.handler).parameters)


# ---------------------------------------------------------------- tasks

@pytest.fixture
def t(saved, tmp_path):
    saved.suggest = lambda task: "G1.1" if "cutover" in task else None
    return tasks.Tasks(tmp_path / "tasks.json", today=lambda: TODAY, goals=saved)


def goal_of(t, title):
    return next(x["goal"] for x in t.store.load() if x["title"] == title)


def say(t, text):
    answer = t.command(text)
    t.asked = text
    return answer


def test_a_task_gets_the_goal_that_was_said(t):
    say(t, "add write the runbook for goal 1")
    assert t.add_task(["write the runbook"], goal="G1") == "Added write the runbook, for G1, Delivery excellence."
    say(t, "add buy milk")
    assert t.add_task(["buy milk"], goal="G2") == "Added buy milk."  # the model made that goal up
    assert (goal_of(t, "write the runbook"), goal_of(t, "buy milk")) == ("G1", None)


@pytest.mark.parametrize("answer, goal", [
    ("yes", "G1.1"), ("Yes, it does.", "G1.1"), ("no", None), ("no, it's for goal 2", "G2"), ("it's for no goal", "none"),
    ("what's the weather?", None)])
def test_a_suggested_goal_counts_only_after_a_yes(t, answer, goal):
    assert t.add_task(["plan the cutover"]).endswith("Does that count towards G1.1, Finish the migration on time?")
    assert goal_of(t, "plan the cutover") is None
    t.command(answer)
    assert goal_of(t, "plan the cutover") == goal


def test_linking_can_be_undone_and_listed(t):
    t.add_task(["plan the cutover", "buy milk"])
    t.command("yes")
    assert t.list_tasks(goal="G1").startswith("You have 2 open tasks for G1")  # an item's tasks count for its objective
    assert "For G1, Delivery excellence: " in t.list_tasks(group_by="goal")
    t.command("undo that")
    assert "don't have any" in t.list_tasks(goal="G1") and "2 open tasks without a goal" in t.list_tasks(goal="unlinked")


def test_a_task_that_serves_no_goal(t):
    t.add_task(["buy milk"])
    say(t, "the milk task has nothing to do with any goal")
    assert t.update_task(task="buy milk") == "Okay, buy milk serves no goal."


def test_progress_comes_from_the_tasks(t, saved):
    for title in ("plan the cutover", "test the cutover"):
        t.add_task([title])
        t.command("yes")
    t.complete_task("plan the cutover")
    saved.asked = "how far am I with goal 1?"
    assert saved.goal_details("G1") == ("For G1, Delivery excellence, I know about 1 finished task: plan the cutover. "
                                        "1 open task: test the cutover.")


def test_goals_are_offered_to_the_model_only_when_they_matter(t):
    def arguments(text):
        say(t, text)
        t.context(text)
        return next(x for x in t.tools if x.name == "add_task").parameters
    assert "goal" not in arguments("add buy milk") and "goal" in arguments("add buy milk for goal 2")
    plain = tasks.Tasks(t.store.path, today=lambda: TODAY)
    assert all("goal" not in x.parameters for x in plain.tools)


# ---------------------------------------------------------------- in the assistant

def test_a_check_in_asks_about_new_goals_once(g, tmp_path):
    t = tasks.Tasks(tmp_path / "tasks.json", goals=g)
    c = Checkins(tmp_path / "checkins.json", t, goals=g)
    now = assistant.datetime(2026, 12, 24, 11, 0)
    c.raised(c.pick(now), "", now)  # the first one of the day
    assert c.pick(now).kind != "goals"  # not sorted yet
    g.sort_lines()
    topic = c.pick(now)
    assert topic.kind == "goals" and topic.text.endswith("Is that right?")
    c.raised(topic, topic.text, now)
    assert c.pick(now).kind != "goals"
    box = Toolbox(None)
    for module in (c, g, t):
        box.register(module)
    assert "saved 2 goals" in box.command("yes")


def bar(g, calls=()):
    a, written = assistant.Assistant.__new__(assistant.Assistant), []
    a.goals, a.convo, a._show_talks, a._checkin_gap = g, MagicMock(handled=False), lambda **_: None, lambda: 0
    a.presence = types.SimpleNamespace(note=lambda *_: None, set=lambda *_: None, face=types.SimpleNamespace(
        bar_stream=written.append, bar_done=lambda *_: None))
    a.toolbox = Toolbox(lambda messages, schemas: list(calls))
    a.toolbox.register(g)
    return a, written


def test_goals_by_typing(g):
    a, written = bar(g)
    a.bar_reads = False  # (reading answers aloud: see test_reading.py)
    assert a._command_in_bar({"instruction": "read my goals"}) and a._command_in_bar({"instruction": "yes"})
    assert a._command_in_bar({"instruction": "show my goals"})
    assert "saved 2 goals" in written[1] and "- **G1** Delivery excellence" in written[2]
    assert not a._command_in_bar({"instruction": "write a haiku"}) and not g.typed
    assert not a._command_in_bar({"instruction": "read my goals", "context": "some selected text"})


def test_the_prompt_has_the_index(home, saved):
    a, _ = bar(saved)
    a.home, a.name = home, "Jarvis"
    a.memory = types.SimpleNamespace(core_block=lambda: "core")
    a.convo = FakeTalks()
    assert "# Kapil's goals\n- G1: Delivery" in a.system_prompt() and "- G1: Delivery" in a.text_system_prompt()
    assert a.system_prompt() == a.system_prompt()


# ---------------------------------------------------------------- the mission

def old_home(tmp_path, soul):
    root = tmp_path / "Assistant"
    root.mkdir()
    (root / "soul.md").write_text(soul, encoding="utf-8")
    return lambda: assistant.Home(root, tmp_path)


def test_an_existing_soul_gets_the_mission_and_keeps_your_section(tmp_path):
    soul = "# Soul\n\nYou're {name}.\n\n## Sailing\n- My own line\n"
    home = old_home(tmp_path, soul)()
    text = home.soul_path.read_text(encoding="utf-8")
    assert text == DEFAULT_SOUL + "\n## Sailing\n- My own line\n"
    assert (home.root / "soul.before-mission.md").read_text(encoding="utf-8") == soul


def test_a_mission_that_was_taken_out_stays_out(tmp_path):
    again = old_home(tmp_path, "# Soul\n\nYou're {name}.\n")
    home = again()
    assert "## Your mission" in home.soul("Jarvis")
    home.soul_path.write_text("# Soul\n\nYou're {name}.\n", encoding="utf-8")
    assert "mission" not in again().soul("Jarvis")


def test_a_new_soul_has_the_mission_once(home):
    assert home.soul("Jarvis").count("## Your mission") == 1
    assert not (home.root / "soul.before-mission.md").exists()
    template = (assistant.Path(assistant.__file__).parent / "template" / "soul.md").read_text(encoding="utf-8")
    assert MISSION in template


# ---------------------------------------------------------------- the copied background note

@pytest.mark.parametrize("reply, spoken", [
    ("Sure. [Background from the app: secret] more", "Sure. "), ("[Time: 10:00] Hello", "Hello"),
    ("[Background from the app: x] Hello [1] there", "Hello [1] there"), ("Use a[0] here", "Use a[0] here"),
    ("Hi [Current date and time: Thursday", "Hi "), ("It's [b", "It's [b")])
@pytest.mark.parametrize("size", [1, 5, 500])
def test_a_copied_note_is_never_spoken(reply, spoken, size):
    parts = [reply[i:i + size] for i in range(0, len(reply), size)]
    assert "".join(assistant.strip_context_echo(parts)).lstrip() == spoken
