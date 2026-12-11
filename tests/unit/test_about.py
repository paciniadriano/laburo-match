"""The user's "about me": kept in their own words, its years theirs to round, read by letters
and never by matching."""

from datetime import date
from typing import Any

from src.app.drafting.checks import check_draft
from src.app.drafting.inputs import draft_context
from src.app.matching.linking import linkable_evidence
from src.app.profile.about import about_years_note, check_about
from src.app.profile.evidence import evidence_set_hash
from src.db.models import Evidence, Job
from src.models.drafting import DraftContent, Paragraph, Sentence
from src.models.profile import WritingStyle
from tests.factories import make_diff

TODAY = date(2026, 12, 11)
MINE = "Soy desarrolladora front hace casi 20 años y me interesan los productos que usa gente real."


def _item(label: str, kind: str, name: str, **columns: Any) -> Evidence:
    fields: dict[str, Any] = {"strength": "detailed", "periods": [], "based_on": [], "quote": ""}
    fields |= {"source": "cv", "active": True, "content_hash": label} | columns
    return Evidence(label=label, kind=kind, name=name, **fields)


JOB = _item("E1", "experience", "Frontend Lead at Nimbus", periods=[["2008-06-01", "2026-12-01"]])
ABOUT = _item("E9", "about", "About me", source="user", quote=MINE)
POSTING = Job(title="Frontend Lead", company="Acme", language="es", raw_text="React")


# --- kept as the user wrote it ------------------------------------------------------------


def test_the_text_is_kept_when_every_word_is_the_users():
    checked = check_about(make_diff(about=f" {MINE} "), f"Mi about: {MINE}", "")

    assert checked.diff.about == MINE and checked.not_applied == []


def test_a_text_the_model_improved_is_not_kept():
    improved = "Soy una apasionada desarrolladora front con casi 20 años de trayectoria."
    checked = check_about(make_diff(about=improved), f"Mi about: {MINE}", "")

    assert checked.diff.about is None
    assert checked.not_applied == [
        "About me: it must be their own words; pass their text exactly as they wrote it."
    ]


def test_an_addition_may_join_the_current_text_with_the_new_words():
    whole = f"{MINE} También me gusta enseñar."
    checked = check_about(make_diff(about=whole), "sumá que también me gusta enseñar", MINE)

    assert checked.diff.about == whole


def test_nothing_said_about_it_changes_nothing_and_a_long_text_is_refused():
    assert check_about(make_diff(), "add Go", MINE).diff.about is None
    long = "palabra " * 200
    checked = check_about(make_diff(about=long), long, "")
    assert checked.diff.about is None and "at most 1000 characters" in checked.not_applied[0]


def test_years_above_the_cvs_dates_get_one_neutral_note_and_never_a_refusal():
    assert about_years_note(MINE, 18.4) == (
        'Your "about me" says 20 years; the dates in your CV add up to 18.4 years. '
        "It stays as you wrote it."
    )
    assert about_years_note("Más de 15 años en front.", 18.4) == ""
    assert about_years_note("Me gusta el front.", 18.4) == ""


# --- read by letters ----------------------------------------------------------------------


def _context(*evidence: Evidence):
    return draft_context(POSTING, [], [], [], list(evidence), WritingStyle(), "CV", "es", TODAY)


def test_when_the_about_states_years_the_introduction_leaves_the_total_out():
    with_years = _context(JOB, ABOUT).text
    without = _context(JOB, _item("E9", "about", "About me", quote="Me gusta el front.")).text

    assert "Years of work in total" not in with_years and "Latest job: E1" in with_years
    assert "Years of work in total: 18.5" in without
    assert f"E9 | about | About me | told by the user | {MINE}" in with_years


def test_the_users_own_figure_passes_the_years_check_only_when_the_sentence_cites_it():
    context = _context(JOB, ABOUT)

    def rules(*ids: str) -> set[str]:
        sentence = Sentence(
            text="Soy desarrolladora front hace casi 20 años.", evidence_ids=list(ids), gap=""
        )
        draft = DraftContent(
            greeting="",
            letter=[Paragraph(sentences=[sentence])],
            sign_off="",
            signature="",
            answers=[],
            summary=[],
        )
        return {f.rule for f in check_draft(draft, context, WritingStyle())}

    assert "years_overstated" not in rules("E9", "E1")
    assert "years_overstated" in rules("E1")  # 18.5 years: the model never rounds up


# --- never read by matching ---------------------------------------------------------------


def test_matching_never_links_it_and_a_new_text_judges_nothing_again():
    assert linkable_evidence([JOB, ABOUT]) == [JOB]
    other = _item("E10", "about", "About me", quote="Otro texto.")
    assert (
        evidence_set_hash([JOB, ABOUT])
        == evidence_set_hash([JOB, other])
        == evidence_set_hash([JOB])
    )
