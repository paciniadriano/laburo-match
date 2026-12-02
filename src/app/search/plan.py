"""The search plan: the target roles the user confirmed, by rule.

No LLM plans the search: the roles were already proposed from the CV and confirmed by the
user, and each source translates them to its own requests. Only the first `MAX_SEARCHED_ROLES`
are asked for, and the others are named, never dropped in silence.
"""

from dataclasses import dataclass
from typing import Any

from src.config.constants import MAX_SEARCHED_ROLES, SEARCH_FETCH_LIMIT
from src.models.profile import Constraints, Preferences
from src.sources.base import SourceQuery


@dataclass(frozen=True)
class SearchPlan:
    target_roles: tuple[str, ...]  # the roles asked for
    left_out: tuple[str, ...] = ()  # roles of the profile past `MAX_SEARCHED_ROLES`

    def warning(self) -> str:
        return roles_left_out_note(self.left_out)

    def summary(self) -> str:
        roles = ", ".join(self.target_roles) or "any role"
        return f"Looking for: {roles}."

    def to_json(self) -> dict[str, Any]:
        """Stored in the run, so every search can be audited later."""
        return {
            "kind": "deterministic",
            "target_roles": list(self.target_roles),
        }


def build_plan(preferences: Preferences) -> SearchPlan:
    roles = tuple(preferences.target_roles or ())
    return SearchPlan(searched_roles(roles), roles[MAX_SEARCHED_ROLES:])


def searched_roles(target_roles: tuple[str, ...]) -> tuple[str, ...]:
    """The roles a search asks the sources for: the first `MAX_SEARCHED_ROLES`, in the user's
    order."""
    return target_roles[:MAX_SEARCHED_ROLES]


def roles_left_out_note(left_out: tuple[str, ...] | list[str]) -> str:
    """For the user, when their profile has more roles than a search asks for; "" otherwise."""
    if not left_out:
        return ""
    return (
        f"Only the first {MAX_SEARCHED_ROLES} target roles are searched; not searched: "
        f"{', '.join(left_out)}. Reorder or remove roles to choose which ones."
    )


def source_query(target_roles: tuple[str, ...], constraints: Constraints) -> SourceQuery:
    """What the sources are asked for this profile. A search and a refresh before showing jobs
    ask the same, so they share the same request keys in the index."""
    return SourceQuery(
        max_jobs=SEARCH_FETCH_LIMIT,
        target_roles=searched_roles(target_roles),
        country=constraints.country or "",
        accepted_modalities=tuple(constraints.accepted_modalities or ()),
    )
