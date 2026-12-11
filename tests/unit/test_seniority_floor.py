"""The user's seniority floor: the levels a title names, and the prefilter that reads them."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.app.jobs.candidate import Candidate
from src.app.search.prefilter import below_seniority
from src.app.search.selection import select_for_screening
from src.config.data.seniority import title_levels

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _job(title: str) -> Candidate:
    return Candidate(uuid4(), title, NOW - timedelta(days=1))


@pytest.mark.parametrize(
    ("title", "levels"),
    [
        ("Junior Software Engineer (Argentina)", {"junior"}),
        ("Remote Junior Full-Stack Engineer — Fintech Platform", {"junior"}),
        ("Dev Full Stack Júnior+ com Autonomia, Impacto em Produção", {"junior"}),
        ("Jr/SSr Fullstack Java Developer", {"junior", "mid"}),
        # "Semi Senior" holds "Senior": it is one level, mid.
        ("Desarrollador Semi Senior Vue y C# (.NET)", {"mid"}),
        ("Desarrollador Backend Java Semisenior - Azure", {"mid"}),
        ("Mid-Senior Full-Stack Engineer (Java /Python + React)", {"mid", "senior"}),
        ("Developer Fullstack Ssr/sr (Java y Angular)", {"mid", "senior"}),
        ("Desenvolvedor Pleno React", {"mid"}),
        ("Sr. Node.js/Next.js Full-Stack Engineer", {"senior"}),
        ("Pasante de Desarrollo", {"intern"}),
        ("Tech Lead", {"lead"}),
        # "Associate" means junior at some employers and a plain employee at others.
        ("Full Stack Web Developer - Associate", set()),
        ("Software Engineer", set()),
        ("Senior Agentic Ai & Conversational Systems Engineer", {"senior"}),
    ],
)
def test_a_title_names_its_levels(title: str, levels: set[str]):
    assert title_levels(title) == levels


@pytest.mark.parametrize(
    ("title", "floor", "left_out"),
    [
        ("Junior Software Engineer", "mid", True),
        ("Trainee Developer", "junior", True),
        # A title that also names a level the user wants stays.
        ("Jr/SSr Fullstack Developer", "mid", False),
        ("Desarrollador Semi Senior", "senior", True),
        ("Mid-Senior Full-Stack Engineer", "senior", False),
        # A title that names no level always stays.
        ("Software Engineer", "senior", False),
        ("Junior Software Engineer", "junior", False),
    ],
)
def test_a_job_is_left_out_only_when_every_level_its_title_names_is_below_the_floor(
    title: str, floor, left_out: bool
):
    assert below_seniority(_job(title), floor) is left_out


def test_no_floor_leaves_nothing_out():
    assert not below_seniority(_job("Junior Software Engineer"), None)


def test_the_search_discards_it_with_its_reason_before_any_llm_call():
    junior, senior = _job("Junior Frontend Engineer"), _job("Senior Frontend Engineer")

    selection = select_for_screening(
        [junior, senior], ("Frontend Engineer",), NOW, 30, limit=10, min_seniority="mid"
    )

    assert selection.to_screen == [senior]
    assert selection.discarded == [(junior, "below_seniority")]
