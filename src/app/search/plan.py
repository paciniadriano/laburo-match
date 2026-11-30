"""The search plan. Built by rule for now; an LLM planner replaces it later in phase 4."""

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
