from dataclasses import replace

import pytest

from src.app.profile.store import JudgingProfile
from src.app.screening.screening_hash import screening_hash
from src.db.models import Evidence
from src.models.place import Place
from src.models.profile import Constraints, Exclusions, OfficeArea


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
    assert _hash(exclusions=Exclusions(min_seniority="mid")) != _hash()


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


def _area(name: str, radius_km: int) -> OfficeArea:
    place = Place(
        geonameid=sum(map(ord, name)),  # any stable id per name
        name=name,
        feature_code="PPLA2",
        country_code="AR",
        admin1="01",
        admin2="",
        admin3="",
        lat=-34.7,
        lon=-58.3,
        population=0,
    )
    return OfficeArea(label=f"{name}, Buenos Aires, AR", place=place, radius_km=radius_km)


def test_office_areas_hash_and_their_order_does_not_matter():
    """A list of objects cannot be sorted as it is: a profile with office areas crashed."""
    quilmes, lanus = _area("Quilmes", 30), _area("Lanús", 0)
    first = _hash(constraints=_constraints(office_areas=[quilmes, lanus]))

    assert first == _hash(constraints=_constraints(office_areas=[lanus, quilmes]))
    assert first != _hash(constraints=_constraints(office_areas=[_area("Quilmes", 20), lanus]))


def test_an_avoided_stack_changes_the_hash_and_an_empty_one_keeps_stored_hashes():
    # Pinned for matching rule 2 with no avoided stack: an empty one must leave every stored
    # fingerprint valid, or setting nothing would make every verdict look old.
    assert _hash() == "1f7c795fb4ee915ef844c284bb0c885da576b9e59ec50514ff78cd42adb860e4"
    assert _hash(avoided_stack=("Java",)) != _hash()
    assert _hash(avoided_stack=("java",)) == _hash(avoided_stack=("Java",))


def test_a_new_avoided_stack_rule_judges_again_only_the_users_who_avoid_something(
    monkeypatch: pytest.MonkeyPatch,
):
    import src.app.screening.screening_hash as module

    before = (_hash(), _hash(avoided_stack=("Java",)))
    monkeypatch.setattr(module, "AVOIDED_STACK_RULE_VERSION", 99)

    assert _hash() == before[0]
    assert _hash(avoided_stack=("Java",)) != before[1]


def test_a_new_matching_rule_judges_every_job_again(monkeypatch: pytest.MonkeyPatch):
    import src.app.screening.screening_hash as module

    before = _hash()
    monkeypatch.setattr(module, "MATCHING_RULE_VERSION", 99)

    assert _hash() != before
