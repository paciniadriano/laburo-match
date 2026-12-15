"""What `make figures` reads: the dev database, the Opik projects and the eval results files.

Everything is read into plain rows here, and `report.py` only computes from them, so each
figure is testable without a database or an Opik account. Nothing here writes anywhere, and
nothing costs money: Opik's API is free to read.
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from opik.rest_api.core.api_error import ApiError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.usage import PRICES, cost_usd
from src.llm.backend import Usage


@dataclass(frozen=True)
class SearchRow:
    """One search of the window, with the counters its calls added up (`search_runs.funnel`)."""

    id: str
    created_at: datetime
    funnel: dict[str, Any]


@dataclass(frozen=True)
class LetterRow:
    """A finished draft of a job the user saved or applied to."""

    applied: bool
    version: int  # 1 = never rewritten through feedback
    edited: bool  # the user pasted back a letter they changed by hand
    edit_rounds: int  # the editor's rounds in its latest version
    removed: int  # sentences the safety net deleted in its latest version
    cost: float | None  # its latest version's model calls; None for a model with no price
    seconds: float  # the latest version's model steps, added up


@dataclass(frozen=True)
class SpanRow:
    trace_id: str
    name: str  # the task (server) or the tool (client)
    type: str  # "llm" or "tool"
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int
    cost: float | None
    seconds: float
    has_text: bool  # input or output recorded (only with OBS_CAPTURE_PII)


@dataclass(frozen=True)
class TraceRow:
    id: str
    name: str  # the tool (server) or "turn" (client)
    seconds: float
    error_code: str  # "" when it answered
    thread_id: str  # a search's run, a draft, a client session
    has_text: bool


@dataclass(frozen=True)
class OpikProject:
    name: str
    traces: list[TraceRow] = field(default_factory=list)
    spans: list[SpanRow] = field(default_factory=list)
    read: bool = False  # False without a key: the report says so instead of showing zeros


@dataclass(frozen=True)
class EvalRun:
    suite: str
    split: str
    stamp: str  # yyyymmdd-hhmmss, from the file name
    commit: str
    cost: float


@dataclass(frozen=True)
class DatabaseFigures:
    searches: list[SearchRow]
    verdicts: Counter[str]  # current verdict of every job a search judged for its user
    discards: Counter[str]  # current prefilter reason of every job left out
    matched: dict[str, int]  # run id -> jobs it matched (verdict not `not_eligible`)
    letters: list[LetterRow]
    serpapi: list[tuple[str, int]]  # (period, credits used), the latest first
    wrong_reports: int  # verdicts the user reported as wrong (`eligibility_wrong`)


async def read_database(session: AsyncSession, since: datetime) -> DatabaseFigures:
    """Every user's rows: the figures are totals and shares, never one person's data."""
    params = {"since": since}
    searches = [
        SearchRow(str(row.id), row.created_at, row.funnel or {})
        for row in await session.execute(
            text(
                "SELECT id, created_at, funnel FROM search_runs "
                "WHERE kind = 'search' AND created_at >= :since ORDER BY created_at"
            ),
            params,
        )
    ]
    # The current state of each job for its user: their latest judgement of it.
    latest = (
        "SELECT DISTINCT ON (rj.user_id, rj.job_id) rj.eligibility, rj.prefilter_reason "
        "FROM run_jobs rj JOIN search_runs r ON r.id = rj.run_id "
        "WHERE rj.status = 'done' AND r.kind = 'search' "
        "ORDER BY rj.user_id, rj.job_id, rj.screened_at DESC NULLS LAST"
    )
    verdicts: Counter[str] = Counter()
    discards: Counter[str] = Counter()
    for row in await session.execute(text(latest)):
        if row.prefilter_reason:
            discards[row.prefilter_reason] += 1
        if row.eligibility:
            verdicts[row.eligibility] += 1
    matched = {
        str(row.run_id): row.jobs
        for row in await session.execute(
            text(
                "SELECT run_id, count(*) AS jobs FROM run_jobs WHERE status = 'done' "
                "AND screened_at >= :since AND eligibility IN ('eligible', 'doubtful') "
                "GROUP BY run_id"
            ),
            params,
        )
    }
    letters = [
        _letter(row.content, row.version, row.status == "applied")
        for row in await session.execute(
            text(
                "SELECT d.content, d.version, dc.status FROM drafts d "
                "JOIN decisions dc ON dc.user_id = d.user_id AND dc.job_id = d.job_id "
                "WHERE d.content ? 'content' AND d.updated_at >= :since"
            ),
            params,
        )
    ]
    serpapi = [
        (row.period, row.used)
        for row in await session.execute(
            text("SELECT period, used FROM usage_counters WHERE name = 'serpapi' ORDER BY 1 DESC")
        )
    ]
    wrong = await session.scalar(text("SELECT count(*) FROM decisions WHERE eligibility_wrong"))
    return DatabaseFigures(searches, verdicts, discards, matched, letters, serpapi, wrong or 0)


def _letter(content: dict[str, Any], version: int, applied: bool) -> LetterRow:
    input_tokens, output_tokens, cached_tokens = content.get("usage") or (0, 0, 0)
    model = content.get("model", "")
    usage = Usage(input_tokens, output_tokens, cached_tokens)
    return LetterRow(
        applied=applied,
        version=version,
        edited=bool(content.get("sent_letter")),
        edit_rounds=content.get("edit_rounds", 0),
        removed=len(content.get("removed") or []),
        cost=cost_usd(model, usage) if model in PRICES else None,
        seconds=sum(content.get("step_seconds") or []),
    )


def read_opik(client: Any, project: str, since: datetime) -> OpikProject:
    """The project's traces and spans since `since` (`client` is an `opik.Opik`). A project
    Opik does not know yet (no trace ever sent to it) has nothing to read."""
    after = f'start_time >= "{since.strftime("%Y-%m-%dT%H:%M:%SZ")}"'
    try:
        return _read_project(client, project, after)
    except ApiError as error:
        if error.status_code == 404:
            return OpikProject(project, read=True)
        raise


def _read_project(client: Any, project: str, after: str) -> OpikProject:
    traces = [
        TraceRow(
            id=trace.id,
            name=trace.name or "",
            seconds=(trace.duration or 0) / 1000,
            error_code=(trace.metadata or {}).get("error_code", ""),
            thread_id=trace.thread_id or "",
            has_text=has_text(trace.input, trace.output),
        )
        for trace in client.search_traces(
            project_name=project, filter_string=after, max_results=100_000
        )
    ]
    spans = [
        _span(span)
        for span in client.search_spans(
            project_name=project, filter_string=after, max_results=100_000
        )
    ]
    return OpikProject(project, traces, spans, read=True)


def _span(span: Any) -> SpanRow:
    usage = span.usage or {}
    return SpanRow(
        trace_id=span.trace_id,
        name=span.name or "",
        type=span.type or "",
        prompt_tokens=int(usage.get("prompt_tokens", 0)),
        completion_tokens=int(usage.get("completion_tokens", 0)),
        cached_tokens=int((span.metadata or {}).get("cached_tokens", 0)),
        cost=span.total_estimated_cost,
        seconds=(span.duration or 0) / 1000,
        has_text=has_text(span.input, span.output),
    )


def has_text(given: dict[str, Any] | None, returned: dict[str, Any] | None) -> bool:
    """Whether a trace or span carries what only `OBS_CAPTURE_PII` lets through: any output,
    or an input value other than the ids, numbers and switches always kept
    (`core.observability.traced_input`)."""
    if returned:
        return True
    return any(
        not (key.endswith("_id") or isinstance(value, (bool, int, float)))
        for key, value in (given or {}).items()
    )


def read_eval_runs(results: Path) -> list[EvalRun]:
    """Every saved eval run, oldest first: what the whole evaluation cost, and the latest run
    of each suite and split the report's figures come from."""
    runs: list[EvalRun] = []
    for path in sorted(results.glob("*.json"), key=lambda p: p.stem[-15:]):
        suite, split, *_ = path.stem.rsplit("-", 3)
        header = json.loads(path.read_text())
        spent = str(header.get("cost", "$0")).split()[0].lstrip("$")
        runs.append(EvalRun(suite, split, path.stem[-15:], header.get("commit", ""), float(spent)))
    return runs
