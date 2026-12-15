"""`make figures`: the report computed from plain rows (no database, no Opik)."""

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from scripts.figures.data import (
    DatabaseFigures,
    LetterRow,
    OpikProject,
    SearchRow,
    SpanRow,
    TraceRow,
    has_text,
    read_eval_runs,
)
from scripts.figures.report import (
    Assumptions,
    build_report,
    checks,
    code_and_caches,
    letters,
    percentile,
    scenarios,
    server_tools,
)

SINCE = datetime(2026, 12, 12, tzinfo=UTC)


def _db(**changes: object) -> DatabaseFigures:
    values: dict[str, object] = {
        "searches": [],
        "verdicts": Counter(),
        "discards": Counter(),
        "matched": {},
        "letters": [],
        "serpapi": [],
        "wrong_reports": 0,
    }
    return DatabaseFigures(**(values | changes))  # pyright: ignore[reportArgumentType]


def _span(trace_id: str, name: str = "requirement_linking", cost: float = 0.001) -> SpanRow:
    return SpanRow(trace_id, name, "llm", 1000, 100, 400, cost, 2.0, has_text=False)


def _trace(trace_id: str, name: str, seconds: float = 1.0, error: str = "") -> TraceRow:
    return TraceRow(trace_id, name, seconds, error, thread_id="", has_text=False)


def test_a_percentile_is_one_of_the_calls_never_a_value_between_two():
    assert percentile([1, 2, 3, 4, 100], 0.5) == 3
    assert percentile([1, 2, 3, 4, 100], 0.95) == 100


def test_ids_numbers_and_switches_are_not_text_but_words_and_any_output_are():
    assert not has_text({"run_id": "r-1", "limit": 10, "confirm": True}, None)
    assert has_text({"job_id": "j-1", "feedback": "shorter"}, None)
    assert has_text({"text": "the posting"}, None)  # what a model read
    assert has_text(None, {"fit": "High"})


def test_letters_tell_sent_as_written_from_rewritten_and_edited_by_hand():
    def letter(version: int, edited: bool = False, applied: bool = True) -> LetterRow:
        return LetterRow(applied, version, edited, edit_rounds=1, removed=0, cost=0.04, seconds=9)

    report = "\n".join(
        letters([letter(1), letter(3), letter(1, edited=True), letter(1, applied=False)])
    )

    assert "Letters written: 4; of jobs marked applied: 3." in report
    assert "too few to read as a rate" in report  # n = 3
    assert "Sent as written (no feedback, no edited letter pasted back): 1 of 3 (33 %)" in report
    assert "feedback rounds per sent letter: 0.7" in report  # (0 + 2 + 0) / 3
    assert "Edited by hand and pasted back: 1." in report


def test_the_code_and_cache_shares_come_from_the_searches_counters():
    search = SearchRow(
        "s-1",
        SINCE,
        {
            "discarded": {"too_old": 6, "office_abroad": 2},
            "screened": 12,
            "extraction_cache_hits": 10,
            "requirements": 40,
            "requirements_by_code": 10,
            "atoms_linked": 50,
            "atoms_asked": 5,
        },
    )
    server = OpikProject("server", spans=[_span("t-1")], read=True)

    report = "\n".join(code_and_caches(_db(searches=[search]), server))

    assert "no new model call (left out" in report and "18 of 20 (90 %)" in report
    assert "amounts of experience): 10 of 40 (25 %)" in report
    assert "from the user's cache: 45 of 50 (90 %)" in report
    assert "provider's cache: 400 of 1000 (40 %)" in report


def test_tool_times_need_five_calls_for_percentiles_and_errors_are_counted_by_code():
    traces = [_trace(f"t-{n}", "list_jobs", seconds=n) for n in range(1, 6)]
    traces.append(_trace("t-9", "explain_match", seconds=40, error="JOB_NOT_FOUND"))

    report = "\n".join(server_tools(OpikProject("server", traces, [], read=True)))

    assert "| list_jobs | 5 | 3.0 | 5.0 | 5.0 | 0 |" in report
    assert "| explain_match | 1 | n too small |  | 40.0 | 1 |" in report
    assert "JOB_NOT_FOUND 1" in report
    assert "Slowest call 40.0 s, against a host cut of 60 s" in report


def test_the_checks_say_which_trace_holds_each_model_call_and_find_no_text():
    server = OpikProject(
        "server",
        traces=[_trace("t-1", "screen_batch"), _trace("t-2", "analyze_posting", error="INTERNAL")],
        spans=[_span("t-1"), _span("t-1"), _span("t-2", "job_extraction")],
        read=True,
    )

    report = "\n".join(checks(server))

    assert "Traces and spans with text: 0 of 5" in report
    assert "screen_batch 2, analyze_posting 1" in report
    assert "ended in an error: 1 of 2 (50 %); internal (not a domain error): 1." in report


def test_eval_runs_are_read_from_the_results_files_names_and_headers(tmp_path: Path):
    for name, cost in (
        ("eligibility_baseline-test-20261214-162643", "$0.0186 of $0.50"),
        ("drafts-dev-20261209-131815", "$0.4000 of $1.00"),
    ):
        (tmp_path / f"{name}.json").write_text(json.dumps({"cost": cost, "commit": "abc1234"}))

    runs = read_eval_runs(tmp_path)

    assert [(run.suite, run.split, run.stamp, run.cost) for run in runs] == [
        ("drafts", "dev", "20261209-131815", 0.4),
        ("eligibility_baseline", "test", "20261214-162643", 0.0186),
    ]


def test_without_opik_the_report_still_prints_what_the_database_holds():
    report = build_report(
        _db(verdicts=Counter(eligible=3, doubtful=1)),
        OpikProject("laburo-match-local"),
        OpikProject("laburo-match-client"),
        [],
        SINCE,
        Assumptions(),
    )

    assert "server laburo-match-local (not read)" in report
    assert "- eligible: 3 of 4 (75 %)" in report
    assert "## Server: model calls by task" not in report
    assert "Not read (no Opik key)." in report


def test_links_per_job_divide_only_by_the_jobs_of_traced_rounds():
    """A database window wider than the traces must not spread one round's links over jobs
    matched before tracing began."""
    round_trace = TraceRow("t-1", "screen_batch", 15.0, "", thread_id="run-1", has_text=False)
    server = OpikProject(
        "server",
        traces=[round_trace],
        spans=[
            _span("t-1", "job_extraction", 0.0006),
            _span("t-1", "requirement_split", 0.0002),
            *(_span("t-1", cost=0.0005) for _ in range(4)),  # 4 link calls, 2 jobs
        ],
        read=True,
    )

    report = "\n".join(
        scenarios(
            _db(matched={"run-1": 2, "untraced": 1000}),
            server,
            OpikProject("client"),
            Assumptions(),
        )
    )

    assert "links $0.0010 per matched job (per user; 2 jobs matched in 1 traced searches)" in report
    assert "A job nobody screened before: $0.0018" in report


def test_a_letter_costs_every_call_of_its_draft_not_only_its_latest_version():
    traces = [
        TraceRow(f"d-{n}", "draft_application", 10.0, "", thread_id="draft-1", has_text=False)
        for n in range(3)  # the first version, then two feedback rounds
    ]
    round_trace = TraceRow("t-1", "screen_batch", 15.0, "", thread_id="run-1", has_text=False)
    search = SearchRow("run-1", SINCE, {})
    server = OpikProject(
        "server",
        traces=[round_trace, *traces],
        spans=[
            _span("t-1", "job_extraction", 0.0006),
            _span("t-1", "requirement_split", 0.0002),
            _span("t-1", cost=0.0005),
            *(_span(f"d-{n}", "draft_edit", 0.02) for n in range(3)),
        ],
        read=True,
    )
    stored = LetterRow(True, 3, False, edit_rounds=1, removed=0, cost=0.02, seconds=9)

    report = "\n".join(
        scenarios(
            _db(searches=[search], matched={"run-1": 1}, letters=[stored]),
            server,
            OpikProject("client"),
            Assumptions(searches_per_month=1, letters_per_month=1),
        )
    )

    assert "): $0.0613 on the server" in report  # one search $0.0013 + one letter $0.06
