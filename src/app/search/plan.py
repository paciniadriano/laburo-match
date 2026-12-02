"""The search plan: the target roles the user confirmed, by rule.

No LLM plans the search: the roles were already proposed from the CV and confirmed by the
user, and each source translates them to its own requests.
"""

from dataclasses import dataclass
from typing import Any

from src.config.constants import SEARCH_FETCH_LIMIT
from src.models.profile import Constraints, Preferences
from src.sources.base import SourceQuery


@dataclass(frozen=True)
class SearchPlan:
    target_roles: tuple[str, ...]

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
    return SearchPlan(target_roles=tuple(preferences.target_roles or ()))


def source_query(target_roles: tuple[str, ...], constraints: Constraints) -> SourceQuery:
    """What the sources are asked for this profile. A search and a refresh before showing jobs
    ask the same, so they share the same request keys in the index."""
    return SourceQuery(
        max_jobs=SEARCH_FETCH_LIMIT,
        target_roles=target_roles,
        country=constraints.country or "",
        accepted_modalities=tuple(constraints.accepted_modalities or ()),
    )
