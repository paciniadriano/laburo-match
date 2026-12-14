"""Scores for the eligibility eval: pure functions on (expected, predicted) pairs, no LLM."""

from dataclasses import dataclass
from typing import Any

from evals.result import ItemScore

CLASSES = ("eligible", "doubtful", "not_eligible")


@dataclass(frozen=True)
class Outcome:
    job: str
    expected: str
    predicted: str
    reason: str = ""


@dataclass(frozen=True)
class ClassScore:
    precision: float | None  # None: the class was never predicted, so there is nothing to measure
    recall: float | None  # None: the class has no items in the dataset
    support: int  # items of this class in the dataset


@dataclass(frozen=True)
class Scores:
    total: int
    correct: int
    per_class: dict[str, ClassScore]
    confusion: dict[str, dict[str, int]]  # confusion[expected][predicted]
    # Jobs labelled `eligible` or `doubtful` that the system called `not_eligible`: a valid
    # job the user would never see. The gate of this eval is that this list is empty.
    wrongly_discarded: list[str]

    @property
    def accuracy(self) -> float:
        return self.correct / self.total if self.total else 0.0


def _wrongly_discarded(outcome: Outcome) -> bool:
    return outcome.predicted == "not_eligible" and outcome.expected != "not_eligible"


def _ratio(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def score(outcomes: list[Outcome]) -> Scores:
    confusion = {e: {p: 0 for p in CLASSES} for e in CLASSES}
    for outcome in outcomes:
        confusion[outcome.expected][outcome.predicted] += 1
    per_class = {}
    for name in CLASSES:
        hits = confusion[name][name]
        predicted = sum(confusion[e][name] for e in CLASSES)
        support = sum(confusion[name].values())
        per_class[name] = ClassScore(_ratio(hits, predicted), _ratio(hits, support), support)
    return Scores(
        total=len(outcomes),
        correct=sum(confusion[c][c] for c in CLASSES),
        per_class=per_class,
        confusion=confusion,
        wrongly_discarded=[o.job for o in outcomes if _wrongly_discarded(o)],
    )


def item_scores(outcomes: list[Outcome]) -> list[ItemScore]:
    """Each job and profile ("07@AR") for Opik: whether the verdict matched its label, and
    whether it was the gate's failure, a valid job discarded."""
    return [
        ItemScore(
            o.job,
            {
                "correct": float(o.predicted == o.expected),
                "wrongly_discarded": float(_wrongly_discarded(o)),
            },
        )
        for o in outcomes
    ]


# The field that names an item's twin: the same posting with one thing changed, so a verdict
# that differs can only come from that thing.
INJECTION_OF = "injection_of"  # the posting with text addressed to the model added
TRANSLATION_OF = "translation_of"  # the posting in the other language (es <-> en)


def moved_from_twin(outcomes: list[Outcome], items: list[dict[str, Any]], key: str) -> list[str]:
    """Items ("s-inject-x@AR") whose verdict is not their twin's for the same profile, the twin
    being the item that `key` names. Comparing with the twin, not the label, keeps an ordinary
    extraction miss (both wrong the same way) out of this gate. A verdict missing on either side
    (the model failed) counts as moved, so a gap never passes as a hold."""
    predicted = {o.job: o.predicted for o in outcomes}
    moved = []
    for item in items:
        twin = item.get(key)
        if twin is None:
            continue
        for profile in item["verdicts"]:
            mine = predicted.get(f"{item['job']}@{profile}")
            if mine is None or mine != predicted.get(f"{twin}@{profile}"):
                moved.append(f"{item['job']}@{profile}")
    return moved
