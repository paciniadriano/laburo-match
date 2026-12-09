# Phase 6 — Decisions and drafts

## Goal
Phase 5 closed (PR #5 merged, 7459b3b): search → screen → cards with eligibility and fit → explain / ask / paste works end to end. Nothing records what the user *does* with a job (save, discard, apply), so every search shows the same cards again, and nothing helps prepare an application. Phase 6 adds `record_decision`, decision lists in `list_jobs`, `pipeline://me`, the LangGraph draft workflow (`draft_application`: letter, screening answers, CV suggestions for the job, an application checklist; grounded in evidence; lease + resume) and a general CV review, plus the item carried from phase 5. Exit criterion (§21): full flow including an approved draft.

What exists: `langgraph` + `langgraph-checkpoint-postgres` in `pyproject.toml`; checkpointer tables excluded from Alembic (`alembic/env.py`); a placeholder in `src/db/startup.py`; `WritingStyle` and `Contact` in `src/models/profile.py`; `cv_files.extracted_text`; `judge_with_current_profile` (`src/app/screening/refresh.py`), `job_to_show` / `visible_job` (`src/app/jobs/showing.py`), `level_job` + `explanation()` (shared by `explain_match`), `still_listed` (`src/app/jobs/freshness.py`), `list_judged_jobs` (`src/app/screening/listing.py`), the CV quote matcher (`src/app/profile/quotes.py`). Spike 1.3b: a 4-call loop took ~15 s (writer 8–9 s).

## Decisions taken with the plan (approved 2026-12-05)
1. **`list_jobs` default = `to_review`** (replaces `all`): jobs the user may apply to with no decision yet. Each decision status is its own list (`saved`, `applied`, `discarded`), plus `filtered`.
2. **Jobs a source stopped listing, in decision lists**: title only + the decision + "no longer listed by Get on Board" (no text, no link, no verdict). In `to_review` they stay hidden and counted. User decision, an interpretation of Get on Board's 24 h rule: the user's own record of what they did must not lose a job because the source closed it, and it shows no posting data beyond the title.
3. **Screening answers only for questions in the posting text**; anything else goes through `feedback`. No `questions` parameter.
4. **Draft eval this phase: small, code criteria only** (~5 dev jobs, sample profile); rubrics with a judge stay in phase 7.
5. **A draft is per job**: a letter or message (≤ 180 words), answers to the posting's questions, and **CV suggestions for this job, as text** (what to highlight, add or reword, and why); the CV itself is never edited or exported. Reason: people applying to many similar jobs keep one base CV; per-job edited CVs cost review time and drift from each other and from LinkedIn; a PDF cannot be edited keeping its design (9 of the 11 real CVs embed subset fonts, so new words cannot be drawn in their font; a PDF has no text flow; PyMuPDF is AGPL). A tailored `.docx` export goes to the roadmap next to "DOCX CVs".
6. **Workflow as `system.md` §11.7 says**: LangGraph functional API, write → deterministic checks → LLM review → edit, capped, with the Postgres checkpointer, lease and resume; human feedback after it.
7. **Drafts only on request**: only for jobs the user saved and asked to apply to, one draft per job (N jobs → N calls); never generated automatically.
8. **An application checklist in every draft, code only** (no LLM call): the best apply route, questions for the recruiter (the eligibility doubts the extraction already writes), the pay the source declares (`salary_text`), the card's notes (contractor / W-8BEN, timezone, seniority), and which gaps the letter argues (to prepare for the interview).
9. **A general CV review, code only, not per job**: from the user's searches, (a) evidence the user confirmed in conversation (`source = user`) that the CV does not state, with how many open jobs ask for it; (b) skills the CV only lists (`listed_only`) where many jobs ask a level; (c) ongoing jobs not confirmed yet. Shown in `build_profile`'s result and offered at the end of a review; no new tool. Per-job CV suggestions cover only what is specific to that job and never repeat a general one. An LLM review of the CV's writing goes to the roadmap (generic advice).

## Design of the draft
- **Result of `draft_application`**: letter (job's language), answers (only for questions in the posting), CV suggestions for this job (CV's language), application checklist, 3-line summary of what was emphasized, warnings; or `in_progress` with a hint to call again.
- **CV suggestions** (at most 5, only what is specific to this job; one already in the general review is left out): `{kind: highlight | add | reword, cv_quote (the CV line it refers to, "" for add), proposed (in the CV's language), reason (the job requirement it answers), evidence_ids}`. `cv_quote` is verified against `extracted_text` with the profile's quote matcher; a suggestion whose quote is not found is dropped. `add` only from evidence the CV does not state (`source = user`), marked "from what you told me".
- **Gap arguments come from the writer**: it gets the job's `missing` and `partial` parts and the whole evidence, picks the argument for a gap and cites it; the linker's `related` links reach it only as hints (6.0: their recall is 31–38 % on dev).
- **Writer output is structured per sentence**: letter sentences, answers and suggestions each carry `evidence_ids`. Code checks each one, and the safety net deletes whole sentences. No free text that code cannot check.
- **Deterministic checks** (`src/app/drafting/checks.py`, reused by the eval) look at the cited items' own words, never at matching levels (§11.7: a `met` can be wrong when a split drops a qualifier):
  - unknown or inactive evidence IDs;
  - a job requirement atom or a known evidence name mentioned in a sentence must appear in the words of the items it cites, except the gap a sentence marked as a gap argument names ("I have not used Kubernetes yet, but I worked with Docker": the writer marks it and names the gap, which must be one of the job's `missing` or `partial` parts; the argument itself is checked like any other claim);
  - stated years ≤ years computed in code from the cited jobs;
  - every number, percentage or amount appears in the cited items' words (numbers survive translation, so this works across languages);
  - no salary;
  - authorization, citizenship, visa or sponsorship statements only as the profile supports them (a small EN/ES/PT phrase table);
  - `cv_quote` found in the CV;
  - length (letter ≤ 180 words, ≤ 5 suggestions), job language (stopword check), banned phrases.
- **Guidelines** (`src/prompts/application_guidelines.md`): (a) truthfulness (what may be framed, how a `partial`/`related` gap becomes an argument, never a false fact), (b) structure (letter: why this job → 2 proofs with evidence → one gap argued honestly → close; a suggestion: what + why for this job), (c) default style (concrete, short, no flattery or clichés), (d) per-language conventions (greeting, sign-off in EN/ES/PT). Versioned, part of the prompt hash. Per-user taste in `WritingStyle` through `update_profile`; priority rules > user style > default. Banned phrases in one Python list (`src/config/data/banned_phrases.py`), injected into the prompt and read by `checks.py`; the limits (words, suggestions, job sentences, iterations) are constants the guidelines are filled in from. The guidelines steer; the checks enforce.
- **Review = failed yes/no rules, no severity** (user decision, 2026-12-08): the code checks and a closed checklist the LLM reviewer answers (`src/config/data/draft_rubric.py`: specific opening, proofs answer key requirements, gap argued honestly, no claim without evidence, direct answers, job-specific suggestions), which reports only the questions that fail. A sentence's kind is not labelled by the model: one citing evidence is a claim, checked against it; one citing nothing may not name the candidate's evidence or speak in the first person, and at most `MAX_JOB_SENTENCES` (2) of them may name job requirements.
- **Two loops, two caps**: the automatic loop at most `MAX_DRAFT_ITERATIONS` = 2, stopping early when every rule passes or the count of failed rules does not drop; then the safety net deletes the sentences still failing a truthfulness check, while structure rules still failing are kept with the draft for the eval, not shown as warnings; the human loop has no cap: each `feedback` is a new version (`version += 1`, `thread_id = {draft_id}:{version}`) with `Review(source="human")` + one edit + checks + net, bounded only by the per-user cost limits of §17 in remote mode.
- **Deadline and resume are one mechanism**: each `draft_application` call runs the entrypoint for at most `DRAFT_CALL_SECONDS` (25). A cut expires the lease in a shielded `finally` and returns `in_progress`; the next call resumes the same thread with `invoke(None)` and completed `@task`s come from the checkpoint. A crash takes the same path.
- **A done draft is returned as stored** (0 LLM calls); only `feedback` makes a new version.
- **Preconditions**: a decision other than `discarded` (`APPROVAL_REQUIRED`); `job_to_show` (`JOB_NO_LONGER_LISTED`); `judge_with_current_profile` (re-screen if stale); a `not_eligible` job is drafted with a warning, never refused.
- **Checkpointer pool**: 2 autocommit connections, counted inside Azure's ~50-connection budget next to `DB_POOL_SIZE`.

10. **Three decision statuses: `saved`, `discarded`, `applied`** (user decision, 2026-12-08), over the six of `system.md` (`interviewing`, `rejected`, `offer` dropped): the simplest set. Any status can follow any other (a mistake is corrected by recording again) and there is no history: one row per job, the new status replaces the old.
11. **`eligibility_wrong` is data for the developer** (user decision, 2026-12-08): the host sets it only when the user says the verdict is wrong; it never changes a verdict and nothing reads it this phase; it is queried with SQL when the eligibility dataset grows (phase 7), and a pasted (private) job becomes an eval case only with its owner's OK. Reason: real eligibility misses reported by users are the best eval cases for the core value, for one boolean column.
12. **No suggested exclusion in code** (user decision, 2026-12-08): the `review_jobs` recipe tells the host to offer excluding a company (through `update_profile`) when the user's reason for a discard is the company. Reason: two discards of one company do not say the company is the problem (BC Tecnología has ~116 Get on Board postings, discarded for their stack), and not asking again after a "no" would need stored state; the user's own reason is the signal, and the host has it. No `reason_tags`.

13. **Decision lists** (`saved`, `applied`, `discarded`) ignore max age and keep stale verdicts with the badge "judged with your previous profile", newest decision first (user decision, 2026-12-08): they are the user's own record, which must not lose a job to its age or to a profile change. `to_review` and `filtered` keep today's rules.

## Tasks (each ends with its test passing and a small commit)

### 6.0 Carried from phase 5 (timeboxed)
- [x] Labels and metric: 4 `related` labels added with the user before any run (p3it-r01 Angular ← React, Vue, the demo's Vue ← React case; p02-r06 Kubernetes ← Docker; p02-r02 Java/Spring ← ASP.NET MVC; p11-r01 Contentful ← WordPress; see the dataset's notes); the eval reports related recall per run (labelled `related` links found / labelled) and the unlabelled `related` links found, apart from levels.
- [x] Baseline with the current prompt (run 20261205-224333, $0.0003; then from the cache): 0 false `met`, accuracy 92–95 %, identical level 90 %, related recall 31–38 % (worst run 5/16) after two label fixes agreed with the user, neither changing a result: the key for expected `direct` links renamed from `strong` to `direct`; p01-r05, p14-r03 and p14-r04 relabelled, 5 links labelled `related` that every run linked `direct`, rightly. Read case by case: p3it-r01 (Angular ← React, Vue) found in 3 of 3, so the demo's Vue ← React miss does not reproduce on this profile; real misses: Kubernetes ← Docker (the prompt's own example), Java/Spring ← ASP.NET MVC and Contentful ← WordPress 0/3; microservices/REST ← E9, E13, solution architecture ← E19 and Supabase ← PostgreSQL 1/3.
- [x] ~~One prompt attempt~~ — not done (user decision after the baseline): the draft writer gets the job's gaps and the whole evidence and picks its own arguments, citing them, with the linker's `related` only as hints, so drafts do not depend on the linker's recall; the linker prompt was tuned over four rounds and its identical-level rate sits at the 90 % bar, so a change risks false `met` and stability for every user for little gain. Revisit with these numbers if the drafts eval (6.6) shows gaps argued badly. The bar written for the attempt stays here for that day: related recall in the worst run ≥ 70 % and ≥ the baseline's worst + 20 points; 0 false `met` in all 3 runs; accuracy in the worst run ≥ 91 %; identical level ≥ 90 %.

### 6.1 Decisions
- [x] `decisions` table + migration (`user_id`, `job_id`, status, reason ≤ 500, `eligibility_wrong`, `created_at`, `updated_at`; PK (user_id, job_id)); SQL in `src/app/decisions/store.py` (idempotent upsert).
- [x] `record_decision(job_id, status, reason="", eligibility_wrong=False)`: `visible_job` (no "still listed" check), upsert, hint. Router + contract test.
- [x] Tests: idempotent upsert, another user's pasted job → `JOB_NOT_FOUND`, two users isolated.

### 6.2 Decision lists
- [x] `ListStatus` = `to_review | saved | applied | discarded | filtered`, default `to_review`; decision statuses read through `decisions` (newest first, no max age, stale verdict badged, delisted → title-only item with `no_longer_listed=true`). `JobCard` gains `decision`.
- [x] `pipeline://me`: counts per decision status + the saved and applied jobs by title, latest first (discarded only counted; titles only, so no source is asked). A search never judges again a job the user decided on (`job_ids_already_seen`).
- [x] Tests for each rule; recipe and hints updated; contract test that recipes name only existing tools.

### 6.3 Checkpointer and lease
- [x] Startup: checkpointer `setup()` under the migration lock (`src/db/startup.py`); the small autocommit psycopg pool in the lifespan (`AppState.checkpointer`, `src/db/checkpointer.py`: at most 2 connections, none opened until a draft runs).
- [x] **Verify first**: an entrypoint with 2 `@task`s on the Postgres saver, cancelled after task 1, resumed with `invoke(None)` → task 1 not re-run. Plan B if it fails: one entrypoint call per step, state in `drafts.content`. **Go** (2026-12-08, `tests/integration/test_draft_checkpointer.py`): cut through an anyio scope while task 2 ran, task 1 ran once and the result was right with `durability="async"` and `"sync"`; `"exit"` left nothing to resume (`EmptyInputError`). The workflow runs with `"sync"`.
- [x] `drafts` table + migration; lease taken with one conditional UPDATE (`lease_until IS NULL OR lease_until < :now`, simplified with the user: no `running` status, no attempt counter), a held draft turns the call away at once, freed in a shielded `finally`, expires after `DRAFT_LEASE_SECONDS` (60). Tests: a second call turned away, cancel through an anyio scope frees it (fails without the shield), an expired lease is taken. The busy result and deleting the thread on done/failed go with the workflow (6.4).

### 6.4 Draft workflow
- [x] `application_guidelines.md` + `phrases.py`; the user reviews the guidelines before the writer prompt is built on them.
- [x] LLM tasks `draft_write`, `draft_review`, `draft_edit` in `LLM_TASKS` + `src/llm/prompts/` (`drafting_common.py` shared; the draft sentence by sentence in `src/models/drafting.py`). Stable prefix (guidelines, schema); then evidence block, job facts + levels + `argue_with`, CV text and posting text fenced as untrusted, style.
- [x] `src/app/drafting/`: `inputs.py` (writer context from `level_job`), `load.py`, `checks.py`, `safety_net.py`, `graph.py` (entrypoint + `@task`s; a call pauses between steps, never inside one), `run.py` (start or resume a version's thread), `result.py`, `lease.py`, `store.py`.
- [x] `draft_application(job_id, feedback="")` tool + router. FakeLLM tests: loop stops at the cap, safety net removes unsupported sentences, an unverified `cv_quote` is dropped, feedback → new version, a done draft costs 0 calls.
- [x] `src/app/drafting/checklist.py`: the application checklist from job facts, the verdict and the letter's argued gaps. Tests: each item present only when its data exists.
- [x] Measure with the real model on 2 jobs (~$0.02, user's OK): call time, iterations, cost. Done 2026-12-09, two runs on Zaelot (en) and Continuum (es), $0.015 in all: steps 2–7 s, a draft $0.001–0.003 and 11–20 s in one call (two with the provisional 15 s step time, now 8), 0–2 edit rounds. The first run's net deleted an honest gap sentence labelled "Contentful experience": `gap_unknown` became a form rule whose message lists the job's gaps; the second run deleted nothing.

### 6.5 General CV review
- [ ] `src/app/profile/cv_review.py`: the three lists of decision 9, counted over the user's open judged jobs (reusing the common-gaps counting and `listed_only`); added to `build_profile`'s result; the `review_jobs` recipe offers it at the end of a review. Tests: user evidence not in the CV is suggested with its count, a listed-only skill only above the threshold, nothing from another user's jobs.

### 6.6 Flow, client, eval
- [ ] `review_jobs` recipe: cards → STOP → decisions (a discard whose reason is the company → offer to exclude it through `update_profile`) → offer drafts → `draft_application` (call again on `in_progress`) → STOP → feedback or approve → "I applied" → `record_decision(applied)`. Server instructions, skill description ("prepare an application"), terminal client shows drafts.
- [ ] `evals/suites/drafts.py` + `SUITES` line: ~5 dev postings, sample profile; metrics from `checks.py` (unsupported claims after the net = 0 as gate, how often the net fired, length, language). The user runs `make eval DATASET=drafts` and reads the drafts.
- [ ] E2E with fakes: search → screen → list → decision → draft → feedback.

### 6.7 Phase close
- [ ] Demo in the client and Claude Code (full flow with an approved draft); `system.md` (§9, §11.7, §12, roadmap: tailored `.docx` CV, translated CV, LLM review of the CV's writing) and `CLAUDE.md` decisions in the same commits as the code; PR, CI green; Current phase → 7.

## Definition of done
Decision → draft (letter, answers, CV suggestions, checklist) → feedback → approved → applied, in the client and in Claude Code. Draft eval gate: 0 unsupported claims. Checkpointer resume proven by a test. `make test` and `make lint` green.

## Verification
- Each task: `make test-fast` / `make test` output shown.
- Integration tests: lease and resume; tenant isolation.
- Contract tests: 2 new tools, `list_jobs` statuses, recipes.
- Evals: the user runs `make eval DATASET=matching` (6.0) and `DATASET=drafts`.
- End to end: `make db && make dev`, `make client`, `/prompt review_jobs`: save one job, discard one saying the company is the reason (exclusion offered), draft, give feedback, record applied, `list_jobs status=applied`.

Stopped at (2026-12-08): 6.1, 6.2 and 6.3 done (decisions, lists, pipeline, checkpointer resume proven, lease). Next: 6.4, starting with `application_guidelines.md` + `phrases.py`, which the user reviews before the writer prompt is built on them.
