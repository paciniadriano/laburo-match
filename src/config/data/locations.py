"""Places the eligibility rules can resolve: countries, regions and ambiguous terms.

First name of each country is the one shown to people; the others are spellings that postings
use. Extending a list never changes how a job is judged unless the new name appears in it: a
place that is not here resolves to "unknown", which can only make a job `doubtful`.
"""

# ISO 3166-1 alpha-2 -> names (English display name first).
COUNTRIES: dict[str, tuple[str, ...]] = {
    "AR": ("Argentina",),
    "BO": ("Bolivia",),
    "BR": ("Brazil", "Brasil"),
    "CL": ("Chile",),
    "CO": ("Colombia",),
    "CR": ("Costa Rica",),
    "CU": ("Cuba",),
    "DO": ("Dominican Republic", "Republica Dominicana"),
    "EC": ("Ecuador",),
    "SV": ("El Salvador",),
    "GT": ("Guatemala",),
    "HN": ("Honduras",),
    "MX": ("Mexico",),
    "NI": ("Nicaragua",),
    "PA": ("Panama",),
    "PY": ("Paraguay",),
    "PE": ("Peru",),
    "UY": ("Uruguay",),
    "VE": ("Venezuela",),
    "US": (
        "United States",
        "United States of America",
        "USA",
        "US",
        "U.S.",
        "U.S.A.",
        "Estados Unidos",
        "EEUU",
        "EE.UU.",
    ),  # fmt: skip
    "CA": ("Canada",),
    "GB": ("United Kingdom", "UK", "Great Britain", "Reino Unido"),
    "ES": ("Spain", "Espana"),
    "PT": ("Portugal",),
    "DE": ("Germany", "Alemania"),
    "FR": ("France", "Francia"),
    "IT": ("Italy", "Italia"),
    "NL": ("Netherlands", "Holland", "Paises Bajos"),
    "IE": ("Ireland", "Irlanda"),
    "PL": ("Poland", "Polonia"),
    "CH": ("Switzerland", "Suiza"),
    "AU": ("Australia",),
    "IN": ("India",),
}

_LATAM = "AR BO BR CL CO CR CU DO EC SV GT HN MX NI PA PY PE UY VE".split()
_EU = "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split()
_SOUTH_AMERICA = "AR BO BR CL CO EC GY PY PE SR UY VE".split()
_CENTRAL_AMERICA = "BZ CR SV GT HN NI PA".split()

REGIONS: dict[str, frozenset[str]] = {
    "LATAM": frozenset(_LATAM),
    "EU": frozenset(_EU),
    "SOUTH_AMERICA": frozenset(_SOUTH_AMERICA),
    "CENTRAL_AMERICA": frozenset(_CENTRAL_AMERICA),
}
REGION_NAMES: dict[str, tuple[str, ...]] = {
    "LATAM": ("LATAM", "Latin America", "Latinoamerica", "America Latina"),
    "EU": ("EU", "European Union", "Union Europea", "UE"),
    "SOUTH_AMERICA": ("South America", "Sudamerica", "America del Sur"),
    # Get on Board declares remote jobs for "Sudamérica, Centroamérica" (31 of 35 regional ones
    # in 8 live pages, 2026-12-17).
    "CENTRAL_AMERICA": ("Central America", "Centroamerica", "America Central"),
}

# Words that say a name is an administrative area ("Partido de Lanús", "Provincia de Buenos
# Aires"), not a city or neighbourhood. GeoNames lists areas under their towns' names too
# ("Departamento de Belgrano" answers to "Belgrano"), so an area counts only when it is named
# as one; otherwise "Belgrano" would be a question instead of the barrio.
AREA_WORDS = (
    "partido", "departamento", "provincia", "province", "comuna", "municipio", "municipality",
    "region", "estado", "state", "county", "condado", "distrito", "district", "alcaldia",
)  # fmt: skip

# Places whose name contains a country's but are somewhere else ("Albuquerque, New Mexico" is in
# the US). They resolve to unknown, never to the country inside their name.
NOT_THE_COUNTRY = ("New Mexico", "Nuevo Mexico", "Panama City", "New Jersey")

# Words that, in the quote of a location restriction, say some places are left out ("Remote in
# LATAM. Not open to candidates in Brazil"). The extraction has no field for excluded places, so
# an exclusion read as a plain place would let in the very country it leaves out. Whole words
# only: Spanish "excluyente" means "required", not "excluded".
EXCLUSION_MARKERS = (
    "except", "excluding", "excluded", "not open", "not available",
    "excepto", "exceptuando", "salvo", "excluido", "excluidos", "excluida", "excluidas",
    "exceto",
)  # fmt: skip

# Words that say a job is open to people anywhere ("Worldwide", "Work from anywhere").
# When nothing else in the posting excludes the user's country, this is a compatible location.
WORLDWIDE_WORDS = (
    "worldwide", "global", "globally", "anywhere", "everywhere", "international", "world",
    "mundo", "mundial", "cualquier", "lugar", "parte",
)  # fmt: skip

# Terms that name no definite set of countries. "Americas" may or may not include a given
# country, and "remote" says nothing about where. They can only mean `doubtful`.
AMBIGUOUS_TERMS = ("americas", "emea", "apac", "remote", "remoto")

# Payroll phrases that only make sense for someone who can be paid through the US system, so
# they ask for the right to work in the US. Ordinary contract types ("contractor", "prestacion
# de servicios") say nothing about where you may live. Not "1099": a contractor abroad signs a
# W-8BEN instead.
US_PAYROLL_MARKERS = ("w2", "w 2", "ssn", "social security")

# Words that make a citizenship or work-authorization quote a security-clearance requirement,
# compared with the profile's `security_clearance`. Whole words, folded.
CLEARANCE_MARKERS = ("clearance", "ts/sci", "top secret", "polygraph")

# Words that name a work modality, folded, whole words. A modality quote that names exactly one
# modality, and it is one the user accepts, offers that work ("Resto del pais: 100% remoto"),
# so a job whose modality depends on where you live is never ruled out. "Office" alone is not
# here: "home office" means working from home.
MODALITY_WORDS = {
    "remote": (
        "remote", "remotely", "remoto", "remota", "remotos", "remotas", "teletrabajo",
        "work from home", "home office",
    ),
    "hybrid": ("hybrid", "hibrido", "hibrida", "hibridos", "hibridas"),
    "onsite": (
        "onsite", "on-site", "in-office", "in person", "in-person", "presencial", "presenciales",
        "oficina", "oficinas",
    ),
}  # fmt: skip
