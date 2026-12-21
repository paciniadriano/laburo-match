"""What to do before sending an application, in code from what is already known: no LLM call.

Each item appears only when its data exists. A job the verdict rules out is drafted anyway,
with that verdict first: the user saved it and has the final word. The apply route is the
card's; the recruiter questions are the ones the eligibility rules wrote for a doubtful verdict;
the pay is what the source declares, shown as written; the notes are the verdict's (contract,
working hours); and the interview will ask about the gap the letter argues and the
job's main gaps, which the letter leaves out when no real related evidence exists.
"""

from src.app.drafting.checks import PLACEHOLDER
from src.app.eligibility.result import DISCLAIMER
from src.core.text import fold
from src.db.models import Job, RunJob
from src.models.drafting import DraftContent
from src.models.matching import Gap

# The job's gaps worth preparing an answer for, most important first (the card's order).
_INTERVIEW_GAPS = 3


def application_checklist(
    job: Job, row: RunJob, apply_email: str, draft: DraftContent
) -> list[str]:
    """`apply_email` only when the posting states it, as the extraction verified it."""
    items = [_apply_route(job, apply_email)]
    if row.eligibility == "not_eligible":
        # The user saved it anyway: the draft is theirs to send, with the verdict in sight.
        items.insert(
            0,
            f"The verdict says you cannot apply from where you are: {row.eligibility_reason} "
            + DISCLAIMER,
        )
    if _has_placeholder(draft):
        items.append("Fill in the parts of the draft in [brackets]: only you can answer them.")
    if row.eligibility == "doubtful" and row.recruiter_questions:
        items += [f"Ask the recruiter: {question}" for question in row.recruiter_questions]
        items.append(DISCLAIMER)
    if job.salary_text:
        items.append(f"Pay, as the source declares it: {job.salary_text}.")
    items += [f"Note: {note}" for note in row.flags]
    gaps = _interview_gaps(draft, row)
    if gaps:
        items.append(
            "Prepare for the interview: expect questions about " + "; ".join(gaps) + ", which "
            "your profile does not fully show. Have an honest answer and a related example ready."
        )
    return items


def _apply_route(job: Job, apply_email: str) -> str:
    route = f"Apply at {job.apply_url or job.url}"
    return route + (f" (the posting also gives {apply_email})." if apply_email else ".")


def _has_placeholder(draft: DraftContent) -> bool:
    texts = [s.text for p in draft.letter for s in p.sentences]
    texts += [s.text for a in draft.answers for s in a.sentences]
    return any(PLACEHOLDER.search(text) for text in texts)


def _interview_gaps(draft: DraftContent, row: RunJob) -> list[str]:
    """The gap the letter argues first, then the job's main ones."""
    sentences = [s for p in draft.letter for s in p.sentences]
    sentences += [s for a in draft.answers for s in a.sentences]
    gaps = [Gap.model_validate(gap) for gap in row.gaps]
    short = {gap.text: _what_is_short(gap) for gap in gaps}
    argued = [short.get(s.gap, s.gap) for s in sentences if s.gap]
    main = [_what_is_short(gap) for gap in gaps[:_INTERVIEW_GAPS]]
    named = [gap.strip().rstrip(".;:").strip() for gap in [*argued, *main]]
    unique = list(dict.fromkeys(name for name in named if name))
    # A part inside a requirement also listed ("Kubernetes" in "Kubernetes or ECS in
    # production") is that requirement told twice: the requirement says more.
    return [name for name in unique if not _inside_another(name, unique)][:_INTERVIEW_GAPS]


def _what_is_short(gap: Gap) -> str:
    """The parts missing from a requirement partly met, else the whole requirement: "React,
    Next.js and TypeScript" read as if React were missing to someone who uses it every day
    (Claude Desktop, 2026-12-19), while a requirement missing whole keeps its "or"."""
    if gap.level == "partial" and gap.missing:
        return ", ".join(gap.missing)
    return gap.text


def _inside_another(name: str, names: list[str]) -> bool:
    words = f" {fold(name)} "
    return any(other != name and words in f" {fold(other)} " for other in names)
