"""What a person writes becomes one place or a question, on real GeoNames places."""

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.geo.places import describe_place, find_country, find_places, places_within
from src.app.geo.resolve import country_of, resolve_place


async def _resolved(session: AsyncSession, text: str, country: str = "", as_area: bool = False):
    result = await resolve_place(session, text, country, as_area)
    assert result.place is not None, [place.name for place in result.choices]
    return result.place


async def test_a_neighbourhood_is_one_place_although_geonames_lists_it_twice(places: AsyncSession):
    point = await _resolved(places, "Núñez", "AR")
    area = await _resolved(places, "Núñez", "AR", as_area=True)

    assert point.feature_code == "PPLX"  # the centre of a radius
    assert area.feature_code == "ADM3"  # "only Núñez": the barrio as an area


async def test_a_city_is_the_point_for_a_radius_and_its_area_when_accepted_whole(
    places: AsyncSession,
):
    assert (await _resolved(places, "Quilmes", "AR")).name == "Quilmes"
    assert (await _resolved(places, "Quilmes", "AR", as_area=True)).name == "Partido de Quilmes"
    assert (await _resolved(places, "Buenos Aires", "AR")).feature_code == "PPLC"
    # "Only CABA": the area that contains every barrio.
    caba = await _resolved(places, "CABA", "AR", as_area=True)
    assert (caba.name, caba.feature_code) == ("Ciudad Autónoma de Buenos Aires", "ADM1")


async def test_a_province_is_never_the_centre_of_a_radius(places: AsyncSession):
    # The province of Buenos Aires is centred 280 km from the city.
    assert (await _resolved(places, "Mendoza", "AR")).feature_code == "PPLA"


async def test_a_town_and_an_area_are_never_told_apart_by_population(places: AsyncSession):
    # A province adds up its towns: "only Mendoza" may mean either, so the person says which.
    for text in ("Mendoza", "Buenos Aires"):
        result = await resolve_place(places, text, "AR", as_area=True)
        assert result.place is None
        assert {place.feature_code for place in result.choices} >= {"ADM1"}
        assert len(result.choices) == 2


async def test_an_area_counts_only_when_it_is_named_as_one(places: AsyncSession):
    # "Departamento de Belgrano" (Santa Fe) also answers to "Belgrano".
    barrio = await _resolved(places, "Belgrano", "AR", as_area=True)
    province = await _resolved(places, "Provincia de Buenos Aires", "AR", as_area=True)

    assert (barrio.admin1, barrio.feature_code) == ("07", "ADM3")
    assert (province.feature_code, province.admin1) == ("ADM1", "01")


async def test_an_area_bigger_than_every_town_of_its_name_counts(places: AsyncSession):
    # GeoNames knows this partido only as "Partido de Esteban Echeverría": loading adds the
    # name without its type.
    echeverria = await _resolved(places, "Esteban Echeverría", "AR", as_area=True)
    # A CABA point called Almirante Brown has no population; the partido has 555k. Both stay,
    # and being of different kinds, they are a question unless the text names the partido.
    brown = await resolve_place(places, "Almirante Brown", "AR", as_area=True)
    partido = await _resolved(places, "Partido de Almirante Brown", "AR", as_area=True)

    assert echeverria.name == "Partido de Esteban Echeverría"
    assert brown.place is None and "Partido de Almirante Brown" in {p.name for p in brown.choices}
    assert (partido.feature_code, partido.admin1) == ("ADM2", "01")


async def test_a_hint_after_a_comma_picks_the_homonym(places: AsyncSession):
    question = await resolve_place(places, "San Martín", "AR")
    mendoza = await _resolved(places, "San Martín, Mendoza", "AR")

    assert question.place is None and len(question.choices) >= 2  # 82k vs 30k: ask
    assert (mendoza.name, mendoza.admin1) == ("San Martín", "13")


async def test_a_country_after_a_comma_sets_the_country(places: AsyncSession):
    quilmes = await _resolved(places, "Quilmes, Argentina")
    condes = await _resolved(places, "Las Condes, Santiago, Chile")

    assert quilmes.country_code == "AR"
    assert condes.country_code == "CL"


async def test_a_far_bigger_homonym_is_taken_without_asking(places: AsyncSession):
    monterrey = await _resolved(places, "Monterrey", "MX")

    assert monterrey.population > 1_000_000


async def test_homonyms_of_similar_size_become_choices_most_populous_first(places: AsyncSession):
    result = await resolve_place(places, "Springfield", "US")

    assert result.place is None
    assert 2 <= len(result.choices) <= 5
    populations = [place.population for place in result.choices]
    assert populations == sorted(populations, reverse=True)


async def test_a_name_the_snapshot_lacks_falls_back_to_its_hint_marked_approximate(
    places: AsyncSession,
):
    result = await resolve_place(places, "Florida, Vicente López", "AR")

    assert result.approximate
    assert result.place is not None and result.place.name == "Partido de Vicente López"


async def test_a_lead_word_postings_put_before_a_place_is_dropped(places: AsyncSession):
    # "Disponibilidad para trabajar en nuestras oficinas ubicadas en el barrio de Barracas".
    for text in ("barrio de Núñez, Argentina", "Zona de Núñez"):
        place = await _resolved(places, text, "AR")
        assert place.name in ("Núñez", "Nuñez"), text


async def test_a_city_glued_after_a_place_is_read_as_its_hint(places: AsyncSession):
    # "Zona de trabajo, Nuñez CABA."
    place = await _resolved(places, "Nuñez CABA", "AR")

    assert place.name in ("Núñez", "Nuñez")


async def test_a_last_word_that_is_no_known_place_is_never_a_hint(places: AsyncSession):
    # "cercano a metro Manquehue": read as Metro near a place called Manquehue, it landed in
    # Indonesia, since no Manquehue could narrow the Metros down.
    result = await resolve_place(places, "metro Manquehue")

    assert (result.place, result.choices) == (None, [])


async def test_a_name_found_as_written_is_never_reworded(places: AsyncSession):
    # "Las Condes" is found whole: it is not "Las" near a place called "Condes".
    place = await _resolved(places, "Las Condes", "CL")

    assert place.name == "Las Condes"


async def test_a_name_the_snapshot_lacks_is_neither_resolved_nor_a_choice(places: AsyncSession):
    # Bernal is a real town, but GeoNames records no population for it: the person names the
    # nearest place the snapshot has (Quilmes) instead.
    for text in ("Atlantis", "Bernal"):
        result = await resolve_place(places, text, "AR")
        assert (result.place, result.choices) == (None, [])


async def test_a_place_is_described_with_its_province(places: AsyncSession):
    quilmes = await _resolved(places, "Quilmes", "AR")
    mendoza = await _resolved(places, "San Martín, Mendoza", "AR")

    assert await describe_place(places, quilmes) == "Quilmes, Buenos Aires, AR"
    assert await describe_place(places, mendoza) == "San Martín, Mendoza Province, AR"


async def test_a_radius_is_described_by_the_places_it_covers(places: AsyncSession):
    palermo = await _resolved(places, "Palermo", "AR")

    covered = [place.name for place in await places_within(places, palermo, 10)]

    assert covered[0] == "Buenos Aires"  # most populous first
    assert {"Belgrano", "Partido de Vicente López"} <= set(covered)
    assert "Palermo" not in covered  # the centre itself
    assert "Ciudad Autónoma de Buenos Aires" not in covered  # a first-level area
    assert "Quilmes" not in covered and "Partido de Quilmes" not in covered  # ~20 km away
    assert len(covered) == len(set(covered))


async def test_a_place_and_its_area_of_the_same_name_are_listed_once(places: AsyncSession):
    palermo = await _resolved(places, "Palermo", "AR")

    covered = [place.name for place in await places_within(places, palermo, 15)]

    assert covered.count("Partido de Avellaneda") + covered.count("Avellaneda") == 1


async def test_a_country_the_hand_made_table_lacks_is_read_from_geonames_in_any_language(
    places: AsyncSession,
):
    # "Japan" is not in config/data/locations.py; GeoNames also has two villages called Japan in
    # Indonesia, which a country read as a place hint used to search around.
    for text in ("Tokyo, Japan", "Tokyo, Japón"):
        tokyo = await _resolved(places, text)
        assert (tokyo.name, tokyo.country_code) == ("Tokyo", "JP")
    assert await country_of(places, "Japão") == "JP"


async def test_a_country_is_never_a_place(places: AsyncSession):
    japan = await resolve_place(places, "Japan")

    assert (japan.place, japan.choices) == (None, [])  # not the villages in Indonesia
    assert all(place.feature_code != "PCLI" for place in await find_places(places, "Japan"))


async def test_a_place_of_the_country_beats_a_far_country_of_its_name(places: AsyncSession):
    # Monserrat is a barrio of Buenos Aires; Montserrat, a territory in the Caribbean that only
    # GeoNames' country rows know. Inside Argentina the barrio wins; elsewhere, the territory.
    barrio = await _resolved(places, "Monserrat", "AR", as_area=True)

    assert (barrio.name, barrio.country_code) == ("Monserrat", "AR")
    assert await country_of(places, "Montserrat") == "MS"
    assert await country_of(places, "Monserrat", within="AR") == ""
    assert (await resolve_place(places, "Japan", "AR")).place is None  # no Japan in Argentina


async def test_inside_a_country_a_place_beats_any_far_country_of_its_name(places: AsyncSession):
    # Costa Rica is also a city of 25,000 in Sinaloa: from Mexico, that is what the name means.
    # Only the name of the country being looked in stays that country (Colombia has a town
    # called Colombia), and with no country to look in, a country's name is the country.
    city = await _resolved(places, "Costa Rica", "MX")

    assert (city.name, city.country_code) == ("Costa Rica", "MX")
    assert (await resolve_place(places, "Colombia", "CO")).place is None
    assert (await resolve_place(places, "Japan")).place is None
    assert await country_of(places, "Costa Rica") == "CR"
    assert await country_of(places, "Costa Rica", within="MX") == ""


async def test_a_country_name_that_is_also_a_province_elsewhere_names_no_country(
    places: AsyncSession,
):
    # Georgia is a country and a US state: a guess could place a job in the wrong country.
    assert await find_country(places, "Georgia") == ""
    assert await find_country(places, "Japan") == "JP"


async def test_countries_are_never_listed_as_places_a_radius_covers(places: AsyncSession):
    tokyo = await _resolved(places, "Tokyo", "JP")

    covered = {place.name for place in await places_within(places, tokyo, 300)}

    assert "Japan" not in covered


async def test_a_town_of_unknown_size_is_reported_beside_the_bigger_homonym_it_lost_to(
    places: AsyncSession,
):
    # Population still decides (a job's office keeps today's reading), and the suburb GeoNames
    # records with no population comes back beside it for a person to be asked.
    result = await resolve_place(places, "Victoria", "AR")
    assert result.place is not None and result.place.admin1 == "08"  # Entre Ríos
    assert [(p.admin1, p.population) for p in result.unsized_homonyms] == [("01", 0)]

    hinted = await resolve_place(places, "Victoria, Buenos Aires", "AR")
    assert hinted.place is not None and hinted.place.admin1 == "01"
    assert hinted.unsized_homonyms == []
