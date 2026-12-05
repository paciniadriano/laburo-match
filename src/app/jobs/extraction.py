"""Extract the facts of one job, reusing the cached result whenever it is still valid.

The facts describe the posting, not the user, so one stored result serves every user. It is
valid while the posting text (`content_hash`), the LLM setup (`version_hash`) and the part of
the text the model reads (`chars_read`) are the same as when it was computed.
"""

from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src import llm
from src.app.jobs.verify import verify_facts
from src.config.constants import JOB_TEXT_MAX_CHARS
from src.config.settings import get_settings
from src.db.models import Job, JobExtraction
from src.db.session import release_connection
from src.llm.backend import Usage
from src.llm.tasks import JOB_EXTRACTION
from src.llm.versioning import version_hash
from src.models.job_facts import JobFacts


@dataclass(frozen=True)
class Extracted:
    facts: JobFacts  # already verified against the posting text
    from_cache: bool
    usage: Usage  # zero when it came from the cache
    version_hash: str  # with the job's content hash and text length, names the stored row


def posting_text(job: Job) -> str:
    """The text the model reads (and the quotes are checked against), capped in size.

    The cap bounds cost and the room an attacker has to hide instructions in a long posting.
    """
    return f"{job.title}\n{job.raw_text}"[:JOB_TEXT_MAX_CHARS]


def extraction_version() -> str:
    """The version a stored extraction must carry to be reused (prompt, schema, model...)."""
    return version_hash(JOB_EXTRACTION, get_settings())


def chars_read_of_jobs() -> ColumnElement[int]:
    """`len(posting_text(job))` computed by Postgres, for queries over many jobs at once.

    Both count characters (code points), not bytes, so the two agree on any text; a test
    checks it on accented text and on a posting longer than the cap.
    """
    full = func.char_length(Job.title) + 1 + func.char_length(Job.raw_text)
    return func.least(full, JOB_TEXT_MAX_CHARS)


def valid_extraction(
    job_id: object, content_hash: object, chars_read: object, version: str
) -> ColumnElement[bool]:
    """The one definition of "this job's stored extraction can be reused".

    The cache lookup passes one job's values; the screening claim passes `Job` columns to ask
    it of every queued job. One definition, so the claim never believes a job is extracted
    while the lookup would pay to extract it again. `chars_read` is what makes a changed size
    cap re-extract only the postings it cut: the text is fixed by `content_hash`, so the same
    length means the same text was read.
    """
    return and_(
        JobExtraction.job_id == job_id,
        JobExtraction.version_hash == version,
        JobExtraction.content_hash == content_hash,
        JobExtraction.chars_read == chars_read,
        JobExtraction.status == "ok",
    )


async def cached_facts(session: AsyncSession, job: Job) -> JobFacts | None:
    """The job's facts if a reusable extraction is stored; never calls the model."""
    stored = await session.scalar(
        select(JobExtraction.facts).where(
            valid_extraction(job.id, job.content_hash, len(posting_text(job)), extraction_version())
        )
    )
    return JobFacts.model_validate(stored) if stored is not None else None


async def extract_job_facts(session: AsyncSession, job: Job) -> Extracted:
    """Cached facts if the text and the LLM setup are unchanged; otherwise one LLM call."""
    current_version = extraction_version()
    text = posting_text(job)
    cached = await session.scalar(
        select(JobExtraction.facts).where(
            valid_extraction(job.id, job.content_hash, len(text), current_version)
        )
    )
    if cached is not None:
        return Extracted(
            JobFacts.model_validate(cached),
            from_cache=True,
            usage=Usage(),
            version_hash=current_version,
        )

    await release_connection(session)
    result = await llm.run(JOB_EXTRACTION.name, text)
    assert isinstance(result.output, JobFacts)
    facts = verify_facts(result.output, text).facts  # quotes the model made up are dropped here

    # Two calls may extract the same job at once; the first stored result wins.
    await session.execute(
        insert(JobExtraction)
        .values(
            job_id=job.id,
            version_hash=result.version_hash,
            content_hash=job.content_hash,
            status="ok",
            chars_read=len(text),
            facts=facts.model_dump(mode="json"),
        )
        .on_conflict_do_nothing()
    )
    return Extracted(facts, from_cache=False, usage=result.usage, version_hash=result.version_hash)
