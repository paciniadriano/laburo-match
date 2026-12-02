import json
from datetime import UTC, datetime
from pathlib import Path

from src.core import clock
from src.sources.base import SourceQuery
from src.sources.getonbrd import RECORDINGS, GetOnBoardReplay, recorded_pages
from tests.factories import gob_item

QUERY = SourceQuery(max_jobs=500)


async def test_every_recorded_job_parses_so_the_adapter_understands_the_real_api_shape():
    result = await GetOnBoardReplay().fetch(QUERY)

    recorded_ids = {
        item["id"]
        for page in recorded_pages(RECORDINGS / "programming")
        for item in json.loads(page.read_text())["data"]
    }
    assert result.jobs and len(result.jobs) == len(recorded_ids)
    assert result.warnings == []  # no malformed job among the real ones
    for job in result.jobs:
        assert job.url.startswith("https://www.getonbrd.com/jobs/")  # attribution link
        assert job.title and job.company and job.language
        assert "[description]" in job.body
        assert "<" not in job.body  # HTML never reaches the LLM


async def test_recorded_hybrid_and_on_site_jobs_carry_their_declared_office():
    result = await GetOnBoardReplay().fetch(QUERY)

    office_work = [job for job in result.jobs if job.modality in ("hybrid", "onsite")]
    assert office_work and all(job.office_text for job in office_work)
    assert all(job.office_text == "" for job in result.jobs if job.modality == "remote")
    assert any(job.office_text == "Santiago, Chile" for job in office_work)


async def test_the_newest_recorded_job_reads_as_published_now_and_relative_ages_are_kept():
    recorded = (await GetOnBoardReplay().fetch(QUERY)).jobs
    far_future = datetime(2027, 6, 1, 12, 0, tzinfo=UTC)

    with clock.freeze(far_future):
        shifted = (await GetOnBoardReplay().fetch(QUERY)).jobs

    dates = [job.posted_at for job in shifted if job.posted_at]
    assert max(dates) == far_future
    original = [job.posted_at for job in recorded if job.posted_at]
    # Every job moved by the same amount: the gaps between them are untouched.
    gaps_before = sorted(max(original) - d for d in original)
    gaps_after = sorted(max(dates) - d for d in dates)
    assert gaps_before == gaps_after


async def test_max_jobs_limits_the_replay():
    result = await GetOnBoardReplay().fetch(SourceQuery(max_jobs=5))

    assert len(result.jobs) == 5


def _page(directory: Path, number: int, *ids: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"data": [gob_item(i) for i in ids], "meta": {"page": number}}
    (directory / f"page-{number}.json").write_text(json.dumps(payload))


async def test_every_page_is_served_in_order_and_a_job_on_two_pages_is_kept_once(tmp_path: Path):
    for number, ids in ((1, ("a", "b")), (2, ("b", "c")), (10, ("d",))):
        _page(tmp_path / "programming", number, *ids)

    pages = recorded_pages(tmp_path / "programming")
    jobs = (await GetOnBoardReplay(tmp_path).fetch(QUERY)).jobs

    assert [p.name for p in pages] == ["page-1.json", "page-2.json", "page-10.json"]
    assert [job.external_id for job in jobs] == ["a", "b", "c", "d"]


async def test_the_replay_serves_the_categories_of_the_roles_and_skips_unrecorded_ones(
    tmp_path: Path,
):
    _page(tmp_path / "programming", 1, "dev")
    _page(tmp_path / "sysadmin-devops-qa", 1, "qa")
    _page(tmp_path / "design-ux", 1, "ux")

    frontend = await GetOnBoardReplay(tmp_path).fetch(
        SourceQuery(max_jobs=50, target_roles=("Frontend Developer",))
    )
    qa_and_data = await GetOnBoardReplay(tmp_path).fetch(
        SourceQuery(max_jobs=50, target_roles=("QA Engineer", "Data Analyst"))
    )

    assert [job.external_id for job in frontend.jobs] == ["dev"]
    assert [job.external_id for job in qa_and_data.jobs] == ["qa", "dev"]  # no data recorded
