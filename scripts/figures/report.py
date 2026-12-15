"""The figures, computed from the rows `data.py` read, as Markdown.

Every figure says how many cases it rests on (n), and one with too few says so instead of a
number: a p95 of three calls, or a share of two letters, would read as a measurement. Costs
are our own prices (`core.usage.PRICES`), the ones the spans carry. Nothing here names a user,
a job or a company: the output is meant for `docs/evaluation.md`.
"""

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from scripts.figures.data import (
    DatabaseFigures,
    EvalRun,
    LetterRow,
    OpikProject,
    SearchRow,
    SpanRow,
    TraceRow,
)
from src.config.constants import MAX_SEARCHED_ROLES
from src.sources.google_jobs import REFRESH_DAYS

MIN_FOR_PERCENTILES = 5
HOST_CUT_SECONDS = 60  # the shortest host timeout measured (system.md §21: Inspector)
ROUND_TARGET_SECONDS = 30  # what one tool call is designed to stay under
SERPAPI_FREE_CREDITS = 250  # a month on the free plan


@dataclass(frozen=True)
class Assumptions:
    """What a month of use looks like; the report prints them next to the estimate."""

    searches_per_month: int = 8  # two a week, during an active job search
    letters_per_month: int = 8
    serpapi_before: int | None = None  # the period's counter before a measured session
    google_max_pages: int = 3  # GOOGLE_JOBS_MAX_PAGES of the server measured; main passes it


# --- small helpers -------------------------------------------------------------------------------


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest rank: always one of the values, never an interpolation between two calls."""
    ordered = sorted(values)
    rank = max(1, math.ceil(q * len(ordered)))
    return ordered[rank - 1]


def money(value: float) -> str:
    return f"${value:.4f}" if value < 1 else f"${value:.2f}"


def percent(part: float, whole: float) -> str:
    return f"{100 * part / whole:.0f} %" if whole else "no data"


def share(part: float, whole: float) -> str:
    if not whole:
        return "no data"
    return f"{part:g} of {whole:g} ({100 * part / whole:.0f} %)"


def _table(header: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return lines


def _seconds(values: Sequence[float]) -> tuple[str, str, str]:
    if len(values) < MIN_FOR_PERCENTILES:
        return ("n too small", "", f"{max(values):.1f}" if values else "")
    return (
        f"{percentile(values, 0.5):.1f}",
        f"{percentile(values, 0.95):.1f}",
        f"{max(values):.1f}",
    )


def _cost(spans: Iterable[SpanRow]) -> float:
    return sum(span.cost or 0 for span in spans)


def _cost_by_trace(spans: Iterable[SpanRow]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for span in spans:
        totals[span.trace_id] += span.cost or 0
    return totals


def _funnel_sum(searches: Iterable[SearchRow], key: str) -> int:
    return sum(int(search.funnel.get(key) or 0) for search in searches)


def _discarded(search: SearchRow) -> int:
    return sum((search.funnel.get("discarded") or {}).values())


# --- sections ------------------------------------------------------------------------------------


def server_tasks(server: OpikProject) -> list[str]:
    llm = [span for span in server.spans if span.type == "llm"]
    by_task: dict[str, list[SpanRow]] = defaultdict(list)
    for span in llm:
        by_task[span.name].append(span)
    rows = []
    for task, spans in sorted(by_task.items(), key=lambda item: -_cost(item[1])):
        prompt = sum(span.prompt_tokens for span in spans)
        rows.append(
            (
                task,
                len(spans),
                f"{prompt:,}",
                percent(sum(span.cached_tokens for span in spans), prompt),
                f"{sum(span.completion_tokens for span in spans):,}",
                money(_cost(spans)),
                money(_cost(spans) / len(spans)),
            )
        )
    lines = ["## Server: model calls by task", ""]
    lines += _table(
        ("task", "calls", "prompt tokens", "cached", "output tokens", "cost", "per call"), rows
    )
    lines += ["", f"Total: {len(llm)} calls, {money(_cost(llm))}."]
    return lines


def server_tools(server: OpikProject) -> list[str]:
    costs = _cost_by_trace(server.spans)
    by_tool: dict[str, list[TraceRow]] = defaultdict(list)
    for trace in server.traces:
        by_tool[trace.name].append(trace)
    rows = []
    for tool, traces in sorted(by_tool.items()):
        seconds = [trace.seconds for trace in traces]
        errors = Counter(trace.error_code for trace in traces if trace.error_code)
        rows.append(
            (
                tool,
                len(traces),
                *_seconds(seconds),
                sum(value > ROUND_TARGET_SECONDS for value in seconds),
                money(sum(costs.get(trace.id, 0) for trace in traces) / len(traces)),
                ", ".join(f"{code} {count}" for code, count in errors.most_common()) or "0",
            )
        )
    lines = ["## Server: tool calls", ""]
    lines += _table(
        ("tool", "calls", "p50 s", "p95 s", "max s", f"> {ROUND_TARGET_SECONDS} s",
         "model cost per call", "errors"),
        rows,
    )  # fmt: skip
    slowest = max((trace.seconds for trace in server.traces), default=0.0)
    lines += [
        "",
        f"Slowest call {slowest:.1f} s, against a host cut of {HOST_CUT_SECONDS} s "
        f"(calls are designed to stay under {ROUND_TARGET_SECONDS} s).",
    ]
    return lines


def searches(db: DatabaseFigures, server: OpikProject) -> list[str]:
    costs = _cost_by_trace(server.spans)
    by_thread: dict[str, list[TraceRow]] = defaultdict(list)
    for trace in server.traces:
        by_thread[trace.thread_id].append(trace)
    rows = []
    for search in db.searches:
        funnel = search.funnel
        traced = by_thread.get(search.id, [])
        rows.append(
            (
                search.created_at.strftime("%Y-%m-%d %H:%M"),
                funnel.get("fetched", 0),
                funnel.get("already_seen", 0),
                _discarded(search),
                funnel.get("to_screen", 0),
                funnel.get("screened", 0),
                funnel.get("extraction_cache_hits", 0),
                funnel.get("llm_calls", 0),
                funnel.get("deadline_cuts", 0),
                sum(trace.name == "screen_batch" for trace in traced),
                money(sum(costs.get(trace.id, 0) for trace in traced)) if server.read else "",
            )
        )
    lines = ["## Searches", ""]
    if not rows:
        return [*lines, "No search in the window."]
    lines += _table(
        ("started (UTC)", "fetched", "seen before", "discarded", "to screen", "screened",
         "extraction cached", "model calls", "deadline cuts", "rounds", "server cost"),
        rows,
    )  # fmt: skip
    lines += [
        "",
        "A search's server cost is its traces' (search, rounds); `list_jobs` costs no model call.",
    ]
    return lines


def code_and_caches(db: DatabaseFigures, server: OpikProject) -> list[str]:
    window = db.searches
    discarded = sum(_discarded(search) for search in window)
    screened = _funnel_sum(window, "screened")
    cached = _funnel_sum(window, "extraction_cache_hits")
    counted = [search for search in window if "requirements" in search.funnel]
    requirements = _funnel_sum(counted, "requirements")
    linked = _funnel_sum(counted, "atoms_linked")
    asked = _funnel_sum(counted, "atoms_asked")
    by_code = _funnel_sum(counted, "requirements_by_code")
    llm = [span for span in server.spans if span.type == "llm"]
    lines = [
        "## How much is code or cache",
        "",
        f"- Eligibility verdicts with no new model call (left out by the prefilter, or an "
        f"extraction already cached; the fit may still link): "
        f"{share(discarded + cached, discarded + screened)}.",
        f"- Requirements resolved in code (languages, studies, soft skills, conditions, "
        f"amounts of experience): {share(by_code, requirements)} "
        f"(searches since the counter exists: {len(counted)}).",
        f"- Requirement parts whose links came from the user's cache: "
        f"{share(linked - asked, linked)}.",
        f"- Prompt tokens served from the provider's cache: "
        f"{share(sum(s.cached_tokens for s in llm), sum(s.prompt_tokens for s in llm))}.",
    ]
    return lines


def verdicts(db: DatabaseFigures) -> list[str]:
    judged = sum(db.verdicts.values())
    lines = [
        "## Verdicts (every job a search judged, as it stands now)",
        "",
        *(f"- {verdict}: {share(count, judged)}" for verdict, count in db.verdicts.most_common()),
        "",
        "Left out before any model call, by reason:",
        "",
    ]
    left_out = sum(db.discards.values())
    lines += [
        f"- {reason}: {share(count, left_out)}" for reason, count in db.discards.most_common()
    ]
    lines += ["", f"Verdicts the user reported as wrong: {db.wrong_reports}."]
    return lines


def letters(rows: Sequence[LetterRow]) -> list[str]:
    applied = [row for row in rows if row.applied]
    as_written = sum(row.version == 1 and not row.edited for row in applied)
    lines = [
        "## Letters",
        "",
        f"Letters written: {len(rows)}; of jobs marked applied: {len(applied)}.",
    ]
    if len(applied) < MIN_FOR_PERCENTILES:
        lines.append(f"(n = {len(applied)}: too few to read as a rate; shown as counts.)")
    if applied:
        rounds = sum(row.version - 1 for row in applied) / len(applied)
        lines += [
            f"- Sent as written (no feedback, no edited letter pasted back): "
            f"{share(as_written, len(applied))}.",
            f"- Rewritten through feedback: {sum(row.version > 1 for row in applied)}; "
            f"feedback rounds per sent letter: {rounds:.1f}.",
            f"- Edited by hand and pasted back: {sum(row.edited for row in applied)}.",
        ]
    if rows:
        lines.append(
            f"- Sentences the safety net deleted: {sum(row.removed for row in rows)} in "
            f"{len(rows)} letters; editor rounds: {sum(row.edit_rounds for row in rows)}."
        )
    priced = [row.cost for row in rows if row.cost is not None]
    if priced:
        lines.append(
            f"- A letter's latest version: {money(sum(priced) / len(priced))} and "
            f"{sum(row.seconds for row in rows) / len(rows):.1f} s of model time, on average."
        )
    return lines


def client(project: OpikProject) -> list[str]:
    lines = ["## Terminal client (the host's orchestration)", ""]
    if not project.read:
        return [*lines, "Not read (no Opik key)."]
    turns = [trace for trace in project.traces if trace.name == "turn"]
    calls = [span for span in project.spans if span.type == "llm"]
    if not turns:
        return [*lines, "No client session in the window."]
    prompt = sum(span.prompt_tokens for span in calls)
    p50, p95, top = _seconds([turn.seconds for turn in turns])
    lines += [
        f"- Turns: {len(turns)}, in {len({turn.thread_id for turn in turns})} sessions; "
        f"model calls: {len(calls)} ({len(calls) / len(turns):.1f} per turn).",
        f"- Cost: {money(_cost(calls))}, {money(_cost(calls) / len(turns))} per turn; "
        f"prompt tokens cached: {share(sum(s.cached_tokens for s in calls), prompt)}.",
        f"- Wait per turn, end to end: p50 {p50} s, p95 {p95} s, max {top} s.",
    ]
    return lines


def session_total(
    db: DatabaseFigures, server: OpikProject, client_project: OpikProject, assumptions: Assumptions
) -> list[str]:
    server_cost = _cost(span for span in server.spans if span.type == "llm")
    client_cost = _cost(span for span in client_project.spans if span.type == "llm")
    now = db.serpapi[0][1] if db.serpapi else 0
    lines = [
        "## What the window cost",
        "",
        f"- OpenAI, server: {money(server_cost)}" + ("" if server.read else " (Opik not read)"),
        f"- OpenAI, terminal client: {money(client_cost)}"
        + ("" if client_project.read else " (Opik not read)"),
        f"- Total OpenAI: {money(server_cost + client_cost)}. With Claude Code or another "
        "host, only the server's part is ours; the host's model is the host's.",
    ]
    if assumptions.serpapi_before is not None:
        lines.append(f"- SerpApi credits in the window: {now - assumptions.serpapi_before}.")
    if db.serpapi:
        period, used = db.serpapi[0]
        lines.append(
            f"- SerpApi credits this plan period (from {period}): {used} of "
            f"{SERPAPI_FREE_CREDITS} free."
        )
    lines.append("- Get on Board: free. Opik: free tier. Hosting: none until the Azure deploy.")
    return lines


def scenarios(
    db: DatabaseFigures, server: OpikProject, client_project: OpikProject, assumptions: Assumptions
) -> list[str]:
    lines = ["## Scenarios (estimates from this window's unit costs)", ""]
    pages = assumptions.google_max_pages
    llm = [span for span in server.spans if span.type == "llm"]
    by_task: dict[str, list[SpanRow]] = defaultdict(list)
    for span in llm:
        by_task[span.name].append(span)

    def mean(task: str) -> float | None:
        spans = by_task.get(task)
        return _cost(spans) / len(spans) if spans else None

    extraction, split = mean("job_extraction"), mean("requirement_split")
    # Links per matched job, from the traced rounds alone: the jobs and the calls must be the
    # same ones, whatever window the database was read for.
    rounds = {t.id: t.thread_id for t in server.traces if t.name == "screen_batch"}
    traced_runs = set(rounds.values()) & set(db.matched)
    matched = sum(db.matched[run] for run in traced_runs)
    linking = _cost(
        span
        for span in by_task.get("requirement_linking", [])
        if rounds.get(span.trace_id) in traced_runs
    )
    if extraction is None or split is None or not matched:
        return [*lines, "Not enough traced screening in the window (an extraction, a split and "
                "a traced round that matched jobs are needed)."]  # fmt: skip
    per_job_links = linking / matched
    cold = extraction + split + per_job_links
    traced = [s for s in db.searches if any(t.thread_id == s.id for t in server.traces)]
    costs = _cost_by_trace(server.spans)
    search_costs = [
        sum(costs.get(t.id, 0) for t in server.traces if t.thread_id == s.id) for s in traced
    ]
    letter_costs = _letter_costs(server) or [row.cost for row in db.letters if row.cost is not None]
    turns = [t for t in client_project.traces if t.name == "turn"]
    client_per_turn = (
        _cost(s for s in client_project.spans if s.type == "llm") / len(turns) if turns else 0
    )
    lines += [
        f"Unit costs: extraction {money(extraction)}, split {money(split)} (both once per job "
        f"for every user), links {money(per_job_links)} per matched job (per user; "
        f"{matched} jobs matched in {len(traced_runs)} traced searches).",
        "",
        f"- A job nobody screened before: {money(cold)}; one another user already screened: "
        f"{money(per_job_links)}.",
        f"- A first search of 100 new jobs on an empty server: {money(100 * cold)}; on a server "
        f"others already use, for the same jobs: {money(100 * per_job_links)}.",
    ]
    if search_costs:
        per_search = sum(search_costs) / len(search_costs)
        lines.append(
            f"- A search in this window, as measured: {money(per_search)} on average "
            f"(n = {len(search_costs)}); a repeated search screens only new jobs."
        )
        month = assumptions.searches_per_month * per_search
        if letter_costs:
            month += assumptions.letters_per_month * sum(letter_costs) / len(letter_costs)
        lines.append(
            f"- A month ({assumptions.searches_per_month} searches, "
            f"{assumptions.letters_per_month} letters, each with its feedback rounds as measured): "
            f"{money(month)} on the server"
            + (
                f", plus about {money(client_per_turn)} per turn of the terminal client."
                if turns
                else "."
            )
        )
    lines.append(
        f"- SerpApi: each role is asked at most once every {REFRESH_DAYS} days, up to "
        f"{pages} pages; {MAX_SEARCHED_ROLES} roles a month are at most "
        f"{MAX_SEARCHED_ROLES * math.ceil(30 / REFRESH_DAYS) * pages} credits, "
        "shared by every user searching the same role in the same country."
    )
    return lines


def _letter_costs(server: OpikProject) -> list[float]:
    """What each letter cost in all, from Opik: every `draft_application` call of one draft
    shares its thread (the draft's id), so the first version, its edits and each feedback
    round add up. The stored draft keeps only its latest version's usage."""
    costs = _cost_by_trace(server.spans)
    by_draft: dict[str, float] = defaultdict(float)
    for trace in server.traces:
        if trace.name == "draft_application" and trace.thread_id:
            by_draft[trace.thread_id] += costs.get(trace.id, 0)
    return [cost for cost in by_draft.values() if cost]


def checks(server: OpikProject) -> list[str]:
    lines = ["## Checks on the real traces", ""]
    if not server.read:
        return [*lines, "Not read (no Opik key)."]
    with_text = sum(s.has_text for s in server.spans) + sum(t.has_text for t in server.traces)
    holders = {trace.id: trace.name for trace in server.traces}
    held = Counter(holders.get(span.trace_id, "(trace outside the window)")
                   for span in server.spans if span.type == "llm")  # fmt: skip
    failed = [trace for trace in server.traces if trace.error_code]
    lines += [
        f"- Traces and spans with text: {with_text} of "
        f"{len(server.spans) + len(server.traces)} (text only with OBS_CAPTURE_PII).",
        "- Model calls by the trace that holds them: "
        + ", ".join(f"{name} {count}" for name, count in held.most_common()),
        f"- Tool calls that ended in an error: {share(len(failed), len(server.traces))}; "
        f"internal (not a domain error): {sum(t.error_code == 'INTERNAL' for t in failed)}.",
    ]
    return lines


def eval_runs(runs: Sequence[EvalRun]) -> list[str]:
    latest: dict[tuple[str, str], EvalRun] = {}
    for run in runs:  # oldest first: the last one stays
        latest[run.suite, run.split] = run
    rows = [
        (run.suite, run.split, f"{run.stamp[:4]}-{run.stamp[4:6]}-{run.stamp[6:8]}", run.commit,
         money(run.cost))
        for run in sorted(latest.values(), key=lambda r: (r.suite, r.split))
    ]  # fmt: skip
    lines = ["## Eval runs (the latest of each suite and split)", ""]
    lines += _table(("suite", "split", "date", "commit", "cost"), rows)
    lines += [
        "",
        f"Every saved run: {len(runs)}, {money(sum(run.cost for run in runs))} in all "
        "(cached answers cost nothing again).",
    ]
    return lines


def build_report(
    db: DatabaseFigures,
    server: OpikProject,
    client_project: OpikProject,
    runs: Sequence[EvalRun],
    since: datetime,
    assumptions: Assumptions,
) -> str:
    header = [
        "# laburo-match figures",
        "",
        f"Window: since {since:%Y-%m-%d %H:%M} UTC. Searches: {len(db.searches)}. "
        f"Opik: server {server.name}"
        + (f" ({len(server.traces)} tool calls)" if server.read else " (not read)")
        + f", client {client_project.name}"
        + (f" ({len(client_project.traces)} turns)." if client_project.read else " (not read)."),
    ]
    sections = [header]
    if server.read:
        sections += [server_tasks(server), server_tools(server)]
    sections += [
        searches(db, server),
        code_and_caches(db, server),
        verdicts(db),
        letters(db.letters),
        client(client_project),
        session_total(db, server, client_project, assumptions),
        scenarios(db, server, client_project, assumptions),
        checks(server),
        eval_runs(runs),
    ]
    return "\n\n".join("\n".join(section) for section in sections) + "\n"
