"""One test per rule of the eligibility definitions in CLAUDE.md. The profile is Argentine."""

import pytest

from src.app.eligibility.declared import Declared, read_declared
from src.app.eligibility.job_places import JobOffice, JobPlaces, Precision
from src.app.eligibility.result import DISCLAIMER
from src.app.eligibility.rules import evaluate_eligibility
from src.models.profile import Constraints, OfficeArea
from tests.factories import make_facts, make_place, make_restriction

AR = Constraints(country="AR", citizenships=["AR"], work_authorizations=["AR"])
LATAM = make_restriction(quotes=["Remote within Latin America"], places=["Latin America"])
US_ONLY = make_restriction(
    quotes=["You must live in any US state"], places=["any US state"], place_scope="countries"
)


QUILMES = make_place("Quilmes", "PPLA2", "AR", "01/06658", -34.72031, -58.25435)
AREA_QUILMES_30 = OfficeArea(label="Quilmes, Buenos Aires, AR", place=QUILMES, radius_km=30)


def verdict(restrictions, constraints: Constraints = AR, **facts):
    return evaluate_eligibility(make_facts(restrictions=restrictions, **facts), constraints)


# --- eligible ------------------------------------------------------------------------------
def test_an_explicit_location_that_includes_the_users_country_and_nothing_else_is_eligible():
    result = verdict([LATAM])

    assert result.verdict == "eligible"
    assert result.quotes == ["Remote within Latin America"]
    assert "Argentina" in result.reason


def test_a_timezone_requirement_is_a_warning_and_does_not_block():
    overlap = make_restriction(
        kind="timezone",
        quotes=["At least five working hours of overlap with Pacific Time"],
        places=[],
        place_scope="not_applicable",
    )

    result = verdict([LATAM, overlap])

    assert result.verdict == "eligible"
    assert result.warnings == [
        'Working hours: "At least five working hours of overlap with Pacific Time"'
    ]


def test_an_inferred_hint_that_includes_the_country_is_not_a_compatible_signal():
    hint = make_restriction(evidence_kind="inferred", quotes=[])

    assert verdict([hint]).verdict == "doubtful"  # nothing explicit says where you can work from


# --- not_eligible --------------------------------------------------------------------------
def test_an_explicit_location_that_excludes_the_users_country_is_not_eligible():
    result = verdict([US_ONLY])

    assert result.verdict == "not_eligible"
    assert result.quotes == ["You must live in any US state"]
    assert "Argentina" in result.reason and "any US state" in result.reason


def test_one_unmet_restriction_is_enough_even_if_another_is_met():
    assert verdict([LATAM, US_ONLY]).verdict == "not_eligible"


def test_a_certain_no_outweighs_doubts_elsewhere():
    doubt = make_restriction(kind="visa", quotes=["B1/B2 visa required"], places=[])

    assert verdict([US_ONLY, doubt]).verdict == "not_eligible"


def test_a_restriction_contradicted_by_another_statement_is_not_enough_to_say_no():
    contradiction = make_restriction(
        evidence_kind="contradictory",
        quotes=["Open to candidates in Argentina", "US residents only"],
        places=[],
    )

    result = verdict([US_ONLY, contradiction])

    assert result.verdict == "doubtful"


def test_a_place_with_a_known_country_and_an_unknown_one_is_never_a_hard_no():
    mixed = make_restriction(places=["Chile", "Narnia"], quotes=["Chile or Narnia"])

    assert verdict([mixed]).verdict == "doubtful"


def test_the_same_restriction_with_only_known_places_is_a_hard_no():
    known = make_restriction(places=["Chile", "Bolivia"], quotes=["Chile or Bolivia"])

    assert verdict([known]).verdict == "not_eligible"


# --- doubtful ------------------------------------------------------------------------------
def test_no_restrictions_at_all_is_doubtful_with_a_question_for_the_recruiter():
    result = verdict([])

    assert result.verdict == "doubtful"
    assert "nothing about where" in result.reason
    assert result.recruiter_questions == ["Can this role be done from Argentina?"]


def test_an_inferred_restriction_that_excludes_the_country_can_only_make_it_doubtful():
    inferred_us = make_restriction(
        evidence_kind="inferred", quotes=["401k and US benefits"], places=["US"]
    )

    assert verdict([LATAM, inferred_us]).verdict == "doubtful"


def test_a_contradiction_is_doubtful_and_shows_both_quotes():
    contradiction = make_restriction(
        kind="modality",
        evidence_kind="contradictory",
        quotes=["100% remote", "hybrid in Las Condes"],
        places=[],
    )

    result = verdict([LATAM, contradiction])

    assert result.verdict == "doubtful"
    assert "100% remote" in result.quotes and "hybrid in Las Condes" in result.quotes
    assert result.recruiter_questions


def test_a_visa_requirement_is_not_compared_and_keeps_the_job_doubtful():
    # The profile does not record which visas a person holds.
    visa = make_restriction(kind="visa", quotes=["Must hold a valid B1/B2 visa"], places=[])

    result = verdict([LATAM, visa])

    assert result.verdict == "doubtful"
    assert "not checked" in result.reason
    assert result.quotes == ["Must hold a valid B1/B2 visa"]


def test_an_inferred_requirement_the_code_cannot_compare_is_only_a_warning():
    inferred = make_restriction(kind="visa", evidence_kind="inferred", quotes=[], places=[])

    result = verdict([LATAM, inferred])

    assert result.verdict == "eligible"
    assert "inferred" in result.warnings[0]


@pytest.mark.parametrize("place", ["Americas", "EMEA"])
def test_ambiguous_places_are_doubtful_not_eligible(place: str):
    result = verdict([make_restriction(places=[place], quotes=[f"Open to {place}"])])

    assert result.verdict == "doubtful"
    assert result.recruiter_questions == ["Is the role open to candidates living in Argentina?"]


def test_a_worldwide_scope_given_by_the_model_is_ambiguous_even_with_a_country_named():
    scoped = make_restriction(places=["Chile"], place_scope="worldwide", quotes=["Anywhere"])

    assert verdict([scoped]).verdict == "doubtful"


def test_an_unknown_profile_country_asks_the_user_instead_of_guessing():
    result = verdict([LATAM], constraints=Constraints())

    assert result.verdict == "doubtful"
    assert result.profile_questions == ["Which country do you live in?"]


@pytest.mark.parametrize("modality", ["hybrid", "onsite"])
def test_an_office_job_asks_for_office_areas_when_the_profile_has_none(modality: str):
    result = verdict([LATAM], work_modality=modality)

    assert result.verdict == "doubtful"
    assert result.profile_questions[0].startswith("Where can you go to an office?")


def test_an_explicit_location_that_excludes_the_country_wins_over_the_office_doubt():
    assert verdict([US_ONLY], work_modality="hybrid").verdict == "not_eligible"


def test_a_text_that_is_not_a_job_posting_is_doubtful():
    result = evaluate_eligibility(make_facts(is_job_posting=False), AR)

    assert result.verdict == "doubtful"
    assert "does not look like a job posting" in result.reason


def test_the_disclaimer_is_available_to_attach_to_every_card():
    assert "not legal advice" in DISCLAIMER


def test_an_ordinary_contract_type_is_a_badge_and_does_not_change_the_verdict():
    contractor = make_restriction(
        kind="payroll",
        quotes=["This is a long-term independent contractor engagement"],
        places=[],
    )

    result = verdict([LATAM, contractor])

    assert result.verdict == "eligible"
    assert result.warnings == [
        'Contract type: "This is a long-term independent contractor engagement"'
    ]


@pytest.mark.parametrize("phrase", ["W2 employees only", "Valid SSN required"])
def test_a_us_specific_payroll_phrase_asks_for_the_right_to_work_in_the_us(phrase: str):
    us_payroll = make_restriction(kind="payroll", quotes=[phrase], places=[])

    result = verdict([LATAM, us_payroll])

    assert result.verdict == "not_eligible"
    assert result.quotes == [phrase]
    assert "right to work in United States" in result.reason


def test_a_1099_contractor_is_a_badge_because_a_contractor_abroad_signs_a_w8ben():
    contract = make_restriction(kind="payroll", quotes=["1099 Contractor position"], places=[])

    result = verdict([LATAM, contract])

    assert result.verdict == "eligible"
    assert result.warnings == [
        'Contract type: "1099 Contractor position" (abroad, contractors usually sign a W-8BEN '
        "instead)"
    ]


def test_a_word_that_merely_contains_a_marker_is_not_us_payroll():
    unrelated = make_restriction(kind="payroll", quotes=["Pay in 10990 pesos"], places=[])

    assert verdict([LATAM, unrelated]).verdict == "eligible"


# --- "work from anywhere" ---------------------------------------------------------------------
ANYWHERE = make_restriction(
    quotes=["Work from anywhere"], places=["anywhere"], place_scope="worldwide"
)


def test_work_from_anywhere_alone_is_a_compatible_location():
    result = verdict([ANYWHERE])

    assert result.verdict == "eligible"
    assert "candidates anywhere" in result.reason
    assert result.quotes == ["Work from anywhere"]


def test_anywhere_with_the_places_left_empty_but_a_worldwide_scope_counts_too():
    scoped = make_restriction(quotes=["Work from anywhere"], places=[], place_scope="worldwide")

    assert verdict([scoped]).verdict == "eligible"


def test_anywhere_does_not_override_another_part_of_the_posting_that_excludes_the_country():
    assert verdict([ANYWHERE, US_ONLY]).verdict == "not_eligible"


def test_anywhere_still_needs_every_other_requirement_to_be_understood():
    visa = make_restriction(kind="visa", quotes=["Must hold a work visa"], places=[])

    assert verdict([ANYWHERE, visa]).verdict == "doubtful"


def test_anywhere_with_a_time_zone_is_still_eligible_with_a_warning():
    overlap = make_restriction(kind="timezone", quotes=["US Eastern overlap"], places=[])

    result = verdict([ANYWHERE, overlap])

    assert result.verdict == "eligible"
    assert result.warnings == ['Working hours: "US Eastern overlap"']


def test_an_inferred_anywhere_is_not_a_compatible_signal():
    inferred = make_restriction(
        evidence_kind="inferred", quotes=[], places=["anywhere"], place_scope="worldwide"
    )

    assert verdict([inferred]).verdict == "doubtful"


def test_anywhere_next_to_named_countries_is_not_a_pure_anywhere():
    mixed = make_restriction(
        quotes=["Anywhere, but mostly Chile"], places=["anywhere", "Chile"], place_scope="worldwide"
    )

    assert verdict([mixed]).verdict == "doubtful"


def test_a_location_with_no_places_and_no_worldwide_scope_says_nothing():
    vague = make_restriction(quotes=["Remote"], places=[], place_scope="not_applicable")

    assert verdict([vague]).verdict == "doubtful"


# --- what the source declares (Get on Board's remote work policy) ----------------------------
def declared(modality: str, offices: str = "", residence: str = "") -> Declared:
    return Declared("Get on Board", modality, offices, residence)


FULLY_REMOTE = declared("remote", residence="anywhere")
ONLY_CHILE = declared("remote", residence="Chile")
SEVERAL_INCLUDING_AR = declared("remote", residence="Chile, Argentina, Peru")
NEW_YORK = make_restriction(
    quotes=["Remote (New York - EST Time)"], places=["New York"], place_scope="countries"
)


def judged(restrictions, source: Declared, **facts):
    return evaluate_eligibility(make_facts(restrictions=restrictions, **facts), AR, source)


def test_fully_remote_with_a_silent_posting_is_eligible_and_cites_the_source():
    result = judged([], FULLY_REMOTE)

    assert result.verdict == "eligible"
    assert result.quotes == [
        "As listed on Get on Board: candidates can reside anywhere in the world"
    ]


@pytest.mark.parametrize(
    ("residence", "country", "opens"),
    [
        ("Sudamérica, Centroamérica", "AR", True),
        ("Sudamérica, Centroamérica", "CR", True),
        ("Sudamérica, Centroamérica", "ES", False),
        ("Sudamérica, North America", "ES", None),  # a region the table cannot read: no signal
    ],
)
def test_regions_the_source_declares_open_or_rule_out_like_countries(
    residence: str, country: str, opens: bool | None
):
    signal = read_declared(declared("remote", residence=residence), country)

    assert (signal.open if signal else None) == opens


def test_fully_remote_turns_a_place_it_cannot_read_into_a_note():
    result = judged([NEW_YORK], FULLY_REMOTE)

    assert result.verdict == "eligible"
    assert 'Place mentioned: "Remote (New York - EST Time)"' in result.warnings


def test_fully_remote_against_a_clear_exclusion_in_the_text_is_doubtful_never_a_no():
    result = judged([US_ONLY], FULLY_REMOTE)

    assert result.verdict == "doubtful"
    assert "You must live in any US state" in result.quotes
    assert any("anywhere in the world" in quote for quote in result.quotes)


@pytest.mark.parametrize("kind", ["citizenship", "work_authorization", "visa"])
def test_fully_remote_does_not_answer_what_no_one_abroad_can_meet(kind: str):
    requirement = make_restriction(kind=kind, quotes=["US citizens only"], places=["US"])

    result = judged([requirement], FULLY_REMOTE)

    assert result.verdict == "doubtful"  # the source's "anyone" against the text's "US only"
    assert "US citizens only" in result.quotes


def test_fully_remote_still_doubts_w2_payroll():
    w2 = make_restriction(kind="payroll", quotes=["W2 employees only"], places=[])

    assert judged([w2], FULLY_REMOTE).verdict == "doubtful"


def test_remote_for_a_list_that_includes_the_users_country_is_eligible():
    assert judged([], SEVERAL_INCLUDING_AR).verdict == "eligible"


def test_remote_only_for_other_countries_is_not_eligible():
    result = judged([], ONLY_CHILE)

    assert result.verdict == "not_eligible"
    assert result.quotes == ["As listed on Get on Board: candidates must reside in Chile"]
    assert "Argentina" in result.reason


def test_remote_only_for_other_countries_is_not_eligible_whatever_the_text_says():
    result = judged([LATAM], ONLY_CHILE)  # user decision: the employer's policy wins

    assert result.verdict == "not_eligible"
    assert "As listed on Get on Board: candidates must reside in Chile" in result.quotes


@pytest.mark.parametrize("modality", ["hybrid", "onsite"])
def test_an_office_in_another_country_is_not_eligible(modality: str):
    result = judged([], declared(modality, offices="Ecuador"))

    assert result.verdict == "not_eligible"
    assert "Ecuador" in result.reason


def test_an_office_in_the_users_country_needs_the_office_areas_to_judge_the_distance():
    result = judged([], declared("hybrid", offices="Argentina"))

    assert result.verdict == "doubtful"
    assert "office areas are not set" in result.reason


def test_a_source_that_declares_nothing_changes_nothing():
    assert judged([LATAM], declared("unknown")).verdict == "eligible"
    assert judged([], declared("unknown")).verdict == "doubtful"


# --- places left out -------------------------------------------------------------------------
NOT_BRAZIL = make_restriction(
    quotes=["Not open to candidates in Brazil"], places=["Brazil"], place_scope="countries"
)
BR = Constraints(country="BR")


def test_an_exclusion_read_as_a_plain_place_never_lets_in_the_country_it_leaves_out():
    assert verdict([LATAM, NOT_BRAZIL], BR).verdict == "doubtful"  # was eligible


def test_an_exclusion_never_rules_out_a_country_it_does_not_name():
    result = verdict([LATAM, NOT_BRAZIL])  # the user is in Argentina; was not_eligible

    assert result.verdict == "doubtful"
    assert "Not open to candidates in Brazil" in result.quotes
    assert result.recruiter_questions == ["Is the role open to candidates living in Argentina?"]


@pytest.mark.parametrize(
    "quote",
    [
        "Remote worldwide, except Argentina",
        "Remoto en LATAM, excepto Brasil",
        "Remoto para LATAM salvo Venezuela",
        "Remote in the Americas, excluding Cuba",
    ],
)
def test_every_exclusion_marker_keeps_the_job_doubtful(quote: str):
    excluding = make_restriction(quotes=[quote], places=["Latin America"])

    assert verdict([excluding]).verdict == "doubtful"


def test_excluyente_means_required_not_excluded():
    required = make_restriction(
        quotes=["Debes vivir en cualquier estado de USA (excluyente)"],
        places=["any US state"],
        place_scope="countries",
    )

    assert verdict([required]).verdict == "not_eligible"


def test_a_sentence_with_no_in_it_is_not_an_exclusion():
    anywhere = make_restriction(
        quotes=["No matter where you live"], places=["Anywhere"], place_scope="worldwide"
    )

    assert verdict([anywhere]).verdict == "eligible"


def test_a_source_open_to_anyone_does_not_turn_an_exclusion_into_a_note():
    result = evaluate_eligibility(
        make_facts(restrictions=[NOT_BRAZIL]), BR, declared("remote", residence="anywhere")
    )

    assert result.verdict == "doubtful"


# Excluded places the extraction names and the quotes confirm (phase 5).
LATAM_BUT_BRAZIL = make_restriction(
    quotes=["Remoto en LATAM, excepto Brasil"],
    places=["Latin America"],
    excluded_places=["Brasil"],
)


def test_a_named_exclusion_of_the_users_country_is_not_eligible():
    result = verdict([LATAM_BUT_BRAZIL], BR)

    assert result.verdict == "not_eligible"
    assert "leaves out Brasil" in result.reason
    assert result.quotes == ["Remoto en LATAM, excepto Brasil"]


def test_a_named_exclusion_of_another_country_lets_the_rest_of_the_restriction_decide():
    assert verdict([LATAM_BUT_BRAZIL]).verdict == "eligible"  # LATAM includes Argentina


def test_a_named_exclusion_does_not_open_a_place_that_does_not_include_the_user():
    eu_but_spain = make_restriction(
        quotes=["Remote in the EU, except Spain"], places=["EU"], excluded_places=["Spain"]
    )

    assert verdict([eu_but_spain]).verdict == "not_eligible"  # the EU never had Argentina


def test_an_exclusion_stated_alone_says_nothing_more_to_someone_it_does_not_leave_out():
    only_brazil_out = make_restriction(
        quotes=["this role is not open to candidates residing in Brazil"],
        places=[],
        excluded_places=["Brazil"],
    )

    assert verdict([LATAM, only_brazil_out]).verdict == "eligible"
    assert verdict([LATAM, only_brazil_out], BR).verdict == "not_eligible"


def test_a_place_listed_both_as_open_and_left_out_counts_as_left_out():
    confused = LATAM_BUT_BRAZIL.model_copy(update={"places": ["Latin America", "Brasil"]})

    assert verdict([confused]).verdict == "eligible"


def test_an_inferred_exclusion_of_the_users_country_is_only_a_doubt():
    inferred = LATAM_BUT_BRAZIL.model_copy(update={"evidence_kind": "inferred"})

    result = verdict([inferred], BR)

    assert result.verdict == "doubtful"
    assert result.recruiter_questions == ["Is the role open to candidates living in Brazil?"]


def test_an_excluded_place_the_code_cannot_read_keeps_the_job_doubtful():
    vague = LATAM_BUT_BRAZIL.model_copy(update={"excluded_places": ["some provinces"]})

    assert verdict([vague]).verdict == "doubtful"


def test_a_source_open_to_anyone_and_a_named_exclusion_of_the_user_contradict_each_other():
    result = evaluate_eligibility(make_facts(restrictions=[LATAM_BUT_BRAZIL]), BR, FULLY_REMOTE)

    assert result.verdict == "doubtful"  # both quotes are shown, with a question
    assert "Remoto en LATAM, excepto Brasil" in result.quotes


def test_a_source_open_to_anyone_and_a_named_exclusion_of_others_is_eligible():
    result = evaluate_eligibility(make_facts(restrictions=[LATAM_BUT_BRAZIL]), AR, FULLY_REMOTE)

    assert result.verdict == "eligible"


def test_a_place_named_after_a_country_does_not_match_that_country():
    new_mexico = make_restriction(
        quotes=["Must reside in Albuquerque, New Mexico"],
        places=["Albuquerque, New Mexico"],
        place_scope="countries",
    )

    assert verdict([new_mexico], Constraints(country="MX")).verdict == "doubtful"  # was eligible


# --- modality: the user says which ways of working they accept -------------------------------
REMOTE_ONLY = AR.model_copy(update={"accepted_modalities": ["remote"]})
HYBRID_QUOTE = "Modalidad híbrida: 3 días por semana en nuestra oficina de Palermo"
HYBRID = make_restriction(
    kind="modality", quotes=[HYBRID_QUOTE], places=[], place_scope="not_applicable"
)


def test_a_hybrid_job_stated_in_the_posting_is_not_eligible_for_someone_who_only_works_remotely():
    result = verdict([LATAM, HYBRID], REMOTE_ONLY, work_modality="hybrid")

    assert result.verdict == "not_eligible"
    assert result.quotes == [HYBRID_QUOTE]
    assert "hybrid" in result.reason and "remote" in result.reason


def test_an_office_job_whose_office_is_not_said_asks_the_recruiter_where():
    both = AR.model_copy(
        update={"accepted_modalities": ["remote", "hybrid"], "office_areas": [AREA_QUILMES_30]}
    )
    result = verdict([LATAM, HYBRID], both, work_modality="hybrid")

    assert result.verdict == "doubtful"
    assert "does not say where the office is" in result.reason
    assert result.recruiter_questions == ["Where exactly is the office?"]


def test_a_modality_only_inferred_by_the_model_never_rules_a_job_out():
    inferred = make_restriction(
        kind="modality", evidence_kind="inferred", quotes=[], places=[],
        place_scope="not_applicable",
    )  # fmt: skip
    assert verdict([LATAM, inferred], REMOTE_ONLY, work_modality="hybrid").verdict == "doubtful"
    assert verdict([LATAM], REMOTE_ONLY, work_modality="hybrid").verdict == "doubtful"


def test_a_posting_that_contradicts_itself_about_modality_stays_doubtful():
    contradictory = make_restriction(
        kind="modality", evidence_kind="contradictory",
        quotes=["100% remoto", HYBRID_QUOTE], places=[], place_scope="not_applicable",
    )  # fmt: skip
    result = verdict([LATAM, contradictory], REMOTE_ONLY, work_modality="hybrid")
    assert result.verdict == "doubtful"


def test_modalities_that_depend_on_where_you_live_never_rule_the_job_out():
    by_place = make_restriction(
        kind="modality",
        quotes=[
            "Buenos Aires: híbrido (2 veces por semana en oficina) - Flex",
            "Resto del país: 100% remoto",
        ],
        places=["Buenos Aires", "Resto del país"],
        place_scope="region",
    )

    result = verdict([LATAM, by_place], REMOTE_ONLY, work_modality="hybrid")

    assert result.verdict == "doubtful"
    assert "Resto del país: 100% remoto" in result.quotes
    assert "where you live" in result.reason


@pytest.mark.parametrize(
    ("quote", "modality"),
    [
        ("Modalidad híbrida | 2 días presenciales + 3 días remotos", "hybrid"),
        ("This is not a hybrid or remote position.", "onsite"),
    ],
)
def test_a_remote_word_inside_an_office_statement_does_not_offer_remote_work(
    quote: str, modality: str
):
    office = make_restriction(
        kind="modality", quotes=[quote], places=[], place_scope="not_applicable"
    )

    assert verdict([LATAM, office], REMOTE_ONLY, work_modality=modality).verdict == "not_eligible"


def test_without_accepted_modalities_in_the_profile_the_job_is_never_ruled_out_for_it():
    assert verdict([LATAM, HYBRID], AR, work_modality="hybrid").verdict == "doubtful"


def test_the_modality_the_source_declares_rules_the_job_out_too():
    facts = make_facts(restrictions=[LATAM], work_modality="remote")
    declared = Declared("Get on Board", "hybrid", "Argentina", "")
    result = evaluate_eligibility(facts, REMOTE_ONLY, declared)

    assert result.verdict == "not_eligible"
    assert result.quotes == ["As listed on Get on Board: hybrid job in Argentina"]


# --- citizenship, the right to work, a security clearance ------------------------------------
US_CITIZENS = make_restriction(
    kind="citizenship", quotes=["US citizens only"], places=["US"], place_scope="countries"
)
US_WORK = make_restriction(
    kind="work_authorization",
    quotes=["Must be authorized to work in the US"],
    places=["US"],
    place_scope="countries",
)
CLEARANCE = make_restriction(
    kind="citizenship",
    quotes=["requires an active TS/SCI clearance"],
    places=[],
    place_scope="not_applicable",
)


def test_a_citizenship_the_profile_does_not_hold_is_not_eligible():
    result = verdict([LATAM, US_CITIZENS])

    assert result.verdict == "not_eligible"
    assert result.quotes == ["US citizens only"]
    assert "United States citizenship" in result.reason


def test_any_citizenship_of_the_ones_asked_meets_it_regions_included():
    eu = make_restriction(
        kind="citizenship", quotes=["EU citizenship required"], places=["EU"], place_scope="region"
    )
    italian_too = AR.model_copy(update={"citizenships": ["AR", "IT"]})

    assert verdict([LATAM, eu], italian_too).verdict == "eligible"


def test_a_citizenship_never_meets_a_residence_restriction():
    eu_residents = make_restriction(
        quotes=["Candidates must reside in an EU country"], places=["EU"], place_scope="region"
    )
    italian_too = AR.model_copy(update={"citizenships": ["AR", "IT"]})

    assert verdict([eu_residents], italian_too).verdict == "not_eligible"


def test_unknown_citizenships_ask_the_user_instead_of_guessing():
    never_asked = AR.model_copy(update={"citizenships": None})

    result = verdict([LATAM, US_CITIZENS], never_asked)

    assert result.verdict == "doubtful"
    assert result.profile_questions == ["Which citizenships do you hold?"]


def test_the_right_to_work_somewhere_the_profile_does_not_list_is_not_eligible():
    result = verdict([LATAM, US_WORK])

    assert result.verdict == "not_eligible"
    assert "right to work in United States" in result.reason


def test_a_citizen_may_always_work_in_their_own_country():
    american = Constraints(country="AR", citizenships=["US"], work_authorizations=None)

    assert verdict([LATAM, US_WORK], american).verdict == "eligible"


def test_unknown_work_authorizations_ask_the_user():
    never_asked = AR.model_copy(update={"work_authorizations": None})

    result = verdict([LATAM, US_WORK], never_asked)

    assert result.verdict == "doubtful"
    assert result.profile_questions == ["Are you authorized to work in United States?"]


def test_a_right_to_work_in_an_unnamed_country_asks_the_recruiter():
    vague = make_restriction(
        kind="work_authorization",
        quotes=["Applicants must be currently authorized to work in the country of this job"],
        places=["the country of this job"],
        place_scope="countries",
    )

    result = verdict([LATAM, vague])

    assert result.verdict == "doubtful"
    assert result.recruiter_questions and not result.profile_questions


def test_a_clearance_asks_the_user_when_the_profile_does_not_say():
    result = verdict([LATAM, CLEARANCE])

    assert result.verdict == "doubtful"
    assert result.profile_questions == ["Do you hold an active security clearance?"]


@pytest.mark.parametrize(("holds", "expected"), [(False, "not_eligible"), (True, "eligible")])
def test_a_clearance_is_compared_once_the_profile_says(holds: bool, expected: str):
    answered = AR.model_copy(update={"security_clearance": holds})

    assert verdict([LATAM, CLEARANCE], answered).verdict == expected


def test_a_met_requirement_is_not_a_place_the_user_may_work_from():
    # "Authorized to work in Argentina" says who may be hired, not where the work is done.
    ar_work = US_WORK.model_copy(
        update={"quotes": ["Must be authorized to work in Argentina"], "places": ["Argentina"]}
    )

    assert verdict([ar_work]).verdict == "doubtful"


def test_an_inferred_citizenship_is_only_a_warning():
    hint = US_CITIZENS.model_copy(update={"evidence_kind": "inferred"})

    assert verdict([LATAM, hint]).verdict == "eligible"


def test_a_requirement_the_posting_contradicts_is_never_a_no():
    open_to_all = US_CITIZENS.model_copy(
        update={
            "evidence_kind": "contradictory",
            "quotes": ["US citizens only", "Open to all nationalities"],
            "places": [],
        }
    )

    assert verdict([LATAM, US_CITIZENS, open_to_all]).verdict == "doubtful"


def test_a_requirement_that_leaves_places_out_is_doubtful_whoever_the_user_is():
    # The places come back as "US" although the employer is excluding them.
    not_us = US_CITIZENS.model_copy(update={"quotes": ["Not open to US citizens"]})

    assert verdict([LATAM, not_us]).verdict == "doubtful"


def test_unknown_citizenships_never_rule_out_the_right_to_work_somewhere():
    # The authorizations list counts only permits besides citizenships, so the person might be
    # a citizen there.
    no_permits_unknown_citizenship = Constraints(
        country="AR", citizenships=None, work_authorizations=[]
    )

    result = verdict([LATAM, US_WORK], no_permits_unknown_citizenship)

    assert result.verdict == "doubtful"
    assert result.profile_questions == ["Which citizenships do you hold?"]


# --- offices and the person's office areas ---------------------------------------------------
BUENOS_AIRES = make_place("Buenos Aires", "PPLC", "AR", "07", -34.61315, -58.37723)
PALERMO = make_place("Palermo", "PPLX", "AR", "07/02014", -34.58856, -58.43053)
LA_PLATA = make_place("La Plata", "PPLA", "AR", "01/06441", -34.92145, -57.95453)
ROSARIO = make_place("Rosario", "PPLA2", "AR", "21/82084", -32.94682, -60.63932)
SANTIAGO = make_place("Santiago", "PPLC", "CL", "12/131/13101", -33.45694, -70.64827)
HYBRID_AR = AR.model_copy(
    update={"accepted_modalities": ["remote", "hybrid"], "office_areas": [AREA_QUILMES_30]}
)
AREA_PALERMO_ONLY = OfficeArea(label="Palermo, CABA, AR", place=PALERMO, radius_km=0)


def _at(
    *offices: JobOffice,
    office_places: tuple[str, ...] = (),
    countries: dict[str, str] | None = None,
) -> JobPlaces:
    return JobPlaces(list(offices), frozenset(office_places), countries or {})


def _office(place, precision: Precision = "city", declared=True, verified=True) -> JobOffice:
    return JobOffice(place.name, place, precision, place.country_code, declared, verified)


def located(restrictions, constraints, places: JobPlaces, source=None, **facts):
    return evaluate_eligibility(
        make_facts(restrictions=restrictions, **facts), constraints, source, places
    )


def test_an_office_within_the_areas_is_a_compatible_location_and_shows_the_distance():
    result = located([], HYBRID_AR, _at(_office(PALERMO, "precise")), declared("hybrid"))

    assert result.verdict == "eligible"
    assert "within your office areas" in result.reason
    assert result.warnings == ["Office: 22 km from Quilmes, Buenos Aires, AR"]


def test_a_stated_office_job_out_of_reach_is_ruled_out_with_the_distance():
    hybrid = located([], HYBRID_AR, _at(_office(SANTIAGO)), declared("hybrid", offices="Chile"))
    far = located([HYBRID], HYBRID_AR, _at(_office(ROSARIO)), work_modality="hybrid")

    # Another country: the source's office country already rules it out, as before.
    assert hybrid.verdict == "not_eligible"
    assert far.verdict == "not_eligible"
    assert "Rosario" in far.reason and "outside your office areas" in far.reason
    assert far.quotes == [HYBRID_QUOTE]


def test_an_office_out_of_reach_never_rules_out_a_job_only_the_model_calls_hybrid():
    result = located([LATAM], HYBRID_AR, _at(_office(ROSARIO)), work_modality="hybrid")

    assert result.verdict == "doubtful"
    assert result.recruiter_questions == ["Is the job remote, or must I go to the office?"]


def test_a_remote_only_user_is_never_asked_for_office_areas():
    # The model reads the job as hybrid, the posting never states it: ask the recruiter, and
    # never ask someone who works only remotely where they would go to an office.
    remote_only = AR.model_copy(update={"accepted_modalities": ["remote"]})

    result = located([LATAM], remote_only, _at(_office(ROSARIO)), work_modality="hybrid")

    assert result.verdict == "doubtful"
    assert "your profile accepts only remote work" in result.reason
    assert result.recruiter_questions == ["Is the job remote, or must I go to the office?"]
    assert result.profile_questions == []


def test_a_city_office_just_beyond_the_radius_is_a_question_not_a_no():
    # La Plata's centre is 35 km from Quilmes: with 30 km accepted, its office may be closer.
    result = located([HYBRID], HYBRID_AR, _at(_office(LA_PLATA)), work_modality="hybrid")

    assert result.verdict == "doubtful" and "about 35 km away" in result.reason


def test_a_city_office_around_a_place_accepted_whole_asks_which_part():
    only_palermo = HYBRID_AR.model_copy(update={"office_areas": [AREA_PALERMO_ONLY]})

    result = located([HYBRID], only_palermo, _at(_office(BUENOS_AIRES)), work_modality="hybrid")

    assert result.verdict == "doubtful"
    assert "not which part" in result.reason
    assert result.recruiter_questions == ["Where exactly is the office?"]


def test_a_remote_job_ignores_offices():
    result = located([LATAM], HYBRID_AR, _at(_office(LA_PLATA)), work_modality="remote")

    assert result.verdict == "eligible" and result.warnings == []


# --- places of location restrictions ---------------------------------------------------------
LIVE_IN_SANTIAGO = make_restriction(
    quotes=["Debes vivir en Santiago"], places=["Santiago"], place_scope="countries"
)
IN_LAS_CONDES = make_restriction(
    quotes=["La modalidad híbrida que ofrecemos, ubicada en Las Condes"],
    places=["Las Condes"],
    place_scope="countries",
)
LAS_CONDES = make_place("Las Condes", "ADM3", "CL", "12/131/13114", -33.41611, -70.58417)
CL = Constraints(country="CL", citizenships=["CL"], work_authorizations=["CL"])


def test_a_city_the_table_cannot_read_is_a_question_never_a_no():
    # Measured: none of the cities restrictions named was where to live. Unread, safe side.
    result = located([LIVE_IN_SANTIAGO], AR, _at())

    assert result.verdict == "doubtful"
    assert result.recruiter_questions == ["Is the role open to candidates living in Argentina?"]


def test_the_office_named_by_a_restriction_is_measured_not_read_as_a_residence():
    # BC Tecnología: a company template names Las Condes in a job declared in Buenos Aires.
    places = _at(
        _office(BUENOS_AIRES),
        _office(LAS_CONDES, "precise", declared=False),
        office_places=("Las Condes",),
    )

    result = located(
        [IN_LAS_CONDES],
        HYBRID_AR,
        places,
        declared("hybrid", offices="Argentina"),
        work_modality="hybrid",
    )

    assert result.verdict == "eligible"
    assert result.warnings == ["Office: ~16 km from Quilmes, Buenos Aires, AR"]


def test_a_restriction_keeps_its_other_places_when_one_is_the_office():
    both = make_restriction(quotes=["Híbrido en Las Condes, Chile"], places=["Las Condes", "Chile"])
    places = _at(_office(LAS_CONDES, "precise", declared=False), office_places=("Las Condes",))

    result = located([both], HYBRID_AR, places, work_modality="hybrid")

    assert result.verdict == "not_eligible" and "limited to Chile" in result.reason


def test_a_country_the_table_lacks_is_read_from_geonames():
    japan = make_restriction(quotes=["Japan only"], places=["Japan"], place_scope="countries")

    placed = located([japan], AR, _at(countries={"Japan": "JP"}))
    unplaced = located([japan], AR, _at())

    assert placed.verdict == "not_eligible" and "Japan" in placed.reason
    assert unplaced.verdict == "doubtful"
