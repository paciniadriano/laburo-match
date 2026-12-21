"""The user's habits: what their own writing does that the letter's form rules forbid. Only text
they typed counts, what they asked to avoid wins, and a habit reaches both the writer (STYLE)
and the checks, so the two never disagree."""

from datetime import date
from typing import Any

from src.app.drafting.checks import check_draft
from src.app.drafting.habits import Habits, habits_of
from src.app.drafting.inputs import draft_context
from src.app.drafting.sent import hand_written
from src.db.models import Evidence, Job
from src.models.drafting import DraftContent, Paragraph, Sentence
from src.models.profile import WritingStyle

TODAY = date(2026, 12, 21)
SYSTEM = "I built the checkout in React. I led the front-end team."
POSTING = Job(title="Frontend Developer", company="Acme", language="en", raw_text="We use React.")
REACT = Evidence(
    label="E1",
    kind="skill",
    name="React",
    strength="detailed",
    periods=[],
    based_on=[],
    quote="React",
    source="cv",
    active=True,
)


def _context(hand: list[tuple[str, str]], style: WritingStyle | None = None):
    style = style or WritingStyle()
    return draft_context(POSTING, [], [], [], [REACT], style, "CV", "en", TODAY, hand_written=hand)


def _rules(text: str, context: Any, style: WritingStyle | None = None) -> set[str]:
    sentence = Sentence(text=text, evidence_ids=["E1"], gap="")
    draft = DraftContent(
        greeting="",
        sign_off="",
        signature="",
        letter=[Paragraph(sentences=[sentence])],
        answers=[],
        summary=[],
    )
    return {f.rule for f in check_draft(draft, context, style or WritingStyle())}


def test_a_phrase_they_added_by_hand_is_theirs():
    sent = SYSTEM + " I am passionate about clean interfaces."
    assert habits_of([], [(SYSTEM, sent)], []).phrases == ("passionate about",)


def test_a_phrase_the_model_left_in_the_letter_is_not_theirs():
    """A letter corrected through feedback is the model's: an editor's leftover sent as is
    must not come back as the user's voice in every later letter."""
    system = SYSTEM + " I am passionate about clean interfaces."
    assert habits_of([], [(system, system + " Thanks.")], []) == Habits()


def test_a_phrase_in_what_they_wrote_about_themselves_is_theirs():
    own = ["Soy desarrollador front-end y apasionado por la accesibilidad."]
    assert habits_of(own, [], []).phrases == ("apasionado por",)


def test_a_phrase_they_asked_to_avoid_never_becomes_a_habit():
    own = ["I am passionate about accessibility."]
    assert habits_of(own, [], ["Passionate about"]).phrases == ()


def test_punctuation_counts_only_where_they_added_it():
    with_semicolon = SYSTEM.replace(". I led", "; I led")
    assert habits_of([], [(SYSTEM, with_semicolon)], []).semicolons
    assert not habits_of([], [(with_semicolon, with_semicolon)], []).semicolons
    listed = SYSTEM + " Trabajé con: React, Angular y Azure."
    assert habits_of([], [(SYSTEM, listed)], []).colons


def test_a_colon_that_is_not_inside_a_sentence_is_no_habit():
    """A greeting, a label line, a link and a time all carry a colon and say nothing about how
    the user builds a sentence."""
    sent = "\n".join(
        [
            "Estimados:",
            "Asunto: Postulación Frontend",
            "Links: https://ana.dev",
            SYSTEM,
            "Puedo hablar a las 10:30.",
        ]
    )
    assert not habits_of([], [(SYSTEM, sent)], []).colons


def test_a_habit_reaches_the_writer_and_the_checks():
    sent = SYSTEM + " I am passionate about clean interfaces; it shows in my work."
    context = _context([(SYSTEM, sent)])
    assert (
        "Their own writing uses (allowed in this letter, never required): the phrase "
        '"passionate about", semicolons'
    ) in context.text
    rules = _rules("I am passionate about React; I used it every day.", context)
    assert "banned_phrase" not in rules
    assert "semicolon" not in rules


def test_without_habits_the_form_rules_stand():
    context = _context([])
    assert "Their own writing uses" not in context.text
    rules = _rules("I am passionate about React; I used it every day.", context)
    assert {"banned_phrase", "semicolon"} <= rules


def test_what_they_asked_to_avoid_wins_over_their_letters():
    sent = SYSTEM + " I am passionate about clean interfaces."
    style = WritingStyle(phrases_to_avoid=["passionate about"])
    context = _context([(SYSTEM, sent)], style)
    assert "banned_phrase" in _rules("I am passionate about React.", context, style)


def test_only_a_letter_changed_by_hand_gives_its_two_versions():
    letter = DraftContent(
        greeting="Hi,",
        sign_off="Best,",
        signature="Ana",
        letter=[Paragraph(sentences=[Sentence(text=SYSTEM, evidence_ids=[], gap="")])],
        answers=[],
        summary=[],
    ).model_dump(mode="json")
    assert hand_written({"content": letter}) is None
    system, sent = hand_written({"content": letter, "sent_letter": "My own letter."}) or ("", "")
    assert SYSTEM in system and sent == "My own letter."
