"""Where a job is, on real GeoNames places: offices declared and extracted, restriction cities."""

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


async def test_a_restriction_city_gets_its_country_from_geonames_with_context(
    places: AsyncSession,
):
    facts = make_facts(
        restrictions=[
            make_restriction(places=["Santiago"]),  # the source declares Chile
            make_restriction(places=["Quito, Ecuador"]),  # its own text names the country
            make_restriction(places=["Santiago (Chile)"]),
            make_restriction(places=["Latin America", "Argentina"]),  # the table reads these
        ]
    )

    located = await locate_job(places, facts, "", location_text="Chile")

    assert located.residence_countries == {
        "Santiago": "CL",
        "Quito, Ecuador": "EC",
        "Santiago (Chile)": "CL",
    }


async def test_a_restriction_city_with_rivals_and_no_context_stays_unknown(places: AsyncSession):
    facts = make_facts(restrictions=[make_restriction(places=["Springfield"])])

    located = await locate_job(places, facts, "")

    assert located.residence_countries == {}  # many Springfields, nothing says which


async def test_a_country_named_alone_is_its_country_never_a_village_of_its_name(
    places: AsyncSession,
):
    facts = make_facts(
        work_modality="hybrid",
        office_locations=["Tokyo, Japan"],
        restrictions=[make_restriction(places=["Japan"])],
    )

    located = await locate_job(places, facts, "Hybrid in Tokyo. Japan only.")

    assert located.residence_countries == {"Japan": "JP"}
    [office] = located.offices
    assert office.place is not None and (office.place.name, office.country) == ("Tokyo", "JP")
