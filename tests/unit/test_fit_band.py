"""The fit band: weighted credit, the cap for a missing required requirement, no band when
nothing can be scored."""

import pytest

from src.app.matching.band import fit_band, fit_score
from src.models.matching import RequirementLevel
from tests.factories import make_requirement


def _scored(*pairs: tuple[str, str]):
    """(necessity, level) pairs -> the requirements and their levels, in the same order."""
    requirements = [make_requirement(required=necessity) for necessity, _ in pairs]
    levels = [RequirementLevel(level=level, reason="test") for _, level in pairs]  # type: ignore[arg-type]
    return requirements, levels


def test_score_weighs_required_twice_unspecified_once_and_nice_to_have_half():
    # required met 2×1 + unspecified partial 1×0.5 + nice missing 0.5×0 = 2.5 of 3.5
    requirements, levels = _scored(
        ("required", "met"), ("unspecified", "partial"), ("nice_to_have", "missing")
    )

    assert fit_score(requirements, levels) == pytest.approx(2.5 / 3.5)


def test_not_assessable_requirements_neither_help_nor_hurt():
    with_soft = _scored(("required", "met"), ("required", "not_assessable"))
    without = _scored(("required", "met"))

    assert fit_score(*with_soft) == fit_score(*without) == 1.0


@pytest.mark.parametrize(
    ("pairs", "band"),
    [
        ((("required", "met"), ("required", "partial")), "high"),  # exactly 0.75
        ((("required", "met"), ("required", "missing"), ("unspecified", "met")), "medium"),
        ((("required", "partial"), ("required", "missing")), "low"),  # 0.25
        ((("unspecified", "partial"),), "low"),  # 0.5, just under the Medium cut (0.55)
    ],
)
def test_band_thresholds(pairs, band):
    assert fit_band(*_scored(*pairs)) == band


def test_a_missing_required_requirement_caps_the_band_at_medium():
    # 9 required met and 1 required missing scores 0.9, but the job asks for something the
    # user does not have.
    pairs = [("required", "met")] * 9 + [("required", "missing")]
    requirements, levels = _scored(*pairs)

    assert fit_score(requirements, levels) == pytest.approx(0.9)
    assert fit_band(requirements, levels) == "medium"


def test_a_missing_nice_to_have_does_not_cap_the_band():
    pairs = [("required", "met")] * 4 + [("nice_to_have", "missing")]

    assert fit_band(*_scored(*pairs)) == "high"


def test_no_scoreable_requirement_gives_no_band():
    assert fit_band(*_scored(("required", "not_assessable"))) is None
    assert fit_band([], []) is None
