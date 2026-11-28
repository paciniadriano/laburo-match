"""Personal identifiers are caught; CV periods and ordinary experience are not."""

import pytest

from src.app.profile.personal_data import looks_personal, strip_street


@pytest.mark.parametrize(
    "text",
    [
        "DNI 12.345.678",
        "Date of birth: 14/03/1993",
        "Fecha de nacimiento: 3 de mayo de 1990",
        "Born May 3, 1990 in Example City",
        "martina.sosa@example.com",
        "+54 9 11 5555-0100",
        "(011) 5555 0100",
        "1155550100",
        "Address: Calle Falsa 123, Example Town",
        "CUIL 20-12345678-3",
        "Fecha nacimiento: 15-10-1990",
        "Estado Civil: Soltera",
        "Edad: 26",
        "Referencia: Ana Ejemplo (RRHH) ana@example.com",
        "Contacto: Alberto – (011) 5555-0100",
    ],
)
def test_identifiers_are_caught(text: str):
    assert looks_personal(text)


@pytest.mark.parametrize(
    "text",
    [
        "Frontend Developer · Example Fintech · Jun 2019 – Feb 2022",
        "10/2011 - 03/2015",
        "2019 - 2021",
        "Year 2012 to 2013 (May 2012/ June 2013)",
        "Soporte a clientes por teléfono y chat",
        "Configured IP address ranges for the office network",
        "Migrated the frontend to Angular 2.0.14",
        "Cut production bugs by 85% in 1 year across ~100 test cases",
        "Introduction to ISO 9001:2000",
        "01/03/10-15/08/2012: Example S.A.- Desarrollador Java Jr.",
        "Más de 15 años de experiencia en QA",
    ],
)
def test_cv_periods_and_ordinary_experience_are_not(text: str):
    assert not looks_personal(text)


def test_a_location_keeps_city_region_and_country_only():
    assert strip_street("Example Street 1234, Example Town, Buenos Aires") == (
        "Example Town, Buenos Aires"
    )
    assert strip_street("Buenos Aires, 1000 A") == "Buenos Aires"
    assert strip_street("Rosario, Santa Fe, Argentina") == "Rosario, Santa Fe, Argentina"
