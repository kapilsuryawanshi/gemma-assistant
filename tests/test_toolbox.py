"""The function calling that reminders and other modules share."""

from types import SimpleNamespace

import pytest

from toolbox import Tool, Toolbox


def module(word, *tools, answer=None):
    m = SimpleNamespace(tools=list(tools), dropped=0, command=lambda text, now: answer if text == word else None,
                        about=lambda text: word in text, context=lambda text, now: f"About {word}")
    m.drop_question = lambda: setattr(m, "dropped", m.dropped + 1)
    return m


def tool(name, handler, **parameters):
    return Tool(name, f"Does {name}", handler, parameters)


def test_schema():
    t = tool("add", None, what=("string", "The text", True),
             priority=({"type": "string", "enum": ["low", "high"]}, "How urgent", False))
    assert t.schema() == {"type": "function", "function": {
        "name": "add", "description": "Does add", "parameters": {
            "type": "object", "required": ["what"], "properties": {
                "what": {"type": "string", "description": "The text"},
                "priority": {"type": "string", "enum": ["low", "high"], "description": "How urgent"}}}}}


def test_only_the_modules_it_is_about_are_offered():
    seen = []
    box = Toolbox(lambda messages, schemas: seen.append((messages, schemas)) or [("milk_add", {"n": 1, "x": 2})])
    box.register(module("milk", tool("milk_add", lambda n: f"added {n}", n=("integer", "How many", True))))
    box.register(module("tea", tool("tea_add", None)))
    assert box.use_tools("some milk") == "added 1"  # 'x' was made up by the model
    messages, schemas = seen[0]
    assert [s["function"]["name"] for s in schemas] == ["milk_add"]
    assert "About milk" in messages[0]["content"] and "About tea" not in messages[0]["content"]


def test_no_model_call_when_it_is_about_nothing():
    box = Toolbox(lambda *_: pytest.fail("called the model"))
    box.register(module("milk"))
    assert box.use_tools("hello") is None and not box.about("hello")


def test_the_module_that_answers_closes_the_others_questions():
    box = Toolbox(None)
    a, b = module("milk", answer="ok"), module("tea")
    box.register(a), box.register(b)
    assert box.command("milk") == "ok"
    assert (a.dropped, b.dropped) == (0, 1)


def test_names_must_differ():
    box = Toolbox(None)
    box.register(module("milk", tool("add", None)))
    with pytest.raises(ValueError):
        box.register(module("tea", tool("add", None)))
