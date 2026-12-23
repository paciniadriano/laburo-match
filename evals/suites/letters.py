"""The letter experiment (phase 7.1): which model setting writes the letter the user would send.

For each posting of the drafts dataset, three variants write the application through the
product's workflow (write, checks, edits, safety net) from the user's own profile, read from the
development database and never written: its active evidence, CV text and writing style. There
are no style examples and the length cap is the first letter's, as for a new user. Only the
model setting of the writer and the editor changes between variants (`VARIANTS`); the
requirement levels are computed once, with the product's settings, so every variant argues the
same fit.

The letters go to a Markdown file numbered in a random order per posting, so the user picks
the one they would send without knowing which variant wrote it; the key stays in the results
file. `python -m evals.letter_picks <file.md>` reads the picks and applies the spec's rule.
Everything here is the user's data: it stays in `evals/results/`, which git ignores.
"""

import asyncio
import random
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from evals.eligibility_run import load_dataset
from evals.result import SuiteResult
from evals.suites.drafts import DraftPosting, load_postings, write_draft
from evals.suites.matching import split_and_link
from src.app.drafting.inputs import DraftContext, draft_context
from src.app.drafting.result import draft_result
from src.app.matching.match import level_requirements
from src.app.matching.split import requirement_key
from src.app.profile.store import active_cv_text, active_evidence, find_user_id, stored_suggestions
from src.config.settings import get_settings
from src.core import clock
from src.core.security import LOCAL_SUBJECT
from src.core.usage import cost_usd
from src.db.models import Evidence, Profile
from src.db.session import make_engine, make_session_factory
from src.llm.backend import Usage
from src.llm.tasks import DRAFT_EDIT, DRAFT_WRITE, LLM_TASKS
from src.models.profile import WritingStyle


@dataclass(frozen=True)
class Variant:
    name: str
    model: str  # "" = the base model
    reasoning_effort: str

    def describe(self) -> str:
        return f"{self.model or 'base model'}, reasoning {self.reasoning_effort}"


VARIANTS = (
    Variant("A", "", "low"),  # the base model
    Variant("B", "", "medium"),
    Variant("C", "gpt-6.2-sol", "low"),  # the product since round 2 (2026-12-11)
)
DRAFT_TASKS = (DRAFT_WRITE.name, DRAFT_EDIT.name)


@dataclass(frozen=True)
class UserProfile:
    evidence: list[Evidence]
    style: WritingStyle
    cv_text: str
    cv_language: str


async def run(dataset: dict[str, Any], concurrency: int) -> SuiteResult:
    profile = await read_profile()
    postings = load_postings(load_dataset(dataset["postings_from"], dataset["split"]))
    today = clock.now().date()
    contexts = await draft_contexts(postings, profile, today, concurrency)

    letters: list[dict[str, Any]] = []
    shown: dict[tuple[str, str], str] = {}
    for variant in VARIANTS:  # one at a time: a variant is a change to the shared task registry
        with draft_tasks(variant):
            outcomes = await asyncio.gather(
                *(
                    write_draft(
                        f"{p.name}:{variant.name}", 0, contexts[p.name], style=profile.style
                    )
                    for p in postings
                )
            )
        for posting, outcome in zip(postings, outcomes, strict=True):
            letters.append(_letter(posting.name, variant, outcome))
            shown[(posting.name, variant.name)] = (
                draft_shown(posting, outcome.output)
                if outcome.output
                else f"FAILED: {outcome.error}"
            )

    key = {p.name: random.sample([v.name for v in VARIANTS], len(VARIANTS)) for p in postings}
    return SuiteResult(
        report=report(letters),
        payload={
            "variants": {v.name: v.describe() for v in VARIANTS},
            "key": key,
            "letters": letters,
        },
        passed=True,  # an experiment: the user's picks decide, through `evals.letter_picks`
        task=DRAFT_WRITE,
        readable=blind_document(postings, key, shown),
    )


async def read_profile() -> UserProfile:
    """The local user's profile from the development database, read only."""
    engine = make_engine(get_settings().database_url)
    try:
        async with make_session_factory(engine)() as session:
            user_id = await find_user_id(session, LOCAL_SUBJECT)
            stored = await session.get(Profile, user_id)
            reading = await stored_suggestions(session, user_id)
            return UserProfile(
                evidence=await active_evidence(session, user_id),
                style=WritingStyle.model_validate(stored.writing_style if stored else {}),
                cv_text=await active_cv_text(session, user_id),
                cv_language=reading.cv_language if reading else "",
            )
    finally:
        await engine.dispose()


async def draft_contexts(
    postings: list[DraftPosting], profile: UserProfile, today: date, concurrency: int
) -> dict[str, DraftContext]:
    """Each posting's writer input, levelled once against the user's evidence."""
    groups, links = await split_and_link(
        {p.name: p.requirements for p in postings}, profile.evidence, concurrency
    )
    contexts = {}
    for posting in postings:
        requirements = posting.requirements.requirements
        job_groups = groups[posting.name]
        levels = level_requirements(requirements, job_groups, links, profile.evidence, today)
        atoms = [
            job_groups[key].atoms if (key := requirement_key(index)) in job_groups else []
            for index in range(len(requirements))
        ]
        contexts[posting.name] = draft_context(
            posting.job,
            requirements,
            atoms,
            levels,
            profile.evidence,
            profile.style,
            profile.cv_text,
            profile.cv_language,
            today,
        )
    return contexts


@contextmanager
def draft_tasks(variant: Variant) -> Iterator[None]:
    """The writer and the editor with the variant's model setting, for the duration of a block.

    `llm.run` looks a task up by name on every call, so replacing the registry's entries is all
    it takes; the eval cache and the version hash include the model and the effort, so each
    variant has its own cached answers."""
    saved = {name: LLM_TASKS[name] for name in DRAFT_TASKS}
    try:
        for name in DRAFT_TASKS:
            LLM_TASKS[name] = replace(
                saved[name],
                model=variant.model or get_settings().llm_base_model,
                reasoning_effort=variant.reasoning_effort,  # type: ignore[arg-type]
            )
        yield
    finally:
        LLM_TASKS.update(saved)


def _letter(posting: str, variant: Variant, outcome: Any) -> dict[str, Any]:
    output = outcome.output or {}
    usage = Usage(*output.get("usage", [0, 0, 0]))
    model = output.get("model", "")
    return {
        "posting": posting,
        "variant": variant.name,
        "model": model,
        "seconds": round(outcome.seconds, 1),
        "cost_usd": round(cost_usd(model, usage), 5) if model else 0.0,
        "words": outcome.letter_words,
        "edit_rounds": output.get("edit_rounds", 0),
        # Truthfulness failures: sentences the safety net deleted, and any a re-check still finds.
        "truth_failures": len(output.get("removed", [])) + len(outcome.truth_after_net),
        "form_failures": [f["rule"] for f in output.get("form_failures", [])],
        "error": outcome.error,
    }


def draft_shown(posting: DraftPosting, output: dict[str, Any]) -> str:
    """The letter and the answers, as the user would read them in the client."""
    shown = draft_result(posting.job, output, "")
    lines = [shown.letter]
    for answer in shown.answers:
        lines += ["", f"**Q: {answer.question}**", "", answer.answer]
    return "\n".join(lines)


def blind_document(
    postings: list[DraftPosting], key: dict[str, list[str]], shown: dict[tuple[str, str], str]
) -> str:
    lines = [
        "# Letter experiment: which one would you send?",
        "",
        "For each posting, write the number of the letter you would send after the `Pick:`",
        "(`none` if you would send none without real changes), and after `Why:` one line on",
        "what the others lack (no thread, sounds robotic, repeats itself...). Then run",
        "`uv run python -m evals.letter_picks <this file>`.",
        "",
    ]
    for posting in postings:
        lines += [f"## {posting.name}: {posting.job.title} ({posting.job.company})", ""]
        lines += ["Pick: ", "", "Why: ", ""]
        for number, variant in enumerate(key[posting.name], start=1):
            lines += [f"### Letter {number}", "", shown[(posting.name, variant)], ""]
    return "\n".join(lines)


def report(letters: list[dict[str, Any]]) -> str:
    """Per variant, what can be said before the picks: cost, time, failures."""
    lines = ["variant  letters  cost      seconds/letter  truth failures  edits"]
    for variant in VARIANTS:
        own = [letter for letter in letters if letter["variant"] == variant.name]
        cost = sum(letter["cost_usd"] for letter in own)
        seconds = sum(letter["seconds"] for letter in own) / len(own)
        lines.append(
            f"{variant.name:<8} {len(own):<8} ${cost:<8.4f} {seconds:<15.1f} "
            f"{sum(letter['truth_failures'] for letter in own):<15} "
            f"{sum(letter['edit_rounds'] for letter in own)}"
        )
    failed = [f"{x['posting']}:{x['variant']} {x['error']}" for x in letters if x["error"]]
    return "\n".join([*lines, *(f"FAILED {line}" for line in failed)])
