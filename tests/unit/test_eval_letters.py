"""The letter experiment: the variants reach the model, and the picks are revealed by the rule."""

import pytest

from evals.letter_picks import PicksError, needs_plan_b, read_picks, summarize, winner
from evals.suites.letters import VARIANTS, blind_document, draft_tasks
from src.config.settings import Settings, get_settings
from src.core.usage import cost_usd
from src.llm.backend import Usage
from src.llm.tasks import DRAFT_EDIT, DRAFT_WRITE, LLM_TASKS, get_task
from src.llm.versioning import resolve_model, version_hash

KEY = {"11": ["B", "A", "C"], "04": ["C", "B", "A"]}


def test_a_variant_changes_the_writer_and_the_editor_only_inside_its_block():
    settings = get_settings()
    before = {name: version_hash(get_task(name), settings) for name in LLM_TASKS}
    base = VARIANTS[0]  # "" = the base model, which the draft tasks no longer use

    with draft_tasks(base):
        for task in (DRAFT_WRITE, DRAFT_EDIT):
            assert resolve_model(get_task(task.name), settings) == settings.llm_base_model
            assert version_hash(get_task(task.name), settings) != before[task.name]
        assert get_task("job_extraction") is LLM_TASKS["job_extraction"]

    assert {name: version_hash(get_task(name), settings) for name in LLM_TASKS} == before


def test_the_adopted_variant_is_the_product_setting_and_every_model_is_priced():
    adopted = VARIANTS[2]
    default = Settings.model_fields["llm_draft_model"].default
    assert (adopted.model, adopted.reasoning_effort) == (default, DRAFT_WRITE.reasoning_effort)
    assert DRAFT_EDIT.model_setting == DRAFT_WRITE.model_setting == "llm_draft_model"
    for variant in VARIANTS:
        cost_usd(variant.model or get_settings().llm_base_model, Usage(1, 1, 0))  # never raises


def _document(picks: dict[str, str]) -> str:
    return "\n".join(
        f"## {posting}: Some job (Acme)\n\nPick: {pick}\n\n### Letter 1\n\nText.\n"
        for posting, pick in picks.items()
    )


def test_picks_are_revealed_through_the_key():
    assert read_picks(_document({"11": "2", "04": "none"}), KEY) == {"11": "A", "04": ""}


@pytest.mark.parametrize("pick", ["", "4", "B"])
def test_an_unreadable_pick_names_its_posting(pick):
    with pytest.raises(PicksError, match="11"):
        read_picks(_document({"11": pick, "04": "1"}), KEY)


def test_the_blind_document_is_read_back_by_the_picks():
    class _Job:
        title, company = "Front-end", "Acme"

    class _Posting:
        def __init__(self, name):
            self.name, self.job = name, _Job()

    shown = {(posting, variant): f"letter {variant}" for posting in KEY for variant in "ABC"}
    document = blind_document([_Posting("11"), _Posting("04")], KEY, shown)  # type: ignore[list-item]
    filled = document.replace("Pick: ", "Pick: 3", 1).replace("Pick: \n", "Pick: 1\n", 1)
    assert read_picks(filled, KEY) == {"11": "C", "04": "C"}
    section_04 = document[document.index("## 04") :]
    assert section_04.index("letter C") < section_04.index("letter A")  # in the key's order


def _letters(**per_variant: tuple[float, float, int]) -> list[dict]:
    """variant=(cost, seconds, truth failures) for one letter each."""
    return [
        {"variant": name, "cost_usd": cost, "seconds": seconds, "truth_failures": truth}
        for name, (cost, seconds, truth) in per_variant.items()
    ]


def test_the_cheapest_variant_picked_in_half_the_postings_wins():
    letters = _letters(A=(0.01, 10, 0), B=(0.02, 15, 0), C=(0.2, 12, 0))
    picks = {"1": "B", "2": "B", "3": "C", "4": "C"}
    assert winner(summarize(letters, picks), len(picks)) == "B"


def test_a_variant_that_adds_truthfulness_failures_or_10_seconds_does_not_win():
    letters = _letters(A=(0.01, 10, 0), B=(0.02, 15, 1), C=(0.2, 21, 0))
    picks = {"1": "B", "2": "B", "3": "C", "4": "C"}
    assert winner(summarize(letters, picks), len(picks)) == ""


def test_plan_b_when_fewer_than_two_of_three_postings_get_a_letter_to_send():
    assert needs_plan_b({"1": "A", "2": "", "3": "", "4": "B", "5": "C"})
    assert not needs_plan_b({"1": "A", "2": "", "3": "B", "4": "B", "5": "C"})
