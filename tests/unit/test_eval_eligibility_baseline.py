"""The eligibility baseline: its input, its quote check, its runner and the comparison scores."""

from pathlib import Path

from evals.eligibility_baseline_run import baseline_input, judge_items, quotes_found
from evals.eligibility_run import EvalPosting, FixturePosting
from evals.metrics.eligibility import Outcome
from evals.metrics.eligibility.comparison import quote_score, scale_costs, unstable
from evals.suites.eligibility_baseline import Comparison, Side, format_report
from src.llm.messages import Message
from src.llm.tasks import ELIGIBILITY_BASELINE, JOB_EXTRACTION
from src.models.eligibility_baseline import BaselineVerdict
from tests.fakes.fake_llm import FakeLLM, InvalidOutput

TEXT = "Frontend Engineer\nRemote within Latin America. React and TypeScript."
GOB = FixturePosting(
    title="Frontend Engineer",
    body="Remote within Latin America.",
    modality="remote",
    location_text="Remote",
    residence="anywhere",
)


# --- the input --------------------------------------------------------------------------------
def test_the_model_reads_the_posting_then_the_source_in_ask_postings_words_then_the_candidate():
    text = baseline_input(EvalPosting(TEXT, GOB), "AR-EU")

    posting, source, candidate = text.split("\n\n")
    assert posting == TEXT
    assert source == (
        "[As listed on Get on Board]\nWork modality: remote\nCandidates may live in: any country"
    )
    assert candidate.splitlines() == [
        "[Candidate]",
        "Lives in: Argentina",
        "Citizenships: Argentina, Italy",
        "Right to work besides citizenships: Argentina",
        "Accepts: remote work",
    ]


def test_a_pasted_posting_has_no_source_block_and_an_office_profile_names_its_area():
    text = baseline_input(EvalPosting(TEXT, None), "AR-H")

    assert "[As listed on" not in text
    assert "Accepts: remote, hybrid, on-site work" in text
    assert "Accepts an office within 10 km of Palermo, Buenos Aires" in text


def test_a_country_the_source_gives_is_shown_and_a_bare_remote_is_not():
    google = FixturePosting("T", "b", "unknown", "Argentina", "", "Google Jobs")

    assert "Location: Argentina" in baseline_input(EvalPosting(TEXT, google), "AR")
    assert "Location:" not in baseline_input(EvalPosting(TEXT, GOB), "AR")


def test_quotes_count_only_when_found_verbatim_in_the_posting_or_the_source_block():
    answer = BaselineVerdict(
        verdict="eligible",
        reason="LATAM",
        quotes=[
            "Remote within  Latin America.",  # whitespace aside
            "Candidates may live in: any country",  # the source's block
            "Open to candidates worldwide",  # not there
        ],
    )

    assert quotes_found(answer, EvalPosting(TEXT, GOB)) == 2


# --- the runner -------------------------------------------------------------------------------
def _answer(messages: list[Message]) -> BaselineVerdict:
    """The model 'decides': Brazil is out, everyone else in, quoting the posting."""
    brazil = "Lives in: Brazil" in messages[-1][1]
    verdict = "not_eligible" if brazil else "eligible"
    return BaselineVerdict(verdict=verdict, reason="r", quotes=["Remote within Latin America."])


async def test_one_call_per_posting_and_profile_with_its_quotes_counted(
    tmp_path: Path, fake_llm: FakeLLM
):
    fake_llm.script(ELIGIBILITY_BASELINE.name, _answer, _answer)
    path = tmp_path / "a.txt"
    path.write_text(TEXT)
    item = {"job": "a", "fixture": str(path), "verdicts": {"AR": "eligible", "BR": "eligible"}}

    report = await judge_items([item], concurrency=2)

    assert [(o.job, o.predicted) for o in report.outcomes] == [
        ("a@AR", "eligible"),
        ("a@BR", "not_eligible"),
    ]
    assert report.quotes == {"a@AR": (1, 1), "a@BR": (1, 1)}
    assert report.paid_calls == 2
    assert not fake_llm.calls_for(JOB_EXTRACTION.name)  # the baseline never extracts


async def test_a_profile_the_model_cannot_answer_is_reported(tmp_path: Path, fake_llm: FakeLLM):
    fake_llm.script(ELIGIBILITY_BASELINE.name, InvalidOutput(), InvalidOutput())
    path = tmp_path / "a.txt"
    path.write_text(TEXT)

    report = await judge_items(
        [{"job": "a", "fixture": str(path), "verdicts": {"AR": "eligible"}}], concurrency=1
    )

    assert report.outcomes == [] and list(report.failed) == ["a@AR"]


# --- the comparison ---------------------------------------------------------------------------
def test_a_verdict_that_changes_or_goes_missing_between_rounds_is_unstable():
    rounds = [
        [Outcome("1@AR", "eligible", "eligible"), Outcome("2@AR", "doubtful", "doubtful")],
        [Outcome("1@AR", "eligible", "eligible"), Outcome("2@AR", "doubtful", "not_eligible")],
        [Outcome("1@AR", "eligible", "eligible")],
    ]

    assert unstable(rounds) == ["2@AR"]


def test_quote_score_lists_the_verdicts_with_a_quote_not_found():
    score = quote_score({"1@AR": (2, 2), "2@AR": (3, 1), "3@AR": (0, 0)})

    assert (score.given, score.found) == (5, 3)
    assert score.verdicts_with_a_missing_quote == ["2@AR"]


def test_the_products_cost_does_not_grow_with_users_and_the_baselines_does():
    rows = scale_costs(jobs=100, users=[1, 10], ours_per_job=0.0003, baseline_per_call=0.0005)

    assert [(r.users, round(r.ours, 4), round(r.baseline, 4)) for r in rows] == [
        (1, 0.03, 0.05),
        (10, 0.03, 0.5),
    ]


def test_the_report_puts_both_sides_side_by_side_and_says_when_cost_was_not_measured():
    good = [Outcome("1@AR", "eligible", "eligible"), Outcome("2@AR", "doubtful", "doubtful")]
    bad = [Outcome("1@AR", "eligible", "not_eligible"), Outcome("2@AR", "doubtful", "doubtful")]
    product = Side("product", JOB_EXTRACTION, rounds=[good, good, good])
    baseline = Side("baseline", ELIGIBILITY_BASELINE, rounds=[bad, good, good])

    text = format_report(Comparison(product, baseline, quote_score({"1@AR": (1, 0)}), []))

    assert "accuracy, mean of 3 rounds" in text
    assert "valid jobs marked not_eligible" in text and "0 / 0 / 0" in text and "1 / 0 / 0" in text
    assert "verdicts not the same in every round" in text and "1 of 2" in text
    assert "0 of 1" in text  # the baseline's quote was not in the posting
    assert "cost at scale: not computed" in text
    assert "1@AR: eligible -> not_eligible" in text
