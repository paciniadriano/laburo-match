"""One told skill per name: what the user tells again about a skill joins what they told before.

Only skills the user told (`source = user`) are joined. A CV skill and a told one of the same
name stay two rows on purpose: a new CV replaces the CV's rows and re-points the told ones to its
jobs (`told_support`), and the CV review reads the told row as the user's words to write. Shown
to the user, they are one line (`summary.skill_lines`).

Joined, nothing true is lost: the rows they rest on are united and every statement is kept, one
per line, since a letter's claim is checked against these words. The level is the one of the
latest statement: how the user rates themselves now. The oldest label stays (the one cached
links and earlier letters cite); the others are deactivated, never deleted.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from src.app.profile.evidence import rehash
from src.core.text import group_same_skills, same_skill_name
from src.db.models import Evidence


@dataclass(frozen=True)
class Joined:
    """A told skill and the rows it absorbed."""

    kept: Evidence
    absorbed: tuple[Evidence, ...]


def label_number(row: Evidence) -> int:
    """A row being added has no label yet: it is the newest."""
    return int(row.label.removeprefix("E")) if row.label else 10**9


def is_told_skill(row: Evidence) -> bool:
    return row.active and row.kind == "skill" and row.source == "user"


def same_told_skill(rows: Iterable[Evidence], name: str) -> Evidence | None:
    """The active told skill of this name ("ASP .NET" is "ASP.NET", "ReactJS" is "React"), the
    oldest if several."""
    matches = [row for row in rows if is_told_skill(row) and same_skill_name(row.name, name)]
    return min(matches, key=label_number) if matches else None


def absorb(kept: Evidence, statement: str, based_on: Sequence[str], strength: str) -> None:
    """Join a later statement about the same skill into `kept`: its rows, its words, its level."""
    kept.based_on = list(dict.fromkeys([*kept.based_on, *based_on]))
    lines = kept.quote.splitlines()
    if statement.strip() and statement.strip() not in (line.strip() for line in lines):
        lines.append(statement.strip())
    kept.quote = "\n".join(lines)
    kept.strength = strength
    rehash(kept)


def join_told_duplicates(rows: Iterable[Evidence]) -> list[Joined]:
    """Join every group of active told skills with one name into its oldest row, in the order
    they were told. Changes the rows in place; the caller saves them."""
    joined = []
    for group in group_same_skills((row for row in rows if is_told_skill(row)), lambda r: r.name):
        if len(group) < 2:
            continue
        kept, *later = sorted(group, key=label_number)
        for row in later:
            absorb(kept, row.quote, row.based_on, row.strength)
            row.active = False
        joined.append(Joined(kept, tuple(later)))
    return joined
