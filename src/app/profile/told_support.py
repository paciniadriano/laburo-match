"""Keep what the user told resting on their jobs when a new CV replaces the old one.

A skill or project the user added ("I used Python at Publicis") names the CV item it rests on
by label (`based_on`). A new CV deactivates every item read from the old one and its reading
stores the same jobs under new labels, so without this step the told item would point at a dead
label: letters could not state its years and CV suggestions could not group it.

After the new reading is stored, each dead label moves to the new item that is the same thing:
same kind and name, else same kind and start date when only one new item has it (a job whose
title changed between CVs still started the same month). A label with no match is dropped, and
a `detailed` item left with no support becomes a `mention`, as a CV skill whose job was dropped:
the common-gaps question then asks again where it was used.

Pure functions: the caller passes the rows, so the rule is testable without a database.
"""

from collections.abc import Sequence

from src.db.models import Evidence


def successor(old: Evidence, fresh: Sequence[Evidence]) -> str | None:
    """The label of the new item that is the same thing as `old`, or None."""
    same_kind = [row for row in fresh if row.kind == old.kind]
    by_name = [row for row in same_kind if row.normalized_name == old.normalized_name]
    if len(by_name) == 1:
        return by_name[0].label
    start = _first_start(old)
    if start is None:
        return None
    by_start = [row for row in same_kind if _first_start(row) == start]
    return by_start[0].label if len(by_start) == 1 else None


def repoint(item: Evidence, moves: dict[str, str | None], active_labels: set[str]) -> bool:
    """Point `item.based_on` at active labels; True when anything changed.

    `moves` maps each dead label to its successor (None when there is none)."""
    if all(label in active_labels for label in item.based_on):
        return False
    based_on: list[str] = []
    for label in item.based_on:
        target = label if label in active_labels else moves.get(label)
        if target is not None and target not in based_on:
            based_on.append(target)
    item.based_on = based_on
    if not based_on and item.strength == "detailed":
        item.strength = "mention"
    return True


def _first_start(row: Evidence) -> str | None:
    starts = [start for start, _ in row.periods if start]
    return min(starts) if starts else None
