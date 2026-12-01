from src.app.screening.screening_hash import screening_hash
from src.models.profile import Constraints, Exclusions

ROLES = ("Frontend Engineer",)


def _constraints(**changes) -> Constraints:
    base = {"country": "AR", "citizenships": ["AR", "ES"], "accepted_modalities": ["remote"]}
    return Constraints(**{**base, **changes})


def _hash(constraints: Constraints | None = None, roles=ROLES, exclusions=None) -> str:
    return screening_hash(constraints or _constraints(), roles, exclusions or Exclusions())


def test_the_same_profile_gives_the_same_hash():
    assert _hash() == _hash()


def test_the_order_of_a_list_does_not_change_the_hash():
    assert _hash(_constraints(citizenships=["AR", "ES"])) == _hash(
        _constraints(citizenships=["ES", "AR"])
    )
    assert _hash(roles=("A", "B")) == _hash(roles=("B", "A"))


def test_a_different_country_changes_the_hash():
    assert _hash(_constraints(country="AR")) != _hash(_constraints(country="UY"))


def test_never_asked_is_not_the_same_as_confirmed_empty():
    never_asked = _constraints(work_authorizations=None)
    confirmed_none = _constraints(work_authorizations=[])

    assert _hash(never_asked) != _hash(confirmed_none)


def test_what_the_search_filters_on_changes_the_hash_too():
    # A job is judged with the whole profile the search uses, so a change in any of these
    # makes the next search judge it again and hides the old verdict from `list_jobs`.
    assert _hash(_constraints(accepted_modalities=["remote", "hybrid"])) != _hash()
    assert _hash(roles=("Data Engineer",)) != _hash()
    assert _hash(exclusions=Exclusions(companies=["Acme"])) != _hash()
    assert _hash(exclusions=Exclusions(max_job_age_days=30)) != _hash()
