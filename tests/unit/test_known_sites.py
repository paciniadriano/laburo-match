from src.config.data.known_sites import is_known_site


def test_the_blocked_portals_are_recognised_in_any_country_domain():
    for url in (
        "https://ar.linkedin.com/jobs/view/senior-front-end-developer",
        "https://www.linkedin.com/jobs/view/1",
        "https://ar.indeed.com/viewjob?jk=ceee8c25c352ab4a",
        "https://www.indeed.com.ar/viewjob?jk=1",
        "https://www.bumeran.com.ar/empleos/x.html",
        "https://www.zonajobs.com.ar/empleos/x.html",
        "https://ar.computrabajo.com/oferta-de-trabajo/x",
    ):
        assert is_known_site(url), url


def test_other_hosts_are_not_blocked_even_if_a_blocked_name_is_in_the_path_or_query():
    for url in (
        "https://boards.greenhouse.io/acme/jobs/1",
        "https://bebee.com/ar/jobs/linkedin-indeed-developer",
        "https://example.com/apply?ref=https://www.linkedin.com/jobs/1",
        "https://notlinkedin.com/jobs/1",
    ):
        assert not is_known_site(url), url


def test_a_malformed_url_is_not_a_known_site():
    assert not is_known_site("")
    assert not is_known_site("not a url")
