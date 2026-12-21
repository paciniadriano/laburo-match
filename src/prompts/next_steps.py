"""The one-line next steps offered when a step ends, each written once.

A step's `next_step_hint` and the recipe both name them, so they live here and the two texts
cannot drift. They are phrased as something the user can say or answer, because a new user
learns what to do next from them, not from a README; the host translates them.
"""

# Setup is over: the one thing to say next.
FIND_JOBS = "now they can say 'find me jobs'"

# Screening totals: why jobs were left out is worth telling with the values behind it, since
# "too old" says neither the limit nor that the user can change it (2026-12-16).
TOTALS = (
    "the totals: eligible and doubtful, then why the rest were left out, one line per entry of "
    "discard_reasons in their words, keeping its values and the words that change it"
)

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

# A host read the first ten skills as all of them and told the user React was missing from
# their CV (2026-12-18).
ALL_SKILLS = (
    "top_skills are only the first ones, the ones their jobs ask for most: a skill is missing "
    "only if skill_names lacks it"
)

# Asked "how many years of each technology, and which did I use at each job?", a host said
# skills have no job and guessed from the titles (Claude Desktop, 2026-12-19).
SKILLS_BY_ITEM = (
    "each job, study and project lists the skills used there (`skills`); its period is the "
    "item's, never a skill's years: how long each skill was used is not known, so say where "
    "it was used and when that job was, never 'N years of' it"
)

# A setup listed the writing style as "not set yet" next to salary and exclusions, then
# described fields it guessed (2026-12-19).
WRITING_STYLE = (
    "the writing style (saved.writing_style) is optional and learned while writing letters: "
    "never list it as missing; if they ask, it is a tone (formal, neutral or casual), phrases "
    "to avoid, a signature and short notes, set by saying how their letters should read"
)

# The host never sees the CV's text, only what build_profile returns: advice about what the CV
# lacks would be a guess (the user's CV already had the summary and links it was told to add,
# 2026-12-18).
EMPTY_CV_REVIEW = (
    "if cv_review is empty, say the system found nothing to add for their jobs; you never see "
    "their CV, so never advise adding something as if it were missing, at most ask whether "
    "their CV already shows it"
)

# A saved job is the step before the letter.
OFFER_LETTER = (
    "unless they already asked for it, offer in one line to write the letter for it ('want me "
    "to write the letter for this one?')"
)

# Several letters asked together are written one at a time: what the user corrects in one
# reaches the next. Naming several jobs ("the letters for 1 and 2") is not asking for them all at
# once (phone session, 2026-12-18: two letters came at once and could not be worked one by one).
ONE_LETTER_AT_A_TIME = (
    "when the user names several jobs ('the letters for 1 and 2'), write only the first one, "
    "and offer the next once they are done with it (ready or sent): what they correct in one "
    "reaches the next; all at once only if they say so ('all at once')"
)

# After a draft: the letter they send teaches the next ones, but only if they say so.
AFTER_DRAFT = (
    "end with one line: when they send it, they tell you 'I sent it', or paste it as they sent "
    "it if they changed it"
)

# The reason the user gives for archiving a job is the best signal of what they never want to
# see again; the filter that matches it saves them the next ones. Only the matching one, and only
# on their reason: two archived jobs of one company do not say the company is the problem
# (2026-12-08), and a job archived with no reason ("I'm done with it") needs nothing.
ARCHIVE_FILTERS = (
    "if their reason is something they never want, offer in one line the one filter that "
    "matches it (update_profile: preview, then apply when they confirm): the company itself -> "
    "exclude that company; the job's level, too junior for them -> leave out jobs below a "
    "level (one level below theirs keeps the jobs a site labels lower than they are); a "
    "technology the job requires -> leave out jobs that require it "
    "('don't show me jobs that ask for Java'); a topic or word -> leave out jobs that mention "
    "it ('nothing that mentions crypto'). A reason about this job alone (its pay, its "
    "posting) needs no filter"
)

# The "about me" is stored word for word, which hosts read as "used word for word in letters"
# (Claude Desktop, 2026-12-19), then could not say how letters use it.
ABOUT_ME_USE = (
    "It is saved as they write it, never used whole: each letter takes from it what fits the "
    "job, their ideas, tone and way of saying things, in its own sentences; never say letters "
    "use it as is"
)

# Asked what the "about me" is before any letter, a host said it could not tell and offered to
# pass it to each letter as feedback (Claude Desktop, 2026-12-20).
ABOUT_ME_FIELD = (
    "Their 'about me' (`about`) is optional and theirs: they set or change it by telling it in "
    "their own words, which update_profile saves; never pass it to a letter as `feedback`"
)

# What a reading of the CV misses or the CV never says counts as short in every job. Told once,
# it counts everywhere and moves to a new CV, while what a reading finds among methods and
# practices varies between readings (a new CV lost "Mentoring" and lowered a fit, 2026-12-20).
# The host never sees the CV, so "add it to your CV" is a guess.
FIT_FROM_CV = (
    "the fit counts only what the system read in their CV: a part they do have may count as "
    "missing or partly met because the CV does not say where or how they used it, or because "
    "the reading missed it. You never see their CV, so never advise adding something to it as "
    "if it were missing; say they can tell where and how they used it (update_profile), which "
    "counts in every job from their next look at them and stays theirs when they upload a new "
    "CV; it may raise a fit, never promise that it will"
)
