"""Where a job is, on real GeoNames places: offices declared, extracted and named by location
restrictions of office jobs; whole country names."""

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.eligibility.job_places import locate_job
from tests.factories import make_facts, make_restriction

HYBRID = make_facts(work_modality="hybrid")


async def test_declared_cities_are_offices_of_city_precision(places: AsyncSession):
    located = await locate_job(
        places, HYBRID, "Modalidad híbrida.", office_text="Santiago, Chile; Valparaíso, Chile"
    )

    assert [(o.place.name if o.place else None, o.precision) for o in located.offices] == [
        ("Santiago", "city"),
        ("Valparaíso", "city"),
    ]
    assert all(o.declared and o.verified and o.country == "CL" for o in located.offices)


async def test_a_neighbourhood_the_text_names_replaces_the_declared_city_around_it(
    places: AsyncSession,
):
    facts = make_facts(work_modality="hybrid", office_locations=["Las Condes, Chile"])

    located = await locate_job(
        places, facts, "La modalidad híbrida, ubicada en Las Condes.", office_text="Santiago, Chile"
    )

    [office] = located.offices
    assert (office.written, office.precision, office.declared) == (
        "Las Condes, Chile",
        "precise",
        False,
    )


async def test_an_office_the_posting_never_names_is_kept_but_not_verified(places: AsyncSession):
    facts = make_facts(work_modality="hybrid", office_locations=["Las Condes, Chile"])

    located = await locate_job(places, facts, "Modalidad híbrida en Santiago.")

    [office] = located.offices
    assert office.place is not None and not office.verified


async def test_a_region_named_as_an_office_is_an_area_and_an_unknown_one_keeps_its_country(
    places: AsyncSession,
):
    located = await locate_job(
        places, HYBRID, "Híbrido.", office_text="Biobío, Chile; Atlantis, Chile"
    )

    region, unknown = located.offices
    assert region.precision == "area" and region.country == "CL"
    assert (unknown.place, unknown.precision, unknown.country) == (None, "area", "CL")


async def test_a_restriction_city_of_an_office_job_is_an_office_not_a_residence(
    places: AsyncSession,
):
    # BC Tecnología's template: "La modalidad híbrida que ofrecemos, ubicada en Las Condes".
    facts = make_facts(
        work_modality="hybrid",
        restrictions=[make_restriction(places=["Las Condes"]), make_restriction(places=["Chile"])],
    )

    located = await locate_job(
        places,
        facts,
        "La modalidad híbrida que ofrecemos, ubicada en Las Condes.",
        office_text="Buenos Aires, Argentina",
        location_text="Argentina",
        declared_modality="hybrid",
    )

    assert located.office_places == frozenset({"Las Condes"})
    declared, from_restriction = located.offices
    assert declared.written == "Buenos Aires, Argentina"
    assert (from_restriction.written, from_restriction.country) == ("Las Condes", "CL")
    assert from_restriction.verified and not from_restriction.declared


async def test_a_restriction_city_uses_the_declared_country_as_a_hint(places: AsyncSession):
    facts = make_facts(work_modality="onsite", restrictions=[make_restriction(places=["Santiago"])])

    located = await locate_job(places, facts, "Presencial en Santiago.", location_text="Chile")

    [office] = located.offices
    assert office.place is not None and office.country == "CL"


async def test_a_restriction_city_of_a_remote_job_is_left_unread(places: AsyncSession):
    # The declared modality beats the model's reading.
    facts = make_facts(work_modality="hybrid", restrictions=[make_restriction(places=["Santiago"])])

    located = await locate_job(
        places, facts, "Santiago.", location_text="Chile", declared_modality="remote"
    )

    assert located.offices == [] and located.office_places == frozenset()
    assert located.country_names == {}  # a city is not a country: it stays an unknown place


async def test_an_inferred_restriction_city_is_never_an_office(places: AsyncSession):
    facts = make_facts(
        work_modality="hybrid",
        restrictions=[make_restriction(places=["Santiago"], evidence_kind="inferred")],
    )

    located = await locate_job(places, facts, "Santiago.", location_text="Chile")

    assert located.offices == [] and located.office_places == frozenset()


async def test_a_country_named_alone_is_its_country_never_a_village_of_its_name(
    places: AsyncSession,
):
    facts = make_facts(
        work_modality="hybrid",
        office_locations=["Tokyo, Japan"],
        restrictions=[make_restriction(places=["Japan"])],
    )

    located = await locate_job(places, facts, "Hybrid in Tokyo. Japan only.")

    assert located.country_names == {"Japan": "JP"}
    assert located.office_places == frozenset()  # a country is not an office
    [office] = located.offices
    assert office.place is not None and (office.place.name, office.country) == ("Tokyo", "JP")
