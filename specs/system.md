# laburo-match — System specification

Status: v1 design, before implementation. Decisions and their reasons live in `CLAUDE.md`; this document describes **what** the system does. Items marked **[verify]** depend on third-party facts (model names, prices, limits, library versions) and must be confirmed during the spikes. Naming follows the job identity rules in `CLAUDE.md`: a job posting is a `job`.

---

## 1. Overview

**Problem.** Many postings say "Remote" but hide restrictions (US-only, work authorization, US hours, payroll in another country), and hybrid or on-site postings may be too far away. Candidates waste time reading postings they cannot take, and job boards rarely tell them how well they fit or how to present their experience.

**Solution.** An MCP server that:
1. Searches jobs in public sources based on the user's profile.
2. Estimates, per job, whether the user can apply **from their location** (`eligible` / `not_eligible` / `doubtful`), with the exact quotes that support the verdict. It is an estimate, not legal advice.
3. Measures fit requirement by requirement, with evidence from the user's CV and their own statements, and explains gaps and how to argue them.
4. Lets the user ask questions about a job and get answers backed by verified quotes.
5. Drafts a cover letter and answers to the posting's questions in the job's language, and says what the base CV should name for that job, without inventing verifiable facts.

**Target user.** Professionals looking for remote, hybrid or on-site jobs, in any country.

---

## 2. Scope

### In v1
- **Tech roles**: sources, fixtures and evals are tech-focused. The architecture is domain-agnostic; other domains only need new evals.
- Profile from a PDF CV + conversation; hard constraints, soft preferences, exclusions, writing style.
- Modalities: remote, hybrid, on-site (hybrid/on-site is the last, decoupled block of phase 4).
- Sources: Google Jobs (via SerpApi) and Get on Board; any other posting is pasted as text into `analyze_posting`.
- Searches built by rule from the confirmed target roles (no LLM planner), deduplication within a search, profile-aware prefilters.
- Eligibility (location, authorization, citizenship, payroll, modality/distance; working hours shown as a warning), fit with evidence, gaps and profile questions aggregated across jobs.
- Q&A about jobs with verified quotes.
- Decisions (saved, archived, applied); a company the user archives a job for, for being that company, can be excluded through `update_profile`.
- Draft workflow (LangGraph): writer, deterministic checks, an edit of what fails, human feedback.
- Terminal MCP client (ReAct), project skill, MCP prompts.
- Evals, Opik observability, Docker, CI, Azure deploy with auth (phase 8).

### Out of v1 (roadmap)
- Scheduled daily search with email digest (Azure Container Apps Jobs).
- Server-side fetching of posting URLs (hosts with web tools can read pages themselves); `research_company` (Tavily search + orchestrator-workers).
- Remotive and other sources whose API terms do not fit a multi-user server.
- Multiple profiles per user (e.g. frontend vs AI CVs).
- Short per-user job numbers ("#47") instead of run-scoped positions.
- Nested years ("5+ years, including at least 3 in a senior role"): the extraction has one `min_years` per requirement, so every atom is asked for the outer number; a per-atom number would change the extraction schema (re-extracting every job).
- Years the user states for a skill ("I have used React for 8 years"), with one aggregated question at the review stop, only if real use shows technology years under-counted: since phase 5 a skill takes no years from the jobs it rests on, and ~12 of 1,265 stored requirements ask years of a technology.
- Replacing or withdrawing what the user said before about a skill (today `update_profile` only adds user evidence), and editing or unlinking a CV item.
- A job linked `direct` to a technology that one of its bullets mentions once still lends that technology the job's whole length; seen as rare, revisit with real profiles.
- A technical certification the CV names but has not obtained yet ("preparing for AWS Solutions Architect") read as obtained: languages already have that rule, other certifications do not; checked on 2026-12-04, none of the 11 real CVs names any technical certification (courses yes, often; "currently studying" is read as `weak` already), so the rule waits for a CV that shows it.
- Two independent requirement splits per job, keeping the lower level of each requirement, only if real use shows splits that drop a qualifier (measured at ~0.3 % of requirement readings in phase 5, see §18).
- An apply link written inside a posting's text (a company form or ATS URL) as an extraction field, verified verbatim like `apply_email`; today only the email is extracted, so such a job's route is the source's link. Add it with the next extraction change, since changing the schema re-extracts every job.
- Interview preparation from job + gaps.
- OCR / vision for scanned CVs; DOCX CVs.
- A CV tailored to a job, exported as `.docx`, next to DOCX CVs: drafts give CV suggestions as text and the PDF is never edited (9 of the 11 real CVs embed subset fonts, so new words cannot be drawn in their font; a PDF has no text flow; PyMuPDF is AGPL).
- A translated CV, for jobs posted in a language the CV is not written in.
- An LLM review of the CV's writing: generic advice, and every rewrite it proposes is a claim to verify; the general CV review (`cv_review`) is code only.
- FastMCP 4 upgrade.
- Ranking by source quality; SBOM and image scanning (optional in phase 8).
- Embeddings, salary benchmarks, auto-apply (never).

---

## 3. Course compliance checklist

| Requirement | Where it is met |
|---|---|
| FastMCP in Python | `src/server.py` |
| ≥ 1 meaningful tool | 12 tools (§12) |
| ≥ 1 MCP prompt with an agentic workflow and a user feedback step | `review_jobs`, `setup_profile` (§12.3) |
| Public GitHub repo | `github.com/paciniadriano/laburo-match` |
| `uv init --python 3.14.0 .` | Phase 0 |
| Organized structure (`src/server.py`, `src/routers/…`, `src/tools/`, `src/app/`, `src/core/` as utils, `src/config/settings.py` with pydantic-settings) | Repository layout in `CLAUDE.md` |
| README from the template, all placeholders replaced: description, setup (clone, uv, env vars, run), env vars and API keys, Cursor JSON config, required features, custom features | Phase 9 |
| No API keys or credentials in the project folder or the repo; `.env.sample` with fake values | `.env` outside the repo via `ENV_FILE_PATH` |
| ≥ 4 custom features | MCP client app, third-party APIs, resources, workflow patterns, advanced agentic pattern, memory, HITL generation→validation, Opik, eval with 20–30+ samples and LLM judge, custom data, CI/ruff/Docker, Descope auth, DB + docker-compose, cloud deploy, structured outputs |
| Submission `.txt` with `GitHub Repository: https://github.com/...` | Phase 9 |
| Course lesson 35: deliberate allocation MCP / skill / CLI | README section "Capability channels" (§4) |

---

## 4. Hosts and capability channels

| Channel | What it provides here |
|---|---|
| **MCP server** (abilities) | Tools, resources and prompts: search, screening, Q&A, decisions, drafts |
| **Skill** (procedure) | `.claude/skills/laburo-match/SKILL.md`: entry point ("find me jobs"), fetches the workflow via `get_workflow_instructions` and follows it |
| **CLI** (existing binaries) | `uv`, `docker compose`, `make`, `git`, `gh` — never wrapped in tools |

| Host | Connection | Entry point |
|---|---|---|
| Terminal client (`client/`) | in-memory (dev, evals) or HTTP | `/prompt/review_jobs`, `/prompt/setup_profile` |
| Claude Code | `.mcp.json` (`type: http`, `http://localhost:8000/mcp`) | Skill (auto) or prompts as slash commands |
| Cursor | `"url": "http://localhost:8000/mcp"` (README JSON block) | Ask in chat; prompts if supported |
| Claude Desktop | Local: `npx mcp-remote http://localhost:8000/mcp` (Node on Windows) or the `fastmcp-remote` bridge; remote: custom connector with the Azure URL | Skill uploaded as zip, or prompts from the "+" menu |

- Windows hosts reach the server running in WSL2 or Docker through `localhost` (checked in spike 1.3).
- Claude Desktop installed from the Microsoft Store keeps its config in `%LOCALAPPDATA%\Claude-Data\<package>\claude_desktop_config.json`, not in `%APPDATA%\Claude` (checked in spike 1.3); quit it from the tray before editing. Other people should use the remote custom connector (public HTTPS URL), not the local JSON route.
- Links: the server never fetches posting URLs. If the user shares a link, the host reads the page with its own web tools (when it has them) and passes its full text as written, never a summary (some web tools, Claude Code's among them, answer a prompt about the page; a page that cannot be read whole is pasted by the user), to `analyze_posting`; for blocked sites (`config/data/known_sites.py`: LinkedIn, Bumeran, ZonaJobs, Computrabajo, Indeed) the host asks the user to paste the text.

---

## 5. Architecture

```
Host (client / Claude Code / Cursor / Claude Desktop)
        │  MCP over Streamable HTTP (in-memory for tests)
        ▼
FastMCP 3.x server ── routers → tools → app (logic)
   │        │            │
   │        │            ├── sources/ (SerpApi, Get on Board)
   │        │            ├── llm/ (LLM_TASKS registry → ChatOpenAI → OpenAI Responses API)
   │        │            ├── geo/ (geo_places lookup + distance)
   │        │            └── drafting/ (LangGraph functional workflow + Postgres checkpointer)
   │        └── custom routes: /upload, /health, /ready
   ├── PostgreSQL (SQLAlchemy async + psycopg 3, Alembic)
   └── Opik (optional), JSON logs to stdout
```

- **Server = workflows**: code decides the path; the LLM performs bounded steps with structured outputs.
- **Client = agent**: the host LLM decides which tool to call, guided by prompts/instructions/skill.
- **Modes**: local (Docker Compose, no auth, `user_id="local"`, exposed only on 127.0.0.1 — the container binds 0.0.0.0 and compose publishes `127.0.0.1:8000:8000` —, FastMCP Host/Origin guard with `host_origin_protection=True`) and remote (Azure, Descope auth fail-closed, per-user limits, `stateless_http=True` passed to `run()`/`http_app()`). Same code; behaviour selected by settings. **Auth** (`APP_ENV=production`): FastMCP's `DescopeProvider` makes the server an OAuth resource server; a request to `/mcp` without a valid token gets 401 with the protected-resource metadata that sends the host to Descope (DCR: each host registers itself, the user logs in or signs up there), and a token is verified (signature, issuer, audience, expiry) before any tool runs; the token's `sub` is `users.external_id`. `/health`, `/ready` and `/upload` (its own signed link) need no token. The settings refuse to start production without `DESCOPE_CONFIG_URL` or with a `PUBLIC_BASE_URL` that is not `https`, and a tool reached in production without a verified user fails with `LOGIN_REQUIRED`, never as the local user.
- **No server-side state in memory between requests**: runs, claims, drafts, leases and pending changes live in Postgres. Nothing depends on the MCP session id.
- **Guards are server-side**: ownership, approval, confirmation phrases, profile completeness and limits are enforced in code; MCP annotations and prompts are hints only.

---

## 6. Configuration

Settings via pydantic-settings; secrets as `SecretStr`. The real `.env` is outside the repo; `ENV_FILE_PATH` points to it. Server-side constants (thresholds, TTLs) live in `config/constants.py`. Operational limits (time budgets, timeouts, retries, paging, concurrency, daily limits) are settings; a value that enters a cache key or version hash, or a measured or decided rule, stays a constant (see `CLAUDE.md`). A test keeps `.env.sample` and the settings in step, both ways.

| Variable | Purpose | Default |
|---|---|---|
| `ENV_FILE_PATH` | Path to the real `.env` | — |
| `APP_ENV` | `local` / `production` | `local` |
| `DATABASE_URL` | Postgres URL (`postgresql+psycopg://…`) | compose service |
| `TEST_DATABASE_URL` | Test database; its name must end in `_test` | compose `laburo_test` |
| `DB_POOL_SIZE` | Connections per server process, never exceeded; independent of `LLM_CONCURRENCY` (a worker holds one for milliseconds) | 10 |
| `LLM_BASE_MODEL` | Model for every task unless a task overrides it | `gpt-6-luna` **[verify]** |
| `LLM_CLIENT_MODEL` | Terminal client ReAct loop | empty → base model |
| `LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES` | One model request's timeout; the SDK's retries of a 429, a 5xx or a timeout. Not part of any cache's version hash | 45, 2 |
| `HTTP_TIMEOUT_SECONDS`, `HTTP_CONNECT_TIMEOUT_SECONDS` | Deadlines of the one shared HTTP client | 10, 5 |
| `GOOGLE_JOBS_MAX_PAGES`, `GOOGLE_JOBS_TIMEOUT_SECONDS`, `GOOGLE_JOBS_DEPTH_SECONDS` | Pages per role (each a paid search), one answer's timeout, and no new page of a role after this long | 3, 20, 10 |
| `OPENAI_API_KEY` | OpenAI key | — |
| `SERPAPI_API_KEY` | Google Jobs via SerpApi (optional; source skipped if empty) | empty |
| `SERPAPI_MIN_SEARCHES_LEFT` | Plan searches the server never spends. Each search first reads SerpApi's Account API (free); below this, or if it does not answer, Google Jobs is skipped with a warning. Then each request reserves on the local counter (period = the plan's renewal date, cap = the plan's monthly searches minus this). Paid `extra_credits` never count as room | 50 |
| `GETONBRD_FETCH_SECONDS` | No Get on Board page starts after this long within one fetch, and a 429 is waited out only if the wait fits; what is not read stays unconfirmed (hidden, with a warning). Every category read in full took 5.5–5.9 s on 2026-12-15 | 12 |
| `OPIK_API_KEY`, `OPIK_PROJECT`, `OPIK_WORKSPACE` | Observability (optional) | empty |
| `OBS_CAPTURE_PII` | Capture profile/draft content in traces | `false` |
| `LIVE_SOURCES` | Comma-separated names of the sources that call their real API (`getonbrd`, `google_jobs`); the others replay their recorded fixtures. A source with a key is live only when listed **and** its key is set; an unknown name stops startup | empty (everything replays; no money is spent) |
| `SERVER_HOST`, `SERVER_PORT` | Bind address and port of the HTTP server (the container sets `0.0.0.0`) | `127.0.0.1`, 8000 |
| `UPLOAD_SIGNING_SECRET` | HMAC for signed upload links and user hashes | — |
| `PUBLIC_BASE_URL` | The server's public URL: upload links, and the resource login tokens are issued for; `https://` required in production | `http://localhost:8000` |
| `DESCOPE_CONFIG_URL` | The Discovery URL Descope shows for the MCP Server: a project issuer (`https://api.<region>.descope.com/v1/apps/P…/.well-known/openid-configuration`, new projects; passed to FastMCP as project id and domain, since FastMCP 3.4 reads only the other form from a URL) or an MCP Server issuer (`…/v1/apps/agentic/P…/M…/…`); any other shape stops startup; required in production, which serves only callers with a token Descope issued for it (local mode has no auth) | empty |
| `MAX_NEW_JOBS_PER_SEARCH` | Safety limit per search: a search queues every job that passes the filters, this only stops a runaway one | 300 |
| `SCREEN_ROUND_SECONDS` | The deadline of one `screen_batch` round: the user waits ~30 s for the first results | 25 |
| `SCREEN_MAX_JOBS_PER_CALL` | Safety limit on the jobs one round may take | 300 |
| `CLAIM_STALE_SECONDS` | `processing` claims older than this are reset to `pending`; must exceed the longest `screen_batch` call | 300 (set from measurements) |
| `EXTRACTION_EXPECTED_SECONDS` | A job still needing extraction starts only while this much of the round is left; must be below `SCREEN_ROUND_SECONDS` (checked at startup) | 15 |
| `DRAFT_CALL_SECONDS`, `DRAFT_STEP_EXPECTED_SECONDS` | A draft call starts a model step only while a whole one fits in its budget; the step must be below the budget (checked at startup). The draft's lease is derived, never set: `DRAFT_CALL_SECONDS + 2 × LLM_REQUEST_TIMEOUT_SECONDS` (115 s), longer than any live call, so only a dead process loses one | 25, 8 |
| `SLOW_TOOL_WARNING_SECONDS` | Log warning threshold (set from measurements) | 30 |
| `LLM_CONCURRENCY` | Jobs screened at the same time in a round (workers); ~19k tokens/min each, so 45 keeps two simultaneous users under the organization's 2M TPM | 45 |
| `JOB_MAX_AGE_DAYS` | Freshness filter (default for new profiles) | 60 |
| `DEFAULT_MAX_COMMUTE_KM` | Radius of an office area around where the user lives when they name no distance | 30 |
| `USER_DAILY_COST_USD`, `DAILY_COST_CEILING_USD`, `USER_DAILY_SEARCHES`, `USER_DAILY_CV_UPLOADS`, `MAX_USERS` | Daily limits, production only (§17) | 0.50, 1.50, 10, 3, 10 |

---

## 7. LLM layer

All calls go through `llm.run(task, variable_input, ...)`. The registry declares, per task: prompt (stable prefix), few-shot examples (stable prefix), output schema, optional model override (default `LLM_BASE_MODEL`), reasoning effort, temperature (only if the model supports it **[verify]**), max output tokens. The factory builds the prompt (stable prefix first), creates a `ChatOpenAI` client on the Responses API (`use_responses_api=True` **[verify]**), computes the **automatic version hash** (prompt + examples + schema + model + model parameters), opens the call's Opik span (`core/observability.llm_span`), records usage (including `cached_tokens`) in the usage module, and uses a `prompt_cache_key` per task.

| Task | Input (variable part) | Output | Notes |
|---|---|---|---|
| `profile_build` | CV text | Evidence list + inferred fields (incl. language levels with source) | Once per CV |
| `job_extraction` | One job | `JobFacts` (below) | Cached per job; 2 few-shots |
| `requirement_split` | One job's requirements | Per requirement: `combinator` ∈ `all` / `any` and `atoms[]` (one thing each; qualifiers, purposes and years dropped; "A or B" → `any`) | Cached per job; one-line invented examples |
| `requirement_linking` | Chunk of unique pending **atoms** + enumerated evidence (names and quotes only: no dates, years or strength) | Per atom: list of `{evidence_id, relation}` with relation ∈ `direct` / `related`; empty list if none | **No level**; cached per evidence set; one-line invented examples |
| `profile_update_parse` | User's change in natural language | Structured profile diff | Preview only (stored in `profile_changes`); applied on confirmation |
| `job_qa` | Job text + the source's declared fields + question | Status + answer + verbatim quote(s) | Every `ask_posting` question |
| `draft_write` | Guidelines (prefix); evidence, job facts with each requirement's level and `argue_with`, CV and posting text fenced as untrusted, the user's style, their corrected letters as style examples, as they sent them (last) | Greeting, sign-off and signature; the letter sentence by sentence with cited evidence IDs and the gap each argues; answers to the posting's questions; a summary | CV suggestions are built in code, never here |
| `draft_edit` | Draft + the checks' failures, or the user's feedback | Revised draft | Only when a check fails, or on feedback |
| `eligibility_baseline` | One posting + the source's declared fields + one candidate in prose | Verdict + reason + verbatim quote(s) | Eval only: the model alone deciding, measured against extraction + rules (phase 7.4); same base model, the §11.3 definitions in its prompt |

**`JobFacts`** (quotes verbatim in the original language; normalized values in English). Phase 2 ships the subset below; the rest arrives with its phase. Strict structured output needs every field, so "nothing found" is `[]` or `""`.
- `is_job_posting`, `language` (ISO 639-1), `work_modality` ∈ `remote` / `hybrid` / `onsite` / `unknown`.
- `apply_email`: `""` unless the posting states one; code keeps it only if it is a valid address that appears verbatim in the job text.
- `restrictions[]` (shape validated in spike 1.5): each with `kind` ∈ `location` / `citizenship` / `work_authorization` / `payroll` / `timezone` / `visa` / `modality`, `evidence_kind` ∈ `explicit` / `inferred` / `contradictory`, `quotes[]`, `places[]` (as written), `place_scope` ∈ `countries` / `region` / `worldwide` / `not_applicable`, `excluded_places[]` (places the statement leaves out, as written; code keeps one only when a verified quote of the restriction names it). A contradiction is one restriction with `evidence_kind = contradictory` and both quotes. Code verifies the quotes: an unverifiable quote is dropped, and a restriction left without enough verified quotes (1 for `explicit`, 2 for `contradictory`) is downgraded to `inferred`, so it can only make a job `doubtful`.
- `office_locations[]`: `"City, Country"` strings as written; empty if none. Phase 4 normalizes them to `{city, region, country_code}` for hybrid/on-site.
- `requirements[]` (phase 5): `text` (English, compounds kept whole, years left out), `quote` (code empties an unverifiable one; the requirement stays, since it can only lower the fit), `type` ∈ skill / experience / language / education / credential / soft / condition, `required` ∈ `required` / `nice_to_have` / `unspecified`, `min_years` (0 = none), `qualifier` ("advanced", "strong"; shown as a badge; lowers only a merely listed skill to `partial`), `language` + `cefr` (language only), `education_level` + `equivalent_experience_ok` (education only). The `requirement_split` task turns them into `combinator` + `atoms[]`.
- `seniority[]`: the levels asked, normalized to the profile's scale ("Ssr/Sr" → mid, senior). `flags[]`: `works_for_client` with a quote; a flag whose quote is not in the text is dropped. No longer shown (phase 5 demo: a third of them wrong, and nothing depends on it); the field leaves the schema at the next extraction change.
- Title, apply link and salary come from the source adapter.

Rules: Responses API (function calling with reasoning) **[verify]**; strict structured outputs (all fields required, nullable where optional) **[verify]**; the client ReAct loop uses `LLM_CLIENT_MODEL` through the same factory.

---

## 8. Profile model

Required for `is_complete`: **country, work authorizations, accepted modalities, target roles, CV uploaded** (plus confirmed office areas when hybrid or on-site is accepted). Everything else optional, inferred from the CV or asked when first needed.

| Section | Fields | Used for |
|---|---|---|
| Contact | name, email, LinkedIn, GitHub, portfolio | Drafts only |
| Hard constraints | country; citizenships (ISO list); work authorizations (countries/regions, e.g. `AR`, `EU`); security clearance (bool); visa sponsorship needed; accepted modalities (`remote`, `hybrid`, `onsite`); office areas (a list of `{label, place, radius_km}`: a GeoNames place and the kilometres accepted around it, 0 = only that place); accepted contract types (`employee_local`, `contractor`, `eor`) with preference order; accepted payment currencies | Eligibility (filter) |
| Soft preferences | target roles, seniority, preferred stack, avoided stack, company types, min salary (amount, currency, period), full/part time, notice period | Ranking, drafts; the avoided stack leaves out the jobs that require it (§11.2) |
| Exclusions | companies, keywords, agencies flag, max job age, min seniority (the lowest level whose jobs the user wants) | Prefilter |
| Evidence | items with id + label (E1…), kind (experience/skill/project/education/certification/language/other/about; `about` is the user's optional text about themselves, at most one active, kept word for word, cited by letters and never read by matching or the screening fingerprint), normalized name, dates (an ongoing job is an open period, counted until `counted_until` until the user confirms it is still going on), `based_on` (the jobs, studies and projects a skill rests on), years (a job's, computed in code when needed, never stored; a skill has none: `based_on` says where it was used, never for how long), quote, strength (`detailed` = used at a job, study or project / `mention` = only listed / `weak` = the CV itself qualifies it as basic or vague: "basic", "coursework", "familiar with"), source (`cv` / `user`), content hash, active flag; language items carry language, CEFR level and level source (`certificate` / `self_assessed` / `user_confirmed`) | Matching, drafts |
| Writing style | tone (`formal`/`neutral`/`casual`), phrases to avoid, signature, notes (≤ 500 chars); no length field: the user changes a letter's length through feedback | Drafts |
| Meta | `schema_version`, `profile_version`, `is_complete` | |

- **Evidence ID**: a short, stable label (E1, E2…) for each evidence item. The LLM answers with IDs only; code looks up years, quotes and strength by ID and rejects unknown IDs.
- **Evidence from the user** (`source=user`) captures their own arguments ("I master Python although I have used it for 2 years: built X and Y"). It counts as evidence and may be used in drafts as the user's claim, never turned into false verifiable facts.
- **Languages**: certificates are mapped to CEFR with a table in `config/data/levels.py` (e.g. Cambridge B2 First → B2, C1 with grade A; C1 Advanced → C1; C2 Proficiency → C2; TOEFL/IELTS score bands; DELE, DELF/DALF, Goethe, CELI/CILS, CELPE-Bras). Free-text levels ("advanced", "fluent", "native") are estimated by the LLM and marked `self_assessed`. `setup_profile` shows each language level for confirmation.
- **Known vs unknown**: optional constraint fields distinguish "never asked" (`None` → unknown) from a confirmed value, including a confirmed empty one (e.g. `citizenships = []`). Unknown values never produce `not_eligible` (§11.3).
- **Office areas**: set through `update_profile` from what the user says ("I live in Quilmes, up to 30 km", "only Belgrano and Palermo", "only zona sur"); the parser returns places as text, code resolves each against `geo_places` (`app/geo/resolve.py`: hints after a comma, twins, towns as radius centres, no population contest between a town and an area), unclear names become questions (also a town that beats, only by population, a homonym in another province GeoNames records with no population, since that is unknown, not small: "Victoria" asks Entre Ríos or the suburb in San Fernando; a job's office keeps the population rule, with no one to ask), a name missing from the map falls back to the place after its comma (marked approximate), and the preview says what each area covers. Stored by label ("Palermo, Ciudad Autónoma de Buenos Aires, AR"), which resolves back to the same place on apply.
- **Pending changes** are not part of the profile: `update_profile` previews live in `profile_changes` (§9).

---

## 9. Data model (PostgreSQL)

UUID primary keys exposed to the LLM; every private table has `user_id NOT NULL` with `ON DELETE CASCADE` from `users`. Shared tables (`jobs` from sources, `job_extractions`, `geo_places`) hold no personal data; jobs pasted with `analyze_posting` are private (`owner_user_id`). Job identity rules (canonical IDs, staleness) are in `CLAUDE.md`.

| Table | Key columns | Notes |
|---|---|---|
| `users` | id, external_id (auth sub), email (from the token's `email` claim, NULL without it; never logged or traced), created_at | Seeded `local` user. `build_profile`'s upsert writes the email; a missing claim never erases a stored one |
| `profiles` | user_id (1:1), constraints JSONB, preferences JSONB, exclusions JSONB, writing_style JSONB, contact JSONB, profile_version, schema_version, is_complete | JSONB validated by Pydantic; every write is `UPDATE … WHERE profile_version = :expected` |
| `profile_changes` | id (= `change_id`), user_id, base_profile_version, diff JSONB, status (`pending`/`applied`/`superseded`/`stale`), created_at, expires_at | A new preview marks the previous pending one `superseded`; a partial unique index keeps at most one `pending` per user. Previews live 60 minutes and store the diff already checked by code. Every evidence write (new CV, its reading, an edit) bumps `profile_version`. Applying locks the pending row (a second apply finds it applied) and runs `UPDATE profiles … WHERE profile_version = :base_profile_version`; 0 rows → `PROFILE_CHANGED` and the transaction rolls back, so the row stays `pending` but can never apply (`stale` is reserved for a later cleanup) |
| `evidence` | id, user_id, label, kind, name, normalized_name, `periods` (JSONB list of the item's own [start, end] intervals, end null while it is still going on), `based_on` (JSONB labels of the items it rests on), `counted_until` (an open period counts until this date until the user confirms it; NULL = until today), quote, strength, source, content_hash, language/cefr/level_source (languages), education_level (`secondary`/`technical`/`bachelor`/`master`/`doctorate`/`course`) and education_status (`completed`/`in_progress`/`incomplete`/`unknown`) (education), active, cv_file_id | New CV deactivates old CV evidence, and its reading moves what the user told to the same items of the new one (same kind and name, else same kind and start date when only one item has it; no match → the label is dropped, and a `detailed` item left with nothing becomes a `mention`); deleting a CV deletes the evidence taken from it (`cv_file_id` cascades); labels keep counting across CVs, so a label never names two items. A skill the user tells again joins the told skill of the same name (`core.text.skill_key`: case, spacing, dots and hyphens aside, and a name is its `.js` form, as in the one name matcher): one told row per skill, its items united, every statement kept one per line, the latest statement's strength, the oldest label kept and the others deactivated; a CV skill and a told one of the same name stay two rows (a new CV replaces one and re-points the other) and are shown as one. Years are not stored: they are computed from the current periods (a skill's from the active experiences in `based_on`), so a corrected job corrects its skills and a confirmed ongoing job keeps growing |
| `cv_files` | id, user_id, content BYTEA, sha256, page_count, extracted_text, document_date, uploaded_at, active, profile_build_version, profile_build JSONB | ≤ 5 MB, PDF only; a partial unique index keeps at most one active CV per user. `extracted_text` has template blocks repeated on later pages removed. `document_date` (from the PDF metadata) bounds "present" in an old CV. `profile_build` holds the verified inferred fields of the CV's reading; a stored reading is kept whatever prompt or model produced it (`profile_build_version` records which, for audit): only a new CV or a failed reading is read |
| `jobs` | id, source (`google_jobs`/`getonbrd`/`pasted`), external_id, owner_user_id (NULL = from a source, shared; set = pasted, private), url, apply_url, company, company_normalized, company_domain, title, location_text, modality (`remote`/`hybrid`/`onsite`/`unknown`, as the source declares it; Get on Board `remote_local` → `remote`), residence_text (who may apply to a remote job as the source declares it: `anywhere` for Get on Board `fully_remote`, the expanded `location_tenants` countries for `remote_local`, else empty), office_text (the office of a hybrid or on-site job as the source declares it: Get on Board's expanded `location_cities`, "Santiago, Chile; Valparaíso, Chile", any of them; else empty), salary_text (the pay as the source declares it in its own fields, never read from the text: Get on Board's `min_salary`/`max_salary` as "USD 1,500–2,000 gross per month", Google Jobs' `detected_extensions.salary` as written; else empty; shown and quoted, never compared), raw_text, content_hash, language, posted_at, first_seen_at, last_seen_at, closed_at, fingerprint, canonical_job_id | UNIQUE (source, external_id) for shared jobs; UNIQUE (owner_user_id, content_hash) for pasted jobs; fingerprint for cross-portal dedupe (shared jobs only); `canonical_job_id` NULL on canonical rows, duplicates point directly to a canonical |
| `job_extractions` | job_id, version_hash, content_hash, status (`ok`/`failed`), facts JSONB, chars_read, split JSONB, split_version_hash, created_at | Cache key (job_id, version_hash, content_hash); a hit also needs `chars_read` = length of the capped text sent today, so a changed size cap re-extracts only the postings it cut. `split` = the facts' skill, experience and credential requirements as atoms (`requirement_split`), filled the first time a screening needs it and valid while `split_version_hash` matches; a new extraction is a new row with no split |
| `geo_places` | geonameid, name, names TEXT[] (every name folded: official, ASCII, Latin-script alternates), feature_code (`PPL…`, `PPLX` neighbourhood, `ADM1`–`ADM3` area), country_code, admin1, admin2, admin3 (nested codes: containment), lat, lon, population; `geo_snapshot` holds the loaded file's hash | Shared reference data from the pinned GeoNames snapshot; GIN index on `names`, index on `country_code` |
| `search_runs` | id, user_id, kind (`search`/`single`), plan JSONB, status, created_at, expires_at, `funnel` JSONB with counters (`fetched`, `by_source`, `already_seen`, `discarded` by reason, `over_cap`, `to_screen`, `screened`, `screen_errors`, `extraction_cache_hits`, `llm_calls`, input and output tokens, `screen_ms`, `deadline_cuts`, and who resolved the matched jobs' requirements: `requirements`, `requirements_by_code`, `atoms_linked`, `atoms_asked`; cached tokens and cost are in the Opik spans), asked_gaps JSONB (atom keys of the common gaps this search asked; a later search of the user never asks them again) | `single` runs: `analyze_posting` and re-screens of one job |
| `run_jobs` | run_id, job_id, user_id, position (run-scoped display number), status (`pending`/`processing`/`done`/`failed`), attempts, claimed_at, last_error, prefilter_reason, prefilter_detail (the value behind the discard, shown in its text: the age limit, the declared place or modality, the excluded company or word, the title's level, the avoided technologies; empty when none), eligibility, eligibility_reason, eligibility_quotes, recruiter_questions JSONB, profile_questions JSONB, distance_km, fit_band, seniority_fit (`under`/`fit`/`over`), requirements_met, requirements_scored, gaps JSONB (scored requirements not fully met, required first, each with its `missing` parts: atoms with no evidence, an `any` requirement's alternatives each on its own when all are missing), flags JSONB, screening_hash, screened_at; the matching columns are filled for `eligible` and `doubtful` jobs only | PK (run_id, job_id); composite FK (run_id, user_id) → `search_runs` keeps `user_id` consistent; index (user_id, job_id, screened_at); claimed with `FOR UPDATE SKIP LOCKED` |
| `atom_links` | user_id, atom_key, version_hash, evidence_hash, links JSONB (`evidence_id`, `relation`, `content_hash`), created_at | Linking cache (§11.4, §14); no level: levels are computed when read |
| `decisions` | user_id, job_id (canonical), status (`saved`/`archived`/`applied`), reason (≤ 500), eligibility_wrong, fit_wrong (`''`/`higher`/`lower`), created_at, updated_at | PK (user_id, job_id); idempotent upsert: status and reason are replaced, `eligibility_wrong` is kept once set (OR), `fit_wrong` is kept until a new report replaces it; no history |
| `drafts` | id, user_id, job_id (canonical), version, status (`in_progress`/`done`/`failed`), lease_until, content JSONB, created_at, updated_at | UNIQUE (user_id, job_id): the row is the lease (`lease_until` in the future = a call holds it). Each generation increments `version` and runs on `thread_id = {draft_id}:{version}`; when it ends, the result is stored in `content` and the LangGraph thread is deleted |
| `source_requests` | id, source, request_key (built by the adapter), last_fetched_at, state JSONB (opaque, read only by the adapter) | UNIQUE (source, request_key). The query index: a source with `refresh_days > 0` is asked a key at most that often; only answered keys are written, so a failed one is asked again. Free sources and every replay (`refresh_days = 0`) never read or write it. Shared across users |
| `source_request_jobs` | request_id, job_id, first_seen_at | PK (request_id, job_id), cascades from both. Every job a request has found; a search adds the jobs of all its keys, asked or not (an incremental answer brings only what is new). Jobs leave by age, not by losing their link |
| `usage_counters` | name, period (named by the caller: `YYYY-MM` for a calendar month, the renewal date `YYYY-MM-DD` for SerpApi), used; primary key (name, period) | Caps per period: one atomic "increment if below cap" statement per reservation, no row until the period's first use. Sources reserve through a function handed to them in `SourceContext`, never with a session of their own |
| `usage_events` | user_id, kind (`tool_call`/`llm`/`serpapi`), task, units, cost_usd, cached_tokens, created_at | Quotas, SerpApi local counter, ceilings, cost display |

Runtime:
- Small psycopg 3 pool with `pool_pre_ping`; one session per concurrent task; a separate small psycopg pool for the LangGraph checkpointer (it needs autocommit).
- At container start, under one advisory lock: Alembic migrations; checkpointer `setup()` (its tables are excluded from Alembic autogenerate with `include_object`); the GeoNames load into `geo_places`, skipped when the snapshot's manifest hash is unchanged.
- Idempotent `cleanup()` at startup: expired runs, expired `profile_changes`, old CVs per retention, stale `processing` claims reset to `pending`.
- All timestamps come from `core.clock.now()` and reach SQL as `:now`.
- Neon note: the pooled endpoint (PgBouncer transaction mode) needs psycopg prepared statements disabled (`prepare_threshold=None`); prefer the direct endpoint.

---

## 10. Sources

| Source | Access | Parameters | Notes |
|---|---|---|---|
| Google Jobs (SerpApi) | API key, 250 searches/month and 250/hour on the free plan (Account API, 2026-12-01); quota checked against the account before each search, `SERPAPI_MIN_SEARCHES_LEFT` kept unspent | one query per distinct target role (at most 3), each paged while its page comes full, up to 3 pages; location and language (from the profile); recency ("last week"/"last month" filters) | Aggregates Bumeran, Computrabajo, LinkedIn, etc.; full descriptions; apply route = the first `apply_options` link |

**Google Jobs via SerpApi, read in the docs on 2026-11-27 (no searches spent; confirm with real samples at the start of phase 4):** up to 10 results per request and every successful request is one search, so the plan's monthly searches bound the results for all users together: SerpApi complements Get on Board, it can never cover "every job". Pagination is `next_page_token` (`start` is discontinued). `ltype` (work from home) and `chips` are deprecated. Results carry `location` as text ("Austin, TX"), `detected_extensions` (`posted_at` as relative text, `salary`, `schedule_type`), `description`, `job_highlights`, `apply_options`, `via` and `job_id`, but **no remote/hybrid/on-site field**. Consequences: the `office_abroad` prefilter cannot act on these jobs (their modality is `unknown`), so the office-country rule of §11.3 must also run at screening, from the extracted `work_modality` and `office_locations` plus the `location` text; the query itself should target the user's country (`location`/`gl`) so on-site results are mostly local; the same job arrives from several boards, which Google already groups under one result (`apply_options`). Cached searches (1 h) are free.
| Get on Board | Public API v0, no key: `GET /api/v0/categories/{category}/jobs?per_page=120&page=N&expand=["company","location_tenants","location_cities"]` | categories from the target roles (a word table in the adapter, `programming` always); remote/seniority filtered on our side | Main LATAM tech source. `per_page` is capped at 120 (a category is ~290 jobs: 3 requests). Structured location fields `countries` and `remote_modality` (`fully_remote` / `remote_local` / `hybrid` / `no_remote`) are what hybrid/on-site needs in phase 4. See the terms below |
| Pasted posting | `analyze_posting(text)` | — | See §11.6; private to the user |

**Get on Board terms** (Section 7.1 "Use of the public API" of its Terms, v1.3, read 2026-12-02 at getonbrd.com/about/tos): free and no key, and it binds every caller of the public API: (a) "Get on Board" shown as the source with a link to each job's `public_url`; (b) applicants apply on its page and we never collect applications, CVs or contact details for these jobs; (c) job data shown as the API returns it, our analysis (AI-produced included) kept apart and labelled as ours; (d) shown data refreshed at least every 24 h and a job removed within 24 h of the API no longer returning it as published; (e) no selling or handing the data on as a dataset or feed; (f) no model training; (g) respect the rate limit (20 requests per 5 s per IP at the time of writing) and errors, never spread requests to evade it; (h) no profiling or contacting professionals; (i) no implied endorsement; (j) no showing it in a product that charges job seekers. The only carve-out (an AI assistant fetching for one user, only for that user) is from (j), which we never trigger, so sharing the `jobs` cache across users is allowed. (d) is met by refreshing on read: Get on Board is behind the query index with one key per category, asked at most daily; before a tool shows jobs it asks the user's due categories (`screen_batch` shows none and asks none), within `GETONBRD_FETCH_SECONDS`, and a job not returned in the last 24 h is not shown (the hint counts them). A due category is read whole, never cut by the search's job count (a cut category is not answered, so its jobs would hide as gone: 713 jobs in all on 2026-12-15, while a search asked at most 500); the bound is 5 pages of 120 per category, about twice the largest (programming, 280), and a category past it is named in a warning. `/api/v0/jobs/{id}` needs a key (401), so a single job cannot be checked alone. Apply route for these jobs is `public_url`; none of the 15 spike postings carried an email.

A source that is not in `LIVE_SOURCES` replays its recording; Get on Board replays every recorded page of the categories the roles ask for (`fixtures/sources/getonbrd/<category>/`, recorded with `scripts/record_fixtures.py`) and moves its dates forward so the newest job reads as published now.

All adapters share one protocol, normalize to the same `Job` model (including the declared modality and countries when the source has them, as structured fields, never as text for the model), report per-source errors without failing the search, and replay fixtures unless listed in `LIVE_SOURCES`. There are no per-user source settings: parameters come from the profile and the plan, and a source with a key is live only when it is listed and its key is set.

**Blocked sites** (`config/data/known_sites.py`, the single list): LinkedIn, Bumeran, ZonaJobs, Computrabajo, Indeed. The server never fetches any posting URL; the list tells hosts where to ask the user to paste the text. It does not rank apply links: Google Jobs' route is its first `apply_options` link.

**GeoNames** (offline): a snapshot filtered from the full dump (`allCountries.zip`): towns of 500+ people or seats of government, every neighbourhood (`PPLX`, often population 0 in GeoNames), towns of any size (`PPL`) within 30 km of a city of 1M+ people or 40 km of one of 2.5M+ (suburbs such as Martínez or Nordelta also have population 0), and administrative areas `ADM1`–`ADM3`, plus one row per country (read only for its names in many languages, never returned as a place), Latin-script names only (~970k places, ~29 MB), committed as `data/geonames/places.tsv.gz` with `MANIFEST.json` (source URL, download date, SHA-256 of the dump and of the file, count, CC BY 4.0); refreshed only on purpose with `make update-geonames`, because GeoNames regenerates its dumps daily. Loaded into the shared `geo_places` table by an idempotent step at startup (TRUNCATE + COPY in one transaction, ~35 s), under the migrations advisory lock, skipped when the manifest hash is unchanged; a file that does not match its manifest is never loaded. Tests load a small real subset (`fixtures/geonames/`). Lookup: folded name against every name of a place (GIN index), optionally by country, most populous first; containment by the nested admin codes; distance by haversine.
- User office areas: resolved in `update_profile` and confirmed by the user; stored in the profile as `office_areas` (§8).
- Office locations: resolved per job; not found or ambiguous → `doubtful`.

---

## 11. Pipelines

### 11.1 `search_jobs`
1. Require a complete profile (`PROFILE_REQUIRED` otherwise).
2. **Plan**: the profile's confirmed target roles, by rule (no LLM planner, see the decisions in `CLAUDE.md`), the first `MAX_SEARCHED_ROLES` (5) of them; the others are named in the search's `warnings` (and in the `update_profile` preview's `notes`), never dropped in silence. Each adapter translates them (Get on Board: categories; Google Jobs: one query per distinct role). Refreshes before showing jobs ask for the same roles. The plan is stored in the run for audit.
3. **Fetch** in parallel from enabled sources.
4. **Normalize** to `Job`; upsert; compute `content_hash`. `fingerprint` and `canonical_job_id` exist in the schema but nothing sets them: cross-portal dedupe is deferred (measured: 0 repeats across the two sources).
5. **Deduplicate** within the search only: the `duplicate` prefilter reason below.
6. **New for the user**: keep only jobs with no decision and no judged `run_jobs` row for this user. A row still `pending`, `failed`, or `processing` with an expired claim is not judged: the new run **takes the job over** (its old row is deleted, so a job waits in one run only) and reports it as `carried_over`. Only jobs this search fetched again are taken over (a posting the source no longer returns is probably closed). Rows `done`, or `processing` under a live claim, count as seen; a `failed` job is tried again, since two failures in one round usually mean the provider was down.
7. **Prefilter** (deterministic, discards only when incompatible with the profile): exclusions, **`below_seniority`** (the user set a min seniority and the job's title names levels, every one below it: "Junior Developer" under mid; "Jr/SSr" names mid and stays; level words are read only in the title, by the table in `config/data/seniority.py`, never from the extraction), older than max age, **`duplicate`** (same employer, title and place within the search: the newest posting is kept; without an employer name nothing is merged), **`residence_abroad`** (the source declares the job remote only for people in countries that are all known and not the user's), **`office_abroad`** (the source declares the job hybrid/on-site and every declared country is known and not the user's), **`modality`** (the source declares the job hybrid/on-site and the profile does not accept it); these follow the employer's declaration whatever the prose says, run before the cap and need no LLM. No title prefilter: a role-family blocklist is deferred (every zero-relevance title in the demo data was a tech role), and titles above the cap are ordered by relevance instead. Restriction phrases in the posting text are judged at screening, never in the prefilter. Each discard gets a `run_jobs` row (status `done`, `prefilter_reason`) and is visible as `filtered`.
8. **Order and safety limit**: every job that passed the filters is queued, ordered by title relevance (screening follows this order, so the most relevant are judged first). Only if more than `MAX_NEW_JOBS_PER_SEARCH` (a safety limit, 300) remain: order by title relevance (overlap with target roles and stack), then recency, and keep the cap; the rest are counted as `over_cap` (no row: they can enter a later search). Create `search_run` + `run_jobs` (status `pending`).
9. Return: `run_id`, counts per source, discard counts by reason, `over_cap`, a one-line plan summary ("Searched: … Excluded: …").

### 11.2 `screen_batch(run_id)`
Idempotent and safe under concurrency. One call is one **round bounded by time** (`SCREEN_ROUND_SECONDS`): it opens with one claim of the `LLM_CONCURRENCY` most relevant jobs, all started at once; after that a free worker takes the next job by relevance only if it is already extracted, or if at least `EXTRACTION_EXPECTED_SECONDS` (15 s, an extraction takes 8–13 s) of the round are left; each verdict is saved at once; the round ends at the deadline or when no worker finds a job it may take; a round takes each job once, so a failed job (attempt counted) waits for the next round, and ends `failed` after its second attempt; a job still in flight at the deadline goes back to `pending`, its cut counted as an attempt only if it was in the round's opening wave, which had the whole round (one that cannot fit in a round must not be paid for in every round; one taken later gets the next round's wave), never when the host cancels the call. Every round returns the best jobs judged so far and `remaining`.
1. **Claim** the next `pending` job of the run (one per worker, in relevance order) with `SELECT … FOR UPDATE SKIP LOCKED`, set them to `processing`. A second concurrent call claims different jobs or none. `processing` rows older than `CLAIM_STALE_SECONDS` are reset to `pending` (crash recovery). If the call is cancelled (host timeout), its claims are released in a `finally`. Already `done` jobs are never reprocessed.
2. **Extraction** (`job_extraction`): cache lookup; the round's opening wave runs every worker at once; malformed output → one retry with the validation error, except an answer cut at the task's `max_output_tokens` (extraction 4,000, split 1,500, linking 2,000, reasoning included), which fails at once (`LLMOutputTruncatedError`). Content is sanitized (HTML, scripts, zero-width/control chars) and capped (~30k chars).
3. **Eligibility** (deterministic, §11.3).
4. **Matching** for `eligible` and `doubtful` jobs (§11.4). A job one of whose requirements, `required` or `unspecified`, asks for a technology of the user's `avoided_stack` with no alternative (an `all` group of its split with no "or" in that sentence, or an `any` group whose every part is avoided), or whose title names one with no "or" in it (names compared by `core.text.has_word`: whole words keeping `.` `#` `+` `&`, compact forms and the `.js` form, so Java is not JavaScript and C# is not C++) keeps its verdict and fit but is left out as `prefilter_reason = avoided_stack`: listed under `filtered`, counted among the discards and as processed, not among the open jobs; `explain_match` still shows its table. The avoided stack is part of the `screening_hash` only when set, with the rule's version (`AVOIDED_STACK_RULE_VERSION`), so a changed rule judges again only the jobs of users who avoid something.
5. **Scoring, flags, ordering**, **aggregated gaps** and **aggregated profile questions** across the run. Each row stores its `screening_hash`. Jobs move to `done`.
6. **Failures**: a failing job increments `attempts`; it returns to `pending` once (the next round retries it, never the same one); after 2 failures it is `failed`, reported as "could not process", and tried again by the next search with a short reason. One failure never fails the call.
7. **Return**: every round returns totals, never cards (`list_jobs` shows them), status `partial` while `remaining > 0` or `done`; while jobs no call has taken are left, the hint sends the host back to `screen_batch` at once, showing nothing in between, so the totals and questions come once every job is analyzed, with eligible and doubtful totals + discarded counts by reason + `discard_reasons` once every job is analyzed (one sentence per reason, most jobs first, with the profile's values and the exact words that change it, as the empty search names its main one) + profile questions + `common_gaps` (parts with no evidence, and parts the CV only lists where the posting asks a level of them, `kind` `missing` or `listed_only`, that ≥ 20 % (and ≥ 2) of the user's open jobs ask for, counted over all their current verdicts they may apply to without archived jobs, as the general CV review counts, not over this run, required or unspecified, compared by `atom_key`, at most 5 of both kinds, ties by key, never one an earlier search of the user asked (the rounds of one search keep the same ones), most common first, each with `asked_in` and a ready question; the answer goes to `update_profile`) + `failed` count + `next_step_hint` (with questions: ask them before showing any job; without: call `list_jobs`).

### 11.3 Eligibility (code)

**Definitions** (testable):
- **`not_eligible`**: at least one **explicit** restriction, not contradicted by another explicit statement, that the profile **known** values do not satisfy. The card shows the restriction and its quote.
- **`eligible`**: every explicit restriction is satisfied by known profile values **and** there is at least one explicit compatible location signal ("Remote — LATAM", "Argentina", an office inside one of the user's office areas) **and** there are no contradictions.
- **`doubtful`**: everything else — no location information, only inferred restrictions, contradictory explicit statements, ambiguous regions, unresolvable office location, or a restriction that depends on a profile field the user has not answered yet. The card shows the reason, the quotes, suggested questions for the recruiter and, when relevant, the profile question.

**Precedence**: inferred restrictions can only produce `doubtful`; contradictory explicit statements → `doubtful` with both quotes; unknown profile values → `doubtful` + a profile question, aggregated at the review stop ("3 jobs require US citizenship. Do you have it?"); the answer goes through `update_profile` and the re-screen is code only (0 LLM calls); rules never approve, they only compare.

**Declared evidence**: what the source states in its own fields (Get on Board's remote work policy: modality, office countries, who may apply) is explicit evidence apart from the text, cited on cards as "As listed on Get on Board: …". Open to the user (fully remote, or a residence list that includes their country): places in the text the code cannot read become notes, a country in the text that excludes the user makes the job `doubtful`, and other explicit requirements are still judged. Closed (residence or office in other countries only): `not_eligible`, whatever the text says (user decision).

**Checks** (each compares an extracted restriction with the profile):
- **Location / region**: places resolved with the table in `config/data/locations.py` (country names, region → countries, ambiguity flags). An explicit "Worldwide" / "Anywhere" / "Work from anywhere" counts as a compatible location signal **only when nothing else in the posting excludes the user's country** (another restriction is still judged on its own and can make the job `not_eligible` or `doubtful`); "Americas", "EMEA", "APAC" or a place the table does not know → `doubtful`. Places the restriction leaves out (`excluded_places`): the user's country among them → `not_eligible`; only others → the rest of the restriction decides; unreadable → `doubtful`; a quote with an exclusion marker but no named excluded place → `doubtful`.
- **Work authorization, citizenship, clearance** (`app/eligibility/requirements.py`): payroll and citizenship phrases are mapped to requirements — "W2 only", "US SSN" → US work authorization ("1099 contractor" is only a badge: a contractor abroad signs a W-8BEN); "US citizens only" → US citizenship; a clearance quote → `security_clearance`, plus its citizenship when it names a country — and compared with the profile: any one of the countries asked is enough, a citizenship counts as the right to work in its country, an unanswered field (`None`) asks the user (a "no" to the right to work needs both citizenships and authorizations answered), a requirement naming no country asks the recruiter, and a contradicted one or one whose quote leaves people out (exclusion markers) stays `doubtful`. A met requirement is not a compatible location signal (it says who may be hired, not where from). **Visa** requirements stay `doubtful`: the profile records no visas.
- **Timezone / hours**: a warning on the card with its quote ("US hours", "EST overlap", "core hours 9–1 ET"), never a verdict; no UTC-window table and no working-hours field in the profile (user decision, spike 1.5: hours vary by team and are rarely stated, so a rule would discard valid jobs on a guess).
- **Contract type and payment currency**: compared with accepted types/currencies (unknown → no effect on the verdict; shown as a badge).
- **Modality**: a hybrid/on-site job the profile does not accept → `not_eligible` when the modality is stated (the source's field, or an explicit modality restriction with a verified quote); the model's reading alone, a posting that contradicts itself, or one that sets the modality by place and offers an accepted one somewhere (a verified quote naming only that modality: "Resto del país: 100% remoto") stays `doubtful`. Remote → location/authorization checks. Hybrid/on-site the profile accepts → its offices are measured against the user's office areas (**Office** below); an office in another country is out of reach even when the city is unknown (when the source declares modality and country, the search prefilter already discarded it as `office_abroad`, see §11.1). Hybrid/on-site the profile does not accept, read only by the model → `doubtful` with a question for the recruiter, never a question about office areas.
- **Office** (hybrid and on-site, `app/eligibility/job_places.py` + `reach.py`): offices come from the source's declared cities, from the extraction's `office_locations` and from the cities explicit location restrictions name in an office job (which then leave the residence judgement), each verified when the posting names it; text offices are looked up only within the job's country (named in their own text, else declared by the source); when the source declares offices, a text office counts only inside or within 30 km of a declared one (it refines the area around the city) and is dropped otherwise, since the form beats the prose; each is measured against the user's office areas: within one → a compatible location signal and a distance badge; outside all of them → `not_eligible` when the modality is stated, else `doubtful`; another country → out of reach; a city's office has 15 km of slack; unknown (unnamed, unplaced, found only by the city after its comma, a region, or the profile has no areas) → `doubtful` with a question for the recruiter or the user.
- Outputs always say: "Eligibility is an estimate based on the posting text, not legal advice; confirm with the employer."

### 11.4 Matching

The LLM **links**; code **decides**.

| Step | Type | What happens |
|---|---|---|
| Code-only types | Code | `language`: compare CEFR levels per language (equal or higher → `met`; lower → `partial` with gap size, small when one level short; a level the CV does not state → `partial` until the user says it; absent → `missing`; self-assessed noted). `education`: ordinal scale (secondary < technical < bachelor < master < doctorate; a course is off the scale); only a `completed` degree meets it, an unfinished or unknown-outcome one is `partial`; "a degree" with no level means technical or above; "or equivalent experience" counts as met with the years the posting names, else 4 (a bachelor's length), of relevant work (below). `soft` → `not_assessable` (hidden by default, never scored). `condition` → shown separately, never scored. **General experience**: an `experience` requirement that names an amount and no subject ("5+ years of experience", "0 a 3 años de experiencia", "3 years of relevant experience"; a small en/es/pt word list, any other word leaves it to the linker) is never split or linked: no minimum ("0 to 3", "up to 2") → `not_assessable` (`no_minimum`; the upper end is a level, which the seniority badge shows); otherwise the years of **relevant work**, the user's jobs behind the `direct` links of the posting's other requirements (a job linked itself, or one a linked skill's `based_on` names), overlaps counted once: enough → `met`, some → `partial` with gap size, none → `missing`. `MATCHING_RULE_VERSION` is part of every `screening_hash`, so a change of these rules makes the next search judge every job again (no LLM call) |
| Split | LLM (job level) | Each requirement of a job becomes `{combinator, atoms[]}` once, cached with the job; the same for every user. Linking only ever sees atoms |
| Key | Code | `atom_key` = the atom's text ignoring case, spacing, hyphens and dots ("Node.js" = "NodeJS"; "C#" ≠ "C"), without years: the model never sees them, so one answer serves every job whatever years it asks. Inside a job, a requirement is its position in the extraction (`r3`) |
| Cache | Code | Exact lookup by `(user, atom_key, version_hash, evidence_hash)`, where `evidence_hash` fingerprints the evidence block exactly as the model reads it (labels, names, the CV's words; no dates), so a date correction or a confirmed ongoing job needs no call. On a miss, the latest row for `(user, atom_key, version_hash)` is reused only if, computed with today's evidence, it is `met` for the years and the qualifier asked and every linked item is unchanged (same content hash) and still active; everything else is re-linked |
| Linking | LLM | Remaining atoms, **deduplicated across the run**, chunked, in parallel: per atom, the evidence IDs with relation `direct` (the evidence is that thing under any name) or `related` (similar but different; only an argument hint), or none. The LLM never decides levels, compares years or judges whether a compound requirement is covered |
| Validation | Code | Evidence IDs must exist; unknown IDs are dropped and flagged |
| Level | Code | Per atom, then per requirement: rules below |
| Store | Code | Cache row with the links and the content hash of each linked item; never the level |

**Level rules** (code). Years are the union of the date intervals of the jobs linked `direct` to the atom (jobs whose own work was that thing), so overlapping experiences are not counted twice; a skill item adds no years, whatever jobs it rests on.

| Links of the atom | Condition | Level |
|---|---|---|
| `direct`, detailed evidence | Years ≥ `min_years`, or no years requested | `met` |
| `direct`, detailed evidence | Years < `min_years` | `partial` with `gap_size` (`small` ≤ 50% short, else `large`) and an argument hint |
| `direct`, detailed evidence, no job linked | Requirement asks for years | `partial` ("years not shown"): used, but the CV does not say for how long |
| `direct`, mention-only evidence | Requirement asks for years | `partial` ("mentioned without detail") |
| `direct`, mention-only evidence | No years requested | `met` |
| `direct`, only `weak` evidence | — | `partial` ("weak mention"), never `met` |
| Only `related` | — | `missing`; the related evidence is shown as the argument hint ("you have X; argue it for Y") |
| None | — | `missing` |

**Combining atoms** (code, per requirement): `all` → `met` only if every atom is `met`; `missing` if no atom has any coverage; otherwise `partial`. `any` → the best atom wins.

- **Fit band**: required requirements weigh more; any `missing` required requirement caps the band at Medium; `unspecified` weighs in between.
- **Seniority fit** (code): job seniority words + required years vs user seniority and years → under / fit / over.
- Each card: `fit_band` (none when nothing is scoreable; such a job is listed after the Low ones), `fit_summary`, a one-line pro/con built in code ("Meets 6 and partly 1 of 9 requirements; missing: Kubernetes; partly: HTML": the met and partial counts, then up to 3 parts short among required and unspecified requirements, missing first, named only when they are names (technologies, tools, certifications), else the first gap; with nothing scoreable, that the posting lists no requirements and to open its link), `badges`, one list of short notes that never change the verdict or the order (the verdict's: office distance, working hours, contract type, places it could not read; the fit's: seniority under/over/fit and each qualifier that alone made a listed skill partial), best apply route (company/ATS link → `apply_email` → aggregator link). Cards are shown only by `list_jobs`, in this order: eligibility → band (High, Medium, none, Low) → age, title relevance only as a tiebreak.
- **Profile corrections**: new, edited or deactivated evidence → new `evidence_set_hash` (the active items' labels and content hashes; a changed seniority preference counts too) → the `screening_hash` changes, so the next search judges those jobs again (extraction and split cached, only atoms whose cached links cannot be reused are re-linked) and `explain_match` re-screens one job lazily. `update_profile` returns no fit delta (deferred: searching again shows the new bands).

**To validate and tune in phase 5** (open from spike 1.7; measure on the larger eval set with dev/test split, then decide):
- **Requirement qualifiers** ("advanced", "strong", "solid"): the extraction stores the qualifier per requirement and the split drops it from the atoms; the level comes from the evidence, except that a skill the CV only lists (`mention`) becomes `partial` when a qualifier is asked, as when years are; detailed use stays `met`, and the card shows the qualifier next to the evidence ("the posting asks for advanced Node.js; your CV shows 2.7 years detailed: confirm it or prepare to argue it").
- **Implied relations** (`SQL` ← `PostgreSQL`, judged `related` in every run of spike 1.7): add one-line invented examples to `requirement_linking` ("SQL" ← "MySQL": `direct`), never a general "A implies B" rule (it would turn Next.js into Node.js backend experience). Re-validate on postings not used for tuning.
- **Years come only from jobs linked `direct`**, computed when needed (levels are never cached, only links), so a corrected job changes every level that counts it at once. A skill's `based_on` gives no years: a skill listed under a 14-year job counted all 14 in the first phase 5 demo.
- Fix `LINKING_CHUNK_SIZE` with the experiment {1, 15, all} (spike 1.7 used 15 only), and measure the stability of `requirement_split` across calls.

### 11.5 `ask_posting(job_id, question)`
1. The job must be visible to the user and still listed by its source (`app/jobs/showing.py`, shared with `explain_match`); an empty question is `QUESTION_REQUIRED`, a long one is cut to 500 characters.
2. Every question goes to `job_qa` (no keyword routing to extracted fields: it would need a phrase table per language, a wrongly routed question gets a confident wrong answer, and salary, contract and timezone are not extracted). Input: the capped posting text, then a block of what the source declares in its own fields ("As listed on Get on Board": work modality, where candidates may live, the office, the pay), then the question last (shared prefix per job), all fenced as untrusted data. The posting text never enters the host's context.
3. Quotes are kept only when found in the posting text (whitespace aside) or in a line of the source's block, shown as "As listed on <source>: …"; at most 3. Response status: `answered`, `not_mentioned`, `ambiguous` (quotes that leave it unclear), `contradictory` (two verified quotes; one → `ambiguous`). No valid quote → `not_mentioned` and the answer is dropped.
4. Answers come from the job, which does not depend on the user, so `ask_posting` never re-screens.

### 11.6 `analyze_posting(text, url="")`
Input contract:
- `text` empty, or only a link → `INVALID_INPUT` ("Paste the posting text; the server does not open links.").
- `url` is optional, must be an http(s) link (≤ 2,000 characters) and is stored only as the link to apply; **nothing is fetched**.
- A complete profile is required (`PROFILE_REQUIRED`, checked before anything is stored).

Flow (`app/jobs/pasted.py`):
1. Clean the text: HTML (a copied page source) becomes plain text without scripts, format and control characters (zero-width, bidi overrides; they can hide text from a person) are removed, blank runs tidied, capped at 30,000 characters. The first line is the title (≤ 120 characters; extraction reads no title), and title + body is exactly the pasted text.
2. Store a private job (`source = pasted`, `owner_user_id` = user, `external_id` = content hash); the same user pasting the same text gets the same job (a link given now fills in a missing one). It never takes part in cross-user dedupe.
3. Judge it with `refresh.py` (a `single` run, or the stored verdict when text and profile are unchanged: no call).
4. `is_job_posting` false → `NOT_A_JOB_POSTING` (the job stays, so pasting it again costs nothing).
5. Returns the same result as `explain_match`: whoever pastes a posting asks "can I apply and how well do I fit", and a card cannot hold a `not_eligible` verdict.

### 11.7 Draft workflow (`draft_application`)
Requires a decision `saved` or `applied` for the job (`APPROVAL_REQUIRED` otherwise) and a job its source still lists (`JOB_NO_LONGER_LISTED`). The verdict is read with the current profile (`app/screening/refresh.py`: judged again as a `single` run if stale), and the requirement levels come from `level_job`, so the draft never contradicts the card. LangGraph functional API on the Postgres checkpointer (psycopg 3): every LLM call is a `@task` (`RetryPolicy(max_attempts=1)`: `llm.run` already retries an invalid answer once), run with `durability="sync"`.

**Execution control:**
- One `drafts` row per (user, job), `status` in `in_progress`, `done`, `failed`. A finished draft and no `feedback` → the stored draft, no model call.
- The row is the lease: one conditional UPDATE (`lease_until IS NULL OR lease_until < :now`) sets `lease_until = :now +` the derived lease (`DRAFT_CALL_SECONDS + 2 × LLM_REQUEST_TIMEOUT_SECONDS`). Held by a live call → `in_progress` at once (no wait, no second execution). Freed in a shielded `finally`, also on cancel; a dead process's lease expires.
- The thread is `{draft_id}:{version}`. LangGraph saves the input as a run starts, so a thread with a checkpoint is resumed with `invoke(None)` (finished steps come back from it) and only one without starts with the input.
- **Time:** a call starts a model step only while a whole one fits in its budget (`DRAFT_CALL_SECONDS`, `DRAFT_STEP_EXPECTED_SECONDS`), else returns `in_progress` and the host calls again. A step that started is never cut, so every call moves the draft on and no step is paid twice. FastMCP background tasks are not used.
- Done → the output is copied to `content` (`status = done`) and the thread is deleted (no CV or posting text stays in checkpoint tables). Failure → the thread is deleted; a round of changes that fails keeps the previous draft (`done`), a first draft that fails is `failed`, and either way the next call starts afresh (`DRAFT_FAILED`).
- `feedback` on a finished draft starts a new `version` from it. Sent while a draft is still being written, it is not applied and the hint says to send it again.

**Steps** (`app/drafting/graph.py`):
1. **Write** (`draft_write`), sentence by sentence with cited evidence IDs: cover letter (at most the words STYLE gives: `LETTER_MAX_WORDS`, 300, until the user has sent a letter, then the median of their last `LETTER_LEARNED_FROM` sent letters, corrected or not, as they sent them, times `LETTER_LEARNED_MARGIN`, never above `LETTER_FEEDBACK_MAX_WORDS`; a version written from feedback gets only that safety cap, 500; the cap is the user's, so it goes in STYLE, after the cached guidelines, and the checks read the same number), answers to the questions the posting asks, and the summary; letter in the job's language. CV suggestions (at most `MAX_CV_SUGGESTIONS`) are built in code, never by the model: what the user told that the job asks for, grouped by the CV item they used it at (none: a projects or courses section), then the posting's names for parts an item read from the CV shows but the CV never writes, with that item; rules from `src/prompts/application_guidelines.md` in three layers, the first winning when two meet: truthfulness and gaps, form (the body's paragraphs: the opening alone, one paragraph per idea, the gap and the close each alone; nothing told twice; length) and voice (the user's writing style, then their style examples, then defaults such as "Best regards,"). Style examples are the letters of their last `MAX_STYLE_EXAMPLES` drafts for jobs they applied to that went through feedback or that they changed by hand and pasted back, as they sent them (the posting's language first, then the newest; never one sent as written, never another user's), placed last in the input, right after THEIR WRITING: up to `MAX_OWN_PARAGRAPHS` paragraphs the user wrote about themselves (their `about` item first, then what they told in conversation of at least `OWN_PARAGRAPH_MIN_WORDS` words, never the CV), from which the writer takes tone, word choice and sentence length, never structure or facts; the sign-off of the newest one in the posting's language that shows one is given in STYLE as a fact (in a pasted letter, the short line above the user's signature; none when the signature is not there), unless the style notes say otherwise. **The letter as sent**: with `sent_letter`, the user's letter pasted back is kept word for word in the stored draft (`drafts.content.sent_letter`, invisible characters removed, at most `SENT_LETTER_MAX_CHARS`), with no model call or check, since it is their text; under the draft's lease, and only on a finished draft (while a new version is written it is not kept and the host is told to send it again); a pasted letter equal to the system's but for whitespace keeps nothing, so a letter sent as written never counts as the user's voice; every reader of a sent letter (style examples, the learned length, the sign-off, the draft shown again) reads it in place of the system's; keeping it records the job as `applied` (sending the letter is applying), keeping the user's reason and any wrong-verdict report. The greeting, sign-off and signature are fields of their own, checked as lines that cite nothing; code lays the letter out (greeting alone, the name under the sign-off). With `feedback`, the round is one edit of the previous draft with the user's request, then the checks and the safety net (steps 2 and 4), as in any round.
2. **Deterministic checks** (`checks.py`): every sentence against the words of the items it cites, never against a requirement's matching level (a `met` can be wrong when a split drops a qualifier, see §18): names (a name met only inside a longer one the job asks, "React" in "React Native", is not named; citing a job supports the skills the profile says were used there), numbers, years (one source: about something the job asks years of, at most what `level_job` counted for it, the card's number, and never more years of a technology than the jobs it was used at add up to; about a technology no requirement counts, none; about experience in general, the union of the cited jobs' periods or the total of every dated job given in INTRODUCTION, the larger), unknown names, links (`invented_link`: a link is read whole, never as names or numbers, and must appear, without scheme, `www.`, case or final slash, in what the model read or in what the user wrote for this version, their feedback and the draft it corrects; a bare host with no path is not read as a link), salary, authorization or location (never stated: a placeholder for the user), banned phrases, gaps, uncited sentences naming the candidate's skills, at most `MAX_JOB_SENTENCES` uncited sentences about the job's stack, a lack said anywhere but the one gap sentence citing its bridge (`lack_without_bridge`) and any doubt about the candidate (`self_doubt`), both by narrow phrase lists in `config/data/draft_terms.py`; a figure of years the user wrote in their `about` item, cited by the sentence, always passes (their own statement, theirs to round); plus length, language, a letter sentence that tells an earlier one again (5 words in a row in common), years of experience in general stated in two sentences (`years_twice`) and a semicolon in a sentence (`semicolon`), all form, fixed by the editor, never deleted. The writer's input carries INTRODUCTION, computed in code: the years of every dated job together (overlaps once), the latest job and the longest one, so the letter can say who the candidate is without the model adding years up.
3. **Edit** (`draft_edit`), only when a check fails, with the checks' messages as the fixes; the checks run again; an edit that does not lower the count of failed rules is dropped and the draft before it kept; at most `MAX_DRAFT_ITERATIONS` edits. There is no LLM reviewer: the critic is code (phase 6 decision 14), so a draft the checks pass costs one call.
4. **Safety net** (`safety_net.py`): sentences still failing a truthfulness rule are deleted; an answer left empty becomes a placeholder; form failures stay with the draft for the eval.
5. Gaps are turned into arguments (user evidence, transferable experience), never hidden behind false facts.
6. **Checklist** (`checklist.py`, code only, stored with the draft): the apply route (plus the email the posting states), a reminder to fill in the [bracketed] parts, the recruiter questions and the disclaimer of a doubtful verdict, the pay the source declares, the card's notes, and what to prepare for the interview (the gap the letter argues, then the job's main gaps, at most 3); each item only when its data exists.

---

## 12. MCP interface

### 12.1 Tools (12)
All parameters simple types with defaults; all results typed and compact with `next_step_hint`; stable error codes. Annotations are hints for hosts; every guard below is enforced in server code. `job_id` is always the UUID from a card (`jobs.id`); a non-UUID value (e.g. a position), an unknown id or another user's pasted job returns `JOB_NOT_FOUND` with "Pass the job_id from the card, not its position." Tools that need a verdict read it through `app/screening/refresh.py`: the user's newest `done` row with the current `screening_hash` (prefilter discards included), else one `single` run that judges the job now with the same round a search uses. The contract test "no `anyOf`" applies to input schemas.

| Tool | Inputs | Output (summary) | Annotations | Errors |
|---|---|---|---|---|
| `build_profile` | `new_upload_link=false` | Creates the account on first use. If no CV, or `new_upload_link`: signed upload link. Else: experiences (ongoing ones with the date "present" was counted until), top skills (the ones the user's open jobs ask for most first, each with that count), projects, the "about me" as written, education, certifications, other items that show ability (leading a migration, mentoring), language levels to confirm, studies whose outcome the CV does not say, office areas when hybrid or on-site is accepted, vague mentions (2–3), the profile as saved (`saved`: `None` = never asked, `[]` = confirmed empty; office areas as lines, without coordinates; the writing style, the same block `profile://me` shows), CV suggestions only for fields not yet settled, missing required fields, every question in one list (the country proposed from the CV's location, so "ok" keeps it; target roles asked comma-separated, up to 5, each searched on its own; a native level the CV states never asked to confirm; while the profile is being set up, an optional lowest level of job to show, never proposed from the CV, then an optional invitation to write an "about me", for letters in their voice, and projects the CV leaves out, for letters and matching), and `cv_review`: up to 5 changes to the base CV that the user's open jobs reward, counted in code over the jobs judged with today's profile or the last search's, empty before any search: language levels the user confirmed that the CV does not write; skills they told that at least 2 open jobs ask for, by name with that count, grouped by the CV item they used them at (a told project the CV lacks named as one to add), never one the CV already shows there, their words kept in `told`; skills the CV only lists where many jobs ask a level. A complete profile with no questions gets a hint to show what is saved and ask whether to change anything. Reads the CV with the LLM only if the reading at upload failed | write, idempotent | — (CV errors come from `/upload`) |
| `update_profile` | `change: str = ""`, `apply: bool = False`, `change_id: str = ""` | Preview (`change_id`, before → after per field (`before` empty for a first value, shown alone), evidence edits named by the item, never by label (language levels, ongoing or ended jobs, the outcome of a study, the user's own evidence), `office_areas` (what each area covers with its reach, "the whole area" or "up to N km around", the default distance named with how to change it, and what was adjusted), `not_applied` with reasons (unclear or unknown places as questions), `not_understood`, `notes` (what the user should know about the change, e.g. that only the first 5 target roles are searched), `is_complete` and `missing_required_fields` for the profile as it would be once confirmed, so the host asks for what would still be missing in the same message; the request is read next to the user's pending preview, so a short correction keeps what was already shown) or `no_changes`; applied result (`is_complete`, `missing_required_fields`, `earlier_results_stale` (only answers to a search's questions are followed by a search at once; otherwise the jobs are judged again when the user next asks to see them), `cv_updates`: what the CV should now say after an evidence edit, a job that ended, a study's outcome, a language level not written in CEFR; no fit delta: searching again shows the new bands) | write | `NO_PENDING_CHANGE` (unknown, superseded or expired change), `PROFILE_CHANGED` (stale preview) |
| `search_jobs` | `max_new: int = 300` (capped by `MAX_NEW_JOBS_PER_SEARCH`; a search queues every job that passes the filters) | `run_id`, counts (incl. `already_seen`, `carried_over`), discard reasons, `over_cap`, plan summary, `source_notes` (the roles a source asked less than daily was not asked for in this search, each with the day it was last asked and the day it is asked again: "Google Jobs is asked once every 6 days per role… (Get on Board: every day). Not asked in this search: Frontend Engineer (last asked 13 Dec, next from 19 Dec)"; none when every role was asked) | write, open-world | `PROFILE_REQUIRED`, per-source warnings (incl. SerpApi monthly cap reached) |
| `screen_batch` | `run_id: str` | One time-boxed round (~25 s). Every round: status `partial`/`done`, `remaining`, eligible and doubtful totals, profile questions, discards by reason (and, when done, `discard_reasons`: each said with its values and the words that change it), `common_gaps`, `failed` | write, idempotent | `RUN_NOT_FOUND`, `RUN_EXPIRED` |
| `analyze_posting` | `text: str`, `url: str = ""`, `company: str = ""` (the employer's name as the posting writes it, read by the host; kept only when the text contains it as whole words, and a later paste of the same text fills a missing one) | The `explain_match` result for the pasted job | write, idempotent (same text = same job), closed world (never opens the link) | `INVALID_INPUT`, `NOT_A_JOB_POSTING`, `PROFILE_REQUIRED` |
| `explain_match` | `job_id: str` | Full card: one-line verdict, eligibility (`eligible`/`doubtful`/`not_eligible`/`filtered`) + quotes + recruiter and profile questions + disclaimer, fit band and summary, badges, requirements table (necessity, level, reason in words, evidence names, years counted of asked, qualifier, `argue_with`: related items that do not count but are worth naming), `not_stated` (only from extracted fields: modality, where to work from, office, seniority, which requirements are mandatory; never salary, which nothing extracts), apply URL and verified email. No table for a job the user cannot apply to (never matched). Levels come from the same `level_job` as the card's band, from cached answers | write (may re-screen a stale job), open world (confirms the job with Get on Board first) | `JOB_NOT_FOUND`, `JOB_NO_LONGER_LISTED` (its source stopped listing it or could not confirm it; checked before any re-screen), `JOB_NOT_JUDGED` (the re-screen failed or ran out of time; asking again retries) |
| `ask_posting` | `job_id: str`, `question: str` | Status (`answered`/`not_mentioned`/`ambiguous`/`contradictory`) + answer + quotes | read-only, open world (confirms the job with Get on Board) | `JOB_NOT_FOUND`, `JOB_NO_LONGER_LISTED`, `QUESTION_REQUIRED` |
| `record_decision` | `job_id: str`, `status: Literal["saved","archived","applied"]`, `reason: str = ""` (cut to 500 characters), `eligibility_wrong: bool = False`, `fit_wrong: Literal["","higher","lower"] = ""` | The decision as stored (replacing the user's earlier one for the job) + hint; archiving's hint tells the host to offer excluding the company through `update_profile` when the user's reason is the company. Works on a job its source no longer lists (the user's record must not depend on the posting closing) | write, idempotent, closed world | `JOB_NOT_FOUND` |
| `list_jobs` | `status: Literal["to_review","saved","applied","archived","filtered"] = "to_review"`, `limit: int = 10` (at most 50), `offset: int = 0` | The only place jobs are shown: one page of cards (verdict, reason, quotes, recruiter questions, fit band and summary, badges, best apply route, `new`, `decision`), `new_total`. Every job is in exactly one list: `to_review` = may apply and not decided on, most useful first, `new` marking the jobs the user's latest search that brought new jobs judged first (none on a first search); `filtered` = left out by prefilters or eligibility and not decided on, with the reason, newest first; `saved`/`applied`/`archived` = the user's decisions, latest decision first. In `to_review` and `filtered`, verdicts made with another profile, jobs past the max age and jobs their source no longer confirms (Get on Board, 24 h, after asking its due categories) are left out; the hint counts the unconfirmed ones and, for the others, says only whether the profile changed after the user's last search (then the host searches and analyzes before listing, without asking), never how many: most of them never come back (a dropped role, a closed or pasted job). The decision lists keep every decided job: no max age, a verdict from another profile shown with the badge "Judged with your previous profile", and a job its source no longer lists shown by title only (`no_longer_listed=true`, no verdict, text or link) | read-only, open world (confirms Get on Board jobs) | |
| `draft_application` | `job_id: str`, `feedback: str = ""`, `sent_letter: str = ""` (the letter as the user sent it, changed by hand, pasted exactly; not with `feedback`) | Draft (letter, answers to the posting's questions, CV suggestions built in code, at most 5: what the user told, grouped by CV place, and the posting's names the CV shows but never writes) + up to 3 lines on what it emphasizes + a checklist built in code, or `in_progress`; with `sent_letter`, the draft with the user's letter, no model call, and the job recorded as `applied` (reason and wrong-verdict report kept); for a job its source no longer lists, the user decided on and has a letter for, only its title and the letter as sent (`no_longer_listed=true`: no company, answers, checklist or suggestions, which are the posting's data or for applying; no changes) | write | `APPROVAL_REQUIRED`, `JOB_NOT_FOUND`, `JOB_NO_LONGER_LISTED` (closed with no letter, or changes asked of a closed job), `DRAFT_FAILED`, `PROFILE_REQUIRED`, `INVALID_INPUT` (`sent_letter` before a letter was written, or with `feedback`) |
| `get_workflow_instructions` | `workflow: Literal["setup_profile","review_jobs"] = "review_jobs"` | Step-by-step workflow text, word for word the MCP prompt of that name | read-only | |
| `delete_my_data` | `confirmation_code: str = ""` | Two calls: without a code nothing is deleted and it returns `confirm`, what is stored (counts by kind) and a 6-character code (HMAC of the user and a 10-minute window with the server's secret: nothing stored, valid 10–20 min), which the host shows and the user types; with that code it deletes the LangGraph threads of the user's drafts, then the `users` row, whose cascade takes profile, evidence, CVs, runs and verdicts, decisions, drafts, atom links, pending changes and pasted jobs with their extractions (`deleted`); with no account, `nothing_stored`. Shared jobs and usage counters (a hash, so a deletion never resets the day) stay | destructive, idempotent | `CONFIRMATION_INVALID` |

### 12.2 Resources (3)
| URI | Content | MIME |
|---|---|---|
| `profile://me` | Profile including writing style, plus the CV summary `build_profile` shows (experiences, top skills, projects, the "about me", education, certifications, other items, languages); no contact data (the profile stores none) | application/json |
| `jobs://{job_id}` | Title, company, source, date, apply link, apply email (only if already extracted: a read never calls the model), what the source declares, and the original text fenced as untrusted (owner check for pasted jobs; not shown once its source stops listing it). A resource is attached by the user, like pasted text, so it may carry the posting's words, which no tool returns | text/markdown |
| `pipeline://me` | Counts of saved, applied and archived jobs, and the saved and applied ones by title and decision date, the latest first (titles only: nothing is asked of the sources) | application/json |

### 12.3 Prompts (2) and server instructions
Both prompts are built from shared fragments in `src/prompts/fragments.py`; `get_workflow_instructions` and the server `instructions` use the same functions.

**`setup_profile`**: call `build_profile` → (if needed) give the upload link and wait → show what was understood, language levels, office areas (if hybrid/on-site), required fields missing, 2–3 vague mentions → **STOP** for corrections/confirmation → `update_profile` preview → **STOP** → apply (if `PROFILE_CHANGED`, preview again).

**`review_jobs`** as built in phase 5 (texts name only tools that exist; a contract test checks it): `search_jobs` (on `PROFILE_REQUIRED`, the setup workflow first) → `screen_batch` → totals → with profile questions or `common_gaps`: no jobs yet, ask them once, numbered ("ok" skips) → **STOP** → answers: `update_profile` (preview → **STOP** → apply, then `search_jobs` + `screen_batch` again, whose new questions go after the cards); a skip: on → `list_jobs`: each card with "new", quote, band, summary, badges, apply link, and the disclaimer; offer the next page, more jobs, explain or ask, save, archive, mark as applied or prepare the application for one, and once per conversation CV suggestions → **STOP** → act on everything said: `screen_batch` again then `list_jobs`, `explain_match`, `ask_posting`, `record_decision`, `update_profile`, a shared posting or link → `analyze_posting` → never a position as `job_id`. Preparing an application (phase 6): `record_decision` `saved` first if the job is not saved (asking to apply is the user's choice) → `draft_application`, called again while `in_progress` → letter, answers, CV suggestions and checklist shown exactly as returned → **STOP** for changes or ready → changes: `draft_application` with `feedback` (a change about how they write in general, not about this job: offer once to save it as their writing style through `update_profile`, preview first) → **STOP**; ready: send it through the checklist's apply route, then `record_decision` `applied` once the user says they applied. The full target flow: if no complete profile → run setup first → `search_jobs` → `screen_batch` while `remaining > 0` (intermediate calls only report progress) → totals (eligible, doubtful, discarded), questions first when there are any → `list_jobs` with how many are new → **single STOP**: accept "ok" (keep recommendations), item edits ("3 yes, 2 no: no agencies"), evidence corrections, answers to aggregated gaps and profile questions → `record_decision` / `update_profile` → offer drafts → if requested: `draft_application` → **STOP** for approval or changes. Always pass the `job_id` from the cards, never positions. If the user shares a link: read it with your own web tools if available, except blocked sites, where you ask the user to paste the text; then call `analyze_posting`. Never call `draft_application` without a saved decision. Never mention internal terms (runs, versions, IDs) to the user.

**Server `instructions`**: 5–8 lines with purpose, typical order and the critical rules above (8 in phase 5: purpose, setup, search, review, the workflow tool, three host rules). The terminal client injects them into its system prompt.

### 12.4 Skill
`.claude/skills/laburo-match/SKILL.md`: third-person description with trigger phrases (search jobs, review postings, check eligibility, analyze a link or pasted posting, set up profile, save or discard jobs, prepare an application, improve the CV); body: pick the workflow, call `mcp__laburo-match__get_workflow_instructions` and follow it, stop where it says STOP, and say the server is not running when its tools are missing. It repeats no rule and no site list: they come with the recipe, so they cannot drift.

### 12.5 Custom HTTP routes
- `GET/POST /upload`: the link is `/upload#t=<token>`, a signed (HMAC), 15-minute token bound to the user, in the URL fragment so it never reaches the server's logs; the page sends it in the `X-Upload-Token` header with the PDF as the raw body (read in chunks, cut off past 5 MB, never spooled to disk). Magic bytes, page cap and text quality are checked before storing (`CV_NOT_PDF`, `CV_TOO_LARGE`, `CV_TOO_MANY_PAGES`, `CV_PARSE_FAILED`, `CV_SCANNED`, `CV_UNREADABLE`; broken links `UPLOAD_LINK_INVALID` / `UPLOAD_LINK_EXPIRED`); stores in `cv_files`; a new PDF replaces the active one, the same PDF again changes nothing. After the upload commits, the route reads the CV with `profile_build` in its own transaction (15–25 s; a browser has no host timeout) and answers `read: true/false`; a failed reading keeps the CV and `build_profile` retries it. The page has a strict CSP (nonce script, `connect-src 'self'`, `frame-ancestors 'none'`); FastMCP's Host/Origin guard covers this route too.
- `GET /health` (liveness, version) and `GET /ready` (DB check).

---

## 13. Human-in-the-loop and UX

- One stop per batch; defaults; short replies; reasons optional.
- Gap aggregation: "LangGraph is missing in 6 of 10 eligible jobs. Do you have it? (yes + detail / no)".
- Profile-question aggregation: "3 jobs require US citizenship. Do you have it? (yes / no)".
- Doubtful items come with questions to ask the recruiter.
- Discards can be audited: `list_jobs(status="filtered")` shows each automatic discard with its reason; `archived` lists the jobs the user archived.
- Users can report wrong eligibility verdicts (`eligibility_wrong=True`): data for the developer (eval candidates, read with SQL), never a change to the verdict.
- Users can say a fit band is wrong: the host opens the job's requirements (`explain_match`), asks which missing or partly met parts they have and where, and saves those as told evidence (`update_profile`), which meets them in every job; when they have none or still disagree, `fit_wrong` (`higher`/`lower`) is stored on the decision, data to calibrate the band from with SQL, never a change to it.
- Tone: describe and suggest, never lecture. Example: "You have 2 of the 5 years requested, but you built X; present it like this…".
- Eligibility always carries the disclaimer: estimate from the posting text, not legal advice.
- Best apply route first: company/ATS link, then apply email, then aggregator.
- All server messages are in English; the host presents them in the user's language.

---

## 14. Caching summary

| Cache | Key | Invalidation |
|---|---|---|
| Job extraction | job_id + version_hash + content_hash | Prompt/examples/schema/model/params change, or job content changes |
| Atom links | user + atom_key + version_hash + evidence_hash | Evidence the model sees changes → new evidence_hash; a previous answer is reused only if it is `met` today for the years and the qualifier asked and all linked evidence is unchanged and active, the rest re-linked; model/prompt change → new version_hash |
| Provider prompt caching | Stable prefix per task (+ `prompt_cache_key`) | Automatic (≥ 1,024 tokens on OpenAI) **[verify]** |
| Eval LLM cache | task + version_hash + model + messages + params | Eval runner only; `--no-cache` for design experiments |

`version_hash` = hash of prompt + examples + schema + model + model parameters, computed automatically by the LLM factory.

---

## 15. Observability

- Opik projects per environment (`laburo-match-dev`, `-eval`, `-prod`); the terminal client traces to its own project, `laburo-match-client` (`client/tracing.py`), to separate orchestration cost from server cost: one trace per user turn, one thread per chat session, one span per model call (tokens, cached tokens, our price; a model with no price keeps its tokens) and one per tool call (ids and numbers of its arguments, whether it failed and its error code). Text only with `OBS_CAPTURE_PII`, as on the server.
- Thread = `run_id` (screening) or `draft_id` (drafts); the MCP session id is optional metadata only. Trace = tool call (`observed_tool`, applied by `register_mcp_tools`, which also puts a correlation id, the tool and the trace id on every log line of the call and warns past `SLOW_TOOL_WARNING_SECONDS`); one span per model call, opened by `llm.run` and named after the task: model, effort, tokens (cached included), our price, version hash, attempts (LangChain's tracer is not used, so no duplicates). A model call outside a tool (the CV reading in `/upload`) gets a trace of its own. Without `OBS_CAPTURE_PII` a trace keeps only IDs, numbers and switches, and spans no text.
- Metadata: task, model, reasoning effort, version hash, cache hit/miss, user HMAC, profile version, run id, batch/chunk sizes.
- Quality metrics: validation retries, citation verification failures, unsupported claims removed by the draft safety net, unknown evidence IDs dropped, contradictions detected, `apply_email` values rejected by verification.
- Feedback scores: user saved a job (1/0); user corrected a requirement; user reported a wrong eligibility verdict.
- PII off by default; jobs from sources (public) captured fully; pasted jobs follow `OBS_CAPTURE_PII`.
- Opik is off without `OPIK_API_KEY` (no-op, no network); the SDK's own Sentry error reporting and usage analytics, and FastMCP's update check, are always off (`src/__init__.py`, before the first `import opik` or `fastmcp`).
- JSON logs to stdout with correlation id and Opik trace id; warning when a tool exceeds `SLOW_TOOL_WARNING_SECONDS`.
- `make figures` (`scripts/figures/`, free and read-only) prints the evaluation report's figures as Markdown from the dev database (funnels, current verdicts, letters, SerpApi counter), both Opik projects (cost per task and tool, cached tokens, tool times against the 60 s cut, errors, text check, client orchestration) and the saved eval runs; `--since` bounds a measured session. Every figure states its n; too few cases print as counts.
- Day-1 check: LangChain spans nest correctly inside `asyncio.gather`.
- README figures: cost per search (first vs repeated) and per job, % of eligibility verdicts without LLM, % of requirements resolved by code or cache, % cached prompt tokens, eligibility distribution and top discard reasons, hallucination guardrail rates, experiment tables, p50/p95 latency per tool.

---

## 16. Security

Prioritized checklist (P0 before any deploy):
- P0: secrets outside the repo, `SecretStr`, `.dockerignore`, gitleaks (pre-commit + CI), GitHub secret scanning + push protection.
- P0: `uv sync --frozen`; uv constraint excluding the compromised LiteLLM versions (1.82.7, 1.82.8, 1.107.0) as defense in depth — current Opik already excludes them in its own requirements; verify the resolved version in `uv.lock`; Actions pinned by SHA; base image by digest.
- P0: structured outputs, delimiters for untrusted content, eligibility in code, exact-match verification of quotes and `apply_email`, static tool descriptions.
- P0: all guards (ownership, approval, confirmations, limits, profile completeness) enforced server-side, never via annotations or prompts.
- P0: no server-side URL fetching (no SSRF surface); content sanitization and length cap for pasted text and source data; format and control characters (zero-width, bidi, Unicode tags: invisible to a person, read by a model) are removed from pasted text (`clean_pasted_text`) and from every text field a source gives (`SourceJob`, so any new source too).
- P0: PDF limits (5 MB, 10 pages, parse in a subprocess with a timeout so it can be killed, magic bytes); no extraction of national IDs, date of birth or photos into the profile.
- P0: `user_id` from auth context, UUIDs, ownership helper (incl. private pasted jobs), tenant-isolation test with two users.
- P0: Descope fail-closed in production; local exposure only on 127.0.0.1 + FastMCP Host/Origin guard (`host_origin_protection=True`, DNS rebinding) **[verify in 3.x]**.
- P0: separate test database with a name guard; scrubbed fixtures (no third-party contact data in the public repo).
- P0 (remote): cost-aware per-user limits and global ceiling; SerpApi quota checked against the provider; no PII in logs/traces; `delete_my_data` cascade (incl. pasted jobs and LangGraph threads); DB TLS + firewall; HTTPS ingress.
- P1: OIDC CD, per-environment keys and provider budget alerts, Dependabot (manual review) + pip-audit, non-root container, masked errors, 3–5 prompt-injection eval cases, privacy section and disclaimer in the README (assists, user decides, never auto-applies; eligibility is not legal advice; CV text is sent to the configured LLM provider).
- P2 (optional, phase 8): SBOM and image scanning, with the Action pinned by SHA.

---

## 17. Cost control

- One usage module with a price table per model: per-user daily limits and a global daily ceiling (production), SerpApi quota counter (period and cap from the Account API), eval budget ($0.50 per run by default, `--budget` overrides), cost per search read in Opik and `make figures`.
- **Daily limits (production only; local mode has none)**, every one a setting, renewed at 00:00 UTC, kept in `usage_counters` under the user's trace hash (never personal data, and deleting an account does not reset its day):
  - Model spending per user, `USER_DAILY_COST_USD` ($0.50), and for the whole server, `DAILY_COST_CEILING_USD` ($1.50). Every model answer, retries included, adds its cost (microdollars) to the user's counter and the server's: the request names its payer once, when the caller is identified (the upload page, by its signed link), through a context variable `llm.run` reads. Tools that use the model (`search_jobs`, `screen_batch`, `analyze_posting`, `ask_posting`, `draft_application` except a pasted sent letter, an `update_profile` preview) check both before they start: the server's day spent → `SERVICE_PAUSED`, the user's → `USAGE_LIMIT`, both saying when they resume; listing, saving, archiving and applying a preview never stop. A call already running may pass a limit by what it spends. Measured on 2026-12-15: a normal busy day ~$0.20, a search $0.005 median and $0.075 max, a letter version ~$0.04, a new user's first search up to ~$0.30.
  - Searches per user, `USER_DAILY_SEARCHES` (10): each may spend SerpApi credits, which dollars do not count.
  - New CVs per user, `USER_DAILY_CV_UPLOADS` (3): each is stored (up to 5 MB); the same PDF again is free; past it nothing is stored.
  - Accounts, `MAX_USERS` (10): sign-up is open, and a stranger's account must not spend the owner's day; `build_profile` refuses a new one past it (`SERVER_FULL`).
- Provider-side spend limits and alerts on OpenAI, SerpApi and Azure.

---

## 18. Evaluation

Evaluation starts in phase 1 (idea validation with 15 real postings, contact data scrubbed) and grows every phase. Every dataset is split into **dev** (~2/3, used to tune prompts and rules) and **test** (~1/3, held out, run only at milestones). With 20–40 items per dataset there is no separate validation split; this is documented in the README.

| Eval | Data | Metrics |
|---|---|---|
| Eligibility | ~30 real postings labelled eligible/not/doubtful + ~10 synthetic variants with hidden restrictions + inferred-only and contradictory cases + profiles with and without US authorization + profiles with unknown fields + tricky regions/payroll, working-hours phrases (warning only) + hybrid/on-site distance cases in several countries (incl. multi-office postings) + 3–5 prompt-injection postings | Precision/recall per class; contradiction detection; rules-only vs rules+LLM vs plain-LLM baseline; cost |
| Extraction quality | Same postings, field-level labels (restrictions, evidence_kind, office locations, apply email, requirements) | Per-field accuracy; cost per job |
| Prefilter | Declared modality and countries, exclusions, max age, in-search duplicates | 0 false discards; discard rate on noise |
| Profile independence | Same postings with 2 profiles (e.g. AR, AR+EU) | Verdict changes match expectations |
| Language consistency | ~5 postings translated ES↔EN | Same extraction and verdict |
| Matching | ~25 postings × requirements labelled with expected links and levels for the sample profile | Link accuracy (evidence + relation), level accuracy per class, **false-`met` rate** |
| Language levels | Certificates and free-text levels on both sides | Correct CEFR mapping and comparison |
| Seniority fit | ~10 labelled cases | Accuracy |
| `ask_posting` | Questions answerable, not mentioned, ambiguous and contradictory | Status accuracy, quote verification |
| `analyze_posting` | ~10 pasted texts (plain, structured, multi-office, not a posting) + input-contract cases | Correct outcome |
| Drafts | Phase 6: 5 dev postings (4 of the matching dataset, 1 synthetic with 6 questions) × 3 runs, each drafted without and with the candidate's style examples; the drafts go to a Markdown file a person reads | Gate: every draft finishes and none keeps a sentence failing a truthfulness check after the net (`checks.py`). Reported: net deletions, the writer's untrue sentences before any edit, what the editor received and fixed, form left (length, language), words, calls, seconds; form and voice against bars written before the run (proofs in one paragraph, no phrase told twice, the user's sign-off). No LLM judge (phase 7, user decision): each letter is read by the user who sends it and corrected through feedback, about 20 per search, so that reading is in the product; changes to the letter are measured by the user's blind reading with a rule set before the run, and whether letters improve with use by the share sent as written and the feedback rounds (`make figures`). Phase 7 ran the **letter experiment** (`make eval DATASET=letters`, `evals/letter_picks.py`; thresholds written before the run): the 5 dev postings, the user's own profile with no style examples (a new user's case), three letters each, shown blind and in random order, the user picking the one they would send: (A) the base model with reasoning `low`, (B) with `medium`, (C) `gpt-6.2-sol` with `low`, for the writer and the editor. The cheapest variant picked in at least half the postings wins, with 0 truthfulness failures added and under +10 s per letter; if fewer than 2 of 3 postings get a letter the user would send, plan B adds an LLM critic for thread, flow and voice to the edit loop. Round 1 (C 3, A 1, B 0, none 1) found form the guidelines taught (semicolons, colons, bare greetings, a stock close); round 2, after fixing it: C 5 of 5, at +10.4 s per letter (18.4 against 8.0, from its edit rounds), accepted by the user; the draft tasks run on `gpt-6.2-sol`. To measure again once the user has 3 corrected letters: A against C with them as style examples |
| Explanations | Sample of `explain_match` outputs | Binary: names every missing required requirement, every `met` cites evidence, disclaimer present |

Matching gate and split quality: 0 false `met` on `required` and `unspecified` requirements in every run (many postings mark nothing as required, so `unspecified` is treated as asked, as in common gaps and the avoided stack); at most 2 % false `met` on the rest, every judgement of every run pooled, so one rare random error does not fail a growing dataset (decided in phase 7 before running; at today's sizes it allows 1 on dev and 0 on test). Known limit: when the split keeps an activity and a technology as one atom ("8+ years developing web applications with React") and the linker ties it to every web job, the card counts the years of all of them, not only of those the technology was used at; seen once on a real profile in phase 6 (10.7 years for 7.4 of React), 0 of 3 runs on the dev item written for it; a letter never states those years (its years check caps a technology by the jobs it was used at). Not fixed (user decision in phase 7: about 12 of 1,265 stored requirements ask years of a technology, and a card saying met instead of partial there is a small harm); if it shows again, the fix is the letter's cap applied in `atom_level`, only when the profile names the jobs a skill was used at. Known limit: a split can drop a qualifier from a list ("Hands-on HubSpot API, integrations or migration projects" → "integration projects"), which lets generic evidence meet it; 3 of 10 splits of that requirement with reasoning `low`, 1 of 10 with `medium` (+50 % time). Another known limit, on the safe side: a split may keep a requirement's examples ("such as TanStack Router, Mantine or Zustand") as required atoms; a rule dropping examples for their category was measured worse in phase 5 (the linker links concrete names, not categories).

Design experiments (Opik experiments, dev split): split reasoning effort `low` vs `medium` on the whole matching dataset (identical split, level accuracy, false `met`, round time); extraction batch size {1, 5, 25}; linking chunk size {1, 15, all}; few-shots on/off in extraction; base model alternatives; per-task model overrides (e.g. drafts).

Runs in Opik: with `OPIK_API_KEY`, `run_eval.py` publishes each finished run as an experiment in `laburo-match-eval` (`evals/opik_experiment.py`), after the results file is saved and with tracing off during the run. The Opik dataset is `{eval}-{split}`, its items the labelled cases (an eligibility job and profile `07@AR`, a matching requirement `p03-r02`, a drafts posting `p03`, or `p03+s` with the style examples), each linked to a trace that carries only the item's id and scores, repeated runs averaged into them (eligibility `correct`, `wrongly_discarded`; matching `correct`, `false_met`, `stable`; drafts `truthful`, `writer_truthful`, `form_left`, `removed`). The experiment's configuration is the run header, which the results file also stores: dataset, model, cost, cache, gate, `commit` (with `+dirty`), `versions` (every task's model and version hash) and `items_scored`. No text reaches Opik, and `profile_build` and `letters` publish nothing. The results file stays the source of truth.

---

## 19. Testing strategy

| Layer | Covers | When |
|---|---|---|
| Unit | Eligibility definitions and precedence (incl. unknown vs confirmed-empty profile values), region/payroll tables, prefilter and cap ordering, GeoNames matching and distance, manifest check, level rules (incl. union of year intervals), CEFR mapping, scoring, in-search dedupe, quote and `apply_email` verification, draft checks, prompt assembly order, version hash (incl. model), `analyze_posting` input contract, fixture PII check | Every PR |
| Integration | Queries, migrations up/down/up, checkpointer `setup()` alongside Alembic, GeoNames load idempotency, cache keys and invalidation (edited/removed/added evidence), idempotency, `screen_batch` claims under concurrency, stale-claim recovery, cancellation releasing claims, `profile_changes` (superseded and stale previews), draft lease (no duplicate execution, resume after expired lease, thread deletion), staleness re-screen, private pasted jobs, tenant isolation | Every PR (real Postgres service, `laburo_test`) |
| Contract | Tool/prompt/resource names, descriptions, input schemas without `anyOf`, annotations, error shapes, server-side guards | Every PR (in-memory client) |
| E2E with fakes | search → screen → explain → decision → draft; cache hit on 2nd run; one source down; one job failing twice; draft loop always failing stops at the cap | Every PR |
| Client smoke | Client starts, lists tools, one scripted ReAct turn | Every PR |
| Evals | §18 | Manual (`workflow_dispatch` / `make eval`) |
| Live source check | Adapters parse real responses | Manual (`make record-fixtures`), ≤ 3 SerpApi calls |

Fakes: `FakeLLM` (scripted per task + schema, fails on unscripted calls, records calls), respx fixtures, frozen clock (`:now` passed to SQL), `OPIK_TRACK_DISABLE=true`, `tests/factories.py`. Database: separate `laburo_test` (the suite aborts on any other name); transactional fixture by default, committed + `TRUNCATE` fixture for concurrency, claim and lease tests. Detailed rules: `.claude/rules/testing.md`.

---

## 20. CI/CD and deployment

- **CI** (every PR): ruff, pyright, gitleaks, pip-audit, unit/contract/integration/e2e tests with a Postgres service (same major as Azure), on Python 3.14 (from `.python-version`). No secrets.
- **CD** (push to `main`, after CI): build image → push to GHCR (tag = commit SHA) → deploy to Azure Container Apps with `azure/container-apps-deploy-action` and OIDC → at container start, under one advisory lock: migrations, checkpointer setup, GeoNames load → `/health` smoke test.
- **Azure**: Container Apps (scale to zero; HTTPS ingress; secrets as Container Apps secrets; `stateless_http=True`; cold start measured at 23–26 s in spike 1.8, so a request that wakes the app can stack ~25 s on a tool call: decide in phase 8 between `min-replicas 1` during demos and evaluation windows, or a smaller image; measure there too whether a call budget of 30–40 s instead of 25 s (`SCREEN_ROUND_SECONDS`) still fits the hosts' cut with a cold start: a long pasted posting new to the server took 34 s in the phase 7 session and needed two `analyze_posting` calls, user decision on 2026-12-14 to test it before changing); managed Postgres (Azure Flexible Server if credits allow, else Neon direct endpoint) with TLS and firewall; budget alert. Document in `docs/azure-deployment.md`.

---

## 21. Phases

Each phase starts by writing `specs/phase-N-<name>.md` in plan mode (goal, tasks, definition of done; spike phases also write numeric go/no-go thresholds and a plan B per spike before running them) and ends with a PR and 3–5 learning-log bullets (private). Evaluation grows in every phase from phase 1. Hours are design estimates; with explanations and verification at every step, expect 1.5–2× in practice.

| Phase | Content | Exit criteria | ~Hours |
|---|---|---|---|
| 0. Setup | WSL2, tools, accounts, repo, `uv init --python 3.14.0 .` then `.python-version` = `3.14`, `.gitignore`/`.gitattributes`, `.env.sample`, env outside repo, CLAUDE files, specs | Clean repo, hooks working, keys outside the repo | 3 |
| 1. Risk spikes (`spikes/`) | 1.1 deps on 3.14 (incl. FastMCP 3.x, psycopg 3) + LiteLLM version resolved in `uv.lock` + FastMCP 3.x still patched · 1.2 Docker + Postgres (major supported by Azure Flexible Server) + Alembic + checkpointer `setup()` alongside Alembic + `laburo_test` · 1.3 FastMCP HTTP tool visible in Cursor, Claude Code, Claude Desktop (from Windows) and Inspector + measure each host's tool timeout + time a draft-like LLM loop · 1.4 LLM: `ChatOpenAI` on the Responses API, strict structured output, tool calling with reasoning, accepted params, `cached_tokens`, Opik nesting · **1.5 idea validation: 15 real postings (scrubbed), hand labels vs extraction (explicit/inferred/contradictory)** · 1.6 pypdf in a subprocess with timeout on a real and the sample CV + evidence and language-level quality · 1.7 linking + level rules on 5 jobs · 1.8 Azure hello-world MCP with `stateless_http=True`: progress notifications and session id behaviour | Go/no-go review against thresholds written before running the spikes; fixtures (scrubbed) and first dev/test labels saved; design adjusted if needed | 16 |
| 2. Vertical slice | Structure, settings, `LLM_TASKS`, core tables, Get on Board only, seeded profile, `search_jobs` → `screen_batch` (basic, with claims) → shortlist in the client (from phase 5, cards come from `list_jobs`), FakeLLM tests, test DB fixtures, CI, eligibility eval harness (dev/test) | End-to-end flow works and is tested | 15 |
| 3. Profile | `/upload`, `build_profile`, `update_profile` two-step with `profile_changes`, `setup_profile`, CEFR mapping, writing style, known vs unknown fields, `is_complete` | Onboarding works end to end | 9 |
| 4. Search & eligibility | SerpApi (quota checked against the provider), in-search dedupe (cross-portal canonicals deferred), profile-aware prefilters (cap ordering by title relevance), location/payroll tables, eligibility definitions and precedence, profile questions, Get on Board categories from roles, freshness (refresh on read). **Last, decoupled block**: hybrid/on-site (GeoNames snapshot in `geo_places`, office areas confirmed in `update_profile`, offices declared and extracted, reach) | Full search with audited discards; eligibility eval on dev split | 14 |
| 5. Matching | Linking + level rules (incl. the open points listed at the end of §11.4), code-only types, deduped chunked linking, caches with evidence_set_hash and version hash (`met`-only reuse), bands, seniority, gaps aggregation, targeted rematch, staleness and lazy re-screen, `explain_match`, `ask_posting` statuses, `analyze_posting` (pasted text, private jobs); `review_jobs`, instructions, `get_workflow_instructions`, skill | Review flow complete in client and Claude Code; matching eval on dev split | 12 |
| 6. Decisions & drafts | `record_decision`, decision lists in `list_jobs`, `pipeline://me`, LangGraph draft workflow + checkpointer + lease + resume + thread cleanup, `drafts`, guidelines, screening answers, code checks + edit + safety net, gaps as arguments, checklist, CV suggestions and the general CV review (code only), style from corrected letters, drafts eval | Full flow including approved draft | 12 |
| 7. Complete evals & observability | Complete datasets, the letter experiment, eval cache, budget guard, experiments, test-split run, Opik complete, README figures | Eval report and figures | 10 |
| 8. Production | Descope fail-closed, usage limits, Azure (Postgres, secrets, CD with OIDC, startup lock), `delete_my_data` (incl. pasted jobs and LangGraph threads), privacy, Host/Origin guard, Claude Desktop remote connector; optional SBOM/image scan | Live demo URL with auth | 10 |
| 9. Delivery | README from the course template (hosts configs, capability channels, features, limitations, privacy, GeoNames attribution), fresh-clone test as an evaluator, submission `.txt` | Submitted | 5 |
| **Total** | | | **~106** |

---

## 22. To verify during the spikes

- Python 3.14 wheels for every dependency (incl. psycopg 3 binary); LiteLLM version resolved in `uv.lock`; FastMCP 3.x latest patch still maintained, and its API for custom routes, auth providers, `stateless_http` (passed to `run()`/`http_app()`), progress, annotations, `strict_input_validation`, `host_origin_protection`.
- `gpt-6-luna` and larger candidates (e.g. `gpt-6-sol`, `gpt-6.1-sol`): current names and prices; Responses API function calling with reasoning effort; temperature support; strict structured output constraints; `prompt_cache_key`; cache-write pricing.
- `ChatOpenAI` with `use_responses_api=True`; Opik integration with LangChain/LangGraph; LangGraph Postgres checkpointer on psycopg 3: `setup()` under the advisory lock, resume with `invoke(None)`, thread deletion.
- Host tool timeouts (Cursor, Claude Code, Claude Desktop, from Windows to WSL2/Docker) and real screening and draft latency → set `SCREEN_ROUND_SECONDS` so a call stays under half the smallest timeout (the funnel stores `screen_ms` per run), `CLAIM_STALE_SECONDS`, `DRAFT_LEASE_SECONDS`, and whether drafts need bounded steps.
- Azure (phase 8): jobs per screening round with `LLM_CONCURRENCY` on the container's CPU (0.5 vCPU on small tiers): 45 workers were measured on a desktop; validating answers, checking quotes and GeoNames lookups are CPU work in one process. Tune the env var there.
- FastMCP with `stateless_http=True`: progress notifications reach the client; `ctx.session_id` behaviour.
- SerpApi Google Jobs response fields in Argentina (`via`, description length, apply links); free plan limits.
- ~~Get on Board current API endpoints, fields and terms~~ (verified in phase 2, see §10).
- ~~GeoNames file, size and license terms; `geo_places` load time~~ (measured in phase 4, see §10).
- Postgres major supported by Azure Flexible Server; Azure Container Apps free grant; Descope plan.

---

## 23. Glossary

- **Job**: a job posting (never a background task; CV work history is `experience`). **Canonical job** (deferred, nothing sets it in v1): the first-seen row of a cross-portal duplicate group.
- **Run**: one search (`search`) or one job screened alone (`single`), with its `run_jobs` rows; users never see the term.
- **Position**: display number of a card in a `list_jobs` page ("the 3"); tools never accept it.
- **Card**: compact representation of a job in a `list_jobs` page, the one shape a job is shown in.
- **Evidence / evidence ID**: a labelled item (E1…) from the CV or the user that can support a requirement; the LLM refers to evidence only by ID.
- **Link**: the LLM's statement that an evidence item relates to an atom of a requirement (`direct` / `related`); levels are computed by code.
- **Atom**: one thing a requirement asks for (a technology, tool, practice or kind of experience); requirements are split into atoms once per job.
- **Explicit / inferred restriction**: stated in the posting vs deduced from indirect signals.
- **Profile question**: a question to the user when a restriction depends on a profile field they have not answered yet.
- **Filtered / archived**: left out automatically by prefilters or eligibility / archived by the user (out of the list to review: not interested, or just done with it).
- **Claim**: marking a job as being processed by one `screen_batch` call.
- **Lease**: time-limited ownership of a draft execution stored in the database.
- **Screening hash**: hash of the profile a job was judged with (constraints, target roles, exclusions), stored on every `run_jobs` row: a different one means the verdict belongs to an older profile.
- **Version hash**: automatic version of an LLM-dependent cache, derived from prompt + examples + schema + model + model parameters.
