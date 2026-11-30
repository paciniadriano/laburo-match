# Phase 3 — Profile

**Goal:** real onboarding. The user's own CV comes in through a signed upload link, becomes cited evidence, the user confirms or corrects it in conversation, and the profile becomes complete with known vs unknown fields (`system.md` §8, §9, §12). Searches then run on that profile instead of the seeded one. The phase also ships the first MCP prompt with a feedback stop (`setup_profile`).

**Scope decisions for this phase:**
- **Nothing in the phase table is cut** (user decision).
- **Home location is stored as text only.** GeoNames resolution and the hybrid/on-site completeness check arrive with phase 4.
- **`make seed` stays** for tests and demos; the real profile lives only in the local database.

**Order:** 3.1 → 3.10. Each task ends with its test passing and a small commit.

## 3.1 Profile model and tables
- [x] `models/profile.py` extended to the §8 fields needed now: constraints (country, citizenships, work authorizations, security clearance, visa sponsorship needed, accepted modalities, home location text + max commute km), preferences (target roles, seniority, preferred/avoided stack, min salary), exclusions (companies, keywords, max job age), writing style, contact. `None` = never asked, `[]` = confirmed empty
- [x] `is_complete` computed in code (`app/profile/completeness.py`): country, work authorizations, accepted modalities, target roles, active CV. The hybrid/on-site home location check waits for phase 4. The seed switches to it in 3.2, once it can store the sample CV through the same intake
- [x] Alembic migration: `cv_files`, `profile_changes`, `profiles.contact`; on `evidence` the language, CEFR level, level source and `cv_file_id` columns (§9)
- [x] Tests: completeness rules; known vs unknown; migrations up/down/up; one active CV and one pending change per user; language evidence checks; deleting a CV deletes its evidence

## 3.2 Signed upload link and CV intake (`/upload`)
- [x] `core/security.py`: HMAC-signed token bound to the user, 15-minute expiry (`UPLOAD_SIGNING_SECRET`), constant-time check
- [x] `routers/ui.py` + `src/ui/upload.html` (plain HTML + vanilla JS): `GET` serves the page; `POST` checks magic bytes, ≤ 5 MB, ≤ 10 pages; a second upload replaces the first. Token in the URL fragment, sent in `X-Upload-Token`; raw body with a streaming cap; strict CSP
- [x] `make seed` stores `data/samples/sample_cv.pdf` through the same intake and computes `is_complete` with `missing_required_fields`
- [x] PDF text with `pdfminer.six` in a subprocess with a timeout (ported from spike 1.6); quality check before any LLM call (100 chars/page, 5 % bad chars incl. `(cid:N)`, 60 % readable words) → `CV_SCANNED` / `CV_UNREADABLE`; stored in `cv_files`, never on disk
- [x] Verified: FastMCP's Host/Origin guard covers custom routes (it is app-wide middleware): a foreign Host gets 421 and a foreign Origin 403 on `/upload`, and the same requests reach the route with the guard off
- [x] Tests: valid, expired and forged token; non-PDF, oversize, too many pages; scanned and garbled fixtures rejected; a subprocess timeout kills the worker. Fictional fixtures only (sample CV + generated hard PDFs)
- [x] Checked on 7 real CVs (kept outside the repo): one was wrongly rejected and two came out scrambled. Fixed: an unmapped glyph counts once, `char_margin=4`, blocks repeated from earlier pages are removed. All 7 pass; fictional tests cover each fix

## 3.3 `profile_build` LLM task
- [x] `llm/prompts/profile_build.py` and its schema in `models/`: evidence items (kind, name, quote, strength `detailed`/`mention`/`weak`, periods), language items (level, source), suggested target roles, inferred location. Registered in `LLM_TASKS`, stable prefix first, CV fenced as untrusted
- [x] Code verifies quotes verbatim against the CV text, computes years as the union of periods, assigns stable labels E1…, drops ID numbers and birth dates, deduplicates languages; a new CV deactivates the old CV's evidence. Read once per CV and kept (after review it is the user's profile; the version hash is recorded for audit). Skills store `based_on` (the items they rest on), not copied dates; ongoing jobs stay open with `counted_until`; years are computed when needed
- [x] Tests: fake LLM output with a fake quote, overlapping periods, a personal ID and a duplicate language
- [x] One real call verified on the sample CV (and on 11 consented real CVs kept outside the repo: experiences match a hand count on all 12, 4 of ~600 items dropped, $0.02 in total)

## 3.4 CEFR table
- [x] `config/data/levels.py`: certificate → CEFR (§8). Certificate levels are shown "to confirm", never applied automatically
- [x] Tests per certificate family (and the seed now stores the sample's languages through the table)

## 3.5 `build_profile` tool
- [x] No active CV → signed upload link. CV present → evidence summary, inferred fields, language levels to confirm, 2–3 vague (`weak`) mentions, missing required fields, `next_step_hint`
- [x] Idempotent: the same CV is never extracted twice. `CV_SCANNED` and `CV_UNREADABLE` come from `/upload` (3.2), which now also reads the CV; `build_profile` raises neither
- [x] Tests: contract (simple parameter types, annotations); both branches; second call makes no LLM call

## 3.6 `update_profile` (two-step)
- [x] `profile_update_parse` LLM task: natural language → structured diff validated by Pydantic
- [x] Preview stored in `profile_changes`, bound to `profile_version`; `apply=True, change_id=…` applies with `UPDATE … WHERE profile_version = :expected`; superseded, expired or unknown → `NO_PENDING_CHANGE`; stale → `PROFILE_CHANGED`
- [x] Evidence edits in the diff, because they are what `build_profile`'s questions ask for: confirm or set a language level (`level_source = user_confirmed`), confirm an ongoing job (clear `counted_until`) or close it at a date, add user evidence (`source=user`) for a vague mention, optionally `based_on` a job. A part of the diff whose label is not an active item of the right kind (an ended job "confirmed" as ongoing, a level for another language) is taken out and listed as not applied with its reason; the rest of the answer still previews. Every evidence write (new CV, reading, edit) bumps `profile_version`, so a preview computed before a new CV can never apply
- [x] After applying, the result says the verdicts of the latest search are now stale (the fit delta waits for matching in phase 5). Writing style goes through the same path
- [x] Tests: preview then apply; a new preview supersedes the old one; a stale preview is rejected; isolation between users

- [x] Found in the first real demo (2026-11-30) and fixed: (1) a study's outcome could not be recorded (no diff part, no question): `education_status` edits, a `build_profile` question for studies with no known outcome, and `education_level` and `education_status` in the evidence hash; (2) a short correction ("the rest is fine") lost what the earlier preview had shown, because the model only saw the saved profile: the unexpired pending preview made against the same version now goes into the model's input, the tool text and the recipe say to send everything, never the correction alone. Checked with the real model on the demo's shape: without the pending preview the authorization, modalities and roles came back empty; with it they were kept, and the three studies became `completed`. `make test` 705 passed
- [x] Found in the first terminal-client demo (2026-11-30) and fixed: nothing returned the saved profile, so "what roles does my profile have?" was answered with the CV's suggestions ("I see no other roles") and the review kept offering already-settled suggestions as pending. `build_profile` now returns `saved` (the three blocks as confirmed) and `suggested` only for fields not yet settled (`open_suggestions`, also what the `update_profile` parser is shown, so an "ok" can never overwrite the user's own roles); a complete profile gets its own hint. Checked on the real local profile. `make test` 713 passed

## 3.7 `setup_profile` MCP prompt
- [x] Shared fragments in `src/prompts/fragments.py`, also used by the server `instructions`; the §12.3 flow with its two STOPs
- [x] Contract test: the prompt is listed and its text contains both stops

## 3.8 Search uses the real profile
- [x] `search_jobs`, prefilter and eligibility read country and target roles from the real profile; `PROFILE_REQUIRED` with an incomplete real profile
- [x] Tests: incomplete profile → `PROFILE_REQUIRED`; a profile completed through `update_profile` searches with its roles

## 3.9 Terminal client
- [x] A command that runs an MCP prompt (`/prompt setup_profile`, §4) and prints the upload link
- [x] Client smoke test covers the command

## 3.10 Profile eval
- [x] `evals/datasets/dev/profile_build.json` from the spike 1.6 hand labels of the fictional CVs (sample, two-column, design-tool export); the real CV's labels stay local, never committed
- [x] Metrics: experience and skill recall, quotes verbatim, no personal-ID leak, cost. Reuses the eval cache and budget guard
- [x] Result recorded here
  - **2026-11-30, dev, `gpt-6-luna`, version `94a1c21a2fd3`, $0.0038:** experiences complete (company + title + period) 11/11; skills 56/56; languages 9/9; citizenships 3/3; quotes in the CV 110/110 (model's draft); personal data kept in stored evidence 0 (gate PASS), proposed by the model 0.
  - The first run scored 8/11: the same freelance job failed on all three CVs. The model had read it right (title and dates, `company: ""`); the label said "Self-employed", but the schema defines `company` as `""` when there is none. Fixed in the label and the metric (no employer → matched by title), not in the prompt.
  - **Limits:** 3 fictional CVs with two label sets, so this saturates and says little about hard cases; the real CVs were checked by hand in 3.3. The model never proposed a personal identifier here, so the leak gate is exercised by unit tests, not by this run. Names of references have no pattern and are not covered.

## Out of scope (later phases)
- **Phase 4:** GeoNames resolution of the home location and the hybrid/on-site completeness check.
- **Phase 5:** matching and the fit delta after a profile change.

## Carried into phase 4
Read these when writing the phase 4 spec.
- The question about the language the CV is written in already exists (`summary.py`); what is left is to propose "native" in the same line when that language is not English, and never to infer a language from the country (user decision, 2026-11-30: not needed in phase 3).
- Eligibility eval: add a case with an exclusion whose quote may be cut before the marker ("except", "salvo").
- The profile eval saturates on 3 fictional CVs (11/11): add harder labelled cases when the extraction or prompt changes.
- First real `profile_update_parse` call (2026-11-30, invented request, about $0.001): the strict schema is accepted and the diff is right, but "I live in Argentina" filled `home_location` with the country. That field is a city or town for the distance check: when phase 4 resolves it with GeoNames, make the prompt leave it null unless a place smaller than a country is named.
- A job with a finished `run_jobs` row counts as already seen (`job_ids_already_seen`) whatever changed in the profile since: a job discarded by a rule that reads the profile (the title blocklist by target roles, `office_abroad` by country) is never reconsidered after the user adds a role or changes country. Decide in phase 4, with the profile-aware prefilters, whether those discards expire when `screening_hash` changes.
- Contact fields by regex in code stay in phase 7.

## Definition of done
- [ ] `make test` green and `make lint` clean; CI green on the PR
- [x] Demo from Claude Code **and** from the terminal client: `setup_profile` → upload link → the user's own CV → confirmations → `update_profile` preview → apply → `search_jobs` uses the real roles and country (output shown). The real CV and profile live only in the local database
- [x] Profile eval on dev recorded here
- [x] New decisions as one line in `CLAUDE.md`; `system.md` updated only where a contract changed
- [ ] PR to `main`; **Current phase** → 4

Stopped at: phase 3 built and demoed from Claude Code and the terminal client (2026-11-30); left: commits, PR to `main` with CI green, **Current phase** → 4. Then write the phase 4 spec in plan mode, starting from "Carried into phase 4".
