"""The reviewer's checklist: closed, yes-or-no questions about a draft's structure and honesty.

The reviewer model answers only these and reports only the ones that fail, so a review can come
back empty and the loop ends; an open "list the problems" review always finds one more. The
eval reports the same ids, so what the loop fixes and what the eval measures are one list.
Truthfulness that code can verify (names, years, numbers, authorizations) is not here: the
deterministic checks own it.
"""

DRAFT_RUBRIC: dict[str, str] = {
    "specific_opening": (
        "Does the letter open with something specific to this posting (its product, problem, "
        "stack or team) rather than generic interest or praise?"
    ),
    "proofs_answer_key_requirements": (
        "Do the letter's proofs answer the job's most important requirements, each with a "
        "concrete thing the candidate did?"
    ),
    "gap_argued_honestly": (
        "Is the gap the letter addresses (if any) named plainly, bridged with real related "
        "experience and never claimed or implied as met? A letter that leaves gaps out passes."
    ),
    "no_claim_without_evidence": (
        "Does every sentence that cites no evidence avoid saying anything about the candidate "
        "(what they did, know or are)?"
    ),
    "answers_direct": (
        "Does each answer to a posting question answer it in its first sentence? Passes when "
        "there are no answers."
    ),
    "suggestions_specific_to_job": (
        "Is each CV suggestion about this job's requirements, not general CV advice? Passes "
        "when there are no suggestions."
    ),
}
