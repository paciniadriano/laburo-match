"""Drafts metrics: what the product's own checks say about the drafts it writes.

A draft has no single right answer, so there are no labels. The gate is the safety net's
promise, checked again on the drafts it returned: every draft finished, and none keeps a
sentence that fails a truthfulness rule. The rest is reported for the person who reads the
drafts:

- how much the net had to delete, and how many truthfulness failures the writer's own draft
  had before any edit;
- what the editor received (the failures of the drafts sent to it), what it fixed (the drop in
  failures of the edits that were kept) and the seconds it added;
- form rules still failing (length, language), the letter's words, model calls and seconds;
- form and voice, with and without the style examples, against bars written before the first
  run with them (2026-12-09): letters whose proofs take two or more paragraphs, letters that
  tell a phrase twice, and, with examples, letters that sign off with the example's words.
"""

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import pairwise
from statistics import fmean
from typing import Any

from evals.result import ItemScore
from src.app.drafting.checks import TRUTH_RULES
from src.config.constants import LETTER_MAX_WORDS
from src.core.text import fold

# Bars written on 2026-12-09, before the first run with the three-layer guidelines: shares of
# the drafts in each group. Read with the drafts, never a gate: style has no yes/no answer.
PROOF_PARAGRAPHS_BAR = 0.8  # the proofs take 2+ paragraphs (was 0 of 15 without examples)
SIGN_OFF_BAR = 0.8  # with examples: the example's sign-off (was 1 of 15)
REPEATS_BAR = 0.2  # at most this share tells a 4-word phrase twice (was 16 of 30)


@dataclass(frozen=True)
class DraftOutcome:
    """One job's draft in one run."""

    job: str
    run: int
    # The workflow's output (`content`, `removed`, `form_failures`, `first_draft`, `checked`,
    # `edit_rounds`, `llm_calls`, `usage`, `step_seconds`); None when the draft failed.
    output: dict[str, Any] | None
    truth_after_net: list[str]  # truthfulness rules a re-check of the final draft finds
    letter_words: int
    seconds: float
    error: str = ""
    styled: bool = False  # written with the style examples
    example_sign_off: str = ""  # the sign-off of the example in the posting's language

    @property
    def content(self) -> dict[str, Any]:
        return self.output["content"] if self.output else {}

    @property
    def proof_paragraphs(self) -> int:
        """Paragraphs of the body that cite evidence: where the proofs and the gap are."""
        return sum(
            any(s["evidence_ids"] for s in p["sentences"]) for p in self.content.get("letter", [])
        )

    @property
    def repeats(self) -> bool:
        """Whether two sentences of the body share a run of 4 words: something told twice."""
        runs = [_runs(s["text"]) for p in self.content.get("letter", []) for s in p["sentences"]]
        return any(a & b for i, a in enumerate(runs) for b in runs[i + 1 :])

    @property
    def took_sign_off(self) -> bool:
        return bool(self.example_sign_off) and _plain(self.content.get("sign_off", "")) == _plain(
            self.example_sign_off
        )

    @property
    def removed(self) -> list[dict[str, str]]:
        return self.output["removed"] if self.output else []

    @property
    def checked(self) -> list[list[dict[str, str]]]:
        """The rules each checked version failed: the writer's draft, then each edit's."""
        return self.output["checked"] if self.output else []

    @property
    def writer_truth_failures(self) -> list[str]:
        """Truthfulness rules the writer's draft failed, before any edit."""
        first = self.checked[0] if self.checked else []
        return [c["rule"] for c in first if c["rule"] in TRUTH_RULES]

    @property
    def editor_received(self) -> int:
        """Failures of the drafts sent to the editor, one count per edit."""
        return sum(len(version) for version in self.checked[:-1])

    @property
    def editor_fixed(self) -> int:
        """How much the kept edits lowered the count; a dropped edit fixed nothing."""
        counts = [len(version) for version in self.checked]
        return sum(max(0, before - after) for before, after in pairwise(counts))

    @property
    def editor_seconds(self) -> float:
        return sum(self.output["step_seconds"][1:]) if self.output else 0.0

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


def score(outcomes: list[DraftOutcome]) -> DraftScores:
    return DraftScores(sorted(outcomes, key=lambda o: (o.job, o.run)))


def item_scores(outcomes: list[DraftOutcome]) -> list[ItemScore]:
    """Each posting for Opik (written with the style examples, an item of its own: `p03+s`),
    averaged over its runs that finished: runs are repetitions of one case, and a failed run
    has no draft to score (the gate already fails on it)."""
    finished: defaultdict[str, list[DraftOutcome]] = defaultdict(list)
    for outcome in outcomes:
        if outcome.output is not None:
            finished[outcome.job].append(outcome)
    return [
        ItemScore(
            job,
            {
                "truthful": fmean(not o.truth_after_net for o in done),
                "writer_truthful": fmean(not o.writer_truth_failures for o in done),
                "form_left": fmean(len(o.form_left) for o in done),
                "removed": fmean(len(o.removed) for o in done),
            },
        )
        for job, done in sorted(finished.items())
    ]


def format_report(scores: DraftScores) -> str:
    done = [o for o in scores.outcomes if o.output is not None]
    lines = [
        "",
        "job     run  words  edits  calls  secs  net deleted / writer's untrue / form left",
    ]
    for o in scores.outcomes:
        if o.output is None:
            lines.append(f"{o.job:<7} {o.run:>3}  FAILED: {o.error}")
            continue
        lines.append(
            f"{o.job:<7} {o.run:>3}  {o.letter_words:>5}  {o.output['edit_rounds']:>5}  "
            f"{o.output['llm_calls']:>5}  {o.seconds:>4.0f}  "
            f"{_rules([r['rule'] for r in o.removed])} / {_rules(o.writer_truth_failures)} / "
            f"{_rules(o.form_left)}"
        )

    deleted = sum(len(o.removed) for o in done)
    writer_untrue = sum(bool(o.writer_truth_failures) for o in done)
    edited = [o for o in done if o.output and o.output["edit_rounds"]]
    form = Counter(rule for o in done for rule in o.form_left)
    over = [o for o in done if o.letter_words > LETTER_MAX_WORDS]
    calls = Counter(o.output["llm_calls"] for o in done if o.output)
    lines += [
        "",
        f"sentences the net deleted: {deleted} in {len(done)} drafts "
        f"({sum(bool(o.removed) for o in done)} drafts touched)",
        f"writer's drafts with a truthfulness failure before any edit: {writer_untrue} of "
        f"{len(done)}",
        f"editor: ran on {len(edited)} drafts, received {sum(o.editor_received for o in done)} "
        f"failures, fixed {sum(o.editor_fixed for o in done)}, added "
        f"{sum(o.editor_seconds for o in done):.0f} s",
        f"model calls per draft: {dict(sorted(calls.items()))}",
        f"form rules still failing: {dict(form) or 'none'}; letters over {LETTER_MAX_WORDS} "
        f"words: {len(over)}",
        "",
        f"failed drafts (must be 0): {len(scores.failed)}",
        f"drafts keeping an untrue sentence after the net (must be 0): "
        f"{len(scores.untrue_after_net)} " + ("PASS" if scores.passed else "FAIL"),
    ]
    for o in scores.untrue_after_net:
        lines.append(f"  {o.job} run {o.run}: {', '.join(o.truth_after_net)}")
    return "\n".join(lines + _style_lines(done))


def _style_lines(done: list[DraftOutcome]) -> list[str]:
    """Form and voice per group, each against its bar (read, never a gate)."""
    lines = ["", "style (bars written before the run; read with the drafts):"]
    for name, group in (
        ("without examples", [o for o in done if not o.styled]),
        ("with examples", [o for o in done if o.styled]),
    ):
        if not group:
            continue
        lines.append(
            f"  {name}: "
            + _against(
                "proofs in 2+ paragraphs",
                sum(o.proof_paragraphs >= 2 for o in group),
                group,
                PROOF_PARAGRAPHS_BAR,
            )
        )
        if name == "with examples":
            lines.append(
                "  with examples: "
                + _against(
                    "the example's sign-off",
                    sum(o.took_sign_off for o in group),
                    group,
                    SIGN_OFF_BAR,
                )
            )
    repeated = sum(o.repeats for o in done)
    most = math.floor(REPEATS_BAR * len(done))
    verdict = "meets" if repeated <= most else "misses"
    lines.append(f"  all: a phrase told twice {repeated} of {len(done)} ({verdict} at most {most})")
    return lines


def _against(what: str, count: int, group: list[DraftOutcome], bar: float) -> str:
    least = math.ceil(bar * len(group))
    verdict = "meets" if count >= least else "misses"
    return f"{what} {count} of {len(group)} ({verdict} at least {least})"


def _runs(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", fold(text))
    return {tuple(words[i : i + 4]) for i in range(len(words) - 3)}


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", fold(text)))


def _rules(rules: list[str]) -> str:
    if not rules:
        return "-"
    return ",".join(f"{rule}×{n}" if n > 1 else rule for rule, n in Counter(rules).items())
