"""Whether a job requires a technology the user does not want to work with (`avoided_stack`).

Read from the job's split, not from its text: a mention ("Java is a plus", "we moved off Java")
is not a requirement, and the split already says whether a requirement asks for all its parts
or for any one of them. A requirement counts when the posting marks it `required` or marks
nothing (`unspecified`): many postings mark nothing at all, and the mark flips between readings,
so `required` alone would let clear Java jobs through. Only a part asked with no alternative
counts: "Java or TypeScript" leaves the user a way in. The split has one combinator per
requirement, so a requirement that mixes both ("Python and TypeScript; working knowledge of
Java, C#, or Go", a real posting) reads as all of them: an "or" in the same sentence as the
technology keeps the job too (in an "all" group only: an "any" group already is the choice).
A technology in the job's title is central to it, whatever the requirements say ("Software
Developer (Java)" whose text says "Java preferred"), unless the title itself offers a choice
("Java or Kotlin Developer"); a slash is not one ("Java/Spring" means both). Every mistake
falls on the safe side: a part the posting calls
nice to have, or one offered next to an "or", keeps the job.
"""

import re
from collections.abc import Mapping, Sequence

from src.app.matching.split import requirement_key
from src.core.text import has_word
from src.models.job_facts import Requirement
from src.models.requirement_split import AtomGroup


def avoided_parts(
    requirements: Sequence[Requirement],
    groups: Mapping[str, AtomGroup],
    avoided: tuple[str, ...],
    title: str = "",
) -> list[str]:
    """The avoided technologies the job requires, as the user wrote them; [] keeps the job."""
    if not avoided:
        return []
    found: list[str] = []
    if not has_word(title, _OR):
        found += [name for name in avoided if has_word(title, (name,))]
    for index, requirement in enumerate(requirements):
        group = groups.get(requirement_key(index))
        if group is None or requirement.required == "nice_to_have":
            continue
        avoided_atoms = [atom for atom in group.atoms if has_word(atom, avoided)]
        if not avoided_atoms:
            continue
        if group.combinator == "any":  # a way in, unless every alternative is avoided
            if len(avoided_atoms) == len(group.atoms):
                found += [name for name in avoided if has_word(" ".join(avoided_atoms), (name,))]
            continue
        found += [
            name
            for name in avoided
            if any(has_word(atom, (name,)) for atom in avoided_atoms)
            and not _offered_with_an_or(requirement, name)
        ]
    return list(dict.fromkeys(found))


_OR = ("or", "o", "ou")  # English (the pivot), Spanish and Portuguese (the quote's language)


def _offered_with_an_or(requirement: Requirement, name: str) -> bool:
    """The technology sits in a sentence of the requirement that offers a choice."""
    sentences = re.split(r"[;.\n]", f"{requirement.text}\n{requirement.quote}")
    return any(has_word(s, (name,)) and has_word(s, _OR) for s in sentences)
