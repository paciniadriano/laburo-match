"""A fingerprint of the profile a job was judged with.

Every `run_jobs` row stores the fingerprint of the profile that judged it: the constraints
screening compares, the roles and exclusions the search filters and ranks with, and the
evidence and seniority the fit band and the seniority badge come from, and the version of the
rules that level requirements. When it differs from
today's, the verdict belongs to a profile the user no longer has: the next search judges the
job again (cheap: the extracted facts, the split and most atom links are cached, and the rules
are code), and until then `list_jobs` leaves it out. The column keeps its first name,
`screening_hash`.
"""

import hashlib
import json
from typing import Any

from src.app.profile.store import JudgingProfile
from src.config.constants import AVOIDED_STACK_RULE_VERSION, MATCHING_RULE_VERSION
from src.core.text import fold
from src.models.profile import Constraints, Exclusions


def _canonical(value: Any) -> Any:
    """Lists are sets for our purposes: ["AR", "ES"] and ["ES", "AR"] mean the same thing.
    Objects (office areas) cannot be compared, so they sort by their JSON; strings sort as
    themselves, which keeps every fingerprint already stored."""
    if not isinstance(value, list):
        return value
    return sorted(value, key=lambda item: item if isinstance(item, str) else _json(item))


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _block(model: Constraints | Exclusions) -> dict[str, Any]:
    return {key: _canonical(value) for key, value in model.model_dump().items()}


def screening_hash(judging: JudgingProfile) -> str:
    """One object, not its parts: a caller that left a part out would compute a fingerprint
    no stored row matches, and every verdict would look old."""
    payload = {
        "constraints": _block(judging.constraints),
        "target_roles": sorted(" ".join(role.split()).casefold() for role in judging.target_roles),
        "exclusions": _block(judging.exclusions),
        "seniority": judging.seniority,
        "evidence": judging.evidence_set_hash,
        "matching_rule": MATCHING_RULE_VERSION,
    }
    if judging.avoided_stack:  # only when set: every fingerprint stored before it stays valid
        payload["avoided_stack"] = {
            "names": sorted(fold(name) for name in judging.avoided_stack),
            # Bumped when the rule changes, so the jobs of users who avoid something are judged
            # again by the next search instead of keeping a verdict the rule no longer gives.
            "rule": AVOIDED_STACK_RULE_VERSION,
        }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
