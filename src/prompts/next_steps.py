"""The one-line next steps offered when a step ends, each written once.

A step's `next_step_hint` and the recipe both name them, so they live here and the two texts
cannot drift. They are phrased as something the user can say or answer, because a new user
learns what to do next from them, not from a README; the host translates them.
"""

# Setup is over: the one thing to say next.
FIND_JOBS = "now they can say 'find me jobs'"

# Screening totals: the discards are worth a look once, not after every round.
SEE_FILTERED = (
    "once per conversation, offer in one line to show what was left out and why ('want to see "
    "what I left out and why?': list_jobs with status='filtered')"
)

# Screening questions: answering takes effort, so the user needs to know what it buys.
WHY_ANSWER = "say in half a line that answering makes the fit and the letters more accurate"

# A search with nothing new is not a failure; the market is.
NO_NEW_JOBS = (
    "say in one line that new postings appear every day, so a search in a few days brings new ones"
)

# A saved job is the step before the letter.
OFFER_LETTER = (
    "unless they already asked for it, offer in one line to write the letter for it ('want me "
    "to write the letter for this one?')"
)

# After a draft: the letter they send teaches the next ones, but only if they say so.
AFTER_DRAFT = (
    "end with one line: when they send it, they tell you 'I sent it', or paste it as they sent "
    "it if they changed it"
)
