"""Questions that stay open for a few minutes (questions.py)."""
from datetime import datetime, timedelta

from questions import OpenQuestion


class Feature:
    waiting = OpenQuestion(timedelta(minutes=3), clock=lambda self: self.now)
    either = OpenQuestion(lambda q: timedelta(minutes=q), clock=lambda self: self.now)
    now = datetime(2026, 12, 23, 12)


def test_it_closes_by_itself():
    a, b = Feature(), Feature()
    assert a.waiting is None
    a.waiting = ("remove", 1)
    assert a.waiting == ("remove", 1) and b.waiting is None
    a.now += timedelta(minutes=3)
    assert a.waiting
    a.waiting = a.waiting  # its time starts again
    a.now += timedelta(minutes=2)
    assert a.waiting
    a.now += timedelta(minutes=2)
    assert a.waiting is None
    a.waiting = "again"
    a.waiting = None
    assert a.waiting is None


def test_a_time_of_its_own():
    a = Feature()
    a.either = 10
    a.now += timedelta(minutes=9)
    assert a.either
    a.either = 1
    a.now += timedelta(minutes=2)
    assert a.either is None


def test_a_feature_that_asked_long_ago_no_longer_offers_the_answer(tmp_path, monkeypatch):
    """Its function for the answer stayed in the model's list until something else was asked."""
    import questions
    from evidence import Evidence
    from goals import Goals
    e = Evidence(tmp_path / "evidence.json", Goals(tmp_path / "goals.md"))
    e._ask("details", id=1)
    assert [t.name for t in e.tools] == ["update_evidence"]

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now() + timedelta(minutes=4)
    monkeypatch.setattr(questions, "datetime", Later)
    assert "log_evidence" in [t.name for t in e.tools]
