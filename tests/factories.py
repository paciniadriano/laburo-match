"""Small builders so each test states only what it cares about."""

from typing import Any

from src.models.cv_profile import (
    CvExperience,
    CvLanguage,
    CvOtherItem,
    CvProfileDraft,
    CvSkill,
)
from src.models.job_facts import Flag, JobFacts, Requirement, Restriction
from src.models.profile_update import (
    ConstraintsChange,
    ExclusionsChange,
    PreferencesChange,
    ProfileDiff,
    WritingStyleChange,
)


def make_restriction(**changes: Any) -> Restriction:
    base: dict[str, Any] = {
        "kind": "location",
        "evidence_kind": "explicit",
        "quotes": ["Remote within Latin America"],
        "places": ["Latin America"],
        "place_scope": "region",
        "excluded_places": [],
    }
    return Restriction(**{**base, **changes})


def make_facts(**changes: Any) -> JobFacts:
    base: dict[str, Any] = {
        "is_job_posting": True,
        "language": "en",
        "work_modality": "remote",
        "restrictions": [],
        "office_locations": [],
        "apply_email": "",
        "requirements": [],
        "seniority": [],
        "flags": [],
    }
    return JobFacts(**{**base, **changes})


def make_requirement(**changes: Any) -> Requirement:
    base: dict[str, Any] = {
        "text": "React",
        "quote": "",
        "type": "skill",
        "required": "required",
        "min_years": 0,
        "qualifier": "",
        "language": "",
        "cefr": "",
        "education_level": "",
        "equivalent_experience_ok": False,
    }
    return Requirement(**{**base, **changes})


def make_flag(**changes: Any) -> Flag:
    return Flag(**{"kind": "works_for_client", "quote": "", **changes})


def gob_item(external_id: str = "job-1", **attributes: Any) -> dict[str, Any]:
    """One item of a Get on Board jobs response, in the shape the real API returns."""
    base: dict[str, Any] = {
        "title": "Frontend Engineer",
        "description_headline": "Requirements",
        "description": "<div>React experience</div><ul><li>TypeScript</li></ul>",
        "projects": "<div>We build payments.</div>",
        "functions": "<ul><li>Build UIs</li></ul>",
        "desirable": "<div>GraphQL</div>",
        "benefits": "<ul><li>Remote work</li></ul>",
        "remote_modality": "fully_remote",
        "countries": ["Chile"],
        "lang": "es",
        "published_at": 1795535105,
        "company": {"data": {"id": "acme", "type": "company", "attributes": {"name": "Acme"}}},
    }
    return {
        "id": external_id,
        "type": "job",
        "attributes": {**base, **attributes},
        "links": {"public_url": f"https://www.getonbrd.com/jobs/{external_id}"},
    }


def gob_page(items: list[Any], page: int = 1, total_pages: int = 1) -> dict[str, Any]:
    return {"data": items, "meta": {"page": page, "per_page": 120, "total_pages": total_pages}}


def make_source_job(external_id: str, title: str = "Frontend Engineer", **changes: Any) -> Any:
    """A normalized job as a source adapter would return it. Each one is a different opening
    (its own employer) unless a test says otherwise. Posted a day before `clock.now()`, never on
    a fixed date, which the max-age filter would leave out once the calendar passed it."""
    from datetime import timedelta

    from src.core import clock
    from src.sources.base import SourceJob

    base: dict[str, Any] = {
        "source": "getonbrd",
        "external_id": external_id,
        "title": title,
        "company": f"Company {external_id}",
        "url": f"https://www.getonbrd.com/jobs/{external_id}",
        "apply_url": f"https://www.getonbrd.com/jobs/{external_id}",
        "location_text": "Remote",
        "body": f"[description]\nWork on {title}",
        "language": "en",
        "posted_at": clock.now() - timedelta(days=1),
    }
    return SourceJob(**{**base, **changes})


async def queue_run(sessions: Any, jobs: int, job_changes: Any = None) -> tuple[Any, Any]:
    """A committed run for the seeded sample user with `jobs` pending jobs.

    Returns (user_id, run_id). Job `n` has external id `job-n` and title `Role n`;
    `job_changes(n)` may return extra `make_source_job` arguments for it. For tests that use
    the `committed_sessions` fixture, which needs data that other connections can see.
    """
    import json
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4

    from src.app.jobs.store import upsert_shared_jobs
    from src.app.profile.seed import seed_sample_profile
    from src.db.models import RunJob, SearchRun
    from tests.conftest import SAMPLE_CV, SAMPLE_EVIDENCE

    now = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
    async with sessions() as session:
        sample = json.loads(SAMPLE_EVIDENCE.read_text())
        user_id = (
            await seed_sample_profile(session, sample, SAMPLE_CV.read_bytes(), max_job_age_days=30)
        ).user_id
        source_jobs = [
            make_source_job(
                f"job-{n}", title=f"Role {n}", **(job_changes(n) if job_changes else {})
            )
            for n in range(jobs)
        ]
        candidates = await upsert_shared_jobs(session, source_jobs, now)
        run = SearchRun(
            id=uuid4(), user_id=user_id, kind="search", expires_at=now + timedelta(hours=24)
        )
        session.add(run)
        await session.flush()
        for position, candidate in enumerate(candidates, start=1):
            session.add(
                RunJob(run_id=run.id, job_id=candidate.job_id, user_id=user_id, position=position)
            )
        await session.commit()
        return user_id, run.id


def sample_reading() -> CvProfileDraft:
    """What a model could answer for the fictional sample CV, with one personal item."""
    return CvProfileDraft(
        cv_language="en",
        experiences=[
            CvExperience(
                title="Senior Frontend Engineer",
                company="Nimbus Logistics",
                start="2022-03",
                end="present",
                quote="Senior Frontend Engineer · Nimbus Logistics (remote)",
                technologies=[],
            ),
            CvExperience(
                title="Frontend Developer",
                company="Pampa Fintech",
                start="2019-06",
                end="2022-02",
                quote="Frontend Developer · Pampa Fintech",
                technologies=[],
            ),
        ],
        skills=[
            CvSkill(
                name="React",
                strength="detailed",
                quote="Built a shared component library in React and TypeScript",
                used_in_experiences=[0, 1],
                used_in_other=[],
            ),
            CvSkill(
                name="Docker",
                strength="weak",
                quote="Docker (basic)",
                used_in_experiences=[],
                used_in_other=[],
            ),
        ],
        other_items=[
            CvOtherItem(
                kind="other",
                name="Identity",
                start="",
                end="",
                level="",
                status="",
                quote="DNI 12.345.678",
                technologies=[],
            ),
        ],
        languages=[
            CvLanguage(
                language="en",
                name="English",
                stated_level="C1",
                certificate="Cambridge C1 Advanced",
                cefr_estimate="C1",
                quote="English: C1 (Cambridge C1 Advanced, 2018)",
            ),
        ],
        suggested_target_roles=["Senior Frontend Engineer"],
        suggested_seniority="senior",
        stated_location="Rosario, Santa Fe, Argentina",
        stated_citizenships=["AR", "IT"],
    )


def example_studio_reading() -> CvProfileDraft:
    """A reading of `CV_PAGE`: one ongoing job."""
    return CvProfileDraft(
        cv_language="en",
        experiences=[
            CvExperience(
                title="Frontend Engineer",
                company="Example Studio",
                start="2020-01",
                end="present",
                quote="Frontend Engineer at Example Studio",
                technologies=[],
            )
        ],
        skills=[],
        other_items=[],
        languages=[],
        suggested_target_roles=[],
        suggested_seniority="",
        stated_location="",
        stated_citizenships=[],
    )


def make_diff(**sections: Any) -> ProfileDiff:
    """A diff that changes nothing, except the fields given per section:
    `make_diff(constraints={"country": "AR"}, ongoing_confirmed=["E3"])`."""
    blocks = {
        "constraints": ConstraintsChange,
        "preferences": PreferencesChange,
        "exclusions": ExclusionsChange,
        "writing_style": WritingStyleChange,
    }
    fields: dict[str, Any] = {
        name: model(**{field: None for field in model.model_fields} | sections.pop(name, {}))
        for name, model in blocks.items()
    }
    lists = (
        "language_levels",
        "ongoing_confirmed",
        "jobs_ended",
        "education_status",
        "evidence_added",
    )
    fields |= {name: sections.pop(name, []) for name in (*lists, "not_understood")}
    fields["about"] = sections.pop("about", None)
    assert not sections, f"unknown diff parts: {sorted(sections)}"
    return ProfileDiff(**fields)


def make_place(
    name: str, code: str, country: str, admins: str, lat: float, lon: float, population: int = 0
) -> Any:
    """A GeoNames place; `admins` is the code path "admin1/admin2/admin3"."""
    from src.models.place import Place

    admin1, admin2, admin3 = (admins.split("/") + ["", "", ""])[:3]
    return Place(
        geonameid=abs(hash((name, code, lat, lon))) % 10_000_000,
        name=name,
        feature_code=code,
        country_code=country,
        admin1=admin1,
        admin2=admin2,
        admin3=admin3,
        lat=lat,
        lon=lon,
        population=population,
    )
