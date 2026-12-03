from dataclasses import replace

from src.app.profile.store import JudgingProfile
from src.app.screening.screening_hash import screening_hash
from src.db.models import Evidence
from src.models.profile import Constraints, Exclusions


def _constraints(**changes) -> Constraints:
    base = {"country": "AR", "citizenships": ["AR", "ES"], "accepted_modalities": ["remote"]}
    return Constraints(**{**base, **changes})


def _item(label: str, content_hash: str = "h", active: bool = True) -> Evidence:
    return Evidence(label=label, content_hash=content_hash, active=active)


PROFILE = JudgingProfile(
    constraints=_constraints(),
    target_roles=("Frontend Engineer",),
    exclusions=Exclusions(),
    seniority="mid",
    evidence=(_item("E1", "a"), _item("E2", "b")),
)


def _hash(**changes) -> str:
    return screening_hash(replace(PROFILE, **changes))


def test_the_same_profile_gives_the_same_hash():
    assert _hash() == _hash()


def test_the_order_of_a_list_does_not_change_the_hash():
    assert _hash(constraints=_constraints(citizenships=["ES", "AR"])) == _hash()
    assert _hash(target_roles=("A", "B")) == _hash(target_roles=("B", "A"))
    assert _hash(evidence=(_item("E2", "b"), _item("E1", "a"))) == _hash()


def test_a_different_country_changes_the_hash():
    assert _hash(constraints=_constraints(country="UY")) != _hash()


def test_never_asked_is_not_the_same_as_confirmed_empty():
    never_asked = _constraints(work_authorizations=None)
    confirmed_none = _constraints(work_authorizations=[])

    assert _hash(constraints=never_asked) != _hash(constraints=confirmed_none)


def test_what_the_search_filters_on_changes_the_hash_too():
    # A job is judged with the whole profile the search uses, so a change in any of these
    # makes the next search judge it again and hides the old verdict from `list_jobs`.
    assert _hash(constraints=_constraints(accepted_modalities=["remote", "hybrid"])) != _hash()
    assert _hash(target_roles=("Data Engineer",)) != _hash()
    assert _hash(exclusions=Exclusions(companies=["Acme"])) != _hash()
    assert _hash(exclusions=Exclusions(max_job_age_days=30)) != _hash()


def test_what_the_fit_comes_from_changes_the_hash():
    # The fit band and the seniority badge come from the evidence and the seniority: a corrected
    # CV must not keep showing the bands of the old one.
    assert _hash(seniority="senior") != _hash()
    assert _hash(evidence=(_item("E1", "a"), _item("E2", "edited"))) != _hash()  # edited
    assert _hash(evidence=(_item("E1", "a"),)) != _hash()  # removed
    assert _hash(evidence=(*PROFILE.evidence, _item("E3", "c"))) != _hash()  # added


def test_an_inactive_item_counts_as_absent():
    with_inactive = (*PROFILE.evidence, _item("E3", "c", active=False))

    assert _hash(evidence=with_inactive) == _hash()
