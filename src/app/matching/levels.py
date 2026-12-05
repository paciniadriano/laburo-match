"""Levels of linked requirements (skills, experience, credentials), computed in code.

The LLM only said which evidence items bear on each atom; this module decides what that is
worth (system.md §11.4), from the evidence as it is today. Levels are never cached: an ongoing
job keeps adding years, and a corrected date must change them at once.

Per atom:
- no link -> missing;
- only `related` links -> missing, with those items as an argument the user can make;
- a `direct` detailed item -> met when no years are asked; when they are, the years are the
  union of the periods of the direct jobs (overlaps counted once): met when they reach the
  years asked, else partial with a gap size, and partial "years not shown" when no job is
  linked (a skill's `based_on` says where it was used, never for how long);
- only `direct` mentions (listed, never shown in use) -> met if neither years nor a qualifier
  ("advanced", "strong") are asked, else partial: a line under "Tools" shows neither;
- only `direct` weak items (the CV itself says "basic") -> partial, never met.

Per requirement: `all` is met only if every atom is, missing if no atom has coverage, else
partial; `any` takes its best atom.
"""

from collections.abc import Mapping, Sequence
from datetime import date

from src.app.profile.evidence import intervals_of, union_years
from src.db.models import Evidence
from src.models.atom_linking import EvidenceLink
from src.models.matching import GapSize, RequirementLevel
from src.models.requirement_split import Combinator

# Short of the years asked by at most half -> a small gap ("4 of 5 years"), else large.
SMALL_GAP = 0.5
_RANK = {"missing": 0, "not_assessable": 0, "partial": 1, "met": 2}


def atom_level(
    links: Sequence[EvidenceLink],
    by_label: Mapping[str, Evidence],
    min_years: float,
    today: date,
    qualifier: str = "",
) -> RequirementLevel:
    """The level of one atom from its links; `by_label` holds the user's evidence.

    The requirement's qualifier lowers only a mention: whether detailed use is "advanced" is
    something a CV cannot show, so code does not guess and the card shows the qualifier."""
    direct = _active(links, by_label, "direct")
    related = [item.label for item in _active(links, by_label, "related")]
    if not direct:
        reason = "related_only" if related else "no_evidence"
        return RequirementLevel(level="missing", reason=reason, related=related)

    detailed = [item for item in direct if item.strength == "detailed"]
    if detailed:
        labels = [item.label for item in detailed]
        if not min_years:
            return RequirementLevel(level="met", reason="shown_in_use", evidence=labels)
        intervals = [span for item in detailed for span in intervals_of(item, today)]
        if not intervals:
            # Shown in use (a skill used at a job, a study, a project) but no linked job whose
            # own work was this: how long is unknown, so neither a "0 years" nor a met.
            return RequirementLevel(
                level="partial", reason="years_not_shown", evidence=labels, related=related
            )
        years = union_years(intervals)
        if years >= min_years:
            return RequirementLevel(
                level="met", reason="years_enough", years=years, evidence=labels
            )
        return RequirementLevel(
            level="partial",
            reason="years_short",
            gap_size=gap_size(years, min_years),
            years=years,
            evidence=labels,
            related=related,
        )

    mentions = [item.label for item in direct if item.strength == "mention"]
    if mentions:
        if not min_years and not qualifier:
            return RequirementLevel(level="met", reason="listed", evidence=mentions)
        reason = "listed_without_years" if min_years else "listed_without_level"
        return RequirementLevel(level="partial", reason=reason, evidence=mentions, related=related)
    weak = [item.label for item in direct]
    return RequirementLevel(level="partial", reason="weak_mention", evidence=weak, related=related)


def requirement_level(
    combinator: Combinator, atoms: Sequence[RequirementLevel]
) -> RequirementLevel:
    """Combine the atoms of one requirement; a single atom is its own level."""
    if not atoms:
        return RequirementLevel(level="missing", reason="no_evidence")
    if len(atoms) == 1:
        return atoms[0]
    if combinator == "any":
        return max(atoms, key=lambda atom: _RANK[atom.level])  # the first of the best wins

    evidence = _union(atom.evidence for atom in atoms)
    related = _union(atom.related for atom in atoms)
    # The years shown are those of the part that limits the requirement: the lowest level,
    # then the fewest years ("1 of 5 years" when one part has 18 and another 1).
    limiting = min(atoms, key=lambda atom: (_RANK[atom.level], atom.years or 0.0))
    if all(atom.level == "met" for atom in atoms):
        return RequirementLevel(
            level="met", reason="every_part_met", evidence=evidence, years=limiting.years
        )
    if all(atom.level == "missing" for atom in atoms):
        return RequirementLevel(level="missing", reason="no_part_covered", related=related)
    return RequirementLevel(
        level="partial",
        reason="some_parts_short",
        evidence=evidence,
        related=related,
        years=limiting.years,
    )


def gap_size(have: float, need: float) -> GapSize:
    return "small" if (need - have) / need <= SMALL_GAP else "large"


def _active(
    links: Sequence[EvidenceLink], by_label: Mapping[str, Evidence], relation: str
) -> list[Evidence]:
    """The items behind the links of one relation that still exist and are active."""
    items = (by_label.get(link.evidence_id) for link in links if link.relation == relation)
    return [item for item in items if item is not None and item.active]


def _union(groups) -> list[str]:
    seen: dict[str, None] = {}
    for labels in groups:
        seen.update(dict.fromkeys(labels))
    return list(seen)
