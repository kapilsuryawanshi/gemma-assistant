"""Lists in an answer, taken over in the conversation document as they were written."""
import pytest

from document import Document, fitted, update
from written import Written, clean

OUTLINE = """I can certainly help with that.

### Onboarding Presentation Template

* **Slide 1: Welcome**
    * *Focus:* Who we are (e.g., the team, the office).
* **Slide 2: First Week**
    * **Focus:** What happens each day. (Use the plan detailed in the previous response).
    * **Length**: Five minutes.
* **Slide 3: Questions**
    * **Focus:** Where to ask.

Which slide do you want to start with?"""
DESIGN = """## Slide Design Suggestions
### Slide 1: Welcome
- **Picture:** The team.
### Slide 2: First Week
- **Picture:** A calendar.
### Slide 3: Questions
- **Picture:** A telephone.
### Colours
- **Main:** Blue."""
BETTER = """### Refined Focus for Slide 2

The first week is about people, not about tools.

* **Monday:** Meet the team.
* **Tuesday:** A walk with a mentor.
* **Friday:** Lunch together."""


class Model:
    """Answers with what's in answers, in turn, and otherwise that nothing changes."""

    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def __call__(self, prompt, schema):
        if list(schema["properties"]) == ["about"]:
            return {"about": "Slides for new colleagues."}
        self.prompts.append(prompt)
        return self.answers.pop(0) if self.answers else {}


def talk(model, doc, *said):
    for asked, answer in said:
        doc = update(model, doc, [("Kapil", asked), ("Jarvis", answer)], "Kapil", "Jarvis")
    return doc


@pytest.fixture
def template():
    return talk(Model({"title": "Onboarding"}), Document(), ("Make me a template for the onboarding", OUTLINE))


def test_a_list_is_taken_over_as_it_was_written(template):
    assert template.markdown() == """# Onboarding

Slides for new colleagues.

## Onboarding Presentation Template

- **Slide 1: Welcome**
  - **Focus:** Who we are (e.g., the team, the office).
- **Slide 2: First Week**
  - **Focus:** What happens each day.
  - **Length:** Five minutes.
- **Slide 3: Questions**
  - **Focus:** Where to ask.
"""
    assert Document.parse(template.markdown()).markdown() == template.markdown()


def test_a_better_slide_goes_where_that_slide_is(template):
    model = Model({"replaced": [1]})
    lines = talk(model, template, ("Can you refine slide 2's focus?", BETTER)).lines()
    at = lines.index("**Slide 2: First Week**")
    assert lines[at + 1:at + 7] == ["  \u00b6 The first week is about people, not about tools.", "  **Monday:** Meet the team.", "  **Tuesday:** A walk with a mentor.",
                                    "  **Friday:** Lunch together.", "  **Length:** Five minutes.", "**Slide 3: Questions**"]
    assert len(model.prompts) == 1  # nothing else needed the model


def test_more_about_the_same_slides_is_put_together(template):
    doc = talk(Model(), template, ("Create a design for the slides", DESIGN))
    assert [h for h, _ in doc.sections] == ["", "Onboarding Presentation Template"]
    lines = doc.lines()
    assert lines[lines.index("**Slide 3: Questions**"):] == ["**Slide 3: Questions**", "  **Focus:** Where to ask.", "  **Picture:** A telephone.", "**Colours**", "  **Main:** Blue."]


def test_another_subject_gets_its_own_part(template):
    shopping = "### Lunch\n- Bread\n- Cheese\n- Apples"
    for place in (0, 1, 2):  # also when the model puts it in a list it has nothing to do with
        doc = talk(Model({"place": place, "heading": "Lunch"}), template, ("What do I buy?", shopping))
        assert doc.sections[-1] == ("Lunch", ["Bread", "Cheese", "Apples"]) and doc.sections[1] == template.sections[1]


def test_what_is_said_about_a_slide_goes_there_too(template):
    doc = talk(Model({"new": [{"section": "Slide 3", "text": "**Speaker:** Lena."}, {"section": "Notes", "text": "**Focus:** Where to ask questions."},
                              {"section": "Notes", "text": "**Template:** A template was provided for the slides."}]}),
               template, ("Lena does slide 3", "Noted."))
    assert doc.lines()[-2:] == ["  **Focus:** Where to ask.", "  **Speaker:** Lena."]


def test_the_model_can_only_change_the_slide_that_was_talked_about(template):
    numbered, numbers = template.numbered("make slide 2 shorter")
    assert [template.lines()[n - 1].strip()[:12] for n in numbers] == ["**Slide 2: F", "**Focus:** W", "**Length:** "]
    assert "**Slide 1: Welcome** (with details)" in numbered


def test_what_goes_to_the_model_can_be_shorter_than_the_page(template):
    whole = template.markdown()
    assert "(e.g." not in fitted(template, len(whole) - 1).markdown() and "Where to ask" in fitted(template, len(whole) - 1).markdown()
    assert "Where to ask" not in fitted(template, 120).markdown() and template.markdown() == whole


def test_a_list_on_one_level():
    flat = "### Plan\n- Step 1: Pack\n- Boxes\n- Step 2: Move\n- Van"
    assert Written(flat).lines == ["**Step 1:** Pack", "  Boxes", "**Step 2:** Move", "  Van"]


@pytest.mark.parametrize("answer", ["Just one sentence.", "Two things:\n- tea\n- milk", "```\n- a\n- b\n- c\n```", "2026. It was a good year.\n\nReally."])
def test_not_a_list(answer):
    found = Written(answer)
    assert not found and found.rest == answer


@pytest.mark.parametrize("line, better", [("**Focus**: x", "**Focus:** x"), ("*Focus:* x", "**Focus:** x"), ("**Why?** x", "**Why?** x"), ("Skill Deep Dive:", "**Skill Deep Dive:**"),
                                          ("It takes $O(n^2)$ $\\rightarrow$ slow", "It takes O(n^2) \u2192 slow"), ("It costs $5 or $6", "It costs $5 or $6"),
                                          ("Use it as described above.", "Use it.")])
def test_the_same_style_everywhere(line, better):
    assert clean(line) == better


def test_a_heading_is_not_repeated_under_itself():
    doc = Document().edited("T", [], [{"section": "Porto", "text": "**Porto:** a bookshop."}, {"section": "Porto", "text": "**Porto:** a tasting."}])
    assert doc.sections == [("Porto", ["A bookshop.", "A tasting."])]


def test_a_list_is_still_known_when_it_is_started_again(home):
    from talks import Talk
    flat = talk(Model({"title": "Lunch"}), Document(), ("What do I buy?", "### Lunch\n- Bread\n- Cheese\n- Apples"))
    before = Talk()
    before.doc = flat
    saved = before.saved()
    assert saved["lists"] == ["Lunch"] and Talk(page=saved["page"], lists=saved["lists"]).doc.is_list("Lunch")


def test_the_fullest_of_two_points_that_say_the_same_stays():
    task = "Lena does the database and Tomas the batch job."
    more = task + " Tomas is away from February 2 to 6."
    doc = Document().edited("T", [], [{"section": "S", "text": f"**Tasks:** {t}"} for t in (task, "The demo is on May 3.")])
    doc = doc.edited("T", [{"line": 1, "text": f"**Tasks:** {more}"}], [{"section": "S", "text": f"**Tasks:** {more}"}])
    assert doc.lines() == ["**Tasks:**", "  " + more, "  The demo is on May 3."]
    one = Document("T", [("S", [f"**Tasks:** {task}"])]).edited("T", [], [{"section": "S", "text": f"**Tasks:** {more}"}])
    assert one.lines() == [f"**Tasks:** {more}"]


def test_a_line_with_two_labels_is_two_points():
    doc = Document().edited("T", [], [{"section": "S", "text": "**Files:** from 14 suppliers. **Destination:** Postgres."}])
    assert doc.lines() == ["**Files:** From 14 suppliers.", "**Destination:** Postgres."]
