"""Server-side constants: thresholds and limits that are not user settings."""

# A pasted job's title is its first line, cut to this length (extraction reads no title).
PASTED_TITLE_MAX_CHARS = 120
PASTED_COMPANY_MAX_CHARS = 120
# A reference link longer than this is not a link someone copied from a browser.
PASTED_URL_MAX_CHARS = 2000

# A question to `ask_posting` is cut to this length: a question, not a second posting.
QUESTION_MAX_CHARS = 500


# A part the CV does not show becomes a question when at least this share of the user's open jobs
# (all their current verdicts, not one search's) ask for it, and at least this many; at most this
# many such questions per review, the most common first. Measured on 2026-12-10 over 20 searches:
# the parts worth asking (Python, TypeScript, Git, which the user had and the CV did not name)
# were at 21-23 % of a search; every later question was at 5-11 %, which the user found not
# worth asking (user decision: 20 %). The share counted over one search failed: later searches
# bring only new jobs (3 to 27), so 5 % of them was below the floor of 2 jobs.
COMMON_GAP_MIN_JOBS = 2
COMMON_GAP_MIN_SHARE = 0.20
MAX_COMMON_GAPS = 5
# The general CV review shows at most this many items: a longer list is one nobody acts on.
MAX_CV_REVIEW_ITEMS = 5

# Posting text is cut here before it reaches the LLM (cost and prompt-injection surface).
JOB_TEXT_MAX_CHARS = 30_000

# Arbitrary app-wide number for the Postgres advisory lock that serializes container startup.
MIGRATION_LOCK_KEY = 727_001

# The draft workflow's checkpointer has its own autocommit connections (LangGraph requires
# them), opened only when a draft runs; counted with DB_POOL_SIZE in Azure's ~50.
CHECKPOINTER_POOL_SIZE = 2

# A draft_application call starts a model step only while this many seconds of its budget are
# left for a whole step, so it returns `in_progress` after about DRAFT_CALL_SECONDS (hosts cut
# at 60 s). A step that started is never cut: a cut one would be paid for again by the next
# call, forever if it always took longer than the budget. Measured on 2026-12-09 with the base
# model over 2 drafts: write 4.5–5.8 s, review 2.1–4.1 s, edit 4.7–5.3 s; 8 leaves room for a
# slower answer and lets a whole draft (~20 s) fit in one call.
DRAFT_CALL_SECONDS = 25
DRAFT_FEEDBACK_MAX_CHARS = 1000  # the user's requested changes to a draft, in their words
# The letter the user sent, pasted back: past 500 words (~3,500 characters) with room to spare,
# never so long that a style example fills the writer's input.
SENT_LETTER_MAX_CHARS = 8000
DRAFT_STEP_EXPECTED_SECONDS = 8
# Longer than any live call (a step that started late, up to its output cap and one retry), so
# only a dead process loses its lease, and the next call resumes after this long.
DRAFT_LEASE_SECONDS = 120

# The draft's limits. The guidelines the model reads are filled in from these, and the checks
# enforce them, so each number lives here only.
# The most words a letter may have, given to the writer in STYLE (not in the cached guidelines,
# since it is the user's): the user changes a letter's length through feedback.
LETTER_MAX_WORDS = 300  # until the user has sent a letter
# Then the length is learned from what they sent: the median of their last letters (as the
# check counts words), with room to spare, so the cap follows them without fitting exactly.
LETTER_LEARNED_FROM = 3
LETTER_LEARNED_MARGIN = 1.2
# A version written from the user's feedback ("longer", "shorter") is read by them as it is
# written, so only this safety cap applies.
LETTER_FEEDBACK_MAX_WORDS = 500
MAX_CV_SUGGESTIONS = 5
# Letter sentences that cite no evidence may name what the posting asks for ("your team works
# in React Native") only this many times: the letter talks about the candidate, not the role.
MAX_JOB_SENTENCES = 2
# The user's letters the writer reads as style examples (drafts of jobs they applied to): two
# show a voice without filling the input with another job's facts.
MAX_STYLE_EXAMPLES = 2
# Paragraphs the user wrote about themselves (their "about me", then what they told in
# conversation), shown to the writer for their voice. A short answer ("Python at Publicis")
# shows no voice, so only texts of at least this many words count.
MAX_OWN_PARAGRAPHS = 3
OWN_PARAGRAPH_MIN_WORDS = 30
# Edits after the first draft when a check fails; the safety net runs after the last one.
MAX_DRAFT_ITERATIONS = 2

# One model call must leave room inside a ~30 s tool call (hosts cut at 60 s; see CLAUDE.md).
LLM_REQUEST_TIMEOUT_SECONDS = 45
LLM_MAX_RETRIES = 2  # the SDK retries 429 and 5xx by itself

# One shared HTTP client for every outbound call (sources, later others).
HTTP_TIMEOUT_SECONDS = 10
HTTP_CONNECT_TIMEOUT_SECONDS = 5

# How long a search run stays usable by `screen_batch`.
RUN_TTL_HOURS = 24
# How long an `update_profile` preview can be applied: enough to read it, not forever.
PROFILE_CHANGE_TTL_MINUTES = 60
# Jobs asked from a source per search, ranked before the screening cap applies. Get on Board
# ignores it: it reads whole categories (713 jobs in all on 2026-12-15), as a cut one would hide.
SEARCH_FETCH_LIMIT = 500
# A search asks the sources for the first this many target roles (user decision, 2026-12-02):
# each role is its own Google Jobs search of up to 3 paid pages, and the quota is shared by
# every user. The others are named in the search's warnings and in the profile preview.
MAX_SEARCHED_ROLES = 5

# A job that still needs extraction starts only while at least this much of the round is left.
# Measured on 2026-12-03 (25 s rounds, real model): an extraction takes 9-11 s (p50, max 21),
# split and linking ~2.5 s each. With 60 workers the window let 11 more jobs finish after the
# opening wave, for 3 extractions cut at the deadline (paid and lost); with 30 it gained none.
# A late start that is cut costs no attempt (see `round.py`), only that one call.
EXTRACTION_EXPECTED_SECONDS = 15

# A job is claimed at most this many times: the first try plus one retry (see `screen_batch`).
MAX_SCREEN_ATTEMPTS = 2

# Jobs the user pasted are not from a source: `source_label` names the others from the registry.
PASTED_SOURCE = "pasted"
PASTED_SOURCE_LABEL = "Pasted by you"

# Why the search prefilter left a job out, in words for the host to pass on.
# The one reason a job gets after it was judged: it requires a technology of the user's avoided
# stack, which only the split of its requirements can tell. It is stored with the prefilter's
# reasons, so the job is left out and listed under `filtered` the same way.
AVOIDED_STACK = "avoided_stack"
# Part of the screening fingerprint of a profile with an avoided stack: 2 = the title rule and
# the matcher that keeps the symbols of names (2026-12-10).
AVOIDED_STACK_RULE_VERSION = 2
# Part of every screening fingerprint: bumped when code levels requirements differently, so the
# next search judges every job again (no LLM call: the levels are code) instead of keeping a
# band the rules no longer give. 2 = an amount of experience with no subject resolved in code
# from the jobs behind the posting's links (2026-12-10).
MATCHING_RULE_VERSION = 2
PREFILTER_REASON_TEXT = {
    "too_old": "Older than the maximum job age of your profile.",
    "office_abroad": "Hybrid or on-site, and every office is in another country.",
    "residence_abroad": "Remote, but only for people who live in other countries.",
    "modality": "Hybrid or on-site, and your profile does not accept that way of working.",
    "excluded_company": "An employer you excluded in your profile.",
    "excluded_keyword": "Mentions a word you excluded in your profile.",
    "below_seniority": "Its title asks for a lower seniority than the lowest you want.",
    "duplicate": "Another posting of the same opening was kept.",
    AVOIDED_STACK: "Requires a technology you said you do not want to work with.",
}

# Pages of `list_jobs`: small enough for the host's context, large enough to browse.
LIST_JOBS_MAX_LIMIT = 50
# Cards per `list_jobs` page unless the host asks for more: a tool result stays in the host's
# context on every later turn, and one page must stay something a person judges in one pass.
LIST_JOBS_DEFAULT_LIMIT = 10

# CV upload limits (`specs/system.md` §16). Parsing runs in a child process that is killed at
# the timeout and cannot use more memory than the cap; real CVs parse in under 0.2 s.
CV_MAX_BYTES = 5 * 1024 * 1024
CV_MAX_PAGES = 10
CV_PARSE_TIMEOUT_SECONDS = 10.0
CV_PARSE_MEMORY_BYTES = 512 * 1024 * 1024
# What `profile_build` reads of a CV. Ten pages of the densest real CV tested (4k characters
# a page) fit; the cap bounds the cost and the room for hidden instructions in a hostile PDF.
CV_TEXT_MAX_CHARS = 40_000
