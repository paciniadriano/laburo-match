# Phase 4 — Search & eligibility

**Goal:** a full search with audited discards: two sources (Get on Board + Google Jobs via SerpApi, its quota checked against the provider), cross-portal dedupe with canonical jobs, an LLM planner with one replan, profile-aware prefilters that are reconsidered when the profile changes, freshness and agency/ghost flags, eligibility eval on the dev split. Last, decoupled block: hybrid/on-site with GeoNames.

**Order:** 4.1 → 4.10; 4.10 can be cut without touching the rest. Each task ends with its test passing and a small commit.

## 4.1 Carry-overs from the phase 3 review
- [x] `screen_round`: separate cancellation from failure. A non-cancellation exception from `screen_one` (eligibility, saving) goes through `record_failure` (counts the attempt; reuses `src/app/screening/results.py`), the call continues; `release_after_cancel` only on timeout/cancel. Test: rules raising for one job → it ends `failed` after 2 attempts and the run finishes.
- [x] `listing.py:38` → `postgresql.distinct_on`; `path_separator = os` in `alembic.ini` (warnings gone from `make test`).
- [x] `CLAUDE.md`: the "no LLM call under a row lock" decision names the profile row; the CV row lock during its first reading is the stated exception.
- [x] Local start with empty `UPLOAD_SIGNING_SECRET` → clear error from `build_profile` (domain error), not a masked generic one.

## 4.2 Generic sources and demo mode per source
Today source-specific knowledge leaks outside `sources/`: `SourceQuery` only carries Get on Board categories, `plan.py` writes `{"getonbrd": …}`, `SOURCE_LABELS` lives in `config/constants.py`, and `jobs.source` has a hardcoded `CHECK` list. Goal: adding a source touches only `sources/<name>.py`, one registry entry and its fixtures.
- [x] Source-neutral `SourceQuery` (target roles/keywords, country, language, accepted modalities, max jobs); each adapter translates it (Get on Board → categories + keyword search; Google Jobs → `q` + `location`/`gl`).
- [x] One registry entry per source in `sources/registry.py`: name, attribution label (replaces `SOURCE_LABELS`), live and replay factories, `key_setting`. The quota counter field arrives with 4.3, where it is first read; "declares modality" is dropped: a `SourceJob` already carries what the source declared. `listing.py`, `report.py`, `extract_batch.py` read the label from it.
- [x] Replace `DEMO_MODE` with `LIVE_SOURCES` (comma-separated, default empty = every source replays its fixtures); a source with a quota is live only when listed and its key is set. Update `settings.py`, `.env.sample`, `system.md` §6, `CLAUDE.md` Environment note.
- [x] Migration: the hardcoded `jobs.source` `CHECK` becomes two structural ones (name format; `pasted` if and only if the job has an owner); upsert validates the source against the registry (`pasted` stays reserved).
- [x] Tests: registry builds live/replay per `LIVE_SOURCES`; quota source never live without a key; a fake third source registered only in the registry flows through `search_jobs` → `screen_batch` → `list_jobs` with no other change.

## 4.3 SerpApi usage cap
- [x] Usage counter in Postgres (one row per counter and month, atomic "increment if below cap" before each request) in `core/usage.py`; `SERPAPI_MONTHLY_CAP` enforced in code; replans and `make record-fixtures` count. Test: concurrent reservations never exceed the cap; month rollover.

## 4.4 Google Jobs adapter
- [x] Record ~5 real searches (user's country/roles, `location`/`gl`), scrub with the existing script, save under `fixtures/sources/google_jobs/`. Recorded 2026-11-30 with `make record-google-jobs`: 6 reservations (one `ReadTimeout`), 5 files, 30 jobs. What the real answers showed:
  - Two English queries (`AI Engineer`, `remote Full-stack Developer`) with `hl=en` in Argentina returned **0 results** ("Google hasn't returned any results", status `Success`). Kept as the empty-result fixtures (`search-3`, `search-4`); the adapter must treat them as "no jobs", not as an error. The cause is `hl`, not the query language (see the probes below).
  - No `job_highlights`, no `work_from_home`: only `schedule_type` (28 of 30 "Tiempo completo"), `posted_at` (23 of 30, **relative and localized**: "hace 6 días"; the sample's other 7 have none) and `salary` (9 of 30, local text "De $92,7 M a $139 M por año").
  - `location` is free text ("Argentina", "Cdad. Autónoma de Buenos Aires", "Argentina (y 78 ubicaciones más)") and missing on 1 of 30. Modality is only in the description (15 of 30 mention remote/hybrid/on-site), so `modality` stays `unknown`.
  - `apply_options` has 1–8 links per job, almost all aggregators (BeBee, JobLeads, Expertini, LinkedIn, Indeed, Jooble, Glassdoor): the best apply route must skip `known_sites.py` hosts. `source_link` is the `via` portal's page. `job_id` is a long opaque string, unique across the 30.
  - The scrubber turned a digit run inside a LinkedIn URL into `[phone removed]` (a false positive): harmless for fixtures, noted in case a test compares URLs.
- [x] Probes on 2026-11-30 (6 more searches; SerpApi's Account API showed 15 used, 3 of them the user's playground tests). Kept as fixtures `search-6` (empty), `search-7`, `search-8`, `search-1-page-2`:
  - Same query `Front-End Developer` in Argentina: `hl=es` → 10 jobs, `hl=en` → 0 (`search-6`). **`hl` must be the market's language**; English queries work with `hl=es` (23 of the first 30 jobs had English descriptions). `hl` only localizes Google's labels ("hace 6 días" / "6 days ago"), it never translates or filters postings.
  - Page 2 of `search-1` (`search-1-page-2`): 10 jobs, all new and on-target, another page available.
  - `United States`, `hl=en` (`search-7`): English labels plus fields never seen in Argentina: `work_from_home: true`, `location: "Anywhere"`, `job_highlights`, a "Remote" filter. A country-level `location` centred on one region (Colorado) for on-site jobs; remote "Anywhere" jobs still came.
  - Date filter: each answer's `filters` carries, per option ("Última semana"…), a `q` with a date phrase and an opaque `uds`. The phrase alone in `q` → 0 results; `q` + `uds` of "Última semana", taken from an answer hours older → 6 jobs, all 5–7 days old, the 3 known ones of that age included and 3 not on pages 1–2 (`search-8`). "Últimos 3 días" → 0, consistent with no job under 5 days among the 20 known. Every answer, empty ones included, carries fresh `uds` values.
  - Empty answers are charged like full ones (Account API: 3 searches in the last hour, 2 of them empty). New Front-End jobs in Argentina: about 6 per week, under 1 per day.
  - The Account API (`account.json`, free) returns `plan_searches_left` and `plan_renewal_date`: the quota renews on the account's sign-up day, not on the calendar month.
- [ ] `sources/google_jobs.py`: parse to `SourceJob` (modality `unknown` unless `work_from_home`, which gives `remote` with `residence_text` left empty: Google's `location: "Anywhere"` means anywhere in the searched country (US results in `search-7`), never the generic contract's `"anywhere"` = worldwide, so it only goes to `location_text`; test on `search-7`; relative `posted_at` in es and en, `job_highlights` appended to the body when present, `apply_options` → best apply route skipping `config/data/known_sites.py`, `via` kept), `next_page_token`, failures as warnings. Request: `q` = one target role in English, `location` = the profile's country in English, `gl` = its ISO code, `hl` = that market's language (table in `config/data/`: `es` for Spanish-speaking countries, else `en`). Replay class like `GetOnBoardReplay`. Tests on the recorded fixtures with respx.
- [ ] Query index (migration + `app/search/`, source-neutral): the adapter splits a `SourceQuery` into requests, each with an opaque `request_key` it builds itself (Google Jobs: normalized role + country + `hl`); one row per (source, `request_key`) with `last_fetched_at` and an opaque `source_state` (JSONB) that only the adapter reads; one row per (query, job) with `first_seen_at`/`last_seen_at`. Each adapter's `SPEC` declares `refresh_days` (`google_jobs` 7, `getonbrd` 0 = always live): a query fetched less than that ago is answered from the index with no API call. The adapter receives the previous `source_state` and returns jobs plus the new one, like a sync cursor. Inside `sources/google_jobs.py` only: the state holds the latest date-filter `uds` values and `last_full_fetch_at`; incremental fetch ("last week", or "last month" past 7 days) with the stored `q` + `uds`; full fetch when never fetched, past 30 days or without a stored `uds`; an empty incremental answer is "no new jobs". `scripts/record_google_jobs.py` builds its requests with the adapter's own request builder, so one place knows how Google is asked. Jobs are shown while within the profile's max age (from `posted_at`, else `first_seen_at`). Shared across users. A source receives all its due requests in one call, each with its state (Google Jobs spreads its per-search credit budget across roles; Get on Board always gets one request), and still never touches the database. A replaying source never writes the index (no `last_fetched_at`, no `source_state`): otherwise a demo search would mark a query fresh in the dev database and, once the source goes live, nothing would be asked to SerpApi for 7 days. Tests: a second search within 7 days spends nothing; after 7 days the request carries the week `uds`; a replay search leaves the index untouched; a fake source with `refresh_days` and its own state flows through with no change outside its adapter.
- [ ] SerpApi quota against the provider, inside `sources/google_jobs.py`: once per search, read the Account API (no credit); below `SERPAPI_MIN_SEARCHES_LEFT` (50) or unreachable → skip SerpApi with a warning (Get on Board continues). The atomic local counter stays (concurrent searches); `core.usage.reserve` takes the period from its caller (the adapter passes `plan_renewal_date`, other uses the calendar month), so `core/` never knows SerpApi; `SERPAPI_MONTHLY_CAP` is replaced. Update `settings.py`, `.env.sample`, `system.md` §6 and the `usage_counters` row, the recording script.
- [ ] Office-country rule also at screening (modality unknown at search time): extracted `work_modality` + `office_locations`/`location` text.

## 4.5 Cross-portal dedupe and canonical jobs
- [ ] `fingerprint` (normalized company + title + location) computed on upsert (`app/jobs/store.py`); a new job matching a canonical gets `canonical_job_id` (no chains, first seen stays canonical); pasted jobs never take part.
- [ ] Readers and tools resolve a duplicate's id to its canonical; best apply route computed across the group. Tests: two portals, same opening → one canonical, one run row.

## 4.6 Profile-aware prefilters, reconsidered on change
- [ ] Exclusions (companies, keywords) and the role-family blocklist (`config/data/role_families.py`, only when the title shares no keyword with target roles/stack) in `app/search/prefilter.py`.
- [ ] Each discard stores the hash of the profile inputs it used (`prefilter_hash` on `run_jobs`); `job_ids_already_seen` treats a discard with a different hash as not seen. Migration + tests: changing country/roles/max age brings discarded jobs back; unchanged profile does not.

## 4.7 Planner, replan and freshness
- [ ] `search_plan` LLM task (prompt in `llm/prompts/`, registered in `LLM_TASKS`): source-neutral distinct target roles (in English) and keywords, which each adapter translates (Get on Board → categories + `/search/jobs?query=`; Google Jobs → one `q` per role); code validates (no duplicates, at most 3 roles); deterministic fallback = today's `build_plan`. Replan once if the pool after prefilter is below a constant. Stored in `search_runs.plan`.
- [ ] SerpApi depth, inside `sources/google_jobs.py`, within a per-search credit budget (`SERPAPI_SEARCH_BUDGET`, 5): page 1 of each target role (at most 3, in parallel) first; then the next page of the role whose last page had the most relevant titles (title relevance ≥ 5 of 10), while a token exists and the last page was full (10 jobs). One query per distinct role, never one per spelling (Google matches synonyms). Relevance from `core/relevance.py`. Per-page counters (jobs, relevant, new) come back as generic per-source stats in `SourceResult`, stored in `search_runs` without interpretation, to calibrate the budget and threshold.
- [ ] Freshness: a shared job a complete fetch of its source no longer returns for 24 h gets `closed_at` (Get on Board terms); `closed` prefilter already exists. `SourceResult` says whether the fetch was `complete` (Get on Board's whole category: yes, unless any page failed, since a 429 or timeout on page 2 means it did not see everything; Google Jobs, incremental and paged: never), and only a complete fetch may close jobs; the others leave by the profile's max age. Test: a Get on Board fetch with a failed page closes nothing.
- [ ] Usage events and status stay source-neutral: `usage_events.kind = 'source_request'` with the source name in `task` (not `'serpapi'`), and `system://status` shows what each source reports about its own quota. Update `system.md` §5/§9 when the table is created.

## 4.8 Agency and ghost flags
- [ ] Warnings only (never discards): agency signals (table of phrases/company names) and ghost signals (very old repost, no company, generic text). Shown as `flags` on cards. Tests per signal.

## 4.9 Eligibility and its eval
- [ ] `system.md` §8/§11.3: timezone is a warning only (user decision).
- [ ] Carried: native-language proposal in the CV-language question (`summary.py`), never inferred from country.
- [ ] Eligibility eval: add the exclusion-quote-cut case, Google Jobs postings, a second profile (profile independence); run on dev; result recorded here.

## 4.10 Hybrid/on-site (last, decoupled)
- [ ] GeoNames `cities500` snapshot + `MANIFEST` in `data/geonames/`, `geo_places` table, load at startup under the migrations advisory lock, `make update-geonames`.
- [ ] Home location resolved and confirmed (`build_profile` question, `update_profile` edit; `exact`/`nearest_town`); `profile_update_parse` leaves `home_location` null when only a country is named (carried); completeness requires it when hybrid/on-site is accepted.
- [ ] Extraction schema: `office_locations` as `{city, region, country_code}` (re-extraction via version hash); decide residence-place ISO normalization with the Google Jobs samples (carried decision).
- [ ] Distance in code vs `max_commute_km` / `extra_accepted_cities`; unresolvable → `doubtful`; `nearest_town` distances marked approximate. Eval: hybrid/on-site cases in several countries, multi-office.

## Definition of done
- [ ] `make test` green, `make lint` clean, CI green on the PR
- [ ] Demo: a search with both sources shows audited discards by reason and dedupe; SerpApi searches left visible (Account API) and above the reserve
- [ ] Eligibility eval on dev recorded here
- [ ] New decisions in `CLAUDE.md`; `system.md` updated where contracts changed
- [ ] PR to `main`; **Current phase** → 5

Stopped at: 4.4 fixtures and probes recorded, SerpApi call design agreed (2026-11-30); next: `sources/google_jobs.py` parser + replay on the fixtures, tests first, no more real searches. Parser design agreed, not yet coded:
- `posted_at` = `clock.now()` minus the relative text ("hace N días", es/en units: hours, days, weeks, months); unparseable or missing → `None`, which never discards (7 of 30 have none). No date shifting in the replay: the date comes from the text at parse time.
- `external_id` = `htidocid` decoded from the base64 JSON inside `job_id` (the rest of `job_id` is search-specific: `uule`, `gl`, `hl`, `fc`); fall back to the whole `job_id` if it cannot be decoded. Check it on the 3 jobs that `search-8` shares with `search-1`/`search-1-page-2`: same `htidocid` across two different requests.
- Pending question left to the user: a "hace 27 días" job vs one with no date, with `max_job_age_days=30` — expected answer: both pass (27 < 30; unknown never discards).
