"""The level table of system.md §11.4; cases ported from spike 1.7's `levels.py`."""

from datetime import date
from typing import Any

from src.app.matching.levels import atom_level, requirement_level
from src.db.models import Evidence
from src.models.atom_linking import EvidenceLink
from src.models.matching import RequirementLevel

TODAY = date(2026, 12, 3)


def _evidence(label: str, kind: str = "skill", **columns: Any) -> Evidence:
    defaults = {"strength": "detailed", "active": True, "quote": "", "periods": [], "based_on": []}
    return Evidence(label=label, kind=kind, name=label, **(defaults | columns))


NIMBUS = _evidence("E1", "experience", periods=[["2022-03-01", None]])  # ongoing: 4.75 years
PAMPA = _evidence("E2", "experience", periods=[["2019-06-01", "2022-03-01"]])  # 2.75 years
FREELANCE = _evidence("E3", "experience", periods=[["2018-01-01", "2021-01-01"]])
REACT = _evidence("E5", based_on=["E1", "E2"])  # used at both jobs; no years of its own
VUE = _evidence("E15", based_on=["E3"])  # 3 years, overlapping Pampa
REDUX = _evidence("E8", based_on=["E2"])
GIT = _evidence("E21", strength="mention")
DOCKER = _evidence("E22", strength="weak")
SVELTE_COURSE = _evidence("E40", based_on=["S1"])  # detailed by a study: no years of work
DROPPED = _evidence("E9", based_on=["E2"], active=False)
BY_LABEL = {
    e.label: e
    for e in (NIMBUS, PAMPA, FREELANCE, REACT, VUE, REDUX, GIT, DOCKER, SVELTE_COURSE, DROPPED)
}


def _level(min_years: float, *links: tuple[str, str]) -> RequirementLevel:
    linked = [EvidenceLink(evidence_id=label, relation=rel) for label, rel in links]  # type: ignore[arg-type]
    return atom_level(linked, BY_LABEL, min_years, TODAY)


def test_no_link_is_missing_and_related_only_is_an_argument_not_coverage():
    assert _level(0).level == "missing"
    related = _level(0, ("E15", "related"))
    assert (related.level, related.reason, related.related) == ("missing", "related_only", ["E15"])


def test_a_detailed_item_meets_a_requirement_without_years():
    assert _level(0, ("E5", "direct")).reason == "shown_in_use"


def test_years_are_the_union_of_the_linked_jobs_not_their_sum():
    # Pampa (2019-06 to 2022-03) and Freelance (2018-01 to 2021-01) overlap: 2018-01 to 2022-03.
    result = _level(4, ("E2", "direct"), ("E3", "direct"))

    assert result.level == "met"
    assert result.years is not None and 4.1 < result.years < 4.2


def test_a_skill_never_borrows_the_years_of_the_jobs_it_rests_on():
    # React rests on Nimbus and Pampa (7 years together), but how long it was used there is
    # not in the CV: a 14-year job with a skill listed once would otherwise count 14 years.
    result = _level(3, ("E5", "direct"))

    assert (result.level, result.reason, result.years) == ("partial", "years_not_shown", None)


def test_the_jobs_linked_with_a_skill_give_the_years():
    result = _level(4, ("E5", "direct"), ("E1", "direct"))  # React and Nimbus (4.75 years)

    assert (result.level, result.reason) == ("met", "years_enough")
    assert result.evidence == ["E5", "E1"]


def test_short_years_are_partial_and_the_gap_is_small_up_to_half_short():
    small = _level(4, ("E2", "direct"))  # Pampa: 2.75 of 4 -> 31 % short
    large = _level(7, ("E2", "direct"))  # 2.75 of 7 -> 61 % short

    assert (small.level, small.gap_size) == ("partial", "small")
    assert (large.level, large.gap_size) == ("partial", "large")


def test_related_links_add_no_years():
    result = _level(4, ("E2", "direct"), ("E1", "related"))

    assert (result.level, result.years, result.related) == ("partial", 2.75, ["E1"])


def test_a_mention_meets_only_when_no_years_are_asked():
    assert _level(0, ("E21", "direct")).level == "met"
    assert _level(2, ("E21", "direct")).reason == "listed_without_years"


def test_a_qualifier_lowers_a_mention_but_not_detailed_use():
    git = [EvidenceLink(evidence_id="E21", relation="direct")]
    react = [EvidenceLink(evidence_id="E5", relation="direct")]

    listed = atom_level(git, BY_LABEL, 0, TODAY, qualifier="advanced")
    shown = atom_level(react, BY_LABEL, 0, TODAY, qualifier="advanced")

    assert (listed.level, listed.reason) == ("partial", "listed_without_level")
    assert (shown.level, shown.reason) == ("met", "shown_in_use")


def test_weak_evidence_is_never_met():
    assert (_level(0, ("E22", "direct")).level, _level(0, ("E22", "direct")).reason) == (
        "partial",
        "weak_mention",
    )


def test_a_skill_shown_only_in_studies_has_no_years_of_work():
    result = _level(1, ("E40", "direct"))

    assert (result.level, result.reason, result.years) == ("partial", "years_not_shown", None)


def test_a_job_linked_to_an_activity_counts_its_own_years():
    assert _level(4.5, ("E1", "direct")).level == "met"  # Nimbus: 4.75 years


def test_a_removed_item_no_longer_counts():
    assert _level(0, ("E9", "direct")).level == "missing"


MET = RequirementLevel(level="met", reason="shown_in_use", evidence=["E5"])
PARTIAL = RequirementLevel(level="partial", reason="weak_mention", evidence=["E22"])
MISSING = RequirementLevel(level="missing", reason="related_only", related=["E15"])


def test_all_needs_every_atom():
    assert requirement_level("all", [MET, MET]).level == "met"
    mixed = requirement_level("all", [MET, MISSING])
    assert (mixed.level, mixed.evidence, mixed.related) == ("partial", ["E5"], ["E15"])
    assert requirement_level("all", [MISSING, MISSING]).level == "missing"
    assert requirement_level("all", [PARTIAL, MISSING]).level == "partial"


def test_any_takes_the_best_atom():
    assert requirement_level("any", [MISSING, PARTIAL, MET]) is MET
    assert requirement_level("any", [MISSING, PARTIAL]) is PARTIAL


def test_a_single_atom_is_its_own_level():
    assert requirement_level("all", [PARTIAL]) is PARTIAL


def test_a_requirement_of_several_parts_shows_the_years_of_the_part_that_limits_it():
    # "5+ years of software development, including senior roles": 18 years for one part and
    # 1 for the other is "1 of 5", never the "0 of 5" a combined level without years showed.
    development = RequirementLevel(level="met", reason="years_enough", years=18.0, evidence=["E1"])
    senior = RequirementLevel(level="partial", reason="years_short", years=1.0, evidence=["E2"])
    not_shown = RequirementLevel(level="partial", reason="years_not_shown", evidence=["E5"])

    assert requirement_level("all", [development, senior]).years == 1.0
    assert requirement_level("all", [development, development]).years == 18.0
    assert requirement_level("all", [development, not_shown]).years is None
