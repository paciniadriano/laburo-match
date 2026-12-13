"""Matching metrics: levels computed by the product against hand labels, over several runs.

Ported from spike 1.7's `evaluate.py`; the measurement rule is the spike's, fixed before its
first run: thresholds count the requirements without a rule conflict (a label the rules cannot
give even from the labelled links, such as a qualifier they do not read); conflicts are shown
apart. A label may accept a second level (`also_ok`) when the labeller doubted.

The gate is 0 false `met`: the product must never tell a user they meet what they do not.
"""

from dataclasses import dataclass, field
from statistics import fmean
from typing import Any

from evals.result import ItemScore

LINKED_TYPES = frozenset({"skill", "experience", "credential"})
ACCURACY_TARGET = 0.80
STABILITY_TARGET = 0.90


@dataclass(frozen=True)
class Outcome:
    """One requirement in one run."""

    level: str | None  # None for requirements that are never scored (soft, condition)
    combinator: str = ""  # the split; "" for types code resolves alone
    atoms: frozenset[str] = frozenset()  # atom keys
    direct: frozenset[str] = frozenset()  # evidence labels linked `direct` to any of its atoms
    related: frozenset[str] = frozenset()
    shown: str = ""  # atoms and their links, for the report


@dataclass
class MatchingScores:
    measured: list[str]
    conflicts: list[str]
    doubtful: list[str]
    linked: list[str]  # measured requirements whose level comes from the LLM's links
    false_met: list[list[str]] = field(default_factory=list)  # per run
    correct: list[int] = field(default_factory=list)  # per run
    exact_links: list[int] = field(default_factory=list)  # per run, over `linked`
    same_level: int = 0  # linked requirements with one level across every run
    same_split: int = 0  # linked requirements split identically in every run
    unstable: list[str] = field(default_factory=list)
    # `related` links are the arguments a draft makes for a gap, so finding them is measured
    # apart from levels (they never change one): labelled links found, and links found that no
    # label names (shown, not judged: labels name only the clear cases).
    related_expected: int = 0
    related_found: list[int] = field(default_factory=list)  # per run
    related_extra: list[int] = field(default_factory=list)  # per run

    @property
    def passed(self) -> bool:
        return all(not keys for keys in self.false_met)

    @property
    def worst_accuracy(self) -> float:
        return min(self.correct) / len(self.measured) if self.measured else 0.0

    @property
    def worst_related_recall(self) -> float:
        if not self.related_expected:
            return 0.0
        return min(self.related_found) / self.related_expected


def acceptable(label: dict[str, Any], level: str | None) -> bool:
    return level == label["level"] or level in label.get("also_ok", [])


def score(
    items: list[dict[str, Any]], runs: list[dict[str, Outcome]], conflicts: list[str]
) -> MatchingScores:
    scored = [item for item in items if item["label"]["level"] is not None]
    measured = [item for item in scored if item["key"] not in conflicts]
    linked = [item for item in measured if item["type"] in LINKED_TYPES]
    scores = MatchingScores(
        measured=[item["key"] for item in measured],
        conflicts=[item["key"] for item in scored if item["key"] in conflicts],
        doubtful=[item["key"] for item in measured if item["label"].get("doubt")],
        linked=[item["key"] for item in linked],
    )
    for run in runs:
        scores.false_met.append(
            [
                item["key"]
                for item in measured
                if run[item["key"]].level == "met" and not acceptable(item["label"], "met")
            ]
        )
        scores.correct.append(
            sum(acceptable(item["label"], run[item["key"]].level) for item in measured)
        )
        scores.exact_links.append(sum(_links_as_labelled(item, run) for item in linked))
        expected = [
            (frozenset(item["label"].get("related", [])), run[item["key"]]) for item in linked
        ]
        scores.related_found.append(sum(len(want & got.related) for want, got in expected))
        scores.related_extra.append(sum(len(got.related - want) for want, got in expected))
    scores.related_expected = sum(len(item["label"].get("related", [])) for item in linked)
    for item in linked:
        outcomes = [run[item["key"]] for run in runs]
        same_level = len({o.level for o in outcomes}) == 1
        same_split = len({(o.combinator, o.atoms) for o in outcomes}) == 1
        scores.same_level += same_level
        scores.same_split += same_split
        if not same_level:
            scores.unstable.append(item["key"])
    return scores


def item_scores(
    items: list[dict[str, Any]], runs: list[dict[str, Outcome]], conflicts: list[str]
) -> list[ItemScore]:
    """Each measured requirement for Opik, its scores the share of runs: the item is the labelled
    requirement and the runs are repetitions of it, so two evals compare item by item."""
    scored = []
    for item in items:
        if item["label"]["level"] is None or item["key"] in conflicts:
            continue
        levels = [run[item["key"]].level for run in runs]
        scores = {
            "correct": fmean(acceptable(item["label"], level) for level in levels),
            "false_met": fmean(
                level == "met" and not acceptable(item["label"], "met") for level in levels
            ),
        }
        if item["type"] in LINKED_TYPES:  # only the model's links can vary between runs
            scores["stable"] = float(len(set(levels)) == 1)
        scored.append(ItemScore(item["key"], scores))
    return scored


def format_report(
    scores: MatchingScores, items: list[dict[str, Any]], runs: list[dict[str, Outcome]]
) -> str:
    measured, linked = len(scores.measured), len(scores.linked)
    lines = [
        f"runs: {len(runs)}  measured: {measured} (linked by the LLM: {linked})  "
        f"rule conflicts: {scores.conflicts}  doubtful labels: {len(scores.doubtful)}",
        "",
    ]
    for number, (false_met, correct, exact, found, extra) in enumerate(
        zip(
            scores.false_met,
            scores.correct,
            scores.exact_links,
            scores.related_found,
            scores.related_extra,
            strict=True,
        ),
        1,
    ):
        lines.append(
            f"run {number}: false met {len(false_met)} {false_met} | "
            f"accuracy {_pct(correct, measured)} | links as labelled {_pct(exact, linked)} | "
            f"related recall {_pct(found, scores.related_expected)} (+{extra} unlabelled)"
        )
    lines += [
        "",
        f"identical level across runs: {_pct(scores.same_level, linked)}  "
        f"identical split: {_pct(scores.same_split, linked)}",
        "",
        f"0 false met (gate):            {'PASS' if scores.passed else 'FAIL'}",
        f"accuracy >= {ACCURACY_TARGET:.0%} (worst run):  "
        f"{'yes' if scores.worst_accuracy >= ACCURACY_TARGET else 'NO'} "
        f"({scores.worst_accuracy:.0%})",
        f"identical level >= {STABILITY_TARGET:.0%}:     "
        f"{'yes' if linked and scores.same_level / linked >= STABILITY_TARGET else 'NO'}",
        f"related recall (worst run):     {scores.worst_related_recall:.0%}",
    ]
    disagreements = _disagreements(items, runs)
    if disagreements:
        lines += ["", "requirements where a run differs from the label:", *disagreements]
    related = _related_differences(items, runs, scores.linked)
    if related:
        lines += [
            "",
            "related links that differ from the label (wanted / found per run):",
            *related,
        ]
    return "\n".join(lines)


def _related_differences(
    items: list[dict[str, Any]], runs: list[dict[str, Outcome]], linked: list[str]
) -> list[str]:
    """Every linked requirement whose `related` links differ from its label in some run, with
    the split's atoms, so a missed argument and an unlabelled one can both be read."""
    lines: list[str] = []
    for item in items:
        if item["key"] not in linked:
            continue
        want = frozenset(item["label"].get("related", []))
        outcomes = [run[item["key"]] for run in runs]
        if all(o.related == want for o in outcomes):
            continue
        lines.append(f"- {item['key']}: {item['text'][:80]}")
        lines.append(f"    wanted related={sorted(want)}")
        for number, outcome in enumerate(outcomes, 1):
            lines.append(f"    run {number}: related={sorted(outcome.related)}  {outcome.shown}")
    return lines


def _links_as_labelled(item: dict[str, Any], run: dict[str, Outcome]) -> bool:
    outcome = run[item["key"]]
    label = item["label"]
    return outcome.direct == frozenset(label.get("direct", [])) and outcome.related == frozenset(
        label.get("related", [])
    )


def _disagreements(items: list[dict[str, Any]], runs: list[dict[str, Outcome]]) -> list[str]:
    lines: list[str] = []
    for item in items:
        label = item["label"]
        if label["level"] is None:
            continue
        outcomes = [run[item["key"]] for run in runs]
        if all(acceptable(label, o.level) for o in outcomes):
            continue
        tag = " [doubtful label]" if label.get("doubt") else ""
        lines.append(f"- {item['key']}{tag}: {item['text'][:80]}")
        lines.append(
            f"    label {label['level']} direct={label.get('direct', [])} "
            f"related={label.get('related', [])}"
        )
        for number, outcome in enumerate(outcomes, 1):
            lines.append(f"    run {number}: {outcome.level} {outcome.shown}".rstrip())
    return lines


def _pct(part: int, whole: int) -> str:
    return f"{part}/{whole} = {part / whole:.0%}" if whole else "n/a"
