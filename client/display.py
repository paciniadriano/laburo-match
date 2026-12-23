"""What the terminal prints. Cards come from the tool's structured result, never from the
model: links and quotes must reach the user exactly as the server verified them."""

from collections.abc import Callable
from typing import Any

from fastmcp.client.client import CallToolResult

from src.models.build_profile import BuildProfileResult
from src.models.drafting import CvSuggestionOut, DraftApplicationResult
from src.models.job_card import JobCard
from src.models.listing import ListJobsResult
from src.models.screening import ScreenBatchResult

Printer = Callable[[str], None]

# One line printed before each step, so a wait of several seconds is never silent: the model
# deciding what to do, or a tool and the most it can take. A tool not listed shows its name.
THINKING = "· thinking…"
_TOOL_STATUS = {
    "build_profile": "reading your profile (reading a CV again takes up to a minute)",
    "update_profile": "preparing the change",
    "search_jobs": "asking the job sources",
    "screen_batch": "checking jobs against your profile (up to ~30 s)",
    "list_jobs": "getting the jobs",
    "explain_match": "comparing the job with your profile",
    "ask_posting": "reading the posting",
    "ask_jobs": "asking every posting (up to ~30 s)",
    "analyze_posting": "reading the posting and checking it against your profile",
    "record_decision": "saving it",
    "draft_application": "writing the application (up to ~30 s)",
    "get_workflow_instructions": "reading the instructions",
    "delete_my_data": "working on deleting your data",
}


def tool_status(name: str) -> str:
    return f"· {_TOOL_STATUS.get(name, name)}…"


_BADGE = {
    "eligible": "ELIGIBLE",
    "doubtful": "DOUBTFUL",
    "not_eligible": "NOT ELIGIBLE",
    "filtered": "LEFT OUT",
}

# Why jobs never reached the list, in words a person reads at a glance.
_DISCARD_LABELS = {
    "office_abroad": "hybrid or on-site in another country",
    "residence_abroad": "remote only for other countries",
    "not_eligible": "not open to your country",
    "duplicate": "duplicate postings",
    "too_old": "too old",
    "closed": "closed",
}


def format_upload_link(result: BuildProfileResult) -> str:
    """The link comes from the tool's result, never from the model: it carries a token in its
    fragment that a retyped copy could break. Empty when there is nothing to upload."""
    if result.status != "upload_needed":
        return ""
    return (
        f"Upload your CV here (PDF, valid {result.upload_link_minutes} minutes, only for you):\n"
        f"  {result.upload_url}"
    )


def format_discards(discarded: dict[str, int]) -> str:
    parts = [f"{n} {_DISCARD_LABELS.get(reason, reason)}" for reason, n in discarded.items() if n]
    return f"Left out: {', '.join(parts)}" if parts else ""


def format_card(position: int, card: JobCard) -> str:
    decision = f" ({card.decision.upper()})" if card.decision else ""
    if card.no_longer_listed:
        return f"{position:>2}.{decision} {card.title} - no longer listed by {card.source}"
    badge = _BADGE[card.eligibility] if card.eligibility else "NOT JUDGED"
    new = " NEW" if card.new else ""
    lines = [f"{position:>2}. [{badge}]{decision}{new} {card.title} - {card.company}"]
    if card.reason:
        lines.append(f"    {card.reason}")
    if card.fit_band:
        lines.append(f"    Fit: {card.fit_band.capitalize()}. {card.fit_summary}")
    lines += [f'    "{quote}"' for quote in card.quotes]
    lines += [f"    Ask the recruiter: {question}" for question in card.recruiter_questions]
    lines += [f"    - {badge}" for badge in card.badges]
    site = f" on {card.apply_site}" if card.apply_site else ""
    lines.append(f"    Full posting and apply{site} ({card.source}): {card.apply_url}")
    return "\n".join(lines)


def format_screening(result: ScreenBatchResult) -> str:
    """Totals only: the jobs come from list_jobs, after the questions. A round with jobs left
    is followed at once by another, so it prints only how many are left."""
    if result.remaining:
        return f"Analyzing more jobs: {result.remaining} left…"
    if result.list_status:
        return f"Your {result.list_status} jobs are analyzed with your current profile."
    counts = f"Judged: {result.eligible_total} eligible, {result.doubtful_total} doubtful"
    discards = format_discards(result.discarded)
    return "\n".join(
        [counts, *([discards] if discards else []), "Every job of this search is analyzed."]
    )


def format_listing(result: ListJobsResult) -> str:
    """The cards, numbered across pages so "the 12th" means the same card to everyone."""
    if result.run_id:
        return f"Analyzing your {result.status} jobs with your current profile…"
    if not result.items:
        return f"No jobs ({result.status.replace('_', ' ')})."
    first, last = result.first_number, result.first_number + len(result.items) - 1
    header = f"Jobs ({result.status.replace('_', ' ')}): {first}-{last} of {result.total}"
    if result.new_total:
        header += f", {result.new_total} new"
    cards = [format_card(n, card) for n, card in enumerate(result.items, start=first)]
    more = ["Ask for more to see the next page."] if result.has_more else []
    footer = [result.disclaimer] if result.disclaimer else []
    return "\n\n".join([header, *cards, *more, *footer])


def format_suggestion(suggestion: CvSuggestionOut) -> str:
    """An addition is the user's to write, in their own words, in the CV's job, study or project
    where they used it; a term is a word the CV shows without writing it. Each says why."""
    names = ", ".join(suggestion.items)
    if suggestion.kind == "term":
        where = ", ".join(f'"{item}"' for item in suggestion.shown_by)
        return (
            f'- Write "{names}" in your CV: the job asks for it, and your CV shows it in {where} '
            "without naming it."
        )
    them = "them" if len(suggestion.items) > 1 else "it"
    told = "; ".join(
        f'{name}: "{words}"' for name, words in zip(suggestion.items, suggestion.told, strict=True)
    )
    if suggestion.place:
        return (
            f'- In "{suggestion.place}", add {names}, in your own words: the job asks for {them}. '
            f"You told me: {told}"
        )
    return (
        f"- Add {names} to your CV, in a projects or courses section: the job asks for {them} and "
        f"nothing in your CV shows where you used it. You told me: {told}"
    )


def format_draft(result: DraftApplicationResult) -> str:
    """The draft as the server checked it: letter, answers, CV suggestions and checklist."""
    title = f"{result.title} - {result.company}" if result.company else result.title
    if result.status == "in_progress":
        return f"Draft for {title}: still being written. Ask again to continue."
    if result.no_longer_listed:
        return f"The letter you sent for {title} (no longer listed)\n\n{result.letter}"
    parts = [f"Draft for {title}", result.letter]
    parts += [f"Q: {a.question}\nA: {a.answer}" for a in result.answers]
    if result.cv_suggestions:
        lines = [format_suggestion(s) for s in result.cv_suggestions]
        parts.append("\n".join(["CV suggestions:", *lines]))
    if result.checklist:
        parts.append("\n".join(["Before sending:", *(f"[ ] {item}" for item in result.checklist)]))
    return "\n\n".join(parts)


# Printed results reach the model reduced to what it acts on: ids to call the next tool with,
# and short facts to pick jobs by. With the whole result it showed it again under the printout
# (the draft, its CV suggestions and checklist, an applied card translated), and once described
# the letter wrongly; a prompt rule against repeating lost to the server's "show it" hints.
PRINTED = (
    "The program already printed this result to the user exactly as the server returned it. "
    "Do not repeat, quote or describe it: where next_step_hint says to show it, that is done."
)
# The link carries a signed token: a copy the model retypes could break it, and two copies
# under each other only confuse.
PRINTED_LINK = (
    "The program already printed the upload link to the user. Do not repeat or rewrite it: "
    "tell them to open the link above and to say when the CV is uploaded."
)
_CARD_FACTS = ("job_id", "title", "company", "new", "eligibility", "fit_band", "decision")
_LIST_PRINTED = ("items", "disclaimer")
_DRAFT_KEPT = ("job_id", "title", "company", "status", "no_longer_listed", "next_step_hint")


def for_model(name: str, data: Any) -> Any:
    """What the model reads of a tool's structured result: everything, except for the results
    the program prints, where it gets only what it needs to act."""
    if name == "build_profile" and data.get("status") == "upload_needed":
        rest = {key: value for key, value in data.items() if key != "upload_url"}
        return {"printed": PRINTED_LINK, **rest}
    if name == "draft_application":
        return {"printed": PRINTED, **{key: data[key] for key in _DRAFT_KEPT if key in data}}
    if name == "list_jobs":
        first = data.get("first_number", 1)
        cards = [
            {"number": first + n, **{key: card.get(key) for key in _CARD_FACTS}}
            for n, card in enumerate(data.get("items", []))
        ]
        rest = {key: value for key, value in data.items() if key not in _LIST_PRINTED}
        return {"printed": PRINTED, **rest, "cards": cards}
    return data


def show_tool_result(name: str, result: CallToolResult, out: Printer = print) -> None:
    """Print a line for each search, the totals after every screening round and the cards of
    every list_jobs page, and every draft."""
    data: Any = result.structured_content
    if result.is_error or data is None:
        return
    if name == "build_profile":
        link = format_upload_link(BuildProfileResult.model_validate(data))
        if link:
            out(link)
    elif name == "search_jobs":
        out(f"  [search] {data['to_screen']} jobs to screen")
        for note in data.get("source_notes", []):
            out(f"  [search] {note}")
    elif name == "screen_batch":
        out(format_screening(ScreenBatchResult.model_validate(data)))
    elif name == "list_jobs":
        out(format_listing(ListJobsResult.model_validate(data)))
    elif name == "draft_application":
        out(format_draft(DraftApplicationResult.model_validate(data)))
