"""Office areas through `update_profile`: named as text, previewed as places, saved resolved.

Runs on the seeded sample profile (AR) and the real GeoNames subset in `fixtures/geonames/`.
"""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Profile
from src.models.profile import Constraints
from src.models.profile_update import AreaRequest
from src.tools.update_profile import apply_profile_change_tool, preview_profile_change_tool
from tests.factories import make_diff
from tests.fakes.fake_llm import FakeLLM

TASK = "profile_update_parse"
HYBRID = ["remote", "hybrid"]


def _areas(*pairs: tuple[str, int | None]) -> list[AreaRequest]:
    return [AreaRequest(place=place, radius_km=radius) for place, radius in pairs]


async def _preview(
    session: AsyncSession, user_id: UUID, fake_llm: FakeLLM, **constraints: Any
) -> Any:
    fake_llm.script(TASK, make_diff(constraints=constraints))
    return await preview_profile_change_tool(session, user_id, "(what the user said)")


async def _saved(session: AsyncSession, user_id: UUID) -> Constraints:
    profile = await session.get(Profile, user_id, populate_existing=True)
    assert profile is not None
    return Constraints.model_validate(profile.constraints)


async def test_only_some_barrios_are_previewed_as_places_and_saved_resolved(
    places: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    result = await _preview(
        places,
        user_id,
        fake_llm,
        accepted_modalities=HYBRID,
        office_areas=_areas(("Belgrano", 0), ("Palermo, Buenos Aires", 0)),
    )

    assert result.status == "preview"
    [line] = [c for c in result.changes if c.field == "constraints.office_areas"]
    assert line.after == (
        "Belgrano, Ciudad Autónoma de Buenos Aires, AR, the whole area, "
        "Palermo, Ciudad Autónoma de Buenos Aires, AR, the whole area"
    )
    assert result.office_areas[0].endswith(", the whole area: offices inside it.")
    assert not [note for note in result.office_areas if "default" in note]

    applied = await apply_profile_change_tool(places, user_id, result.change_id)

    assert applied.status == "applied" and applied.missing_required_fields == []
    areas = (await _saved(places, user_id)).office_areas
    assert areas is not None
    assert [(a.place.name, a.place.feature_code, a.radius_km) for a in areas] == [
        ("Belgrano", "ADM3", 0),
        ("Palermo", "ADM3", 0),
    ]


async def test_where_someone_lives_without_a_distance_takes_the_default_radius(
    places: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    result = await _preview(
        places,
        user_id,
        fake_llm,
        accepted_modalities=HYBRID,
        office_areas=_areas(("Quilmes", None)),
    )

    # Said, with how to change it: in the C4 session the person did not know where 30 km came
    # from or that it could change.
    note, coverage = result.office_areas
    assert note == (
        "Quilmes, Buenos Aires, AR: up to 30 km, the default distance. Say another (for "
        "example 'up to 20 km') to change it."
    )
    assert coverage.startswith("Quilmes, Buenos Aires, AR and up to 30 km around: Buenos Aires")


async def test_an_unclear_name_is_a_question_and_the_clear_ones_still_preview(
    places: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    result = await _preview(
        places,
        user_id,
        fake_llm,
        accepted_modalities=HYBRID,
        office_areas=_areas(("San Martín", 20), ("Quilmes", 20)),
    )

    [question] = result.not_applied
    assert question.startswith('"San Martín": several places have this name: ')
    assert "San Martín, Mendoza Province, AR" in question
    [line] = [c for c in result.changes if c.field == "constraints.office_areas"]
    assert line.after == "Quilmes, Buenos Aires, AR and up to 20 km around"


async def test_a_town_beaten_only_by_a_homonym_of_unknown_size_is_a_question(
    places: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    # GeoNames gives the suburb in San Fernando population 0, so by population alone "Victoria"
    # would be the one in Entre Ríos (25k), 250 km away.
    asked = await _preview(
        places, user_id, fake_llm, accepted_modalities=HYBRID, office_areas=_areas(("Victoria", 20))
    )
    [question] = asked.not_applied
    assert question.startswith('"Victoria": several places have this name: ')
    assert (
        "Victoria, Entre Ríos Province, AR" in question and "Victoria, Buenos Aires, AR" in question
    )

    # The answer names the province, and the label it is saved by resolves back to it.
    answered = await _preview(
        places,
        user_id,
        fake_llm,
        accepted_modalities=HYBRID,
        office_areas=_areas(("Victoria, Buenos Aires", 20)),
    )
    [line] = [c for c in answered.changes if c.field == "constraints.office_areas"]
    assert (
        answered.not_applied == []
        and line.after == "Victoria, Buenos Aires, AR and up to 20 km around"
    )
    applied = await apply_profile_change_tool(places, user_id, answered.change_id)
    assert applied.status == "applied"
    areas = (await _saved(places, user_id)).office_areas
    assert areas is not None and [(a.place.admin1, a.place.population) for a in areas] == [
        ("01", 0)
    ]


async def test_when_no_named_area_resolves_the_current_ones_are_kept(
    places: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    result = await _preview(places, user_id, fake_llm, office_areas=_areas(("Atlantis", 0)))

    assert result.status == "no_changes"  # a typo never empties the list
    assert result.not_applied == [
        '"Atlantis": not in the map. Name the nearest town, or its partido or comuna.'
    ]


async def test_adjustments_are_said_a_missing_place_and_a_city_without_a_boundary(
    places: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    result = await _preview(
        places,
        user_id,
        fake_llm,
        accepted_modalities=HYBRID,
        office_areas=_areas(("Florida, Vicente López", 10), ("Monterrey, Mexico", 0)),
    )

    assert result.office_areas[:2] == [
        '"Florida, Vicente López" is not in the map; using Partido de Vicente López, '
        "Buenos Aires, AR instead.",
        "Monterrey, MX has no boundary in the map: using 30 km around its centre. "
        "Say another distance if you prefer.",
    ]


async def test_an_explicit_empty_list_clears_the_areas(
    places: AsyncSession, user_id: UUID, fake_llm: FakeLLM
):
    first = await _preview(places, user_id, fake_llm, office_areas=_areas(("Quilmes", 10)))
    await apply_profile_change_tool(places, user_id, first.change_id)

    cleared = await _preview(
        places, user_id, fake_llm, accepted_modalities=["remote"], office_areas=[]
    )
    await apply_profile_change_tool(places, user_id, cleared.change_id)

    assert (await _saved(places, user_id)).office_areas == []
