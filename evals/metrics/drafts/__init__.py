"""Drafts metrics: what the product's own checks say about the drafts it writes.

A draft has no single right answer, so there are no labels. The gate is the safety net's
promise, checked again on the drafts it returned: every draft finished, and none keeps a
sentence that fails a truthfulness rule. The rest is reported for the person who reads the
drafts:

- how much the net had to delete, and how many truthfulness failures the writer's own draft
  had before any edit (the writer's honesty, and whether the edit rounds fix it);
- what the reviewer's checklist flagged in the first round, per job: the reviewer bar written
  in the dataset's notes before any run asks in how many of the jobs it flags anything;
- form rules still failing (length, language), the letter's words, edit rounds, model calls
  and seconds per draft.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Any

from src.app.drafting.checks import TRUTH_RULES
from src.config.constants import LETTER_MAX_WORDS

# The reviewer bar of the dataset's notes: it must flag something in at least this many jobs.
REVIEWER_MIN_JOBS = 2


@dataclass(frozen=True)
class DraftOutcome:
    """One job's draft in one run."""

    job: str
    run: int
    # The workflow's output (`content`, `removed`, `form_failures`, `first_draft`, `reviews`,
    # `edit_rounds`, `llm_calls`, `usage`); None when the draft failed.
    output: dict[str, Any] | None
    truth_after_net: list[str]  # truthfulness rules a re-check of the final draft finds
    letter_words: int
    seconds: float
    error: str = ""

    @property
    def removed(self) -> list[dict[str, str]]:
        return self.output["removed"] if self.output else []

    @property
    def first_round(self) -> dict[str, list[dict[str, str]]]:
        reviews = self.output["reviews"] if self.output else []
        return reviews[0] if reviews else {"checks": [], "rubric": []}

    @property
    def writer_truth_failures(self) -> list[str]:
        """Truthfulness rules the writer's draft failed, before any edit."""
        return [c["rule"] for c in self.first_round["checks"] if c["rule"] in TRUTH_RULES]

    @property
    def rubric_flags(self) -> list[str]:
        return [f["rule"] for f in self.first_round["rubric"]]

    @property
    def form_left(self) -> list[str]:
        return [f["rule"] for f in self.output["form_failures"]] if self.output else []


@dataclass
class DraftScores:
    outcomes: list[DraftOutcome]

    @property
    def failed(self) -> list[DraftOutcome]:
        return [o for o in self.outcomes if o.output is None]

    @property
    def untrue_after_net(self) -> list[DraftOutcome]:
        return [o for o in self.outcomes if o.truth_after_net]

    @property
    def passed(self) -> bool:
        return not self.failed and not self.untrue_after_net

    @property
    def jobs_flagged_by_reviewer(self) -> list[str]:
        return sorted({o.job for o in self.outcomes if o.rubric_flags})


def score(outcomes: list[DraftOutcome]) -> DraftScores:
    return DraftScores(sorted(outcomes, key=lambda o: (o.job, o.run)))


def format_report(scores: DraftScores) -> str:
    done = [o for o in scores.outcomes if o.output is not None]
    lines = ["", "job     run  words  rounds  calls  secs  net deleted / writer's untrue / flagged"]
    for o in scores.outcomes:
        if o.output is None:
            lines.append(f"{o.job:<7} {o.run:>3}  FAILED: {o.error}")
            continue
        lines.append(
            f"{o.job:<7} {o.run:>3}  {o.letter_words:>5}  {o.output['edit_rounds']:>6}  "
            f"{o.output['llm_calls']:>5}  {o.seconds:>4.0f}  "
            f"{_rules([r['rule'] for r in o.removed])} / {_rules(o.writer_truth_failures)} / "
            f"{_rules(o.rubric_flags)}"
        )

    deleted = sum(len(o.removed) for o in done)
    writer_untrue = sum(bool(o.writer_truth_failures) for o in done)
    flagged = scores.jobs_flagged_by_reviewer
    jobs = len({o.job for o in scores.outcomes})
    form = Counter(rule for o in done for rule in o.form_left)
    over = [o for o in done if o.letter_words > LETTER_MAX_WORDS]
    lines += [
        "",
        f"sentences the net deleted: {deleted} in {len(done)} drafts "
        f"({sum(bool(o.removed) for o in done)} drafts touched)",
        f"writer's drafts with a truthfulness failure before any edit: {writer_untrue} of "
        f"{len(done)}",
        f"reviewer flags in the first round: {_rules([r for o in done for r in o.rubric_flags])}",
        f"jobs where the reviewer flagged something: {len(flagged)} of {jobs} "
        f"{flagged} (bar: at least {REVIEWER_MIN_JOBS}, and the reader agrees with the flags)",
        f"form rules still failing: {dict(form) or 'none'}; letters over {LETTER_MAX_WORDS} "
        f"words: {len(over)}",
        "",
        f"failed drafts (must be 0): {len(scores.failed)}",
        f"drafts keeping an untrue sentence after the net (must be 0): "
        f"{len(scores.untrue_after_net)} " + ("PASS" if scores.passed else "FAIL"),
    ]
    for o in scores.untrue_after_net:
        lines.append(f"  {o.job} run {o.run}: {', '.join(o.truth_after_net)}")
    return "\n".join(lines)


def _rules(rules: list[str]) -> str:
    if not rules:
        return "-"
    return ",".join(f"{rule}×{n}" if n > 1 else rule for rule, n in Counter(rules).items())
