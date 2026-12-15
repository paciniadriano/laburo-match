"""Link atoms to the user's evidence: what the model sees and how its answer is checked.

The model sees each evidence item as label, name and the CV's own words, and nothing that
decides a level (dates, years, strength): levels are computed in code from the links. Languages
and studies never reach it, since code compares them alone.

The evidence block goes first in the message and the atoms last: the block is the same for
every call of one user, so the provider serves it from its prompt cache.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from src.db.models import Evidence
from src.models.atom_linking import AtomLinking, EvidenceLink

CODE_ONLY_KINDS = frozenset({"language", "education"})
# The user's "about me" says who they are, for letters: an interest proves no requirement.
NEVER_LINKED = CODE_ONLY_KINDS | {"about"}


def linkable_evidence(evidence: Sequence[Evidence]) -> list[Evidence]:
    """The active items the model may link, in label order (E2 before E10)."""
    items = [e for e in evidence if e.active and e.kind not in NEVER_LINKED]
    return sorted(items, key=lambda e: _label_number(e.label))


# The kind as the prompt names it: an activity atom ("software development") is met by the
# jobs whose work it was, so the model must know which items are jobs. Without it, it linked
# achievements inside a job ("Mentored 3 developers") instead of the jobs (spike 1.7 and the
# first matching eval).
_KIND_SHOWN = {"experience": "job"}


def evidence_block(items: Sequence[Evidence]) -> str:
    """One line per item: `E5 | skill | React | Built the customer portal in React`."""
    lines = []
    for item in items:
        fields = [item.label, _KIND_SHOWN.get(item.kind, item.kind), item.name]
        if quote := " ".join(item.quote.split()):
            fields.append(quote)
        lines.append(" | ".join(fields))
    return "\n".join(lines)


def linking_input(block: str, atoms: Sequence[str]) -> tuple[str, dict[str, str]]:
    """The variable part of the prompt, and the call's atom ids ("a1") -> atom text."""
    ids = {f"a{index}": atom for index, atom in enumerate(atoms, 1)}
    listed = "\n".join(f"{atom_id}: {atom}" for atom_id, atom in ids.items())
    return f"EVIDENCE (ID | kind | name | words from the CV):\n{block}\n\nATOMS:\n{listed}", ids


@dataclass(frozen=True)
class VerifiedLinks:
    links: dict[str, list[EvidenceLink]]  # atom id -> its links, for every atom answered
    unanswered: list[str]  # atom ids the model skipped: asked again next time, never cached
    unknown_evidence: int = 0  # links to labels that were not in the block, dropped


def verify_links(output: AtomLinking, atom_ids: Sequence[str], labels: set[str]) -> VerifiedLinks:
    """Keep the answers for atoms that were asked, linked only to labels that were shown; an
    item linked twice keeps its strongest relation."""
    links: dict[str, list[EvidenceLink]] = {}
    unknown = 0
    for answer in output.results:
        if answer.atom_id not in atom_ids or answer.atom_id in links:
            continue
        kept: dict[str, EvidenceLink] = {}
        for link in answer.links:
            if link.evidence_id not in labels:
                unknown += 1
            elif link.evidence_id not in kept or link.relation == "direct":
                kept[link.evidence_id] = link
        links[answer.atom_id] = list(kept.values())
    unanswered = [atom_id for atom_id in atom_ids if atom_id not in links]
    return VerifiedLinks(links, unanswered, unknown_evidence=unknown)


def _label_number(label: str) -> tuple[int, str]:
    digits = label[1:]
    return (int(digits), label) if digits.isdigit() else (10**9, label)
