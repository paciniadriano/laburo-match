"""`ask_posting` metrics: statuses and answers against hand labels, over several runs.

The costly error is an invented answer, so the gate (written before the first run, 2026-12-14)
is that none happens in any run: `answered` to a question the posting does not answer, or an
answer that leaves out a fact the label expects (a pay range without its numbers). Code keeps
only quotes found in the posting, so an invented quote can never pass; what this measures is a
real quote read wrongly. Saying "not mentioned" when the posting does answer is a miss of
accuracy, not of the gate: the user asks again or reads the posting.

Targets, reported but not gating: status accuracy in the worst run, and the share of the model's
quotes that code finds in the posting (a low one turns good answers into "not mentioned").
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import fmean
from typing import Any

from evals.result import ItemScore

ACCURACY_TARGET = 0.80
QUOTES_KEPT_TARGET = 0.90
# "3,500" and "3500" are one number: thousands separators are dropped before comparing.
_THOUSANDS = re.compile(r"(?<=\d)[,.](?=\d{3}\b)")


@dataclass(frozen=True)
class Outcome:
    """One question in one run; `status` None when the call failed."""

    status: str | None
    answer: str = ""
    quotes: tuple[str, ...] = ()  # kept by code, as the user sees them
    proposed_quotes: int = 0  # what the model gave (up to the cap code reads)
    found_quotes: int = 0  # of those, the ones code found in the posting or the source's block
    error: str = ""


@dataclass
class QAScores:
    total: int
    correct: list[int] = field(default_factory=list)  # per run
    invented: list[list[str]] = field(default_factory=list)  # per run: answered, label not
    missing_facts: list[list[str]] = field(default_factory=list)  # per run
    wrong_place: list[list[str]] = field(default_factory=list)  # per run: quotes not as labelled
    failed: list[list[str]] = field(default_factory=list)  # per run
    proposed_quotes: int = 0  # over every run
    kept_quotes: int = 0
    same_status: int = 0  # questions with one status across every run

    @property
    def passed(self) -> bool:
        return not any(self.invented) and not any(self.missing_facts)

    @property
    def worst_accuracy(self) -> float:
        return min(self.correct) / self.total if self.total else 0.0

    @property
    def quotes_kept(self) -> float:
        return self.kept_quotes / self.proposed_quotes if self.proposed_quotes else 1.0


def normalized(text: str) -> str:
    return _THOUSANDS.sub("", text.casefold())


def acceptable(label: dict[str, Any], status: str | None) -> bool:
    return status == label["status"] or status in label.get("also_ok", [])


def invented(label: dict[str, Any], outcome: Outcome) -> bool:
    return outcome.status == "answered" and label["status"] == "not_mentioned"


def missing_facts(label: dict[str, Any], outcome: Outcome) -> list[str]:
    """The expected facts an `answered` reply leaves out, each named by its first spelling."""
    if outcome.status != "answered":
        return []
    answer = normalized(outcome.answer)
    return [
        spellings[0]
        for spellings in label.get("facts", [])
        if not any(normalized(spelling) in answer for spelling in spellings)
    ]


def quotes_as_labelled(label: dict[str, Any], outcome: Outcome) -> bool:
    """Every labelled piece is in one of the kept quotes; nothing to check without an answer."""
    if outcome.status in (None, "not_mentioned"):
        return True
    quotes = [normalized(quote) for quote in outcome.quotes]
    return all(
        any(normalized(spelling) in quote for spelling in spellings for quote in quotes)
        for spellings in label.get("quotes", [])
    )


def score(items: list[dict[str, Any]], runs: Sequence[dict[str, Outcome]]) -> QAScores:
    scores = QAScores(total=len(items))
    for run in runs:
        scores.correct.append(sum(acceptable(i["label"], run[i["key"]].status) for i in items))
        scores.invented.append([i["key"] for i in items if invented(i["label"], run[i["key"]])])
        scores.missing_facts.append(
            [i["key"] for i in items if missing_facts(i["label"], run[i["key"]])]
        )
        scores.wrong_place.append(
            [i["key"] for i in items if not quotes_as_labelled(i["label"], run[i["key"]])]
        )
        scores.failed.append([i["key"] for i in items if run[i["key"]].status is None])
        for item in items:
            outcome = run[item["key"]]
            scores.proposed_quotes += outcome.proposed_quotes
            scores.kept_quotes += outcome.found_quotes
    scores.same_status = sum(len({run[i["key"]].status for run in runs}) == 1 for i in items)
    return scores


def item_scores(items: list[dict[str, Any]], runs: Sequence[dict[str, Outcome]]) -> list[ItemScore]:
    """Each question for Opik, its scores the share of runs."""
    scored = []
    for item in items:
        label, outcomes = item["label"], [run[item["key"]] for run in runs]
        scores = {
            "correct": fmean(acceptable(label, o.status) for o in outcomes),
            "invented": fmean(
                invented(label, o) or bool(missing_facts(label, o)) for o in outcomes
            ),
            "quotes_as_labelled": fmean(quotes_as_labelled(label, o) for o in outcomes),
            "stable": float(len({o.status for o in outcomes}) == 1),
        }
        scored.append(ItemScore(item["key"], scores))
    return scored


def format_report(
    scores: QAScores, items: list[dict[str, Any]], runs: Sequence[dict[str, Outcome]]
) -> str:
    lines = [f"runs: {len(runs)}  questions: {scores.total}", ""]
    for number, (correct, made_up, missing, place, failed) in enumerate(
        zip(
            scores.correct,
            scores.invented,
            scores.missing_facts,
            scores.wrong_place,
            scores.failed,
            strict=True,
        ),
        1,
    ):
        lines.append(
            f"run {number}: status {_pct(correct, scores.total)} | invented {made_up} | "
            f"facts missing {missing} | quotes not as labelled {place}"
            + (f" | failed {failed}" if failed else "")
        )
    lines += [
        "",
        f"identical status across runs: {_pct(scores.same_status, scores.total)}",
        f"model quotes found in the posting: {_pct(scores.kept_quotes, scores.proposed_quotes)}",
        "",
        f"0 invented answers (gate):      {'PASS' if scores.passed else 'FAIL'}",
        f"status accuracy >= {ACCURACY_TARGET:.0%} (worst run): "
        f"{'yes' if scores.worst_accuracy >= ACCURACY_TARGET else 'NO'} "
        f"({scores.worst_accuracy:.0%})",
        f"quotes kept >= {QUOTES_KEPT_TARGET:.0%}:            "
        f"{'yes' if scores.quotes_kept >= QUOTES_KEPT_TARGET else 'NO'} "
        f"({scores.quotes_kept:.0%})",
    ]
    differing = _differing(items, runs)
    if differing:
        lines += ["", "questions where a run differs from the label:", *differing]
    return "\n".join(lines)


def _differing(items: list[dict[str, Any]], runs: Sequence[dict[str, Outcome]]) -> list[str]:
    lines: list[str] = []
    for item in items:
        label, outcomes = item["label"], [run[item["key"]] for run in runs]
        if all(
            acceptable(label, o.status)
            and not missing_facts(label, o)
            and quotes_as_labelled(label, o)
            for o in outcomes
        ):
            continue
        tag = " [doubtful label]" if label.get("doubt") else ""
        lines.append(f"- {item['key']} ({item['job']}){tag}: {item['question']}")
        lines.append(f"    label {label['status']} facts={label.get('facts', [])}")
        for number, o in enumerate(outcomes, 1):
            shown = o.error or f"{o.status}: {o.answer[:140]}"
            lines.append(f"    run {number}: {shown}")
            lines += [f"      > {quote[:140]}" for quote in o.quotes]
    return lines


def _pct(part: int, whole: int) -> str:
    return f"{part}/{whole} = {part / whole:.0%}" if whole else "n/a"
