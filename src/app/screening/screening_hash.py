"""A fingerprint of the profile a job was judged with.

Every `run_jobs` row stores the fingerprint of the profile that judged it: the constraints
screening compares, and the roles and exclusions the search filters and ranks with. When it
differs from today's, the verdict belongs to a profile the user no longer has: the next search
judges the job again (cheap: the extracted facts are cached and the rules are code), and until
then `list_jobs` leaves it out. The column keeps its first name, `screening_hash`.

Later phases add the evidence set hash and the preferences used for fit and seniority.
"""

import hashlib
import json
from typing import Any

from src.models.profile import Constraints, Exclusions


def _canonical(value: Any) -> Any:
    """Lists are sets for our purposes: ["AR", "ES"] and ["ES", "AR"] mean the same thing."""
    return sorted(value) if isinstance(value, list) else value


def _block(model: Constraints | Exclusions) -> dict[str, Any]:
    return {key: _canonical(value) for key, value in model.model_dump().items()}


def screening_hash(
    constraints: Constraints, target_roles: tuple[str, ...], exclusions: Exclusions
) -> str:
    """Every argument is required: a caller that left one out would compute a fingerprint no
    stored row matches, and every verdict would look old."""
    payload = {
        "constraints": _block(constraints),
        "target_roles": sorted(" ".join(role.split()).casefold() for role in target_roles),
        "exclusions": _block(exclusions),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
