"""A judged job as a card: the one place a stored verdict becomes what the user reads."""

from urllib.parse import urlparse

from src.app.matching.card_text import fit_badges, fit_summary, level_badges
from src.core.discard_text import discard_text
from src.db.models import Job, RunJob
from src.models.decisions import DecisionStatus
from src.models.job_card import JobCard
from src.models.matching import Gap
from src.sources.registry import source_label

# On a decision list, a verdict made with another profile is still shown, marked as such.
OLDER_PROFILE_BADGE = "Judged with your previous profile"
# How the person is hired, when it is not full time (most jobs are: a badge on each would be
# noise).
_EMPLOYMENT_BADGES = {
    "part_time": "Part time",
    "freelance": "Freelance",
    "internship": "Internship",
}


def apply_site(url: str) -> str:
    """The site a link goes to, without "www.": "ar.linkedin.com"; "" for no link."""
    host = urlparse(url).hostname or ""
    return host.removeprefix("www.")


def _job_badges(job: Job) -> list[str]:
    badge = _EMPLOYMENT_BADGES.get(job.employment_type)
    return [*([badge] if badge else []), *level_badges(job.title, job.declared_seniority)]


def job_card(run_job: RunJob, job: Job, new: bool = False) -> JobCard:
    """The job's own facts come first (how it hires, the level its site lists), then the
    verdict's notes (office, hours, contract), then the fit's (qualifiers). A job left out
    before screening says why instead."""
    if run_job.prefilter_reason:
        reason = run_job.prefilter_reason
        return JobCard(
            job_id=str(job.id),
            title=job.title,
            company=job.company,
            source=source_label(job.source),
            eligibility="filtered",
            reason=discard_text(reason, run_job.prefilter_detail),
            badges=_job_badges(job),
            apply_url=job.apply_url or job.url,
            apply_site=apply_site(job.apply_url or job.url),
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
        fit_summary=fit_summary(
            run_job.requirements_met,
            run_job.requirements_scored,
            gaps,
            matched=run_job.eligibility in ("eligible", "doubtful"),
        ),
        badges=[*_job_badges(job), *run_job.flags, *fit_badges(gaps)],
        apply_url=job.apply_url or job.url,
        apply_site=apply_site(job.apply_url or job.url),
        posted_at=job.posted_at,
        new=new,
    )


def title_only_card(job: Job, decision: DecisionStatus, no_longer_listed: bool) -> JobCard:
    """A decided job with no verdict to show. When its source stopped listing it, only the
    title stays: the user's record of what they did, with no posting data beyond it."""
    if no_longer_listed:
        return JobCard(
            job_id=str(job.id),
            title=job.title,
            source=source_label(job.source),
            decision=decision,
            no_longer_listed=True,
        )
    return JobCard(
        job_id=str(job.id),
        title=job.title,
        company=job.company,
        source=source_label(job.source),
        badges=_job_badges(job),
        apply_url=job.apply_url or job.url,
        apply_site=apply_site(job.apply_url or job.url),
        posted_at=job.posted_at,
        decision=decision,
    )
