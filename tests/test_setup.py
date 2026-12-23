"""The shared setup in conftest.py does what the other tests rely on."""

import pytest

import assistant


def test_calling_the_model_fails_the_test():
    with pytest.raises(pytest.fail.Exception, match="tried to call"):
        assistant.ollama_json("any-model", "hello", {"type": "object"})


def test_home_is_a_fresh_temporary_folder(home, tmp_path):
    assert home.root == tmp_path / "Assistant"
    assert home.index_path.exists()
    assert not home.reminders_path.exists()
