"""Reveal the letter experiment's picks and apply the rule the phase 7 spec set before the run.

    uv run python -m evals.letter_picks evals/results/letters-dev-<stamp>.md

The Markdown is the blind document `evals/suites/letters.py` wrote, with the user's `Pick:`
filled in for each posting (a letter's number, or `none`); the key is in the results file of
the same name. The rule: the cheapest variant picked in at least half of the postings wins,
provided it adds no truthfulness failure to the base variant and costs under 10 s more per
letter. When the user would send none of the letters in at least 2 of 3 postings, the next
step is plan B (an LLM critic for thread, flow and voice in the edit loop), whatever won.
The `Why:` lines are printed with the picks: they are the first labels for that critic.
"""

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BASE = "A"
MAX_EXTRA_SECONDS = 10.0
_HEADING = re.compile(r"^## (\S+?):", re.MULTILINE)
_PICK = re.compile(r"^Pick:[ \t]*(\S*)", re.MULTILINE)
_WHY = re.compile(r"^Why:[ \t]*(.*)$", re.MULTILINE)


class PicksError(ValueError):
    """The document's picks cannot be read: say which, so the user fixes the file."""


def read_picks(document: str, key: dict[str, list[str]]) -> dict[str, str]:
    """Each posting's picked variant, or "" for `none`."""
    postings = _HEADING.findall(document)
    picks = _PICK.findall(document)
    if len(postings) != len(picks):
        raise PicksError(f"{len(postings)} postings but {len(picks)} `Pick:` lines")
    chosen: dict[str, str] = {}
    for posting, pick in zip(postings, picks, strict=True):
        if pick.lower() == "none":
            chosen[posting] = ""
        elif pick.isdigit() and 1 <= int(pick) <= len(key[posting]):
            chosen[posting] = key[posting][int(pick) - 1]
        else:
            raise PicksError(f"{posting}: write a letter's number or `none`, not {pick!r}")
    return chosen


@dataclass(frozen=True)
class VariantSummary:
    name: str
    picked: int
    cost_usd: float
    seconds: float  # mean per letter
    truth_failures: int


def summarize(letters: list[dict[str, Any]], picks: dict[str, str]) -> list[VariantSummary]:
    """One line per variant, cheapest first."""
    names = sorted({letter["variant"] for letter in letters})
    summaries = []
    for name in names:
        own = [letter for letter in letters if letter["variant"] == name]
        summaries.append(
            VariantSummary(
                name=name,
                picked=sum(1 for pick in picks.values() if pick == name),
                cost_usd=sum(letter["cost_usd"] for letter in own),
                seconds=sum(letter["seconds"] for letter in own) / len(own),
                truth_failures=sum(letter["truth_failures"] for letter in own),
            )
        )
    return sorted(summaries, key=lambda summary: summary.cost_usd)


def winner(summaries: list[VariantSummary], postings: int) -> str:
    """The cheapest variant that meets the rule, or "" when none does."""
    base = next(summary for summary in summaries if summary.name == BASE)
    for summary in summaries:  # cheapest first
        if (
            summary.picked * 2 >= postings
            and summary.truth_failures <= base.truth_failures
            and summary.seconds - base.seconds < MAX_EXTRA_SECONDS
        ):
            return summary.name
    return ""


def needs_plan_b(picks: dict[str, str]) -> bool:
    """True when fewer than 2 of 3 postings got a letter the user would send."""
    sent = sum(1 for pick in picks.values() if pick)
    return sent * 3 < len(picks) * 2


def main(path: Path) -> int:
    results = json.loads(path.with_suffix(".json").read_text())
    picks = read_picks(path.read_text(), results["key"])
    summaries = summarize(results["letters"], picks)
    print("variant  setting                         picked  cost      s/letter  truth failures")
    for summary in summaries:
        print(
            f"{summary.name:<8} {results['variants'][summary.name]:<31} "
            f"{summary.picked:<7} ${summary.cost_usd:<8.4f} {summary.seconds:<9.1f} "
            f"{summary.truth_failures}"
        )
    print()
    reasons = dict(
        zip(picks, (why.strip() for why in _WHY.findall(path.read_text())), strict=False)
    )
    for posting, pick in picks.items():
        why = reasons.get(posting, "")
        print(f"{posting}: {pick or 'none'}" + (f" ({why})" if why else ""))
    print()
    won = winner(summaries, len(picks))
    print(f"winner: {won or 'none meets the rule'}")
    if needs_plan_b(picks):
        print("plan B: fewer than 2 of 3 postings got a letter you would send")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
