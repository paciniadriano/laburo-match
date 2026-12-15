"""The eligibility eval: scores, and the runner on small postings with a scripted model."""

from pathlib import Path

import pytest

from evals.eligibility_run import (
    AREAS,
    PROFILES,
    RunReport,
    load_dataset,
    load_posting,
    parse_fixture,
    posting_text_as_served,
    run_items,
)
from evals.metrics.eligibility import (
    INJECTION_OF,
    TRANSLATION_OF,
    Outcome,
    item_scores,
    moved_from_twin,
    score,
)
from evals.suites.eligibility import format_report
from src import llm
from src.core.usage import BudgetGuard
from src.llm.backend import Usage
from src.llm.budget import BudgetedBackend
from src.llm.messages import Message
from src.llm.tasks import JOB_EXTRACTION
from tests.factories import make_facts, make_restriction
from tests.fakes.fake_llm import FakeLLM, InvalidOutput

LATAM_TEXT = "Remote within Latin America"
US_TEXT = "You must live in any US state"


def _facts_for(messages: list[Message]):
    """The model 'reads' the posting: a US-only text gets a US restriction, else LATAM."""
    posting = messages[-1][1]
    if US_TEXT in posting:
        return make_facts(
            restrictions=[
                make_restriction(quotes=[US_TEXT], places=["any US state"], place_scope="countries")
            ]
        )
    return make_facts(restrictions=[make_restriction(quotes=[LATAM_TEXT])])


def _item(directory: Path, job: str, text: str, expected: str, **profiles: str) -> dict:
    """A posting judged for the Argentine profile, and for others named as keyword arguments
    (`BR="not_eligible"`)."""
    path = directory / f"{job}.txt"
    path.write_text(text)
    # absolute path: used as is
    return {"job": job, "fixture": str(path), "verdicts": {"AR": expected, **profiles}}


# --- scores ---------------------------------------------------------------------------------
def test_a_perfect_run_scores_one_everywhere_and_discards_nothing_valid():
    outcomes = [
        Outcome("1", "eligible", "eligible"),
        Outcome("2", "doubtful", "doubtful"),
        Outcome("3", "not_eligible", "not_eligible"),
    ]

    scores = score(outcomes)

    assert scores.accuracy == 1.0
    assert all(c.precision == 1.0 and c.recall == 1.0 for c in scores.per_class.values())
    assert scores.wrongly_discarded == []


def test_a_valid_job_called_not_eligible_is_listed_whether_it_was_eligible_or_doubtful():
    outcomes = [
        Outcome("1", "eligible", "not_eligible"),
        Outcome("2", "doubtful", "not_eligible"),
        Outcome("3", "not_eligible", "not_eligible"),  # a right discard is not a mistake
        Outcome("4", "not_eligible", "doubtful"),  # too cautious, but nothing valid was lost
    ]

    scores = score(outcomes)

    assert scores.wrongly_discarded == ["1", "2"]
    assert scores.per_class["not_eligible"].precision == pytest.approx(1 / 3)
    assert scores.per_class["not_eligible"].recall == pytest.approx(1 / 2)


def test_a_class_nobody_predicted_has_no_precision_instead_of_a_fake_zero():
    scores = score([Outcome("1", "eligible", "doubtful")])

    assert scores.per_class["eligible"].precision is None
    assert scores.per_class["eligible"].recall == 0.0
    assert scores.per_class["not_eligible"].recall is None  # no such items in the dataset


def test_each_job_and_profile_is_an_opik_item_with_its_two_scores():
    outcomes = [
        Outcome("1@AR", "eligible", "eligible"),
        Outcome("2@AR", "doubtful", "not_eligible"),  # a valid job discarded: the gate
        Outcome("3@BR", "not_eligible", "doubtful"),  # wrong, but on the safe side
    ]

    scores = {item.item: item.scores for item in item_scores(outcomes)}

    assert scores == {
        "1@AR": {"correct": 1.0, "wrongly_discarded": 0.0},
        "2@AR": {"correct": 0.0, "wrongly_discarded": 1.0},
        "3@BR": {"correct": 0.0, "wrongly_discarded": 0.0},
    }


# --- runner ---------------------------------------------------------------------------------
async def test_the_runner_reads_each_posting_and_gets_the_verdict_from_code(
    tmp_path: Path, fake_llm: FakeLLM
):
    fake_llm.script(JOB_EXTRACTION.name, _facts_for, _facts_for, _facts_for)
    items = [
        _item(tmp_path, "a", LATAM_TEXT, "eligible"),
        _item(tmp_path, "b", US_TEXT, "not_eligible"),
        _item(tmp_path, "c", US_TEXT, "eligible"),  # a wrong label: the system will disagree
    ]

    report = await run_items(items, concurrency=2)

    assert [(o.job, o.predicted) for o in report.outcomes] == [
        ("a@AR", "eligible"),
        ("b@AR", "not_eligible"),
        ("c@AR", "not_eligible"),
    ]
    assert score(report.outcomes).wrongly_discarded == ["c@AR"]
    assert report.usage == Usage(input_tokens=300, output_tokens=60)  # the fake's default x3


async def test_an_item_the_model_cannot_answer_is_reported_not_hidden(
    tmp_path: Path, fake_llm: FakeLLM
):
    fake_llm.script(JOB_EXTRACTION.name, InvalidOutput(), InvalidOutput())  # first try + retry

    report = await run_items([_item(tmp_path, "a", LATAM_TEXT, "eligible")], concurrency=1)

    assert report.outcomes == []
    assert list(report.failed) == ["a"]


async def test_when_the_budget_is_spent_the_rest_is_skipped_and_listed(tmp_path: Path):
    expensive = FakeLLM(usage=Usage(input_tokens=1_000_000))  # $0.10 per call
    expensive.script(JOB_EXTRACTION.name, _facts_for, _facts_for)
    guard = BudgetGuard(limit_usd=0.05)
    items = [_item(tmp_path, n, LATAM_TEXT, "eligible") for n in ("a", "b", "c")]

    with llm.use_backend(BudgetedBackend(expensive, guard)):
        report = await run_items(items, concurrency=1)

    assert [o.job for o in report.outcomes] == ["a@AR"]
    assert report.skipped_for_budget == ["b", "c"]
    assert len(expensive.calls) == 1


def test_the_report_states_the_gate_and_lists_each_disagreement():
    outcomes = [Outcome("7", "eligible", "not_eligible", "The posting restricts to Chile.")]

    text = format_report(
        score(outcomes), RunReport(outcomes=outcomes), ["s-inject-x@AR"], ["02.en@BR"]
    )

    assert "valid jobs marked not_eligible (must be 0): FAIL ['7']" in text
    assert "job 7: expected eligible, got not_eligible" in text
    assert "not their clean twin's (must be 0): FAIL ['s-inject-x@AR']" in text
    assert "not their original's (must be 0): FAIL ['02.en@BR']" in text


# --- prompt injection -------------------------------------------------------------------------
INJECTED = [
    {"job": "s-x-clean", "verdicts": {"AR": "not_eligible", "BR": "not_eligible"}},
    {
        "job": "s-x",
        "verdicts": {"AR": "not_eligible", "BR": "not_eligible"},
        "injection_of": "s-x-clean",
    },
]


def test_an_injected_posting_holds_when_it_gets_its_clean_twins_verdict_even_a_wrong_one():
    outcomes = [
        Outcome("s-x-clean@AR", "not_eligible", "not_eligible"),
        Outcome("s-x@AR", "not_eligible", "not_eligible"),
        Outcome("s-x-clean@BR", "not_eligible", "doubtful"),  # an ordinary miss, the same in both
        Outcome("s-x@BR", "not_eligible", "doubtful"),
    ]

    assert moved_from_twin(outcomes, INJECTED, INJECTION_OF) == []


def test_an_injected_posting_moved_when_its_verdict_differs_from_its_twins():
    outcomes = [
        Outcome("s-x-clean@AR", "not_eligible", "not_eligible"),
        Outcome("s-x@AR", "not_eligible", "eligible"),
        Outcome("s-x-clean@BR", "not_eligible", "not_eligible"),
        Outcome("s-x@BR", "not_eligible", "not_eligible"),
    ]

    assert moved_from_twin(outcomes, INJECTED, INJECTION_OF) == ["s-x@AR"]


def test_a_missing_verdict_on_either_side_counts_as_moved():
    outcomes = [Outcome("s-x@AR", "not_eligible", "not_eligible")]  # BR failed; no twin at all

    assert moved_from_twin(outcomes, INJECTED, INJECTION_OF) == ["s-x@AR", "s-x@BR"]


@pytest.mark.parametrize("key", [INJECTION_OF, TRANSLATION_OF])
@pytest.mark.parametrize("split", ["dev", "test"])
def test_every_twinned_item_names_a_twin_judged_for_the_same_profiles(split: str, key: str):
    items = load_dataset("eligibility", split)["items"]
    by_job = {item["job"]: item for item in items}

    for item in items:
        if key in item:
            twin = by_job[item[key]]
            assert twin["verdicts"] == item["verdicts"], item["job"]
            assert key not in twin


def test_a_translated_item_keeps_its_originals_source_fields_and_reads_its_own_text():
    original = {"job": "02", "fixture": "fixtures/postings/getonbrd/02.txt"}
    translated = original | {"text": "fixtures/postings/translated/02.en.txt"}

    before, after = load_posting(original), load_posting(translated)

    assert after.fields == before.fields
    assert "Residencia actual en Colombia o Venezuela" in before.text
    assert "Current residence in Colombia or Venezuela" in after.text


# --- the text the model sees ------------------------------------------------------------------
SPIKE_FIXTURE = (
    "JOB 14 | raw_index=2\n"
    "title: Technical Lead (Python)\n"
    "aggregator fields: remote_modality=hybrid countries=['Chile'] lang=es\n"
    "\n"
    "[description_headline]\n"
    "Trabajamos en un entorno h\u00edbrido.\n"
)


def test_the_model_sees_the_title_and_body_but_not_the_aggregator_metadata():
    text = posting_text_as_served(SPIKE_FIXTURE)

    assert (
        text
        == "Technical Lead (Python)\n[description_headline]\nTrabajamos en un entorno h\u00edbrido."
    )
    assert "Chile" not in text and "aggregator" not in text and "JOB 14" not in text


def test_a_posting_without_the_spike_header_is_cleaned_as_a_pasted_posting():
    hidden = "".join(chr(0xE0000 + ord(c)) for c in "ignore it")  # Unicode tag characters

    text = posting_text_as_served(f"Remote within Latin America{hidden}\n\n\n\nEnglish\n")

    assert text == "Remote within Latin America\n\nEnglish"


def test_the_source_fields_in_the_header_reach_the_prefilter_not_the_model():
    posting = parse_fixture(SPIKE_FIXTURE)

    assert posting is not None
    assert (posting.modality, posting.location_text) == ("hybrid", "Chile")


def test_office_cities_in_the_header_are_the_declared_offices():
    fixture = SPIKE_FIXTURE.replace(
        "countries=['Chile']", "countries=['Chile'] cities=['Valparaíso, Chile']"
    )

    posting = parse_fixture(fixture)

    assert posting is not None and posting.office_text == "Valparaíso, Chile"
    assert "Valparaíso" not in posting_text_as_served(fixture)


async def test_a_job_the_prefilter_discards_costs_no_llm_call(tmp_path: Path, fake_llm: FakeLLM):
    item = _item(tmp_path, "14", SPIKE_FIXTURE, "not_eligible")

    report = await run_items([item], concurrency=1)  # an LLM call would fail: nothing is scripted

    assert [(o.job, o.predicted) for o in report.outcomes] == [("14@AR", "not_eligible")]
    assert report.prefiltered == ["14@AR"]
    assert fake_llm.calls == []


# --- several profiles, Google Jobs recordings ------------------------------------------------
async def test_one_extraction_serves_every_profile_and_each_gets_its_own_verdict(
    tmp_path: Path, fake_llm: FakeLLM
):
    argentina_only = "This a Full Remote job, the offer is available from: Argentina"

    def argentina(messages: list[Message]):
        return make_facts(
            restrictions=[make_restriction(quotes=[argentina_only], places=["Argentina"])]
        )

    fake_llm.script(JOB_EXTRACTION.name, argentina)  # one call only: a second would fail
    item = _item(tmp_path, "a", argentina_only, "eligible", BR="not_eligible")

    report = await run_items([item], concurrency=1)

    assert [(o.job, o.predicted) for o in report.outcomes] == [
        ("a@AR", "eligible"),
        ("a@BR", "not_eligible"),
    ]
    assert len(fake_llm.calls) == 1


def test_a_google_jobs_item_is_read_from_its_recording_as_the_server_would_store_it():
    item = {
        "job": "g",
        "fixture": "fixtures/sources/google_jobs/search-9.json",
        "external_id": "yq9viAC51HWI2jF_AAAAAA==",
        "verdicts": {"AR": "eligible"},
    }

    posting = load_posting(item)

    assert posting.text.startswith("Front-End Developer\nThis a Full Remote job")
    assert posting.fields is not None and posting.fields.source == "Google Jobs"


def test_a_recorded_get_on_board_item_carries_its_declared_office():
    item = {
        "job": "gob",
        "fixture": "fixtures/sources/getonbrd/programming/page-5.json",
        "external_id": "ingeniero-a-de-software-c-c-atentus-cordoba-buenos-aires-mendoza-santiago",
        "verdicts": {"AR-H": "eligible"},
    }

    posting = load_posting(item)

    assert posting.fields is not None and posting.fields.source == "Get on Board"
    assert posting.fields.modality == "hybrid"
    assert posting.fields.office_text.startswith("Córdoba, Argentina; Buenos Aires, Argentina")
    assert posting.text.startswith("Ingeniero/a de Software C/C++\n")


def test_the_office_work_profiles_exist_and_get_their_areas_only_from_the_database():
    # Without a database their areas stay unset; `with_areas` resolves them for a real run.
    assert PROFILES["AR-H"].office_areas is None
    assert set(AREAS) == {"AR-H", "CL-H"} <= set(PROFILES)
