"""`make eval`: run an eval on a dataset split and print what it measured.

    python -m evals.run_eval --dataset eligibility --split dev [--budget 0.50] [--no-cache]

It costs real money (small: cents), so it is manual only. The default budget is a safety net:
the run stops calling the model when it is spent and says which items it did not judge.
What is measured, and what makes a run fail, belongs to each suite in `evals/suites/`.
"""

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import opik

from evals.eligibility_run import REPO_ROOT, load_dataset
from evals.opik_experiment import publish
from evals.suites import SUITES
from src import llm
from src.config.settings import Settings, get_settings
from src.core import clock
from src.core.observability import setup_observability
from src.core.usage import BudgetGuard
from src.llm.backend import LLMBackend
from src.llm.budget import BudgetedBackend
from src.llm.eval_cache import CachingBackend
from src.llm.runner import get_backend
from src.llm.tasks import LLM_TASKS
from src.llm.versioning import resolve_model, version_hash

CACHE_DIR = REPO_ROOT / ".cache" / "evals" / "llm"
RESULTS_DIR = REPO_ROOT / "evals" / "results"
OPIK_PROJECT = "laburo-match-eval"


def build_backend(
    real: LLMBackend, guard: BudgetGuard, cache_dir: Path | None
) -> BudgetedBackend | CachingBackend:
    """Budget closest to the provider, cache outside it: a cache hit never reaches the guard."""
    budgeted = BudgetedBackend(real, guard)
    return CachingBackend(budgeted, cache_dir) if cache_dir else budgeted


def code_version() -> str:
    """The commit the run used, `+dirty` with uncommitted changes: verdicts and levels are
    computed in code, so a rule change moves scores with no prompt changing."""

    def git(*arguments: str) -> str:
        done = subprocess.run(["git", *arguments], cwd=REPO_ROOT, capture_output=True, text=True)
        return done.stdout.strip()

    commit = git("rev-parse", "--short", "HEAD") or "unknown"
    return commit + ("+dirty" if git("status", "--porcelain") else "")


def task_versions(settings: Settings) -> dict[str, str]:
    """Every task's model and version hash, not only the suite's main one: matching also
    depends on the split, drafts on the editor."""
    return {
        name: f"{resolve_model(task, settings)} {version_hash(task, settings)[:12]}"
        for name, task in LLM_TASKS.items()
    }


async def main(args: argparse.Namespace) -> int:
    settings = get_settings()
    guard = BudgetGuard(args.budget)
    cache_dir = None if args.no_cache else CACHE_DIR
    backend = build_backend(get_backend(), guard, cache_dir)

    dataset = load_dataset(args.dataset, args.split)
    with llm.use_backend(backend):
        result = await SUITES[args.dataset](dataset, settings.llm_concurrency)

    cache_note = (
        "off"
        if isinstance(backend, BudgetedBackend)
        else (f"{backend.hits} hits, {backend.misses} misses")
    )
    extra: dict[str, Any] = {
        "dataset": f"{args.dataset} / {args.split}",
        "model": resolve_model(result.task, settings),
        "version_hash": version_hash(result.task, settings)[:12],
        "cache": cache_note,
        "cost": f"${guard.spent_usd:.4f} of ${guard.limit_usd:.2f}",
        "commit": code_version(),
    }
    print("\n".join(f"{key}: {value}" for key, value in extra.items()))
    print(result.report)
    # What a comparison of runs needs to explain a change; too long for the printed header.
    extra |= {"items_scored": len(result.items), "versions": task_versions(settings)}

    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = clock.now().strftime("%Y%m%d-%H%M%S")
    path = RESULTS_DIR / f"{args.dataset}-{args.split}-{stamp}.json"
    path.write_text(json.dumps({**extra, **result.payload}, indent=2))
    print(f"\nsaved: {path.relative_to(REPO_ROOT)}")
    if result.readable:
        document = path.with_suffix(".md")
        document.write_text(result.readable)
        print(f"to read: {document.relative_to(REPO_ROOT)}")
    # Only now: with tracing on during the run, every model call would be a trace of its own.
    if setup_observability(settings, OPIK_PROJECT):
        try:
            published = publish(
                opik.get_global_client(),
                dataset=f"{args.dataset}-{args.split}",
                experiment=path.stem,
                config=extra | {"passed": result.passed},
                items=result.items,
            )
            if published:
                print(f"opik: experiment {path.stem} in {OPIK_PROJECT}")
        except Exception as error:  # the run is paid for and saved; Opik is only its view
            print(f"opik: not published ({type(error).__name__})")
    return 0 if result.passed else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=sorted(SUITES), required=True)
    parser.add_argument("--split", choices=["dev", "test"], required=True)
    parser.add_argument("--budget", type=float, default=0.50, help="USD; the run stops at it")
    parser.add_argument("--no-cache", action="store_true", help="ignore the eval cache")
    sys.exit(asyncio.run(main(parser.parse_args())))
