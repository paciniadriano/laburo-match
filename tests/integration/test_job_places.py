"""Where a job is, on real GeoNames places: offices declared, extracted and named by location
restrictions of office jobs; whole country names."""

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.eligibility.job_places import locate_job
from src.app.eligibility.rules import evaluate_eligibility
from src.models.profile import Constraints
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

    # Not a residence, and not an office either: the source's form says Buenos Aires.
    assert located.office_places == frozenset({"Las Condes"})
    [office] = located.offices
    assert office.written == "Buenos Aires, Argentina" and office.declared


async def test_a_text_office_counts_only_near_an_office_the_source_declares(places: AsyncSession):
    # Duoc UC's template: "Sede Concepción" on the form, "la sede San Carlos de Apoquindo" in
    # the benefits. The employer's form beats the prose, as for countries and modality.
    facts = make_facts(
        work_modality="onsite", office_locations=["Las Condes, Chile", "Atlantis, Chile"]
    )

    located = await locate_job(
        places,
        facts,
        "Jornada en la sede Las Condes. Atlantis.",
        office_text="Santiago, Chile; Buenos Aires, Argentina",
        declared_modality="onsite",
    )

    # Las Condes is inside Santiago and refines it; Atlantis is not in the map, so it cannot be
    # shown to be near a declared office.
    assert [office.written for office in located.offices] == [
        "Buenos Aires, Argentina",
        "Las Condes, Chile",
    ]


async def test_a_text_office_in_the_area_around_a_declared_city_counts(places: AsyncSession):
    # Pudahuel is a comuna of Greater Santiago, 20 km from the point GeoNames gives the city.
    facts = make_facts(work_modality="onsite", office_locations=["Pudahuel, Chile"])

    located = await locate_job(
        places,
        facts,
        "Modalidad presencial en Pudahuel.",
        office_text="Santiago, Chile",
        declared_modality="onsite",
    )

    assert "Pudahuel, Chile" in [office.written for office in located.offices]


async def test_an_office_is_never_looked_up_outside_the_country_of_the_job(places: AsyncSession):
    # "Santiago Centro" is only in Mexico's part of the map; Chile calls it the comuna of
    # Santiago. Placed in Mexico, the office would be out of reach for everyone in Santiago.
    facts = make_facts(
        work_modality="onsite",
        office_locations=["Santiago Centro"],
        restrictions=[make_restriction(places=["Santiago Centro"])],
    )
    text = "Este rol es 100% presencial en Santiago Centro."

    for location_text in ("Chile", "Santiago, Región Metropolitana de Santiago, Chile"):
        located = await locate_job(places, facts, text, location_text=location_text)

        assert located.offices, location_text
        assert all(office.country != "MX" for office in located.offices), location_text


async def test_without_declared_offices_the_text_offices_are_all_there_is(places: AsyncSession):
    facts = make_facts(work_modality="hybrid", office_locations=["Las Condes, Chile"])

    located = await locate_job(places, facts, "Híbrido en Las Condes.")

    assert [office.written for office in located.offices] == ["Las Condes, Chile"]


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


async def test_a_barrio_named_like_a_far_country_is_not_that_country(places: AsyncSession):
    # "Debes vivir en Monserrat" in a job declared in Argentina names a barrio of Buenos Aires,
    # not the Caribbean territory: read as a country, it would rule out every Argentine.
    facts = make_facts(restrictions=[make_restriction(places=["Monserrat"])])

    located = await locate_job(
        places, facts, "Debes vivir en Monserrat.", location_text="Argentina"
    )

    assert located.country_names == {}


async def test_a_residence_restriction_naming_a_country_stays_that_country(places: AsyncSession):
    # Costa Rica is also a city of Sinaloa, but where to live is named by country: the table
    # reads it, and the rule that lets a local place win never sees it.
    facts = make_facts(
        restrictions=[
            make_restriction(
                quotes=["Debes vivir en Costa Rica"], places=["Costa Rica"], place_scope="countries"
            )
        ]
    )
    in_mexico = Constraints(country="MX", citizenships=["MX"], work_authorizations=["MX"])

    located = await locate_job(places, facts, "Debes vivir en Costa Rica.", location_text="Mexico")

    assert located.country_names == {} and located.offices == []
    assert evaluate_eligibility(facts, in_mexico, None, located).verdict == "not_eligible"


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


async def test_an_excluded_country_the_table_lacks_is_read_from_geonames_and_is_never_an_office(
    places: AsyncSession,
):
    excluding = make_restriction(
        quotes=["Hybrid in Tokyo or remote in Asia, except Japan"],
        places=["Tokyo"],
        excluded_places=["Japan"],
    )
    facts = make_facts(work_modality="hybrid", restrictions=[excluding])

    located = await locate_job(places, facts, "Hybrid in Tokyo or remote in Asia, except Japan.")

    assert located.country_names["Japan"] == "JP"
    assert "Japan" not in located.office_places


async def test_an_office_the_map_knows_only_by_its_hint_is_not_placed_at_the_hint(
    places: AsyncSession,
):
    """Measured from the centre of Buenos Aires, an office park 33 km away would look close."""
    facts = make_facts(work_modality="hybrid", office_locations=["Parque Inventado, Buenos Aires"])

    located = await locate_job(places, facts, "Híbrido en Parque Inventado, Buenos Aires.")

    [office] = located.offices
    assert (office.place, office.precision, office.country) == (None, "area", "AR")
