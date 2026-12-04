"""A judged job as a card: the one place a stored verdict becomes what the user reads."""

from src.app.matching.card_text import fit_badges, fit_summary
from src.config.constants import PREFILTER_REASON_TEXT
from src.db.models import Job, RunJob
from src.models.job_card import JobCard
from src.models.matching import Gap
from src.sources.registry import source_label


def job_card(run_job: RunJob, job: Job, new: bool = False) -> JobCard:
    """The verdict's and the job's notes come first (office, hours, works for a client), then
    the fit's (seniority, qualifiers). A job left out before screening says why instead."""
    if run_job.prefilter_reason:
        reason = run_job.prefilter_reason
        return JobCard(
            job_id=str(job.id),
            title=job.title,
            company=job.company,
            source=source_label(job.source),
            eligibility="filtered",
            reason=PREFILTER_REASON_TEXT.get(reason, reason),
            apply_url=job.apply_url or job.url,
            posted_at=job.posted_at,
        )
    gaps = [Gap.model_validate(gap) for gap in run_job.gaps]
    return JobCard(
        job_id=str(job.id),
        title=job.title,
        company=job.company,
        source=source_label(job.source),
        eligibility=run_job.eligibility,  # pyright: ignore[reportArgumentType]
        reason=run_job.eligibility_reason,
        quotes=run_job.eligibility_quotes,
        recruiter_questions=run_job.recruiter_questions,
        fit_band=run_job.fit_band,  # pyright: ignore[reportArgumentType]
        fit_summary=fit_summary(run_job.requirements_met, run_job.requirements_scored, gaps),
        badges=[*run_job.flags, *fit_badges(run_job.seniority_fit, gaps)],
        apply_url=job.apply_url or job.url,
        posted_at=job.posted_at,
        new=new,
    )
