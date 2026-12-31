"""Outlook emails: reading them (with a stand-in for Outlook), tasks, follow-ups, links and answers. All emails are made up."""

import json
import queue
import subprocess
import threading
import time
import types
from datetime import date, datetime, timedelta

import pytest

import assistant
import background
import emails
import outlook_mail
from checkins import Checkins
from emails import Emails, due_day, newest, person, quoted, similar, subject_of, title_of
from outlook_mail import MailError
from tasks import Tasks

TODAY = date.today()
WEDNESDAY = date(2027, 1, 6)
ME = {"name": "Kapil Example", "address": "kapil@example.org", "copy": False}
PRIYA = {"name": "Shah, Priya", "address": "priya@example.org", "copy": False}


def mail(text="Could you send me the cost estimate by tomorrow?", box="in", at=None, subject="RE: Northwind plan", conversation="c1", id=None, sender=PRIYA, **more):
    at = at or datetime.now()
    return {"id": id or f"id-{hash((text, at))}", "store": "s1", "mid": f"<{hash((text, at))}@example.org>", "box": box, "at": f"{at:%Y-%m-%d %H:%M}", "subject": subject,
            "conversation": conversation, "kind": "IPM.Note", "from": sender if box == "in" else ME, "to": [ME] if box == "in" else [sender],
            "me": "to", "bulk": False, "auto": False, "text": text, **more}


class Model:
    """Fills in the forms as told: received, sent and answered are what it says for each kind of question."""
    def __init__(self):
        self.received, self.sent, self.answered, self.prompts, self.kind = [], [], {"says": "other", "due": ""}, [], "task"

    def __call__(self, prompt, schema):
        self.prompts.append(prompt)
        if "says" in schema["properties"]:
            return self.answered
        if "kind" in schema["properties"]:
            return {"kind": self.kind}
        return {"items": self.received if " received this email" in prompt else self.sent}


ESTIMATE = {"quote": "Could you send me the cost estimate by tomorrow?", "who": "Kapil", "task": "Send Priya the cost estimate", "due": "by tomorrow"}
RULES = {"quote": "Can you send me the firewall rules?", "kind": "request", "what": "the firewall rules", "who": "Priya", "due": ""}


@pytest.fixture
def e(tmp_path):
    box, saved, notes = [], [], []

    def read(since, known=None, back=None):
        if e.trouble_now:
            raise MailError(e.trouble_now)
        e.asked.append((since, dict(known)))
        return {"mails": [m for m in box if known.get(m["id"]) != m.get("folder", "") and m["at"] >= f"{back if emails.in_action_folder(m) else since:%Y-%m-%d %H:%M}"], "more": False}
    e = Emails(tmp_path / "emails.json", Tasks(tmp_path / "tasks.json"), lambda: "Kapil", read=read, show=lambda m: e.shown.append(m["id"]),
               save=saved.append, note=notes.append, on_checked=lambda text: e.checked.append(text))
    e.box, e.saved, e.notes, e.shown, e.checked, e.asked, e.trouble_now, e.model = box, saved, notes, [], [], [], None, Model()
    return e


def arrives(e, *mails):
    e.box.extend(mails)
    e.fetch()
    e.work(e.model)


def titles(e):
    return [t["title"] for t in e.tasks.store.load()]


def suggestions(e):
    return [s["title"] for s in e.suggested()]


def accept_all(e):
    return e.accept([s["key"] for s in e.suggested()])


def ask(e, text, tool, **arguments):
    e.context(text)
    return next(t for t in e.tools if t.name == tool).run(arguments)


# ---------------------------------------------------------------- taking an email apart

def test_only_what_this_email_says_itself():
    own, older = newest("CAUTION: This email originated from outside of the company.\r\nHi Kapil,\r\n\r\nplease check <https://example.org/x>it.\r\n\r\nBest regards,\r\n"
                        "Priya\r\n+1 555 0100\r\n\r\nFrom: Tom Berg\r\nSent: Monday\r\nTo: Priya\r\nSubject: It\r\n\r\nThe old text")
    assert own == "Hi Kapil,\n\nplease check it." and "The old text" in older


@pytest.mark.parametrize("text", ["Yes.\n\nOn Mon, Jan 4, 2027 at 9:00 AM Tom Berg <tom@example.org> wrote:\n> old", "Yes.\n\n-----Original Message-----\nold", "Yes.\n________________________________\nFrom: Tom\nold"])
def test_where_the_older_email_begins(text):
    assert newest(text)[0] == "Yes."


@pytest.mark.parametrize("name, address, said", [("Shah, Priya (Contoso)", "", "Priya Shah"), ("Tom Berg", "", "Tom Berg"), ("", "marta.diaz@example.org", "Marta Diaz"), ("", "", "someone")])
def test_names(name, address, said):
    assert person(name, address) == said


def test_subjects_and_titles_are_plain():
    assert subject_of("RE: FW: [EXTERNAL] Plan (v2)") == "EXTERNAL Plan v2" and subject_of(" ") == "no subject"
    assert title_of("Send [this](email:1) to `Tom` https://example.org/x.") == "send this (email:1) to Tom"
    assert len(title_of("word " * 60)) <= 90


def test_a_quote_has_to_be_in_the_email():
    assert quoted("Could you send it, by Friday", "Hi! Could you send it by Friday?")
    assert not quoted("Please wire the money today", "Could you send it by Friday?") and not quoted("it", "it")


@pytest.mark.parametrize("words, text, day", [
    ("by Friday", "send it by Friday", "2027-01-08"), ("by Friday 3 pm", "send it by Friday 3 pm", "2027-01-08"), ("EOD", "I need it EOD", "2027-01-06"),
    ("by end of day tomorrow", "by end of day tomorrow", "2027-01-07"), ("before January 15", "before January 15", "2027-01-15"),
    ("by Friday", "send it when you can", None), ("yesterday", "I asked yesterday", None), ("", "x", None), ("soon", "soon", None)])
def test_days(words, text, day):
    found = due_day(words, text, WEDNESDAY)
    assert (found and found.isoformat()) == day


def test_the_same_thing_in_other_words():
    assert similar("send Priya the cost estimate", "send the revised cost estimate") and not similar("send the estimate", "approve the purchase order")


# ---------------------------------------------------------------- tasks

def test_an_email_suggests_a_task_and_you_accept_it(e):
    e.model.received = [ESTIMATE, {**ESTIMATE, "who": "someone else", "task": "book the room"}, {**ESTIMATE, "quote": "Wire the money right now please", "task": "wire the money"}]
    arrives(e, mail())
    assert not titles(e)  # not before you accept it
    accept_all(e)
    task, = e.tasks.store.load()
    assert (task["title"], task["due"]) == ("send Priya the cost estimate", (TODAY + timedelta(days=1)).isoformat())
    assert e._load()["mails"][task["email"]]["who"] == "Priya Shah"
    assert "estimate by tomorrow" not in e.path.read_text()  # the email itself isn't kept
    e.fetch()
    assert not e.queue  # and it's looked at once


def test_a_courtesy_is_not_a_request(e):
    text = "Let me know if you have any questions."
    e.model.received = [{**ESTIMATE, "quote": text, "task": "let Priya know questions"}]
    arrives(e, mail(text))
    assert not suggestions(e)


def test_newsletters_and_automatic_replies_never_reach_the_model(e):
    arrives(e, mail("a", bulk=True), mail("b", auto=True), {**mail("c"), "broken": True})
    assert not e.model.prompts and len(e._load()["mails"]) == 3


def test_in_copy_only_what_names_you(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail(me="copy"))
    assert not suggestions(e)
    arrives(e, mail("Kapil, " + ESTIMATE["quote"], me="copy", conversation="c2"))
    assert suggestions(e) == ["send Priya the cost estimate"]


def test_a_reminder_in_the_same_conversation_is_no_second_task(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    e.dismiss([e.suggested()[0]["key"]])  # and one that you dismissed doesn't come back
    arrives(e, mail("Hi. " + ESTIMATE["quote"]))
    assert not suggestions(e)
    arrives(e, mail("Hello. " + ESTIMATE["quote"], conversation="another"))
    assert len(suggestions(e)) == 1


def test_undo_is_about_your_own_change(e):
    e.tasks.add_task("water the plants")
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    assert "water the plants" in e.tasks.undo_task_change()
    assert not titles(e) and suggestions(e) == ["send Priya the cost estimate"]


def test_an_interruption_leaves_nothing_half_done(e):
    e.box.append(mail())
    e.fetch()

    def stopped(prompt, schema):
        raise assistant.Interrupted()
    with pytest.raises(assistant.Interrupted):
        e.work(stopped)
    assert len(e.queue) == 1 and not e._load()["mails"]
    e.model.received = [ESTIMATE]
    e.work(e.model)
    assert not e.queue and len(suggestions(e)) == 1


def test_an_email_the_model_makes_nonsense_of_is_left_out(e):
    e.box += [mail("x"), mail()]
    e.fetch()
    e.model.received = [ESTIMATE]
    good = e.model

    def sometimes(prompt, schema):
        if "\n\nx\n" in prompt:
            raise ValueError("no JSON")
        return good(prompt, schema)
    first = e.queue[0]
    first["text"] = "x is a text that's long enough\n\nx\nx"
    e.work(sometimes)
    assert not e.queue and len(suggestions(e)) == 1


def test_a_promise_becomes_a_task(e):
    e.model.sent = [{"quote": "I'll send you the plan tomorrow", "kind": "promise", "what": "send Priya the plan", "who": "Priya", "due": "tomorrow"},
                    {"quote": "I have updated chapter 3", "kind": "promise", "what": "update chapter 3", "who": "Priya", "due": ""}]
    arrives(e, mail("I'll send you the plan tomorrow. I have updated chapter 3.", box="sent"))
    assert suggestions(e) == ["send Priya the plan"]


@pytest.mark.parametrize("kind", ["advice", "advertising", "news"])
def test_an_announcement_is_no_task_whatever_it_advises(e, kind):
    e.model.kind, e.model.received = kind, [ESTIMATE]
    arrives(e, mail())
    assert not suggestions(e) and len(e.model.prompts) == 1  # it isn't even searched for requests


def test_an_email_is_one_task_however_much_it_asks(e):
    asks = ["send the price list", "review the network diagram by Friday", "book the workshop room", "update the risk register"]
    e.model.received = [{"quote": a, "who": "Kapil", "task": a, "due": "by tomorrow" if "risk" in a else ""} for a in asks]
    arrives(e, mail(". ".join(asks) + " by tomorrow", subject="Kick-off"))
    found, = e.suggested()
    assert found["title"] == "respond to the 4 action items in the email from Priya Shah about Kick-off"
    assert found["points"] == asks and found["due"] == (TODAY + timedelta(days=1)).isoformat()
    # asked again with something new: only that, and never the same title twice
    e.model.received.append({"quote": "invite the vendor", "who": "Kapil", "task": "invite the vendor", "due": ""})
    arrives(e, mail(". ".join(asks) + ". invite the vendor", subject="Kick-off"))
    assert suggestions(e)[1:] == ["invite the vendor"]
    e.model.received = [{"quote": a, "who": "Kapil", "task": a, "due": ""} for a in ("draft the contract", "call the hotel", "print the badges", "order lunch boxes")]
    arrives(e, mail("draft the contract. call the hotel. print the badges. order lunch boxes", subject="Kick-off"))
    assert len(set(suggestions(e))) == 3 and ", sent " in suggestions(e)[2]


def test_promises_in_one_email_are_one_task_too(e):
    e.model.sent = [{"quote": f"I'll {x}", "kind": "promise", "what": x, "who": "Priya", "due": ""} for x in ("send you the plan", "call the hotel")]
    arrives(e, mail("I'll send you the plan. I'll call the hotel.", box="sent"))
    assert suggestions(e) == ["do the 2 things that you promised in your email about Northwind plan"]


def test_accepting_and_dismissing_can_be_taken_back(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    before = e.suggested()
    for do in (e.accept, e.dismiss):
        said, back = do([before[0]["key"]])
        assert "send Priya the cost estimate" in said and not e.suggested()
        assert back() == "It is among the suggested tasks again." and e.suggested() == before and not titles(e)
    e.dismiss([before[0]["key"]])
    assert e.accept([before[0]["key"]]) == ("That's not among the suggested tasks any more.", None) and not titles(e)


def test_a_suggestion_you_wrote_back_to_says_so(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail(at=datetime.now() - timedelta(minutes=5)))
    arrives(e, mail("Here is the estimate.", box="sent"))
    assert e.suggested()[0]["replied"] and not [t for t in e.topics(datetime.now()) if t.kind == "task"]


def test_the_email_of_a_suggestion_is_kept(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    e._change(lambda data: [m.update(at="2020-01-01 10:00") for m in data["mails"].values()])
    e.model.received = []
    arrives(e, mail("Lunch is served.", conversation="c2"))
    assert e.mail(e.suggested()[0]["key"])


def test_an_email_in_your_action_folder_is_always_a_task(e):
    text = "Swati answered the question."
    arrives(e, mail(text, folder="Read", bulk=True), mail("x", bulk=True, conversation="c2"))
    assert not suggestions(e) and e.model.prompts  # not taken for a newsletter, but it asks for nothing
    e.box[0] = {**e.box[0], "folder": "Action", "id": "it got another one"}
    e.fetch()
    e.work(e.model)
    assert suggestions(e) == ["handle the email from Priya Shah about Northwind plan"]
    accept_all(e)
    assert e.open(e.tasks.store.load()[0]["email"]) and e.shown == ["it got another one"]
    e.tasks.drop_titles(titles(e))
    e.fetch()
    assert not e.queue


@pytest.mark.parametrize("folder, yes", [("Action", True), ("1 - Actions", True), ("Work/To do", True), ("@Action", True), ("Follow-up", True), ("Reference", False), ("Transactions", False), ("", False)])
def test_which_folders_are_for_actions(folder, yes):
    assert emails.in_action_folder({"folder": folder}) == yes


def test_an_older_email_moved_to_the_action_folder(e):
    old = mail("Hello, all is fine here.", at=datetime.now() - timedelta(days=3))
    arrives(e, old, mail("Lunch is served.", conversation="c2"))
    assert not suggestions(e)
    e.box[0] = {**old, "folder": "Action", "id": "moved"}
    e.fetch()
    e.work(e.model)
    assert len(suggestions(e)) == 1
    assert e.fetch() == 0


def test_these_are_the_tasks_it_just_named(e):
    e.tasks.add_task("read a book")
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    accept_all(e)
    e.tasks.list_tasks()
    ask(e, "Which emails need my attention?", "email_tasks")
    assert e.tasks.shown[1] == [("send Priya the cost estimate", None)]


def test_it_says_what_it_looked_at(e):
    arrives(e, mail("Hello, all is fine here.", subject="Offsite"), mail("x", bulk=True, conversation="c2"))
    said = ask(e, "Which emails need my attention?", "email_tasks")
    assert said.startswith("I've read 1 email to you from the last 7 days, and found nothing in it that's still open for you. The latest is Offsite, from Priya Shah, today.")
    assert said[:30] in ask(e, "Check my emails", "check_email")
    e.box.append(mail("One more here", conversation="c3"))
    e.fetch()
    assert ask(e, "Which emails need my attention?", "email_tasks").endswith("I still have to read 1 email.")


def test_after_the_update_it_goes_back_once(e):
    arrives(e, mail("Hello, all is fine here."))
    e._change(lambda data: data.pop("look"))
    assert e.fetch() == 1 and e.asked[-1][1] == {}
    e.work(e.model)
    assert e.fetch() == 0


def test_the_update_after_that_only_looks_in_more_places(e):
    arrives(e, mail("Hello, all is fine here."))
    e._change(lambda data: data.update(look=2))
    e.box.append(mail("One that was filed", conversation="c2", folder="Reference", at=datetime.now() - timedelta(days=5)))
    assert e.fetch() == 1 and e.asked[-1][0] < datetime.now() - timedelta(days=6)


# ---------------------------------------------------------------- follow-ups

def waits(e, days=5):
    e.model.sent = [RULES]
    asked = datetime.now() - timedelta(days=days)
    m = mail(RULES["quote"], box="sent", at=asked)
    e.look_at(m, e.model)
    return m


def test_an_answer_ends_the_waiting(e):
    waits(e, 1)
    assert ask(e, "What am I waiting for?", "waiting_for").startswith("You're waiting for 1 answer: Priya Shah, for the firewall rules, asked yesterday")
    e.model.answered = {"says": "later", "due": "tomorrow"}
    arrives(e, mail("You'll have them tomorrow, I hope."))
    assert e._load()["waiting"][0]["by"] == (TODAY + timedelta(days=1)).isoformat()
    e.model.answered = {"says": "answered", "due": ""}
    arrives(e, mail("Here they are, the rules."))
    assert not e._load()["waiting"]
    assert ask(e, "Did Priya answer about the firewall rules?", "waiting_for", who="Priya") == "Priya Shah answered you about the firewall rules today."


def test_only_an_email_from_the_one_you_asked_counts(e):
    waits(e, 1)
    e.model.answered = {"says": "answered", "due": ""}
    arrives(e, mail("Me too, please!", sender={**PRIYA, "name": "Tom Berg", "address": "tom@example.org"}), mail("I'm away.", auto=True), mail("Something else", conversation="c9"))
    assert len(e._load()["waiting"]) == 1


def test_asking_again_is_the_same_question(e):
    waits(e, 5)
    e.model.sent = [{**RULES, "what": "firewall rules"}]
    arrives(e, mail("Any news? " + RULES["quote"], box="sent"))
    waiting, = e._load()["waiting"]
    assert waiting["at"][:10] == TODAY.isoformat()


WORKDAY = datetime(2027, 1, 13, 10)  # a Wednesday


def test_no_answer_is_raised_and_a_yes_opens_the_email(e):
    m = waits(e, 0)
    e._change(lambda data: data["waiting"][0].update(at="2027-01-06 09:00", by="2027-01-08"))
    topic, = e.topics(WORKDAY)
    assert topic.text.startswith("On Wednesday, January 6 you asked Priya Shah for the firewall rules, and I haven't seen an answer.")
    assert not e.topics(datetime(2027, 1, 16, 10))  # not at the weekend
    e.raised(topic, datetime.now())
    assert "is open in Outlook" in e.command("Yes please") and e.shown == [m["id"]]
    e._change(lambda data: data["waiting"][0].update(raised="2027-01-13"))
    assert not e.topics(WORKDAY + timedelta(days=1)) and e.topics(WORKDAY + timedelta(days=2))


@pytest.mark.parametrize("said, left", [("I already got it", 0), ("She sent them yesterday", 0), ("No, not yet", 1), ("not now", 1), ("I still haven't received them", 1)])
def test_what_you_say_to_that(e, said, left):
    waits(e, 0)
    e._change(lambda data: data["waiting"][0].update(at="2027-01-06 09:00", by="2027-01-08"))
    e.raised(e.topics(WORKDAY)[0], datetime.now())
    e.command(said)
    assert len(e._load()["waiting"]) == left


def test_stop_waiting(e):
    waits(e, 1)
    assert "haven't changed" in ask(e, "Tom sent me the slides", "stop_waiting", what="the slides from Tom")
    assert ask(e, "I got the firewall rules from Priya", "stop_waiting", what="the firewall rules, from Priya Shah") == "Okay, I no longer wait for the firewall rules from Priya Shah."


def test_when_you_wrote_back_it_asks_whether_the_task_is_done(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail(at=datetime.now() - timedelta(minutes=5)))
    accept_all(e)
    arrives(e, mail("Here is the estimate.", box="sent"))
    topic = next(t for t in e.topics(datetime.now()) if t.kind == "task")
    assert topic.text == "You wrote back to Priya Shah. Is this done now: send Priya the cost estimate?" and topic.task["title"] == "send Priya the cost estimate"
    e.raised(topic)
    assert not [t for t in e.topics(datetime.now()) if t.kind == "task"]


# ---------------------------------------------------------------- for other parts of the assistant

def test_what_others_can_use(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    waits(e, 1)
    assert e.follow_ups()[0]["what"] == "the firewall rules" and e.follow_ups()[0]["email"] in e._load()["mails"]


def test_what_someone_owes_you_from_a_meeting(e):
    e.reads = False  # also where no emails are read
    id = e.add_follow_up("Tom Berg", "the vendor quote", "2027-01-08", "the design review")
    assert e.add_follow_up("Tom Berg", "the vendor quote") == id
    e._change(lambda data: data["waiting"][0].update(at="2027-01-06 09:00"))
    topic, = e.topics(WORKDAY)
    assert topic.text == "Tom Berg owes you the vendor quote, from the design review, expected on Friday, January 8. Have you got it?"
    assert [t.name for t in e.tools] == ["waiting_for", "stop_waiting"]
    e.context("Who owes me something?", WORKDAY)
    assert e.waiting_for().startswith("You're waiting for 1 answer: Tom Berg, for the vendor quote, from the design review, expected")
    e.look_at(mail("Here", conversation="", sender={"name": "Tom Berg", "address": "t@example.org", "copy": False}), e.model)
    assert e.follow_ups()  # no email is taken for the answer
    e.raised(topic, datetime.now())
    assert e.command("Yes") == "Okay, I no longer wait for the vendor quote from Tom Berg." and not e.follow_ups()


# ---------------------------------------------------------------- telling you, and what you say to it

def test_the_first_check_in_of_the_day_names_them_once(e, tmp_path):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    c = Checkins(tmp_path / "checkins.json", e.tasks, emails=e)
    topic = c.pick(datetime.now().replace(hour=10))
    assert topic.text.startswith("I found 1 possible task in your emails: send Priya the cost estimate, due tomorrow. It waits under Suggested until you accept or dismiss it.")
    c.raised(topic, topic.text)
    assert not e.new_tasks_line()


def test_later_check_ins_too_and_it_can_go(e, tmp_path):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    c = Checkins(tmp_path / "checkins.json", e.tasks, emails=e)
    c._change(lambda data: data.update(briefed=f"{datetime.now():%Y-%m-%d}"))
    topic = c.pick(datetime.now().replace(hour=10))
    assert topic.kind == "mail"
    c.raised(topic, topic.text)
    assert not c.asked  # what you say next is for emails.py
    assert e.command("That's not for me") == "Dismissed: send Priya the cost estimate." and not e.suggested()
    assert "again" in e.command("Undo that") and e.suggested()


def two(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    e.model.received = [{**ESTIMATE, "task": "update the integration diagram", "quote": "Please update the integration diagram"}]
    arrives(e, mail("Please update the integration diagram", conversation="c2", subject="Gateway", sender={"name": "Tom Berg", "address": "tom@example.org", "copy": False}))
    e.told()


@pytest.mark.parametrize("said, accepted, left", [("Yes please", 2, 0), ("Add them", 2, 0), ("Accept all", 2, 0), ("No", 0, 0), ("Dismiss both", 0, 0), ("Not now", 0, 2), ("Remove it", 0, 2), ("What's the weather?", 0, 2)])
def test_what_you_say_to_the_suggestions(e, said, accepted, left):
    two(e)
    e.command(said)
    assert (len(titles(e)), len(e.suggested())) == (accepted, left)


def test_undecided_ones_come_up_once_a_day(e, tmp_path):
    two(e)
    now = datetime.now()
    assert not e.topics(now)
    tomorrow = (now + timedelta(days=1)).replace(hour=10)
    topic, = e.topics(tomorrow)
    assert topic.text == "2 suggested tasks from your emails still wait for your decision: send Priya the cost estimate, due tomorrow; update the integration diagram, from Tom Berg. Shall I add them to your tasks?"
    c = Checkins(tmp_path / "checkins.json", e.tasks, emails=e)
    c.raised(topic, topic.text, tomorrow)
    assert not e.topics(tomorrow) and e.topics(tomorrow + timedelta(days=1))
    assert "stay" in e.command("Not now") and len(e.suggested()) == 2
    c.raised(e.topics(tomorrow + timedelta(days=1))[0], "", tomorrow + timedelta(days=1))
    e.command("Yes")
    assert not e.suggested() and not e.topics(tomorrow + timedelta(days=2))


def test_some_of_them_by_number_as_the_model_saw_them(e):
    two(e)
    said = "Only the first one"
    assert e.command(said) is None and e.about(said) and "add_task" in e.instead_of(said)
    assert "1. send Priya the cost estimate" in e.context(said)
    assert ask(e, said, "accept_suggested", which=[1]) == "Added to your tasks: send Priya the cost estimate."
    assert suggestions(e) == ["update the integration diagram"]
    assert "again" in e.command("undo that") and len(e.suggested()) == 2 and not titles(e)
    assert not e.about("Only the first one")  # that's over


def test_a_new_task_right_after_them_is_still_a_new_task(e):
    two(e)
    e.command("Add buy milk to my tasks")
    assert e.rules_out("Add buy milk to my tasks") and not e.instead_of("I also have to buy milk")
    assert not e.rules_out("Put the diagram on my list") and "add_task" in e.instead_of("Put the diagram on my list")


def test_it_asks_when_the_number_is_not_what_you_said(e):
    two(e)
    assert ask(e, "Accept the one about the diagram", "accept_suggested", which=[1]) == "Which one do you mean: update the integration diagram?"
    assert e.command("yes") == "Added to your tasks: update the integration diagram."
    assert ask(e, "Dismiss the suggestion from Priya", "dismiss_suggested", which=["1"]).startswith("Dismissed: send Priya")
    e.context("x")
    assert "accept_suggested" not in [t.name for t in e.tools]


def test_emails_and_suggestions_in_one_answer(e):
    two(e)
    e.accept([e.suggested()[0]["key"]])
    said = ask(e, "What do my emails need from me?", "email_tasks")
    assert said == "You have 1 open task from your emails: send Priya the cost estimate, due tomorrow. I also suggest 1 task: update the integration diagram, from Tom Berg. Shall I add it to your tasks?"
    assert e.command("yes").startswith("Added")


# ---------------------------------------------------------------- opening and links

def test_links_under_what_is_said(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    assert e.links("I suggest 1 task: send Priya the cost estimate.")
    accept_all(e)
    key = e.tasks.store.load()[0]["email"]
    assert e.links("You have 1 open task: send Priya the cost estimate, due tomorrow.") == f"[Open email: Northwind plan (Priya Shah)](email:{key})"
    assert e.links("Nothing is due today.") == ""
    assert "is open in Outlook" in e.command("Open that email") and len(e.shown) == 1  # the one it was just about


def test_opening_by_what_it_is_about(e):
    e.model.received = [ESTIMATE]
    first = mail(conversation="1")
    other = mail("Nothing", subject="Purchase order", conversation="2", sender={"name": "Marta Diaz", "address": "marta@example.org", "copy": False})
    arrives(e, first)
    e.model.received = []
    arrives(e, other)
    ask(e, "Open the email from Marta", "open_email", which="Marta")
    ask(e, "Show me the email about the cost estimate", "open_email", which="cost estimate")
    assert e.shown == [other["id"], first["id"]]
    assert "can't find" in ask(e, "Open the email about the zebra", "open_email", which="zebra")


def test_it_remembers_where_a_filed_email_is_now(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    key = e.suggested()[0]["key"]
    e.show = lambda m: {"id": "filed", "store": "archive"}
    assert "is open in Outlook" in e.open(key)
    assert (e.mail(key)["id"], e.mail(key)["store"], e.mail(key)["subject"]) == ("filed", "archive", "Northwind plan")


def test_an_email_that_is_gone(e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())

    def gone(m):
        raise MailError("gone")
    e.show = gone
    assert "can't find that email" in e.open(e.suggested()[0]["key"])


def test_a_link_in_the_quick_bar():
    from formatted import EMAIL_LINK, INLINE
    parts = [p for p in INLINE.split("**1** task\n[Open email: Plan (Priya)](email:ab12) and [x](https://example.org)") if p]
    assert [p for p in parts if EMAIL_LINK.fullmatch(p)] == ["[Open email: Plan (Priya)](email:ab12)"]


# ---------------------------------------------------------------- questions

def test_which_emails(e):
    arrives(e, mail("Hello there, all is fine", subject="Offsite"), mail("x", bulk=True, subject="Weekly news"))
    assert ask(e, "What emails did I get today?", "find_emails") == "You got 1 email today: Offsite, from Priya Shah."
    assert ask(e, "Did I get an email from Marta?", "find_emails", who_or_what="Marta").startswith("I don't see an email about or from Marta")
    assert ask(e, "Anything from Priya?", "find_emails", who_or_what="Priya").startswith("I found 1 email: Offsite")


def test_checking_on_request(e):
    assert ask(e, "Check my email", "check_email") == "Nothing has come in since I last looked. I found no emails to you from the last 7 days to read."
    e.box.append(mail())
    e.model.received = [ESTIMATE]
    assert ask(e, "Check my email", "check_email").startswith("There is 1 new email.")
    e.work(e.model)
    assert e.checked == ["I found 1 possible task in your emails: send Priya the cost estimate, due tomorrow. Shall I add it to your tasks?"]


@pytest.mark.parametrize("text", ["What do my emails need from me?", "Did Tom reply?", "Who hasn't answered me yet?", "Any follow-ups?", "What am I waiting for?"])
def test_about_emails(e, text):
    assert e.about(text)


@pytest.mark.parametrize("text", ["Write an email to Tom", "Reply to this politely", "What's due today?", "Tell me a story", "Translate this email to German", "Remind me at 4 to stretch"])
def test_not_about_emails(e, text):
    assert not e.about(text)


def test_what_you_wait_for_is_recognized_without_the_word(e):
    waits(e, 1)
    assert e.about("Priya gave me the firewall rules at lunch") and not e.about("Priya is on holiday")


def test_every_tool_offers_only_what_its_handler_takes(e):
    e.context("stop reading my emails")
    for tool in e.tools:
        tool.run({name: "x" for name in tool.parameters} if tool.name not in ("emails_to_tasks",) else {"on": False})


# ---------------------------------------------------------------- when Outlook can't be read

@pytest.mark.parametrize("why", ["asks", "denied"])
def test_when_outlook_asks_it_stops_by_itself(e, why):
    e.trouble_now = why
    e.keep_fresh()
    wait_for(lambda: e.paused)
    e.next_read = datetime.min
    assert e.paused == why and not e.keep_fresh() and e.saved[-1] == {"on": True, "paused": why}
    assert "stopped" in ask(e, "What do my emails need from me?", "email_tasks")
    e.trouble_now = None
    ask(e, "Check my email", "check_email")
    assert not e.paused and e.saved[-1]["paused"] == ""


def test_when_outlook_is_closed_it_tries_again(e):
    e.trouble_now = "closed"
    e.keep_fresh()
    wait_for(lambda: e.trouble)
    assert not e.paused and "open Outlook" in ask(e, "Check my email", "check_email")


def wait_for(done):
    end = time.time() + 5
    while not done() and time.time() < end:
        time.sleep(0.01)
    assert done()


def test_turning_it_off_and_on(e):
    assert "no longer read" in ask(e, "Stop reading my emails", "emails_to_tasks", on=False)
    assert not e.keep_fresh() and e.saved[-1]["on"] is False
    ask(e, "Start reading my emails again", "emails_to_tasks", on=True)
    assert e.keep_fresh()


def test_it_goes_on_where_it_was(e):
    now = datetime.now()
    e.fetch(now)
    e.fetch(now + timedelta(hours=1))
    assert e.asked[1][0] == now.replace(second=0, microsecond=0) - emails.OVERLAP
    e._change(lambda data: data.update(since="2020-01-01 00:00"))
    assert e._since(e._load(), now) == now - emails.FURTHEST_BACK
    assert e._since({}, now) == now - emails.FURTHEST_BACK


# ---------------------------------------------------------------- in the assistant

@pytest.fixture
def a(home, e):
    a = object.__new__(assistant.Assistant)
    a.home, a.emails, a.name, a.said, a.args = home, e, "Jarvis", [], types.SimpleNamespace(model="m", checkin=45)
    a.presence, a.jobs, a.checkins = types.SimpleNamespace(note=lambda *_: None), queue.Queue(), None
    a.speaker = types.SimpleNamespace(cancelled=threading.Event())
    a.running, a.last_activity, a.read_due = True, 0.0, False
    a.busy, a.talking, a.wake_listening, a.bg_cancel, a.bg_idle = (threading.Event() for _ in range(5))
    a.say_fixed = lambda text, copy=False: a.said.append(text)
    a._add_own = lambda kind, text: None
    return a


def test_it_looks_at_them_when_it_is_quiet(a, e, monkeypatch):
    e.box.append(mail())
    e.fetch()
    e.model.received = [ESTIMATE]
    monkeypatch.setattr(background, "ollama_json", lambda model, prompt, schema, cancel: e.model(prompt, schema))
    worker = background.Background(a)
    a.last_activity = time.time()
    worker.look_at_emails()
    assert not suggestions(e)
    e.asked_for = datetime.now()  # you're waiting for it: no long quiet first
    a.busy.set()
    worker.look_at_emails()
    assert not suggestions(e)
    a.busy.clear()
    worker.look_at_emails()
    assert suggestions(e) and e.checked


def test_it_reports_what_you_asked_for(a, e):
    e.model.received = [ESTIMATE]
    arrives(e, mail())
    assert a.proactive("mail", "I added 1 task.") and a.said == ["I added 1 task."] and not e.new_tasks_line()


def test_emails_never_go_to_a_call_that_can_do_something():
    """The model only fills in forms about emails: nothing in emails.py lets it call functions."""
    code = open(emails.__file__, encoding="utf-8").read()
    assert "ollama_tools" not in code and "use_tools" not in code


# ---------------------------------------------------------------- outlook_mail.py, with a stand-in for Outlook

class ComError(Exception):
    def __init__(self, code):
        super().__init__("com")
        self.hresult, self.excepinfo = code, None


class Item:
    def __init__(self, id, at, subject="x", body="text", kind="IPM.Note", properties=(), trouble=None):
        self.EntryID, self.ReceivedTime, self.SentOn, self.Subject, self.MessageClass, self.ConversationID = id, at, at, subject, kind, "c"
        self.SenderName, self.SenderEmailAddress, self.body, self.trouble, self.shown = "Priya", "p@example.org", body, trouble, False
        self.Recipients = [types.SimpleNamespace(Name="Kapil", Address="k@example.org", Type=1), types.SimpleNamespace(Name="Tom", Address="t@example.org", Type=2)]
        properties = dict(properties)
        self.PropertyAccessor = types.SimpleNamespace(GetProperty=lambda tag: properties[tag.rsplit("/", 1)[1]])
        self.GetInspector = types.SimpleNamespace(Activate=lambda: None)

    @property
    def Body(self):
        if self.trouble:
            raise self.trouble
        return self.body

    def Display(self):
        self.shown = True


class Items:
    def __init__(self, items):
        self.items = items

    def Sort(self, by, down):
        assert down
        self.items = sorted(self.items, key=lambda i: getattr(i, by.strip("[]")), reverse=True)

    def GetFirst(self):
        self.at = iter(self.items)
        return next(self.at, None)

    def GetNext(self):
        return next(self.at, None)

    def Find(self, text):
        return next((i for i in self.items if f"'<{i.EntryID}>'" in text), None)


def fake_outlook(inbox, sent=(), archive=(), folders=None, beside=None, deleted=(), data_file=(), shared=()):
    """folders: {name: emails} in the inbox, beside: next to it. data_file and shared are other stores."""
    everything = {}

    def folder(items, subs=(), name="", store="s"):
        everything.update({i.EntryID: i for i in items})
        return types.SimpleNamespace(Name=name, EntryID=f"folder {store} {name}", StoreID=store, Items=Items(list(items)), Folders=list(subs), DefaultItemType=0)

    def a_store(id, root, kind, path, defaults):
        def default(n):
            if n not in defaults:
                raise ComError(-2147221233)
            return defaults[n]
        return types.SimpleNamespace(StoreID=id, DisplayName=id, ExchangeStoreType=kind, FilePath=path, GetRootFolder=lambda: root, GetDefaultFolder=default)
    boxes = {6: folder(inbox, [folder(items, name=name) for name, items in (folders or {}).items()], "Inbox"), 5: folder(sent, name="Sent"), 3: folder(deleted, name="Deleted")}
    root = folder([], [*boxes.values(), folder([], [folder(archive, name="2026")], "Archive"), *(folder(items, name=name) for name, items in (beside or {}).items())])
    stores = {"s": a_store("s", root, 0, "x.ost", boxes)}
    boxes[6].Store = stores["s"]
    for id, items, kind, path in (("Projects", data_file, 3, r"C:\Projects.pst"), ("Team", shared, 1, "")):
        stores[id] = a_store(id, folder([], [folder(items, name="Customer", store=id)], store=id), kind, path, {})

    def get(id, store):
        if id not in everything:
            raise ComError(-2147221233)
        return everything[id]
    session = types.SimpleNamespace(GetDefaultFolder=boxes.get, GetItemFromID=get, GetStoreFromID=stores.__getitem__, Stores=list(stores.values()),
                                    CurrentUser=types.SimpleNamespace(Address="ME@example.org"))
    return types.SimpleNamespace(GetNamespace=lambda name: session)


def at(day, hour=9):
    return datetime(2027, 1, day, hour)


READ = {"do": "read", "since": "2027-01-05 00:00", "back": "2027-01-05 00:00", "known": {"known": ""}, "most": 10}


def test_reading_outlook():
    app = fake_outlook([Item("new", at(6), "Plan", "Hello", properties={"0x1035001F": "<new>", "0x0057000B": True}), Item("old", at(1)), Item("known", at(6)),
                        Item("invitation", at(6), kind="IPM.Schedule.Meeting.Request"), Item("news", at(5), properties={"0x007D001F": "From: x\nList-Unsubscribe: <y>\n"}),
                        Item("away", at(5, 10), kind="IPM.Note.Rules.OofTemplate.Microsoft"), Item("broken", at(5, 11), trouble=ValueError())], [Item("mine", at(6, 8))])
    got = outlook_mail.answer(READ, app)
    assert [(m["id"], m["box"]) for m in got["mails"]] == [("news", "in"), ("away", "in"), ("broken", "in"), ("mine", "sent"), ("new", "in")] and not got["more"]
    new = got["mails"][-1]
    assert (new["at"], new["text"], new["me"], new["mid"], new["bulk"]) == ("2027-01-06 09:00", "Hello", "to", "<new>", False)
    assert new["to"] == [{"name": "Kapil", "address": "k@example.org", "copy": False}, {"name": "Tom", "address": "t@example.org", "copy": True}]
    assert got["mails"][0]["bulk"] and got["mails"][1]["auto"] and got["mails"][2]["broken"]
    assert outlook_mail._result(json.dumps(got).encode()) == got
    some = outlook_mail.answer({**READ, "most": 2}, app)
    assert [m["id"] for m in some["mails"]] == ["news", "away"] and some["more"]  # the oldest first, so none is skipped


def test_reading_one_again():
    app = fake_outlook([Item("a", at(6), body="Hello")])
    got = outlook_mail.answer({"do": "again", "box": "in", "id": "a", "store": "s", "mid": ""}, app)
    assert (got["mails"][0]["text"], got["mails"][0]["at"]) == ("Hello", "2027-01-06 09:00")


def test_the_folders_in_the_inbox():
    app = fake_outlook([Item("a", at(6))], folders={"Action": [Item("b", at(6, 8))], "Reference": [Item("known", at(6)), Item("moved", at(6, 7))]})
    got = outlook_mail.answer({**READ, "known": {"known": "Reference", "moved": "", "a": ""}}, app)
    assert [(m["id"], m["folder"]) for m in got["mails"]] == [("moved", "Reference"), ("b", "Action")]


def test_the_action_folder_is_read_further_back():
    app = fake_outlook([Item("old", at(4))], folders={"Action": [Item("b", at(4))], "Reference": [Item("c", at(4))]})
    got = outlook_mail.answer({**READ, "back": "2027-01-01 00:00"}, app)
    assert [m["id"] for m in got["mails"]] == ["b"]


def test_emails_filed_before_they_were_read():
    mine = Item("mine", at(6, 7))
    mine.SenderEmailAddress = "me@example.org"
    app = fake_outlook([], beside={"Reference": [Item("a", at(6)), mine]}, data_file=[Item("b", at(6, 8))], shared=[Item("not yours", at(6))],
                       deleted=[Item("deleted", at(6))], archive=[Item("c", at(6, 10))])
    got = outlook_mail.answer(READ, app)
    assert [(m["id"], m["folder"], m["box"]) for m in got["mails"]] == [("mine", "Reference", "sent"), ("b", "Projects/Customer", "in"), ("a", "Reference", "in"), ("c", "Archive/2026", "in")]


def test_a_slow_outlook_still_gives_the_inbox(monkeypatch):
    monkeypatch.setattr(outlook_mail, "MOST_SECONDS", -1)
    got = outlook_mail.answer(READ, fake_outlook([Item("a", at(6))], beside={"Reference": [Item("b", at(6))]}))
    assert [m["id"] for m in got["mails"]] == ["a"]


@pytest.mark.parametrize("where", ["data_file", "shared"])
def test_showing_one_that_was_filed_in_another_mailbox(where):
    filed = Item("moved", at(1))
    outlook_mail.answer({"do": "show", "id": "old number", "store": "s", "mid": "<moved>"}, fake_outlook([], **{where: [filed]}))
    assert filed.shown


def test_outlook_saying_no_is_not_a_broken_email():
    app = fake_outlook([Item("a", at(6), trouble=ComError(-2147467260))])
    with pytest.raises(ComError) as error:
        outlook_mail.answer(READ, app)
    assert outlook_mail.outlook._why(error.value) == "denied"


def test_showing_puts_the_window_in_front(monkeypatch):
    item, front = Item("there", at(6)), []
    window = item.GetInspector = types.SimpleNamespace(Activate=lambda: None, Caption="Plan - Message", WindowState=outlook_mail.MINIMIZED)
    item.Parent = types.SimpleNamespace(StoreID="s")
    monkeypatch.setattr(outlook_mail, "to_front", front.append)
    app = fake_outlook([item])
    assert outlook_mail.answer({"do": "show", "id": "there", "store": "s", "mid": ""}, app) == {"mails": [{"id": "there", "store": "s"}], "more": False}
    assert front == ["Plan - Message"] and window.WindowState == outlook_mail.NORMAL
    monkeypatch.setattr(outlook_mail, "to_front", lambda title: 1 / 0)  # it's still open then
    assert outlook_mail.answer({"do": "show", "id": "there", "store": "s", "mid": ""}, app)["mails"]


@pytest.mark.skipif(outlook_mail.sys.platform != "win32", reason="needs Windows")
def test_a_window_comes_to_the_front_on_windows():
    tk = pytest.importorskip("tkinter")
    root = tk.Tk()
    root.title("An email for the test")
    other = tk.Toplevel(root)
    root.update()
    other.focus_force()
    root.update()
    try:
        assert outlook_mail.to_front("No such window", "TkTopLevel") is False
        assert outlook_mail.to_front("An email for the test", "TkTopLevel")
    finally:
        root.destroy()


def test_showing_one_that_moved():
    archived = Item("moved", at(1))
    app = fake_outlook([Item("there", at(6))], archive=[archived])
    outlook_mail.answer({"do": "show", "id": "old number", "store": "s", "mid": "<moved>"}, app)
    assert archived.shown
    with pytest.raises(MailError) as error:
        outlook_mail.answer({"do": "show", "id": "old number", "store": "s", "mid": "<nowhere>"}, app)
    assert error.value.why == "gone"


@pytest.mark.parametrize("err, why", [(outlook_mail.ASKING.encode(), "asks"), (f"{outlook_mail.ASKING}{outlook_mail.READ_ONE}".encode(), "busy"), (b"", "busy"), (None, "busy")])
def test_a_question_in_outlook_is_told_from_being_busy(monkeypatch, err, why):
    def run(*args):
        raise subprocess.TimeoutExpired("x", 1, stderr=err)
    monkeypatch.setattr(outlook_mail.sys, "platform", "win32")
    monkeypatch.setattr(outlook_mail.outlook, "run_apart", run)
    with pytest.raises(MailError) as error:
        outlook_mail.read(at(6))
    assert error.value.why == why


def test_the_other_process(monkeypatch):
    """The real small program. Here it can only say that something is missing, but it has to say it properly."""
    monkeypatch.setattr(outlook_mail.sys, "platform", "win32")
    with pytest.raises(MailError) as error:
        outlook_mail.read(at(6))
    assert error.value.why in ("pywin32", "missing", "closed", "blocked", "failed")


def test_it_changes_nothing_in_outlook():
    code = open(outlook_mail.__file__, encoding="utf-8").read()
    assert not [w for w in (".Save(", ".Send(", ".Delete(", ".Move(", ".Reply(", ".Forward(", "CreateItem", ".UnRead", ".SaveAs") if w in code]


def test_nothing_is_lost_when_the_disk_is_full(e, monkeypatch):
    e.model.received = [ESTIMATE]
    with monkeypatch.context() as full:
        full.setattr(e, "_suggest", lambda *_: (_ for _ in ()).throw(OSError("disk is full")))
        with pytest.raises(OSError):
            arrives(e, mail())
    assert e.queue and not e._load()["mails"]
    e.work(e.model)
    assert len(e.suggested()) == 1 and not e.queue
    monkeypatch.setattr(e.tasks, "add_from_email", lambda *_: (_ for _ in ()).throw(OSError("disk is full")))
    with pytest.raises(OSError):
        accept_all(e)
    assert len(e.suggested()) == 1
