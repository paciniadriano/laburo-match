"""What to do before sending an application, in code from what is already known: no LLM call.

Each item appears only when its data exists. The apply route is the card's; the recruiter
questions are the ones the eligibility rules wrote for a doubtful verdict; the pay is what the
source declares, shown as written; the notes are the card's (contract, working hours,
seniority); and the gaps the letter argues are what the interview will ask about.
"""

from src.app.drafting.checks import PLACEHOLDER
from src.app.eligibility.result import DISCLAIMER
from src.app.matching.card_text import fit_badges
from src.db.models import Job, RunJob
from src.models.drafting import DraftContent


def application_checklist(
    job: Job, row: RunJob, apply_email: str, draft: DraftContent
) -> list[str]:
    """`apply_email` only when the posting states it, as the extraction verified it."""
    items = [_apply_route(job, apply_email)]
    if _has_placeholder(draft):
        items.append("Fill in the parts of the draft in [brackets]: only you can answer them.")
    if row.eligibility == "doubtful" and row.recruiter_questions:
        items += [f"Ask the recruiter: {question}" for question in row.recruiter_questions]
        items.append(DISCLAIMER)
    if job.salary_text:
        items.append(f"Pay, as the source declares it: {job.salary_text}.")
    items += [f"Note: {note}" for note in [*row.flags, *fit_badges(row.seniority_fit, [])]]
    gaps = _argued_gaps(draft)
    if gaps:
        items.append(
            "Prepare for the interview: the letter argues " + ", ".join(gaps) + ", so expect "
            "questions about it and have an example ready."
        )
    return items


def _apply_route(job: Job, apply_email: str) -> str:
    route = f"Apply at {job.apply_url or job.url}"
    return route + (f" (the posting also gives {apply_email})." if apply_email else ".")


def _has_placeholder(draft: DraftContent) -> bool:
    texts = [s.text for p in draft.letter for s in p.sentences]
    texts += [s.text for a in draft.answers for s in a.sentences]
    return any(PLACEHOLDER.search(text) for text in texts)


def _argued_gaps(draft: DraftContent) -> list[str]:
    sentences = [s for p in draft.letter for s in p.sentences]
    sentences += [s for a in draft.answers for s in a.sentences]
    return list(dict.fromkeys(s.gap for s in sentences if s.gap))
