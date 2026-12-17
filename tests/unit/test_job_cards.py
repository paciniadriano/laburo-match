"""What a card adds from the job itself: how the person is hired and where its link goes."""

import pytest

from src.app.screening.cards import apply_site, title_only_card
from src.db.models import Job


@pytest.mark.parametrize(
    ("url", "site"),
    [
        ("https://www.jobleads.com/ar/job/123?x=1", "jobleads.com"),
        ("https://ar.linkedin.com/jobs/view/1", "ar.linkedin.com"),
        ("https://www.getonbrd.com/jobs/frontend", "getonbrd.com"),
        ("", ""),
    ],
)
def test_the_site_is_read_from_the_link_itself(url: str, site: str):
    assert apply_site(url) == site


def _job(employment_type: str) -> Job:
    return Job(
        source="google_jobs",
        title="Frontend",
        company="Acme",
        url="https://www.google.com/x",
        apply_url="https://www.bebee.com/job/1",
        employment_type=employment_type,
    )


@pytest.mark.parametrize(
    ("employment_type", "badges"),
    [("part_time", ["Part time"]), ("freelance", ["Freelance"]), ("full_time", [])],
)
def test_a_job_that_is_not_full_time_says_so_on_its_card(employment_type: str, badges: list):
    card = title_only_card(_job(employment_type), "saved", no_longer_listed=False)

    assert (card.badges, card.apply_site) == (badges, "bebee.com")
