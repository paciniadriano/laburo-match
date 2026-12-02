"""The search plan: the target roles the user confirmed, by rule.

No LLM plans the search: the roles were already proposed from the CV and confirmed by the
user, and each source translates them to its own requests.
"""

from dataclasses import dataclass
from typing import Any

from src.models.profile import Preferences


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
