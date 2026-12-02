from src.app.jobs.verify import verify_facts
from tests.factories import make_facts, make_flag, make_requirement, make_restriction

POSTING = """We are hiring a frontend engineer.
Remote within Latin America. Candidates must be
US citizens. Send your CV to jobs@acme.io"""


def test_a_quote_that_appears_in_the_posting_is_kept():
    facts = make_facts(restrictions=[make_restriction(quotes=["Remote within Latin America"])])

    result = verify_facts(facts, POSTING)

    assert result.facts.restrictions[0].quotes == ["Remote within Latin America"]
    assert result.quotes_dropped == 0


def test_a_quote_spanning_a_line_break_still_matches():
    facts = make_facts(restrictions=[make_restriction(quotes=["Candidates must be US citizens"])])

    assert verify_facts(facts, POSTING).facts.restrictions[0].quotes != []


def test_an_invented_quote_is_dropped_and_the_restriction_loses_its_hard_verdict():
    facts = make_facts(restrictions=[make_restriction(quotes=["Only residents of Chile"])])

    result = verify_facts(facts, POSTING)

    restriction = result.facts.restrictions[0]
    assert restriction.quotes == []
    assert restriction.evidence_kind == "inferred"  # can only make the job doubtful now
    assert (result.quotes_dropped, result.restrictions_downgraded) == (1, 1)


def test_a_slightly_altered_quote_is_not_accepted():
    facts = make_facts(restrictions=[make_restriction(quotes=["Remote in Latin America"])])

    assert verify_facts(facts, POSTING).facts.restrictions[0].evidence_kind == "inferred"


def test_an_inferred_restriction_without_quotes_stays_inferred_and_is_not_counted():
    facts = make_facts(restrictions=[make_restriction(evidence_kind="inferred", quotes=[])])

    result = verify_facts(facts, POSTING)

    assert result.facts.restrictions[0].evidence_kind == "inferred"
    assert result.restrictions_downgraded == 0


def test_a_contradiction_needs_two_real_quotes():
    both = make_restriction(
        kind="modality",
        evidence_kind="contradictory",
        quotes=["Remote within Latin America", "Candidates must be US citizens"],
    )
    one_fake = both.model_copy(update={"quotes": ["Remote within Latin America", "Office in Lima"]})

    assert (
        verify_facts(make_facts(restrictions=[both]), POSTING).facts.restrictions[0].evidence_kind
        == "contradictory"
    )
    downgraded = verify_facts(make_facts(restrictions=[one_fake]), POSTING)
    assert downgraded.facts.restrictions[0].evidence_kind == "inferred"
    assert downgraded.facts.restrictions[0].quotes == ["Remote within Latin America"]


def test_an_email_in_the_posting_is_kept():
    result = verify_facts(make_facts(apply_email="jobs@acme.io"), POSTING)

    assert result.facts.apply_email == "jobs@acme.io"
    assert result.email_rejected is False


def test_an_email_not_in_the_posting_is_rejected():
    result = verify_facts(make_facts(apply_email="hr@other.com"), POSTING)

    assert result.facts.apply_email == ""
    assert result.email_rejected is True


def test_a_malformed_email_is_rejected_even_if_the_text_contains_it():
    result = verify_facts(make_facts(apply_email="not-an-email"), "write to not-an-email please")

    assert result.facts.apply_email == ""
    assert result.email_rejected is True


def test_no_email_is_not_a_rejection():
    assert verify_facts(make_facts(apply_email=""), POSTING).email_rejected is False


CLIENT_POSTING = """Buscamos para uno de nuestros clientes un Frontend Developer.
Remoto en LATAM, excepto Brasil. Requisitos: 3+ años de React."""


def test_an_excluded_place_named_by_a_verified_quote_is_kept():
    restriction = make_restriction(
        quotes=["Remoto en LATAM, excepto Brasil."], excluded_places=["Brasil"]
    )

    result = verify_facts(make_facts(restrictions=[restriction]), CLIENT_POSTING)

    assert result.facts.restrictions[0].excluded_places == ["Brasil"]
    assert result.excluded_places_dropped == 0


def test_an_excluded_place_no_verified_quote_names_is_dropped():
    # The model may translate or invent: only the posting's own words exclude anyone.
    restriction = make_restriction(
        quotes=["Remoto en LATAM, excepto Brasil."], excluded_places=["Brazil", "Peru"]
    )

    result = verify_facts(make_facts(restrictions=[restriction]), CLIENT_POSTING)

    assert result.facts.restrictions[0].excluded_places == []
    assert result.excluded_places_dropped == 2


def test_an_excluded_place_needs_its_quote_to_survive_verification():
    restriction = make_restriction(quotes=["Not open to Brasil"], excluded_places=["Brasil"])

    result = verify_facts(make_facts(restrictions=[restriction]), CLIENT_POSTING)

    assert result.facts.restrictions[0].excluded_places == []


def test_a_requirement_keeps_its_place_but_loses_an_invented_quote():
    real = make_requirement(text="3+ years of React", quote="3+ años de React", min_years=3)
    invented = make_requirement(text="Node.js", quote="Experiencia en Node.js")

    result = verify_facts(make_facts(requirements=[real, invented]), CLIENT_POSTING)

    assert [r.quote for r in result.facts.requirements] == ["3+ años de React", ""]
    assert result.facts.requirements[1].text == "Node.js"  # it can only lower the fit
    assert result.requirement_quotes_dropped == 1


def test_a_flag_without_a_verified_quote_is_dropped():
    real = make_flag(quote="Buscamos para uno de nuestros clientes")
    invented = make_flag(quote="Staff augmentation for a US bank")

    result = verify_facts(make_facts(flags=[real, invented]), CLIENT_POSTING)

    assert result.facts.flags == [real]
    assert result.flags_dropped == 1
