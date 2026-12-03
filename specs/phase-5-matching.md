# Phase 5 — Matching

## Goal
Phase 4 closed (PR #4 merged, b67b488): search + eligibility work end to end. Today a card says *whether* the user can apply, not *how well they fit*: `run_jobs.fit_band`, `gaps`, `flags` exist but nothing fills them, the shortlist ranks by title relevance as a stand-in, and the review flow (`review_jobs`, `explain_match`, `ask_posting`, `analyze_posting`) does not exist. Phase 5 adds matching with the design validated in spike 1.7 (split into atoms → LLM links atoms to evidence `direct`/`related` → code computes levels; 0 false-`met`, 84–90 % accuracy, 93–94 % stable) and completes the review flow. It also carries the extraction change deferred from phase 4 (`excluded_places`, works-for-a-client flag).

## Decisions taken with the plan (approved 2026-12-02)
1. **Keep `requirement_split` as its own task** (spec design), cached with the job's extraction and shared by every user. Reason: the matching eval feeds hand-written requirements to split → link → level, exactly as in the spike; folding the split into extraction would force aligning extracted requirements with labels by fuzzy text. Cost: one extra small call per job, once, shared.
2. **Linking runs per job inside the screening worker**, one call with that job's uncached atoms (typically 10–25 = the "chunk"). "Deduplicated across the run" comes from the atom cache (same `atom_key` → hit once linked); two workers may link the same atom twice in a round: accepted. No run-wide linking stage: it would fight the time-bounded worker pool of `screen_batch`.
3. **Cache the links, compute levels at read time.** Levels depend on years, and an ongoing job's years grow daily; the cache stores what the LLM said (links + linked items' content hashes), code recomputes levels from today's evidence. `met`-only reuse after an evidence change stays as recorded in CLAUDE.md.
4. **No fit delta in `update_profile` (defer).** After answering gaps, evidence changes → `screening_hash` changes → the next `search_jobs` treats those jobs as not seen and re-judges them (extraction/split cached, only changed atoms re-linked). The recipe says "search again to see updated fit". Saves a targeted-rematch path and its tests. (Spec §11.4 / §12.1 updated in the same commit.)
5. **Seniority is a badge** (under / fit / over), never changes the band or the order. **No laundry-list flag** (measured in 5.1, see CLAUDE.md).
6. **Resources this phase**: `profile://me` and `jobs://{job_id}`; `pipeline://me` waits for decisions (phase 6), `system://status` for usage (phase 8).
7. **Matching eval grows modestly**: dev 5 → 10 postings, test 2 → 5, from recorded fixtures (incl. Spanish and Google ones), labels written before any run, doubtful ones reviewed by the user (as in spike 1.7).

## Tasks (each ends with its test passing and a small commit)

### 5.1 Extraction change (job-level, shared)
- [x] `JobFacts` gains `requirements[]` (text normalized in English, quote, `type` ∈ skill/experience/language/education/credential/soft/condition, `required` ∈ required/nice_to_have/unspecified, `min_years`, `qualifier` ("advanced", "strong"; "" if none), `language` + `cefr` for language, `education_level` + `equivalent_experience_ok` for education), `seniority_words`, `flags` (`works_for_client` with quote), and `excluded_places[]` on location restrictions. Files: `src/models/job_facts.py`, `src/llm/prompts/job_extraction.py`, quote verification in `src/app/jobs/verify.py` (unverified requirement quote → requirement kept, quote dropped; unverified flag quote → flag dropped).
- [x] Eligibility: a verified `excluded_places` naming the user's country → `not_eligible`; not naming it → the exclusion-marker rule no longer forces `doubtful` for that restriction (`src/app/eligibility/rules.py`; CLAUDE.md line on exclusion markers updated).
- [x] Re-extract the eligibility eval set (user runs `make eval DATASET=eligibility`, ~$0.01); gate must still PASS. Measure required counts per job (laundry-list decision) and `works_for_client` hits on the recorded set if cheap.

### 5.2 `requirement_split` task
- [x] New LLM task (`src/llm/prompts/requirement_split.py`, registry in `src/llm/tasks.py`), output per requirement `{combinator, atoms[]}`; port from spike `split.py` (orphan `spikes` branch). Stored next to the extraction (`job_extractions.split JSONB`, `split_version_hash`; Alembic migration), computed once per job. Only for skill/experience/credential types.

### 5.3 Code-only types
- [x] `src/app/matching/code_types.py`: language (CEFR compare via `config/data/levels.py`; self-assessed noted), education (ordinal scale; "or equivalent experience" + enough years → met), soft → `not_assessable`, condition → shown apart. Unit tests from spike `levels.py` cases.

### 5.4 Linking, levels, cache
- [x] `requirement_linking` task (port `link_atoms.py`): system prompt (stable) → user's evidence block (names + quotes, no dates/years/strength; stable per user, so provider-cached) → atoms last. One-line invented examples incl. "SQL" ← "MySQL": `direct`.
- [x] Levels in code (`src/app/matching/levels.py`, port spike `levels.py`): §11.4 table, union of intervals reusing `src/app/profile/periods.py`, weak never `met`, `all`/`any` combination.
- [x] `atom_links` table keyed by the hash of the evidence as the model sees it (no years in `atom_key`, levels never cached: a corrected job changes its skills' levels without a call). Unknown evidence IDs dropped and counted.
- [x] Integration tests: hit, miss, `met` reuse after an unrelated added item, no reuse after a linked item changed or deactivated.

### 5.5 Matching eval (dev)
- [x] `evals/suites/matching.py` + `SUITES` line: hand requirements → split → link → level against labels; metrics: false-`met` (gate: 0 on non-excluded items), level accuracy, identical-level rate over 3 runs, split stability. Port the spike's `evaluate.py`.
- [x] Grow datasets (decision 7), labels before running; user reviews the doubtful ones. Qualifier rule ("advanced" lowers to `partial`?) decided here with the data, not before. Decided: a qualifier lowers only a `mention` to `partial` (4f772ff). Dev result after four prompt rounds (5a96fc4, run 20261203-035950): accuracy 93–96 %, identical level 90 %, gate FAIL by 1 false `met` in 1 of 3 runs (p07-r11, a nice-to-have whose generic "customer-facing engineering role" atom flipped 1/3, 3/3, 0/3, 1/3 across rounds). Prompt tuning on dev stopped there (user decision): the gate is not lowered and is judged again at 5.11.

### 5.6 Matching in screening: band, seniority, card
- [x] `screen_one` runs split + linking + levels for `eligible`/`doubtful` jobs; `run_jobs.fit_band`, `gaps`, `seniority_fit`, `requirements_met`/`requirements_scored` filled (migration c3e7a9d1f5b8).
- [x] Fit band (`src/app/matching/band.py`): credit met 1 / partial 0.5 / missing 0; weight required 2 / unspecified 1 / nice 0.5; soft and condition excluded; High ≥ 0.75, Medium ≥ 0.55, else Low; any missing required caps at Medium; no scoreable requirement → no band. Thresholds are constants, checked on the dev postings.
- [x] Seniority badge (job words + required years vs profile seniority + total experience years).
- [x] Card: fit band, one-line pro/con, badges (flags, qualifiers, seniority). Order: eligibility → band → age (title relevance only as tiebreak) in `report.py` and `listing.py`.
- [x] `screening_hash` adds `evidence_set_hash` + seniority preference.
- [x] Measure a round: jobs per 20 s before/after matching on the demo data. Matching made extraction 10× longer (1–2 jobs per 20 s round vs 53 in phase 2); after the round redesign (25 s, opening wave, 15 s extraction window, cut rule, output caps, fixed DB pool, backend validation), measured with the real model on fixtures: 30 workers 30 jobs, 60 workers 71, 3 users × 30 ~32 each, no 429. Default 45 workers by tokens per minute. Next lever: `reasoning_effort=none` for extraction (about half the output is reasoning), tried before 5.11 with its evals.

### 5.7 Review stop pieces
- [x] `common_gaps`: required atoms `missing` in ≥ 2 shortlisted jobs ("Kubernetes is missing in 4 of 10 jobs. Do you have it?"); answers go through `update_profile` as user evidence (already supported). Built over every open job of the run, not only the 10 cards (the shortlist moves each round), with `unspecified` atoms too (15 of 33 postings mark nothing as required), at most 5; an `any` requirement missing whole adds each alternative on its own, so "React or Vue" and "React" are not two overlapping questions (user review). Known limit: a "no" is not remembered, so the next search may ask again.
- [x] Header count "Since your last search: N new" counts only jobs seen for the first time (phase 4 note). `new_since_last_search`: open jobs no other run of the user had judged (a job queued but never judged is new); null on the first search.

### 5.8 Staleness and lazy re-screen
- [x] `src/app/screening/refresh.py`: latest done row with current `screening_hash`, else a `single` run that screens the one job (caches make it cheap). Used by `explain_match` (and `draft_application` in phase 6). Reuses `screen_round` with one worker (claims, deadline, failures, host cancel); `JOB_NOT_FOUND` for a position, an unknown id or another user's pasted job; `JOB_NOT_JUDGED` when the re-screen fails or is cut, and asking again makes a new run.

### 5.9 Tools
- [x] `explain_match(job_id)`: eligibility + quotes + disclaimer, requirements table (evidence, relation, level, qualifier, "how to argue it" from `related` links), what the posting does not say, flags, apply route, verdict. `JOB_NOT_FOUND` on non-UUID. Also `JOB_NO_LONGER_LISTED` (Get on Board's 24 h rule, checked before re-screening); `level_job` split out of `match_job` so the table and the band share one computation; reason codes in words with a test that every code has them.
- [x] `ask_posting(job_id, question)`: answer from stored facts when the question maps to a field (0 LLM calls), else `job_qa` task with verified quotes; statuses `answered`/`not_mentioned`/`ambiguous`/`contradictory`. Changed with the user: every question goes to `job_qa` (no keyword routing), with the source's declared fields as a quotable block of their own; showing a job (visible + still listed) moved to `app/jobs/showing.py` for both tools.
- [x] `analyze_posting(text, url="")`: sanitize + cap, reuse same user's same text, private job (`owner_user_id`), `NOT_A_JOB_POSTING`, `single` run, returns the card. Requires a complete profile. Returns the `explain_match` result instead of the card (shared `explanation()`); title = first line; the tool description lists the blocked sites from `known_sites.py`.
- [x] Contract tests: names, annotations, no `anyOf`, error shapes. Error shapes checked through a real MCP client (`[CODE] message`) for the three job tools.

### 5.10 Workflow, resources, skill
- [x] `review_jobs` prompt + `get_workflow_instructions(workflow)` tool from the same functions in `src/prompts/` (single source); server instructions updated. The recipe names only tools that exist (decisions and drafts join in phase 6; a contract test checks it); the blocked sites come from `known_sites.py`; the round is ~25 s in the texts.
- [x] Resources `profile://me`, `jobs://{job_id}` (owner check for pasted jobs) in `src/resources/` + `routers/resources.py`. Domain errors reach the host as `[CODE] message` (`ResourceError`, an `McpError` on the client); `jobs://` follows `job_to_show` and never calls the model (`cached_facts`).
- [x] `.claude/skills/laburo-match/SKILL.md`. A pointer to the workflow tool only: no rule or site list copied into it.

### 5.11 Phase close
- [ ] Extraction with `reasoning_effort=none`: re-measure a round (scratch script, ~$0.05) and run the eligibility and matching evals in the same pass as the ones below; adopt only if both gates hold.
- [ ] Test-split matching eval (user runs `make eval-test DATASET=matching`); dev eligibility eval still PASS. The dev matching gate failed by one flipping item (see 5.5): 0 false `met` on test → the problem is local; false `met` on test too → a structural fix (a `direct` link counts only when two independent linkings agree), not more prompt rules.
- [ ] Demo: review flow in the terminal client and in Claude Code (live Get on Board; SerpApi only with OK).
- [ ] `system.md` / `CLAUDE.md` updated for every contract change (in the same commits); PR, CI green; Current phase → 6.

## Definition of done
Review flow complete in the client and Claude Code (search → screen with fit bands → explain → ask → paste a posting); matching eval on dev with 0 false-`met` on the gate items; eligibility dev eval still PASS after the re-extraction; `make test` and `make lint` green.

## Verification
- Each task: `make test-fast` / `make test` output shown; new unit tests for levels, bands, code-only types; integration tests for the atom cache and single-run re-screen; contract tests for the 3 new tools.
- Evals: `make eval DATASET=matching` and `DATASET=eligibility` (user runs them; costs cents; output pasted).
- End to end: `make db && make dev`, then `make client`: `/prompt review_jobs`, check cards show bands, `explain_match` on one, `ask_posting` a salary question, paste a posting into `analyze_posting`.

## Reused code
- Spike 1.7 on orphan branch `spikes`: `spikes/1.7-linking/{split,link_atoms,levels,evaluate}.py`, datasets already in `evals/datasets/{dev,test}/matching.json`.
- `src/app/screening/screen.py` (`screen_one`), `src/app/screening/report.py`, `src/app/jobs/listing.py`, `src/app/screening/screening_hash.py`, `src/app/jobs/verify.py`, `src/app/profile/periods.py`, `config/data/levels.py`, `src/llm/tasks.py` + `runner.py`, `evals/run_eval.py` + `evals/suites/`.

Stopped at (2026-12-03, second note): 5.1–5.4 done and the 5.5 suite built. Eligibility dev eval after the workplace-names-an-office fix (03b66cf): 97 %, PASS. First matching dev eval on the 35 spike items: 0 false `met` in 3 runs, accuracy 90–94 %, identical level 88 % (target 90 %), identical split 69 %; the one firm-label miss (achievements linked instead of jobs for "software engineering") led to showing each item's kind to the linker (93b83bf). Datasets grown to dev 10 postings / 79 items and test 5 / 51, labels committed before any run (9ce0fc2) and the doubtful ones reviewed by the user (648aad3). Dev database still lacks the two phase 5 migrations (`make migrate`). Next: the user runs `make eval DATASET=matching` on dev and pastes the output; read every disagreement, decide the qualifier rule with that data, tick the dataset box; then 5.6.

Stopped at (2026-12-03, third note): 5.5 closed. Qualifier rule decided and built (4f772ff); split and linking prompt fixes from four dev rounds, p02-r01 relabelled met by the user, pavalith-r05 text corrected (5a96fc4). Dev gate still FAIL by p07-r11 flipping 1 of 3 runs; no more tuning on dev, judged again with the test split at 5.11. Next: 5.6 (matching in screening: band, seniority, card).

Stopped at (2026-12-03, fourth note): 5.6 half done. Fit band (`src/app/matching/band.py`), seniority badge (`seniority.py`), `screening_hash` over the whole `JudgingProfile` (adds `evidence_set_hash` + seniority preference), and `screen_one` matching eligible/doubtful jobs into `fit_band`, `seniority_fit`, `requirements_met`/`requirements_scored`, `gaps` (migration c3e7a9d1f5b8). Dev database lacks 3 migrations (`make migrate`). Next in 5.6: card (band, pro/con from the counts and the first gap, badges) and order eligibility → band → age in `report.py` and `listing.py`; then check the band thresholds on the dev postings and measure a round.

Stopped at (2026-12-03, fifth note): 5.6 card and order done (d1d5bad shared order eligibility → band → age, title only a tiebreak; 9e8b8a4 card `fit_band`, `fit_summary`, `badges`; 383c7ac Medium band from 0.55, read on the dev labels). Fixed ad9e979: the profile fingerprint crashed on office areas, so a profile with them could not search. Measuring a round (user's dev profile, fixtures only, ~$0.01) found 1–2 jobs per 20 s round against 53 in phase 2: extraction now takes 8–13 s (output ~1,800 tokens), the round's first job ran alone and used the whole round. Round redesign agreed, in order: (1) done, 113d194: no DB connection held while the model answers; (2) `round.py`: up to 30 workers, a job that needs extraction starts only at the round's start, known jobs any time, cap 25 s, the round ends when nothing is left; (3) one "needs extraction" predicate shared with the extraction cache; (4) no retry inside a round, a cut or a failure counts an attempt (not a known job cut late, not a host cancel), `failed` after 2; (5) `max_output_tokens` per task; (6) small DB pool, not tied to workers; (7) `CLAUDE.md` and `system.md` round decision rewritten with these numbers; (8) re-measure with 30 and 60 workers, 1 and 3 simultaneous users, counting 429 retries. Next: step 2.

Stopped at (2026-12-03, sixth note): round redesign done and measured (6af70c3, 4343ef8, ef3c3c8, b19fc44, 28481b1, 315c5d4, 7a825c6 and this docs commit): opening wave, 15 s extraction window, attempts only for failures and opening-wave cuts, output caps, DB_POOL_SIZE, backend validating answers itself, LLM_CONCURRENCY 45. 5.6 closed. Next: 5.7 (`common_gaps`, header count).

Stopped at (2026-12-03, seventh note): 5.7–5.10 done. 5.7 common gaps (any-alternatives counted apart) and `new_since_last_search`; 5.8 `refresh.py`; 5.9 `explain_match`, `ask_posting` (always `job_qa`, with the source's declared block), `analyze_posting` (returns the explanation), error shapes through a real MCP client; 5.10 `review_jobs` + `get_workflow_instructions` (recipes name only existing tools), resources, skill. Next: 5.11, starting with the extraction `reasoning_effort=none` experiment and the evals (user runs them), then the demo and the PR.

Stopped at (2026-12-03, eighth note): nothing left in 5.1–5.10. Open before 5.11: push the branch (25 commits CI has not run on yet); write down in the `system.md` roadmap that an apply link inside a posting's text is not extracted (only `apply_email`), for the next extraction change. The `ask_posting`, `analyze_posting` and explanation evals belong to phase 7 (§21), not 5.11. The demo needs the server running (`make db` + `make dev`, or `make up`). Next: those two items, then the extraction `reasoning_effort=none` experiment.
