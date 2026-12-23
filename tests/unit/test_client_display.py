"""What the terminal prints: totals after a screening round, cards from list_jobs, drafts."""

from fastmcp.client.client import CallToolResult

from client.display import (
    PRINTED,
    PRINTED_LINK,
    for_model,
    format_draft,
    format_listing,
    format_screening,
    show_tool_result,
)
from src.models.drafting import CvSuggestionOut, DraftAnswerOut, DraftApplicationResult
from src.models.job_card import JobCard
from src.models.listing import ListJobsResult
from src.models.screening import ScreenBatchResult


def _card(n: int, **changes: object) -> JobCard:
    fields: dict[str, object] = {
        "job_id": str(n),
        "title": f"Role {n}",
        "company": "Acme",
        "source": "Get on Board",
        "eligibility": "doubtful",
        "reason": "The posting says nothing about where you can work from.",
        "apply_url": f"https://example.com/{n}",
        "posted_at": None,
    }
    return JobCard.model_validate(fields | changes)


def _screening(eligible: int, doubtful: int, **changes: object) -> ScreenBatchResult:
    result = ScreenBatchResult(
        status="done",
        processed=eligible + doubtful,
        failed=0,
        remaining=0,
        next_step_hint="",
        eligible_total=eligible,
        doubtful_total=doubtful,
    )
    return result.model_copy(update=changes)


def test_a_screening_round_prints_totals_and_never_jobs():
    text = format_screening(_screening(1, 29))

    assert text.startswith("Judged: 1 eligible, 29 doubtful")
    assert "Role" not in text


def test_the_reasons_jobs_were_left_out_are_shown_in_words():
    result = _screening(1, 0, discarded={"office_abroad": 20, "too_old": 0, "not_eligible": 2})

    text = format_screening(result)

    assert "Left out: 20 hybrid or on-site in another country, 2 not open to your country" in text


def test_a_round_with_jobs_left_prints_only_how_many_and_the_last_one_the_totals():
    assert "Every job of this search is analyzed." in format_screening(_screening(0, 3))
    left = format_screening(_screening(0, 3, remaining=4))
    assert left == "Analyzing more jobs: 4 left…"  # the totals come with the last round


def test_a_decision_list_judged_again_prints_no_totals_and_no_empty_list():
    judged = format_screening(_screening(0, 0, list_status="saved"))
    assert judged == "Your saved jobs are analyzed with your current profile."
    waiting = ListJobsResult(
        status="saved",
        items=[],
        total=0,
        first_number=1,
        has_more=False,
        next_after="",
        next_step_hint="",
        disclaimer="",
        run_id="r1",
    )
    assert format_listing(waiting) == "Analyzing your saved jobs with your current profile…"


def test_a_listing_prints_whole_cards_numbered_across_pages_and_marks_the_new_ones():
    cards = [
        _card(11, new=True, quotes=["Remote in LATAM"], fit_band="medium", fit_summary="Meets 3"),
        _card(12),
    ]
    result = ListJobsResult(
        status="to_review", items=cards, total=25, new_total=4, first_number=11, has_more=True,
        next_after="c", next_step_hint="", disclaimer="An estimate, not legal advice.",
    )  # fmt: skip

    text = format_listing(result)

    assert text.startswith("Jobs (to review): 11-12 of 25, 4 new")
    assert "11. [DOUBTFUL] NEW Role 11 - Acme" in text
    assert '"Remote in LATAM"' in text and "Fit: Medium. Meets 3" in text
    assert "12. [DOUBTFUL] Role 12 - Acme" in text
    assert "Full posting and apply (Get on Board): https://example.com/12" in text
    assert "Ask for more to see the next page." in text
    assert text.endswith("An estimate, not legal advice.")


def test_a_left_out_job_says_why():
    card = _card(1, eligibility="filtered", reason="Older than the maximum job age.")
    result = ListJobsResult(
        status="filtered", items=[card], total=1, first_number=1, has_more=False, next_after="",
        next_step_hint="", disclaimer="",
    )  # fmt: skip

    assert "1. [LEFT OUT] Role 1 - Acme\n    Older than the maximum job age." in format_listing(
        result
    )


def test_a_decision_list_shows_the_decision_and_only_the_title_of_a_closed_job():
    saved = _card(1, decision="applied")
    closed = JobCard(
        job_id="2", title="Role 2", source="Get on Board", decision="applied", no_longer_listed=True
    )
    result = ListJobsResult(
        status="applied", items=[saved, closed], total=2, first_number=1, has_more=False,
        next_after="", next_step_hint="", disclaimer="",
    )  # fmt: skip

    text = format_listing(result)

    assert "1. [DOUBTFUL] (APPLIED) Role 1 - Acme" in text
    assert text.endswith(" 2. (APPLIED) Role 2 - no longer listed by Get on Board")


def _draft(**changes: object) -> DraftApplicationResult:
    fields: dict[str, object] = {
        "job_id": "1", "title": "Frontend Engineer", "company": "Acme", "status": "done",
        "letter": "Hola equipo de Acme:\n\nTrabajo con React hace seis años.",
        "answers": [DraftAnswerOut(question="Expected salary?", answer="[To fill in: salary]")],
        "cv_suggestions": [
            CvSuggestionOut(kind="add", place="Front-End Developer at Nimbus",
                            items=["Python", "Kafka"],
                            told=["I used it for data imports", "Event streams"]),
            CvSuggestionOut(kind="add", items=["Go"], told=["A CLI side project"]),
            CvSuggestionOut(kind="term", items=["JavaScript"],
                            shown_by=["Front-End Developer at Nimbus"]),
        ],
        "checklist": ["Apply at https://example.com/1", "Fill in the [To fill in: ...] parts"],
        "next_step_hint": "",
    }  # fmt: skip
    return DraftApplicationResult.model_validate(fields | changes)


def test_a_draft_prints_letter_answers_suggestions_and_checklist_as_returned():
    text = format_draft(_draft())

    assert text.startswith("Draft for Frontend Engineer - Acme\n\nHola equipo de Acme:\n\n")
    assert "Q: Expected salary?\nA: [To fill in: salary]" in text
    assert (
        '- In "Front-End Developer at Nimbus", add Python, Kafka, in your own words: the job '
        'asks for them. You told me: Python: "I used it for data imports"; Kafka: "Event streams"'
    ) in text
    assert (
        "- Add Go to your CV, in a projects or courses section: the job asks for it and nothing "
        'in your CV shows where you used it. You told me: Go: "A CLI side project"'
    ) in text
    assert (
        '- Write "JavaScript" in your CV: the job asks for it, and your CV shows it in '
        '"Front-End Developer at Nimbus" without naming it.'
    ) in text
    assert text.endswith("Before sending:\n[ ] Apply at https://example.com/1\n"
                         "[ ] Fill in the [To fill in: ...] parts")  # fmt: skip


def test_a_draft_still_being_written_says_so_in_one_line():
    assert format_draft(_draft(status="in_progress", letter="")) == (
        "Draft for Frontend Engineer - Acme: still being written. Ask again to continue."
    )


def test_a_closed_jobs_draft_prints_only_the_letter_the_user_sent():
    closed = _draft(company="", no_longer_listed=True, letter="Hi,\n\nAs I sent it.")

    assert format_draft(closed) == (
        "The letter you sent for Frontend Engineer (no longer listed)\n\nHi,\n\nAs I sent it."
    )


# --- what the model reads of a printed result ---------------------------------------------------


def test_the_model_reads_a_printed_draft_only_as_its_status_and_ids():
    draft = _draft().model_dump(mode="json")

    seen = for_model("draft_application", draft)

    assert seen == {
        "printed": PRINTED,
        "job_id": draft["job_id"],
        "title": "Frontend Engineer",
        "company": "Acme",
        "status": "done",
        "no_longer_listed": False,
        "next_step_hint": draft["next_step_hint"],
    }  # no letter, answers, CV suggestions, summary or checklist to repeat


def test_the_model_reads_printed_cards_only_as_what_it_picks_jobs_by():
    listing = ListJobsResult(
        status="to_review",
        items=[_card(1, eligibility="eligible", fit_band="high", new=True, quotes=["Remote"])],
        total=11,
        first_number=1,
        has_more=True,
        next_after="c",
        next_step_hint="For the next page, list_jobs with after='c'.",
        disclaimer="Eligibility is an estimate.",
    ).model_dump(mode="json")

    seen = for_model("list_jobs", listing)

    assert seen["cards"] == [
        {
            "number": 1,
            "job_id": "1",
            "title": "Role 1",
            "company": "Acme",
            "new": True,
            "eligibility": "eligible",
            "fit_band": "high",
            "decision": None,
        }
    ]
    assert (seen["printed"], seen["has_more"], seen["next_step_hint"]) == (
        PRINTED,
        True,
        "For the next page, list_jobs with after='c'.",
    )
    assert "items" not in seen and "disclaimer" not in seen


def test_the_model_never_sees_the_upload_link_the_program_printed():
    # Seen on 2026-12-21 (fresh-clone run): the model repeated the link under the printed one.
    data = {
        "status": "upload_needed",
        "upload_url": "http://localhost:8000/upload#t=signed",
        "upload_link_minutes": 15,
        "next_step_hint": "Give the user this link…",
    }

    seen = for_model("build_profile", data)

    assert "upload_url" not in seen
    assert "signed" not in str(seen)
    assert seen["printed"] == PRINTED_LINK
    assert seen["next_step_hint"] == data["next_step_hint"]


def test_a_profile_with_a_cv_reaches_the_model_whole():
    data = {"status": "ready", "upload_url": "", "skill_names": ["React"], "next_step_hint": "Show"}

    assert for_model("build_profile", data) == data


def test_results_the_program_does_not_print_reach_the_model_whole():
    data = {"job_id": "1", "requirements": ["React"], "next_step_hint": "Explain it."}

    assert for_model("explain_match", data) == data


def test_a_search_prints_why_a_source_brought_nothing_new_for_some_roles():
    note = "Google Jobs is asked once every 6 days per role. Not asked in this search: ..."
    data = {"to_screen": 0, "source_notes": [note]}
    printed: list[str] = []

    result = CallToolResult(
        content=[], structured_content=data, meta=None, data=None, is_error=False
    )
    show_tool_result("search_jobs", result, printed.append)

    assert printed == ["  [search] 0 jobs to screen", f"  [search] {note}"]
