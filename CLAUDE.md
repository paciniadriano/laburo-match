# laburo-match

> *"Laburo" is Argentine slang for "job".*
> An MCP server that finds remote, hybrid and on-site jobs, tells you which ones you can actually apply to from where you live, measures how well you fit each one with cited evidence, and helps you prepare the application without inventing anything.

Capstone project for the Agentic AI Engineering course (MCP server track). The full system specification lives in `specs/system.md`; read it when you need details. This file holds the rules, conventions and decisions that apply to every session. Testing rules live in `.claude/rules/testing.md` and load when working on tests, evals or fixtures.

**Current phase: 4 — Search & eligibility**

---

## How we work (spec-driven, lightweight)

- `specs/system.md` describes **what** the system does: tools, flows, data model, pipelines, evaluation.
- `specs/phase-N-<name>.md` is created **at the start of each phase**, in plan mode: goal, tasks as checkboxes, definition of done. Spike phases also write numeric go/no-go thresholds and a plan B per spike **before** running them. Timebox: 20–30 minutes.
- This file is the **only** place for decisions (one line each: decision → reason).
- **Reality beats the spec.** If a spike, test or eval contradicts the spec, follow the evidence and update the spec afterwards.
- Update a spec **only when a contract changes** (tool signature, DB schema, flow behaviour), in the **same commit** as the code change. Bug fixes and refactors do not touch specs.
- Small changes (typo, failing test, rename) do not need plan mode.

### Session rules
1. At the start of a session: read the spec of the **current phase** (above) and continue from the first unchecked task.
2. A task is done when its test passes and its checkbox is ticked in the phase spec.
3. At the end of a session: tick completed boxes and add a one-line `Stopped at: …` note at the bottom of the phase spec.
4. When a phase ends: update **Current phase** in this file.
5. Show evidence (test output, command results), do not just claim success.

---

## Tech stack

| Area | Choice |
|---|---|
| Language | Python 3.14: `uv init --python 3.14.0 .` (course requirement), then `.python-version` = `3.14` and `requires-python = ">=3.14,<3.15"`; Docker and CI use the same minor |
| Package manager | uv; `uv.lock` committed; installs always `uv sync --frozen` |
| MCP | FastMCP 3.x, pinned (`fastmcp>=3.4.7,<4`); follow the FastMCP 3.x docs, not the course code |
| Transport | Streamable HTTP only (local Docker and Azure). In-memory transport for tests, evals and the client in dev |
| Database | PostgreSQL, same major locally, in CI and in Azure; SQLAlchemy 2 async + psycopg 3 (`postgresql+psycopg`); Alembic migrations |
| LLM access | `ChatOpenAI` from `langchain-openai` (only `langchain-core` + `langchain-openai`), OpenAI Responses API |
| Workflow engine | LangGraph functional API, **only** for the draft workflow; Postgres checkpointer (psycopg 3) |
| Observability | Opik (optional at runtime: the server works without a key) |
| HTTP | One shared `httpx.AsyncClient` with timeouts |
| PDF | `pdfminer.six` (MIT, `>=20251230`), parsed in a subprocess with a timeout. Never PyMuPDF (AGPL) |
| Geography | GeoNames snapshot derived from its full dump (CC BY), loaded into Postgres |
| Quality | ruff, pyright (basic), pre-commit, gitleaks |
| Tests | pytest, pytest-asyncio, respx, real Postgres (separate test database) |
| Deploy (phase 8) | Azure Container Apps, image in GitHub Container Registry, GitHub Actions CI/CD with OIDC |

### Models
- `LLM_BASE_MODEL=gpt-6-luna` → every task, unless a task in `LLM_TASKS` declares an override.
- `LLM_CLIENT_MODEL` → terminal client ReAct loop (empty = base model).
- `LLM_JUDGE_MODEL` → eval judge only (empty = base model). A larger model such as Sol is a candidate, not a rule.
- Model names, prices and parameter support change: verify against current OpenAI docs before relying on them.

---

## Environment

- Development runs inside **WSL2 (Ubuntu)**. The repo lives in the Linux filesystem (`~/projects/laburo-match`), never under `/mnt/c`.
- `.gitattributes` forces LF line endings.
- **No secrets in the project folder.** The real `.env` lives outside the repo (e.g. `~/.config/laburo-match/.env`) and is found through `ENV_FILE_PATH`. The repo only contains `.env.sample` with fake values (course requirement).
- Windows hosts (Claude Desktop, possibly Cursor) reach the server through `localhost`. In the container the server binds `0.0.0.0` and compose publishes `127.0.0.1:8000:8000`; `make dev` binds `127.0.0.1`.
- `LIVE_SOURCES` lists the sources that call their real API; the rest replay fixtures. Live Get on Board is free, so the local `.env` may set `LIVE_SOURCES=getonbrd`; `google_jobs` spends SerpApi searches, so list it only on purpose (it also needs its key).

---

## Commands (Makefile)

| Command | What it does |
|---|---|
| `make setup` | `uv sync --frozen`, install pre-commit hooks |
| `make up` / `make down` | Start / stop Postgres + MCP server with Docker Compose |
| `make db` | Start only Postgres (dev and `laburo_test` databases) |
| `make dev` | Run the server locally with `uv run` over HTTP on `localhost:8000` (needs `make db`) |
| `make migrate` | Apply Alembic migrations, the checkpointer setup and the GeoNames load |
| `make client` | Run the terminal MCP client |
| `make test` | All tests (unit, integration, contract, e2e with fakes) on `laburo_test`. $0, no keys |
| `make test-fast` | Unit + contract tests, no DB |
| `make lint` | ruff + pyright |
| `make eval DATASET=<name>` | One eval on the dev split (`eligibility` by default, `profile_build`; manual only; costs money; $0.50 per run by default, `--budget` overrides). `make eval-test` runs the held-out split at milestones |
| `make record-fixtures` | Record every Get on Board page, scrub contact data, save fixtures (free; manual only) |
| `make record-google-jobs` | Record a few real Google Jobs searches the same way (SPENDS SerpApi searches through the quota check; skips searches already recorded; manual only) |
| `make scrub-fixtures` | Scrub contact data from fixtures added by hand |
| `make update-geonames` | Download GeoNames' full dump (420 MB, kept outside the repo), rewrite the snapshot and its `MANIFEST.json` (manual only) |

---

## Repository layout

```
src/
  server.py              # create_mcp_server(): FastMCP app, lifespan (DB pools, httpx), auth, middleware
  routers/               # MCP contract only: tools.py, resources.py, prompts.py, ui.py (custom HTTP routes); context.py (AppState, user session), error_mapping.py
  tools/                 # one file per tool, written as the ordered steps of that tool (see Code conventions)
  resources/             # one file per MCP resource (phase 5)
  app/                   # business logic by domain, with its own SQL: profile/, search/, jobs/, eligibility/, matching/, qa/, drafting/, geo/
  sources/               # source adapters (google_jobs, getonbrd)
  llm/                   # tasks.py (LLM_TASKS registry), runner.py (llm.run), messages.py, versioning.py, openai_backend.py, prompts/ (one file per LLM task), eval cache
  models/                # Pydantic contracts: LLM outputs, profile blocks, tool I/O schemas
  db/                    # database infrastructure only: base, session, models/ (the tables), migrations, startup
  prompts/               # host-facing only: MCP prompt texts, shared workflow fragments, application_guidelines.md (LLM task prompts live in llm/prompts/)
  config/                # settings.py (pydantic-settings), constants.py, data/{locations,levels,known_sites,role_families}.py
  core/                  # errors.py, logging.py, observability.py, usage.py (costs/limits), clock.py, security.py
  ui/upload.html         # CV upload page (plain HTML + vanilla JS)
data/geonames/           # pinned GeoNames snapshot + MANIFEST (refreshed manually)
data/samples/            # fictional CV (PDF) and sample profile
client/                  # terminal MCP client (ReAct loop, commands, display)
tests/                   # unit/, integration/, contract/, e2e/, fakes/, factories.py
evals/                   # datasets/{dev,test}/, metrics/<metric>/, run_eval.py
fixtures/                # recorded API responses and pasted postings, contact data scrubbed (shared by tests, evals, demo mode)
scripts/                 # fixture scrubbing, GeoNames snapshot update
specs/                   # system.md + one spec per phase
alembic/                 # migrations
.claude/                 # settings.json (permission allowlist), rules/testing.md, skills/laburo-match/SKILL.md
```

---

## Code conventions

- All code, comments, docs and commit messages in **English**. Server messages (errors, hints, disclaimers) are in English too; the host translates them.
- **Readable over clever.** Small functions, explicit names, docstrings that explain the *why* of the current design (never the history of how we got there).
- Three layers: `routers/` (MCP contract and docstrings for the LLM) → `tools/` (orchestration) → `app/` (logic and API clients). Routers never contain logic.
- **A `tools/` file reads as the ordered steps of the tool** (validate → call named functions → shape the result). Any step longer than a few lines becomes a function in `app/<domain>/`, named for what it does, so the tool stays short and each piece is testable alone.
- **SQL lives with its domain** (`app/jobs/store.py`, `app/search/runs.py`), never in `tools/` or `routers/`. `db/` holds no queries. `models/` are Pydantic contracts; `db/models/` are the tables. Helpers used by several domains go in `core/`, never imported sideways from another domain.
- **Tool parameters use simple types**: `str`, `int`, `bool`, `list[str]`, `Literal[...]`, with defaults instead of `None`. No `Optional`, no unions. A contract test enforces it on input schemas.
- Tools exchange **IDs** (`run_id`, `job_id`), not large text. Results are typed Pydantic models, compact, with a short `next_step_hint`.
- Errors: domain exceptions mapped to `ToolError` with a stable `error_code` and an actionable message. Never return stack traces (`mask_error_details=True`).
- Every tool declares annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`). **Annotations and prompts are hints, never security**: every guard is enforced in server code.
- `strict_input_validation=True` on the server.
- **All LLM calls go through `llm.run(task_name, ...)`** using the `LLM_TASKS` registry. No provider SDK imports outside `src/llm/`.
- Prompts are built **stable prefix first, variable content last** (prompt caching). No dates, IDs or user data in the prefix.
- **No server-side state in memory between requests.** Runs, drafts, pending changes and leases live in Postgres.
- All time through `core.clock.now()`, also in SQL: pass `:now` as a parameter, never the database `now()`. All HTTP through the shared client. One DB session per concurrent task (never share a session inside `asyncio.gather`).
- Writes that depend on a version use optimistic concurrency (`UPDATE … WHERE version = :expected`).
- Long-running tools (`screen_batch`, `draft_application`) release their claims or expire their lease in a `finally` when the call is cancelled, inside an `anyio.CancelScope(shield=True)` → FastMCP cancels with anyio scopes, where every `await` in a cancelled scope raises again, so an unshielded cleanup never runs; a test cancels through a scope, because `Task.cancel()` would pass without the shield.
- `user_id` always comes from the auth context (`get_current_user_id()`, `"local"` without auth), never from a tool argument.
- In LangGraph, everything non-deterministic (LLM calls, clock reads) lives inside `@task`.
- No generic repository classes, no DI framework, no Redis, no queues.

---

## Job identity

- **One name everywhere:** a job posting is a `job` in the DB, code, resources and errors. "Job" never means a background task, and CV work history is `experience`, never `job`. Tables `jobs`, `job_extractions`, `run_jobs`; columns `job_id`, `canonical_job_id`; resource `jobs://{job_id}`; error `JOB_NOT_FOUND`. Only exception: the tool names `analyze_posting` and `ask_posting`, which read better for the host LLM.
- **`job_id` = `jobs.id`** (opaque UUID). Cross-portal canonical jobs are deferred (see Sources decisions): `canonical_job_id` and `fingerprint` exist in the schema but nothing sets them yet. If they are ever used: the first job seen stays canonical, duplicates point directly to it (no chains), tools resolve a duplicate's ID to its canonical, and the best apply route is computed across the group.
- **`decisions` and `drafts`** reference the canonical `job_id`, one row per (user, job) across all runs. Each draft generation increments `drafts.version` and runs on `thread_id = {draft_id}:{version}`.
- **Run-dependent results** (eligibility, fit, gaps, flags) live in `run_jobs` (`run_id`, `job_id`, `user_id`). Readers use the user's most recent `run_jobs` row with `status = done`.
- **Staleness:** each `run_jobs` row, prefilter discards included, stores a `screening_hash` of the profile it was judged with (constraints, target roles and exclusions; later `evidence_set_hash` and the preferences used for fit and seniority). If it differs from the current one, or there is no done row, `explain_match` and `draft_application` re-screen the job as a `single` run (caches keep LLM calls to what changed), the next search treats the job as not seen and judges it again, and `list_jobs` (which never re-screens) leaves it out and says how many it left out. `ask_posting` answers from job facts, which do not depend on the user.
- **`analyze_posting`** creates a `single` run too (`search_runs.kind = 'single'`), so every job has a `run_jobs` row and there is one read path. Pasted jobs are private (`jobs.owner_user_id`) and never take part in dedupe.
- **Positions** ("the 3") are run-scoped display numbers. The host maps them to `job_id`; tools never accept positions. A non-UUID `job_id` returns `JOB_NOT_FOUND`: "Pass the job_id from the card, not its position."

---

## Security rules (always)

- Untrusted content (postings, CVs) goes inside clear delimiters and is treated as data, never as instructions.
- Eligibility verdicts are computed in code. LLM output is structured (enums, evidence IDs); quotes and `apply_email` are verified by exact match in code.
- The server never fetches posting URLs: `analyze_posting` takes pasted text; the URL is only a reference.
- CV upload: PDF only, magic bytes, size and page caps, parsed in a subprocess with a timeout, scanned PDFs rejected.
- Local HTTP is exposed only on `127.0.0.1` and uses FastMCP's Host/Origin guard (`host_origin_protection=True`). Production auth (Descope) is fail-closed.
- No PII in logs or traces (`OBS_CAPTURE_PII=false` by default); users appear as an HMAC hash.
- Never scrape or fetch LinkedIn, Bumeran, ZonaJobs, Computrabajo or Indeed; `config/data/known_sites.py` is the single list.
- Jobs pasted with `analyze_posting` are private to their owner.
- Destructive tools need explicit confirmation arguments that posting text cannot produce.
- Eligibility is an estimate from the posting text, never legal advice; outputs say so.

---

## Git workflow

- One branch per phase (`phase-1-spikes`, `phase-2-vertical-slice`, …), PR when the phase is done, merge to `main` with CI green.
- Small commits with clear messages. Never commit secrets, `.env` files or anything git-ignored.
- GitHub Actions pinned by commit SHA; base images pinned by digest.

---

## Decisions (decision → reason)

### Product
- Core value = eligibility from the user's location, not job aggregation → aggregation already exists in several MCP servers; eligibility for candidates outside the hiring country does not.
- v1 targets tech roles (sources, fixtures, evals); the architecture stays domain-agnostic → clear metrics and coherent examples without blocking other domains later.
- Country, citizenships, work authorizations and modalities come from the profile; nothing is hardcoded → works for any country.
- Nothing is fixed to a country: v1's source (Get on Board) and fixtures are centered on LATAM, so a user elsewhere gets fewer results until SerpApi (phase 4); widening coverage means adding sources and rows to the `config/data/` tables (for Google Jobs, a row in its adapter's market table), not changing code → LATAM is where the job supply and the test data are, not a limit of the design; a place the tables do not know only makes a job `doubtful`.
- Remote, hybrid and on-site supported; hybrid/on-site require an office inside one of the user's confirmed office areas → covers local markets too. No relocation countries → user decision: out of scope. It is the last, decoupled block of phase 4 → it can be postponed without touching the rest.
- Office locations are normalized by the LLM (city, region, ISO country; a list when the posting names several offices) and resolved with the pinned GeoNames snapshot; distance is computed in code; unresolvable locations → `doubtful` → global coverage without hand-made zone tables.
- Hybrid/on-site whose office country is known and differs from the user's country is discarded even if the city is unknown; unknown country or unresolvable city in an acceptable country is `doubtful` → a border cannot be crossed daily, so waiting for a city adds nothing.
- When the source declares modality and country (Get on Board's `remote_modality` and `countries`), the search prefilter discards those jobs as `office_abroad` (and remote jobs only for other countries as `residence_abroad`), before the cap and with no LLM call, whatever the prose says (user decision: the employer's own policy beats a company blurb such as "work globally") → the cap fills with possible jobs; in the demo data 20 of 30 jobs were hybrid in Chile, the model found the office city in only 7 of the 15 it called hybrid, and on the 15 hand-labelled postings the rule removes exactly the two labelled `not_eligible`.
- A search queues every job that passes the filters, most relevant first; `MAX_NEW_JOBS_PER_SEARCH` (300) is only a safety limit → a job seeker wants everything they can apply to; an extraction costs about $0.00024, is paid once per job and is shared by every user, so the count is not what limits the wait.
- Postings of the same opening inside one search (same employer, title and place) keep only the newest (`duplicate`); without an employer name nothing is merged → one opening is one decision.
- Cross-portal dedupe with canonical jobs is deferred → measured on 2026-12-01: 0 of 53 Google Jobs postings matched any of 289 Get on Board ones (not even by company), none listed Get on Board among its apply links, and Google already groups one posting across boards (`apply_options`) and the same posting across our searches (`htidocid`); a fingerprint, canonicals and id resolution in every reader would be machinery for a problem measured at zero. If live searches with both sources show repeats, the simple fix is to compare employer + title across sources inside one search (`split_duplicates`; the place text differs between sources), without canonicals.
- `list_jobs` arrives in phase 2, read-only, with `all` and `filtered` only; the decision statuses join in phase 6 → user decision: once a search queues every possible job, more than the 10 shortlist cards must be reachable, and statuses that cannot have rows yet would only confuse the host.
- Get on Board's remote work policy is explicit evidence, apart from the posting text: `fully_remote` ("candidates can reside anywhere in the world") makes a job `eligible` unless the text asks for something no one abroad can meet (citizenship, US work authorization or visa, clearance, W2, SSN) or names a country that excludes the user (then `doubtful` with both quotes); `remote_local` ("candidates must reside in" the expanded `location_tenants`) opens the job when the list includes the user's country and rules it out otherwise, whatever the text says (`residence_abroad` in the prefilter; user decision after the Niuro postings: "Mexico only" on the form, "work location globally" in the blurb) → user decision after reading the job pages; an earlier reading of `remote_local` as plain remote was wrong. Cards cite it as "As listed on Get on Board: …", never as posting text.
- Get on Board's declared office cities (`location_cities`, expanded) are the office of a hybrid or on-site job, stored apart from the text as `jobs.office_text` ("Santiago, Chile; Valparaíso, Chile", any of them) and resolved in code like any other place; the recorded fixtures got the names by city id from one live read of every tech category (36 ids, 11 free requests), so their jobs did not change → measured on 2026-12-02: 215 of the 369 hybrid or on-site jobs declared in Santiago name no place of Santiago in their text, so without this field their office would be unknown; folding the cities into `location_text` would have broken the country rule (`office_abroad`), which reads that field.
- Where a user accepts an office is one list of office areas `{place, radius_km}`: a radius around a place ("I live in Quilmes, up to 30 km"; no distance = `DEFAULT_MAX_COMMUTE_KM`), or a place accepted whole with radius 0 (a barrio, partido, comuna or CABA, which contain what lies inside; a city with no boundary in the map becomes a radius around its centre, said in the preview); a named zone ("zona sur") is expanded by the LLM once into partidos and confirmed; it replaces home location, max commute, extra accepted cities and office days per week; areas are resolved once in `update_profile`, previewed with what each covers ("Palermo + 10 km: Belgrano, Núñez, Recoleta…") and stored by label, which resolves back to the same place when the preview is applied → user decision on 2026-12-02 after asking for neighbourhoods and "only zona sur"; one concept instead of three fields; ambiguity (many "San Martín") and misses are handled once, as questions, not per job; required only from someone who accepts hybrid or on-site work.
- A restriction whose quotes the code cannot verify is downgraded to `inferred`, never deleted → it can only make the job `doubtful`: a fake quote must not discard a good job, and removing a real restriction must not promise an `eligible` one.
- Eligibility verdicts have formal definitions: `not_eligible` needs an explicit, uncontradicted restriction the profile does not meet; `eligible` needs all explicit restrictions met plus an explicit compatible location signal; everything else is `doubtful` → testable and never overconfident.
- Inferred restrictions (e.g. US-only benefits) can only make a job `doubtful`; contradictory explicit statements → `doubtful` with both quotes and a question for the recruiter → never discard on guesses.
- Unknown profile fields (`None` = never asked, different from a confirmed empty value) can only produce `doubtful`; the questions are aggregated at the review stop → never discard on missing data, never ask job by job.
- Payroll, citizenship and clearance phrases ("W2 only", "US SSN", "US citizens only", "security clearance") map to required authorizations, citizenships or a clearance and are compared with the profile in code (`app/eligibility/requirements.py`): any one of the countries asked is enough, a citizenship counts as the right to work in that country, an unanswered profile field asks the user (a "no" to the right to work needs both citizenships and authorizations answered: the list holds only permits besides citizenships), a requirement that names no country asks the recruiter, and one the posting contradicts or whose quote leaves people out ("Not open to US citizens") is only a doubt; a met one is never a sign of where the user may work from; visas are not compared → nothing is absolute, it depends on who the user is; the profile records no visas, and "no sponsorship" depends on where the work is done; found missing in phase 4 (phase 2 had left these `doubtful` as "not checked yet"); measured: 2 of 721 Get on Board and 1 of 33 Google jobs in Argentina carry one, but 5 of 10 in a US search, the kind of posting users paste.
- An explicit "work from anywhere" is a compatible location signal only if nothing else in the posting excludes the user's country; regions such as "Americas" or unknown places stay `doubtful` → the other restrictions of the posting are still judged, so a posting open to everyone cannot hide a restriction that rules the user out.
- A location restriction whose verified quote leaves places out ("except", "excluding", "not open", "excepto", "salvo", "exceto"; whole words, so "excluyente", which means required, is not one) is always `doubtful`, whoever the user is, and is not a place issue a source's "open to anyone" can turn into a note until `excluded_places` arrives with phase 5's extraction change (deferred from 4.10 on 2026-12-02: 1 of 813 real postings excludes a country, and the change re-extracts everything anyway) → the extraction has no field for excluded places: "Remote in LATAM. Not open to candidates in Brazil" read as the place "Brazil" made a Brazilian user `eligible` and an Argentine one `not_eligible`; a marker can also sit in a sentence that excludes nothing, so neither a yes nor a no is safe.
- Place names that contain a country's ("New Mexico", "Panama City", "New Jersey") resolve to unknown → they matched Mexico and Panama, so a Mexican user met a New Mexico residence restriction.
- Posting places stay "as written" and are resolved by the table in `config/data/locations.py`; the profile stores ISO 3166-1 alpha-2 codes; the LLM never normalizes places to ISO codes: a place the table cannot read (a city: "Santiago", "Quito, Ecuador") is resolved in GeoNames by code, within the country its own text names, else the country its source declares, else anywhere under the usual homonym rules → measured on 2026-12-02: 14 of 30 explicit location restrictions in the stored extractions named a city the table cannot read, and every one had its country in its text or in its source (Get on Board declares Chile), or was a city with no rival (Mexico City); a model's normalization could not be checked, a lookup can; a place still unresolved only makes a job `doubtful`.
- An ordinary contract type (contractor, employee) is shown as a badge and never changes a verdict; only US-specific payroll phrases (W2, SSN) matter, as work-authorization requirements; "1099 contractor" is a badge with a note → contract type says nothing about where a person may live; checked on the spike postings, where a plain "contractor" had wrongly kept three valid jobs `doubtful`; a contractor abroad signs a W-8BEN instead of receiving a 1099 (tax guides, user decision).
- A job whose stated modality (the source's field, or an explicit modality restriction with a verified quote) is one the profile does not accept is discarded: in the prefilter when the source declares it, else `not_eligible` at screening; the model's reading alone never rules a job out → the user said how they work; Get on Board declares modality on all its jobs (128 of 289 hybrid in the demo data), so the prefilter spares those extractions, and Google's hybrid jobs are caught at screening.
- A posting that sets the modality by place ("Buenos Aires: híbrido", "Resto del país: 100% remoto") is never ruled out for its modality when one verified quote names only a modality the user accepts; it stays `doubtful` until the office areas are known; a quote naming other modalities too ("2 días presenciales + 3 días remotos") offers nothing → found by the eligibility eval on 2026-12-02: the model quoted all three lines and the code discarded the job as hybrid for a remote-only user who might live where it is remote.
- The profile is assumed stable while someone searches (1–3 months), so filtering on citizenship, visas, roles, modality or exclusions is right; when it does change, the next search judges again, with the new profile, every job it still brings, and `list_jobs` stops showing verdicts made with the old one; nothing is deleted → user decision: the simplest way for a changed profile to search well and for the old results to stop showing; one fingerprint on the existing `screening_hash` column (no separate `prefilter_hash`); judging again is cheap (cached extraction, rules in code); a job the user no longer searches for (a dropped role) simply stops showing.
- Rules may only discard when the profile is incompatible; positive verdicts need extraction + deterministic comparison → cheap filters never remove valid jobs.
- No title prefilter: a role-family blocklist is deferred; above the cap, jobs are ordered by title relevance and recency and the rest are `over_cap`, not discarded → measured on 2026-12-01: the 50 of 342 demo titles that share no word with Frontend/Full-Stack are all tech roles (architects, tech leads, SAP consultants, DevOps, managers), so a list of other families would discard nothing, and one of tech roles risks losing wanted ones ("Tech Lead"); the cap is not reached (~74 jobs to screen), so ranking already keeps them last at no real cost.
- Exclusions the user confirmed are prefilter discards: an employer whose name contains an excluded one as whole words (`excluded_company`), or an excluded word anywhere in the title or text (`excluded_keyword`), whole words ignoring case and accents → the user chose them, so a mention anywhere is enough; whole words keep "crypto" from excluding "cryptography".
- Eligibility is presented as an estimate, never as legal advice → the employer has the final word.
- A years gap yields `partial` **only when evidence of the skill exists** (with gap size small/large); no evidence → `missing`; years are the union of date intervals → users can fight for their strengths without hiding real absences, and overlapping experiences never count twice.
- Languages are matching requirements, not eligibility constraints; levels are compared on CEFR (certificates mapped by table, self-assessed levels marked as such) → speaking a language is a qualification, not a location restriction.
- Drafts may frame and emphasize freely but never state false verifiable facts (years, titles, employers, authorizations, salary) → false facts are checked in interviews and cost the user the job.
- Tone is never moralistic: describe the situation, give strategies → the tool works for the user.
- Fit is shown as bands (High/Medium/Low), not percentages → percentages imply false precision.
- Shortlist order: eligibility → fit band → job age → most useful first. Until matching gives a fit band (phase 5), the title's relevance to the target roles stands in for it, in the shortlist and in `list_jobs` → user decision: Oracle, VoIP and SAP titles were topping a frontend list.
- The shortlist shows at most 10 cards, with totals for the rest → tool results enter the host's context on every later turn, and one review stop must stay something a person can judge in one pass; the others stay in `run_jobs` for `list_jobs`.
- Best apply route: company/ATS link → `apply_email` (only if stated verbatim) → aggregator link → the most direct route first.
- No ghost-job signals; "works for a client" (placed at a client of the poster, or a recruiter posting for another company) is one extraction field with a verified quote, shown as a badge that never changes a verdict, added with phase 5's extraction change (its `flags`) → measured on 2026-12-02 over 780 recorded jobs: none without a company, old ones already left out by the max-age filter and Get on Board's 24 h refresh, no source says "reposted"; "nuestros clientes" is in 116 of 721 Get on Board texts, mostly employers talking about their customers, so a phrase table cannot tell the ~20 real cases apart; the user decides.
- Timezone overlap is a warning that never changes a verdict; no UTC-window table and no working-hours field (user decision, spike 1.5) → hours vary by team and are rarely stated, so a rule would discard valid jobs on a guess.
- A job with no date counts as at least as old as its `first_seen_at` for the max-age filter; one just met is always kept → it is a floor, not a guess: without it an undated job linked in the query index would stay shown forever, while "unknown never discards" still holds for what we have just seen.
- A discard that depends on the profile (country, roles, exclusions, max age) stores the hash of the inputs it used (`prefilter_hash`), and a job discarded under a different hash counts as not seen → "already seen" forever would hide jobs the user's corrected profile now allows; an unchanged profile re-judges nothing.

### Sources
- Google Jobs via SerpApi + Get on Board; any other posting is pasted into `analyze_posting` → legal, public, no scraping.
- The server never fetches posting URLs; hosts with web tools may read a page and pass its text, except blocked sites, where the user pastes it → no SSRF surface, no crawler or headless browser; hosts already have web access.
- Get on Board jobs always carry the source name and a link to their `public_url`, and that link is their apply route; our analysis is shown apart and labelled as an estimate; one page at a time, backing off on 429 → its terms (Section 7.1, read 2026-12-02) bind every caller of the public API: attribution, applicants sent to its page, job data shown as returned, 20 requests per 5 s per IP; the carve-out for an AI assistant fetching for one user covers only the clause on charging job seekers, which we never do, so the shared `jobs` cache across users is allowed.
- Get on Board categories come from the target roles, by a word table inside its adapter (English and Spanish), plus `programming` always → a QA, data or DevOps user found nothing in `programming` (0 QA titles in 289 jobs); fetching more only adds jobs that title relevance ranks last, fetching less loses jobs silently.
- A Get on Board job its source has not returned in the last 24 h is never shown (`max_unseen_hours` on the built source: live Get on Board 24; Google Jobs and every replay 0); Get on Board sits behind the query index with one key per category, asked at most daily, and only a category read in full counts as answered; before `screen_batch` and `list_jobs` show jobs they ask the due categories (`refresh_before_showing`), and what is still unconfirmed is left out and counted in the hint ("no longer lists them", or the source's warning) → its terms require refreshing shown data every 24 h and removing a job within 24 h of the API no longer returning it; refreshing on read keeps a job saved two days ago usable, needs no background worker (Azure scales to zero), and the index makes one refresh per category per day serve every user (a timestamp per job could not: with different category sets, one user's refresh would hide another's unrefreshed jobs, and a removed job would trigger a refetch on every read); `/jobs/{id}` needs a key (401), so a single job cannot be checked alone.
- Remotive is not used → its terms (≤ 4 requests/day, no use to collect sign-ups) do not fit a multi-user server.
- SerpApi's quota is checked against the provider: once per search the free Account API gives `plan_searches_left`, and below `SERPAPI_MIN_SEARCHES_LEFT` (50), or when it does not answer or answers something unreadable, SerpApi is skipped with a warning; both live in the adapter; the atomic local counter stays for concurrent searches, with the account's `plan_renewal_date` as its period and `searches_per_month − SERPAPI_MIN_SEARCHES_LEFT` as its cap, both passed in by the adapter (no monthly-cap setting); paid `extra_credits` never count as room → measured on 2026-12-01: the account counted 15 used where the local counter said 12 (the playground), and the calendar-month counter had reset on Dec 1 while the plan renews on the 18th; empty answers are charged like full ones.
- Live sources receive a `SourceContext` (shared HTTP client, settings, a `reserve` function bound to the database at startup); a source never opens a session or writes SQL → paid quota must be reserved right before each request, and only the adapter knows when it asks (pages depend on relevance), while sources stay testable with respx and a fake `reserve`.
- Google Jobs requests: `q` = one distinct target role in English, `location` = the profile's country, `gl` its code, `hl` = that market's language, from a market table inside the adapter (Google's location name and `hl` per country, separate from `config/data/locations.py`); a country not in it skips Google Jobs with a warning; only measured markets and same-language ones are listed, plus Brazil (`pt`, user decision, still to probe) → measured: the same query gave 10 jobs with `hl=es` and 0 with `hl=en` in Argentina; `hl` only localizes Google's labels, English queries return postings in both languages, and the pipeline already reads both. Searching the employer's country (US with `hl=en`) is not done: those jobs mostly require residence there. An empty answer costs a credit like a full one and looks like "no jobs", so a wrong `hl` would spend quietly; a country-to-language table in `config/data/` would also invite inferring a person's language from their country, which the profile never does.
- One query per distinct role, never several roles in one query → a page holds at most 10 jobs whatever the query says, so mixing roles only dilutes each one, lowers cache sharing across users and hides which role ran dry; Google already matches spellings and synonyms.
- Google Jobs results feed a query index shared by all users: a query is asked to SerpApi at most every 6 days (`refresh_days` on the built source: Google Jobs live 6, Get on Board live 1; every replay 0, which bypasses the index, so a demo neither reads nor writes it), incrementally with Google's own "last week" filter (`q` + `uds` of the date filter's option, found by filter and option name in a small `es`/`en` label table; a language without labels, such as Brazil's `pt`, always fetches in full), and in full the first time, every 30 days, after a gap of over 30 days or after two empty weeks in a row (a stale `uds`, whose lifetime is unmeasured, would look like "no new jobs"); after a gap of over 14 days, "last month" is asked instead of "last week" (one search per key); jobs stay shown while within the profile's max age, not for a cache TTL → about 6 new Front-End jobs per week in Argentina, so a daily query buys about 1 new job per credit and a weekly one about 6; a key falls due after 6 days but is asked only when someone searches, so a 7-day refresh would land past the week almost every time, Google's relevance order ignores dates (a full page 1 mixed 6- to 27-day-old and undated jobs), so a month page is a random draw from 30 days and brings about gap/3 new jobs, while a week page brings that week's jobs (about 6) and is never full; one search each, the month wins past 3 × the weekly count (18 days for Front-End in Argentina), and 14 is the user's choice, at most one job away, to be revisited with paging, where two month pages beat a week page from about 9 days; asking both for one key adds only ~3.7 jobs for the second search, less than a second month page; the phrase alone in `q` returned nothing, `q` + `uds` from an older answer worked; Get on Board, free and live, covers day-to-day freshness; only full fetches see undated jobs (7 of 30).
- Google Jobs' apply route is its first `apply_options` link, never reordered and never ranked by `known_sites.py` → the first was the `via` portal's own link in all 53 recorded postings; Google groups other postings under one card (dLocal next to JPMorgan Chase), so promoting a later link, even one naming the company, can send the user to another opening.
- The query index is source-neutral: `app/search/` stores an adapter-built `request_key` (never a source's parameters such as `hl`), its last fetch and an opaque `source_state` that only the adapter reads and returns (Google Jobs keeps its `uds` values there), and each source declares its `refresh_days`; a search adds every job its keys have found so far, asked or not, and only answered keys are marked fresh → the same rule as the rest of the sources design: Google's date filters must not leak into the pipeline, and another source can keep its own cursor without a schema change.
- SerpApi depth is per request key, inside the adapter: each role pages on its own while its last page came full (10 jobs) and a token exists, up to 3 pages, and no page starts after 10 s; no per-search budget shared across roles and no relevance threshold → measured on 2026-12-02: Front-End in Argentina, paged to its end, ended at page 2 (17 jobs; on 2026-11-30 its page 2 had come full), pages took 0.7–1.1 s, and all 83 recorded titles share a word with their role; a shared budget made a role's depth depend on how many other roles the user has, for a month (full fetches are monthly); a short page ends the role even when SerpApi offers a token (a 6-job week page had one).
- No per-user source settings: location and language come from the profile, Get on Board categories from the target roles, max age from the exclusions → no extra table and no tool to edit it.
- SerpApi fixtures come from about 10 real searches recorded at the start of its block, including probes that settled the request design (scrubbed, counted against the quota) → the adapter is tested on real response shapes, not guesses, for a small slice of the free quota.
- Sources are generic: adding one is one adapter file in `sources/` that declares its `SPEC` (name, label, live and replay factories, key), one line in the registry and its fixtures, with no change in search, screening, listing or the DB schema; `LIVE_SOURCES` (default empty = every source replays its fixtures) replaces `DEMO_MODE`; no plugin system or dynamic loading → source-specific knowledge must not leak into the pipeline, and turning one source live must not spend another's quota.
- A source's warnings say what happened, never which source; `fetch_all` adds the source's label → the internal name (`getonbrd: unexpected error`) reached the user, and one format in one place cannot drift between adapters.
- Company research (Tavily, orchestrator-workers) is roadmap, not v1 → not needed for the core value.

### Architecture
- Client = ReAct agent; server = workflows where code controls the path and the LLM does bounded steps → predictable cost, testable, evaluable.
- `search_jobs` (fast) + `screen_batch` (extract, eligibility, matching) instead of one tool per step → fewer agent turns, protected against host timeouts.
- `screen_batch` is idempotent and safe under concurrency: jobs are claimed with `SELECT … FOR UPDATE SKIP LOCKED`, have per-job status and attempts, stale `processing` rows are reset, failures are retried once → partial failures never break a run.
- Design for a 60 s host timeout: one tool call must finish in about 30 s; progress notifications are not relied on to extend it → measured: Inspector cuts at 60 s even with progress, Claude Code waited > 90 s; Claude Desktop (via `mcp-remote`) completed a 70 s call, Cursor not yet measured; on Azure a cold start adds 23–26 s to the first request after idle.
- `screen_batch` is one round bounded by time (`SCREEN_ROUND_SECONDS`, 20 s): a pool of `LLM_CONCURRENCY` workers takes the next job by relevance as soon as one is free, saves each verdict at once, and at the deadline gives the jobs in flight back to the queue without counting an attempt; every round returns the best jobs judged so far and `remaining`, and the host continues only if the user asks → user decision: the first results must arrive within ~30 s, so time, not a job count, is the limit; cached jobs take milliseconds and a round covers them all; a pool never waits for the slowest job of a batch; a failed job is retried once inside the same round.
- Extraction cache also stores `chars_read` (length of the capped text the model saw) → a changed size cap re-extracts only the postings it cut or can now read whole, and never invalidates the ones that fitted either way.
- Job-level facts are extracted once and cached; user-level comparison is code → one LLM call per job regardless of how many users see it.
- Extraction marks each restriction as explicit, inferred or contradictory, with quotes → eligibility precedence rules need it.
- Extraction: one job per LLM call, in parallel with a concurrency limit; batch size is a setting decided by an experiment → isolation and quality; tokens cost the same either way.
- Matching: each requirement is split once per job into atoms (`all`/`any`); the LLM only **links** atoms to evidence IDs with `direct` or `related`, and only `direct` counts; **code** computes each atom's level from relation, evidence strength and years and combines the atoms → semantics where LLMs are strong, arithmetic, thresholds and "is the whole requirement covered" where code is reliable; validated in spike 1.7 on 58 requirements (0 false-`met`, 84–90 % level accuracy, 93–94 % identical across 3 runs), after judging coverage of compound requirements inside the prompt was either too cautious or too generous.
- Evidence strength has three values: `detailed`, `mention` and `weak` (the CV says "basic", "coursework", "familiar with"); weak evidence never gives `met` → a vague claim must not become a verified skill. Qualifiers inside a requirement ("advanced") are not checked by code yet.
- No text fast path and no skill taxonomy → exact-name matching ignores context and taxonomies fail silently; both produced false-`met` results in the experiment.
- CV text comes from `pdfminer.six` as the only engine, with no pypdf fallback; `>=20251230` fixes two deserialization CVEs → pypdf returned the Canva CV in scrambled reading order with no quality signal (5 of 9 bullets under the wrong job), so there is no trigger for a fallback; pdfminer orders text by page position at the same speed.
- CV text quality is checked in code before any LLM call (characters per page, bad-character ratio, share of readable words); thresholds 100 / 5 % / 60 %, language-agnostic → scanned (`CV_SCANNED`) and garbled (`CV_UNREADABLE`) PDFs never reach extraction. Vision/OCR stays in the roadmap: 0 of 4 text-based CVs failed after the engine change.
- An unmapped glyph (`(cid:N)`) counts as one bad character, not the eight of its text → a real LaTeX CV with unmapped ligatures, dashes and bullets was rejected at 8.3 % while 92 % of its words read fine; counted per glyph it is 1 %, and a junk font is still rejected because nearly all its glyphs are unmapped.
- pdfminer runs with `char_margin=4` (default 2) → justified text stretches spaces past the default, which split sentences into pieces printed out of order (2 of 7 real CVs); 4 fixed both and left the text of the sample, two-column and Canva CVs unchanged.
- From page 2 on, runs of 4+ lines identical to earlier pages are removed before the text is stored → design templates repeat the header or sidebar on every page and the parser interleaves the copy with the experience, splitting bullets so their quotes cannot be verified; single repeated lines (a city, a footer) are real content and stay.
- `profile_build` output is verified in code before it becomes evidence: an item with a personal identifier or a quote not found in the CV is dropped (the user can add it in conversation); quotes match ignoring whitespace, hyphens, case and Unicode forms, with each unmapped glyph `(cid:N)` matching 1–3 characters; skills merge by name, languages by code → unsupported evidence could match a requirement the person does not meet; on 11 real CVs and the sample, 4 of ~600 items were dropped, all quotes a sidebar had split in two.
- A skill stores no dates: `based_on` lists the jobs, studies and projects that use it, and its years are computed when needed from the active jobs there (never stored); a study or project makes it `detailed` with no years; a `detailed` skill whose supporting item was dropped becomes a `mention` → "3 years of Python" means at work, six years of university are not six years of Python, and a corrected job ("I left in 2015") corrects every skill used there; copied periods kept 14 years of PHP after the job was corrected.
- An ongoing job is an open period counted until `counted_until`: the day the PDF was saved (its metadata) when that is earlier than today, unless it is earlier than a date the CV states (a placeholder such as reportlab's 2000-01-01), else the upload day; once the user confirms the job is still going on, `counted_until` is cleared and it counts until today; `build_profile` asks only about jobs still to confirm → three 2011–2014 CVs said "present" and would have counted 12–15 extra years; a fourth was re-exported today, so only the confirmation catches it; a frozen end date stopped a current job from growing and left no way to record "still there".
- A bare year in a CV period is taken at July 1, and the whole year when start and end are the same year → the unbiased guess when the month is unknown: "2014 – 2024" is ten years and back-to-back roles meet without overlapping, where the whole-year reading added a year to each.
- Personal identifiers are caught by patterns (emails, digit runs that are not years, lone full dates, dates in words) and labels (DNI, "Address:", estado civil…); two full dates joined by a dash are a period → checked on every line of 11 real CVs with no false positives; names of references are only covered by the prompt, since no pattern finds a name.
- A CV's stored reading is kept whatever prompt or model produced it (`profile_build_version` is for audit); only a new CV or a failed reading is read, under `SELECT … FOR UPDATE` on the CV row; labels keep counting across CVs and old rows stay inactive → once the user has reviewed it, the reading is their profile, not a cache: re-reading on a version change (even a new `LLM_BASE_MODEL` in `.env`) would wipe what they confirmed, relabel their evidence and run inside `build_profile`, where a long CV meets the host timeout; two calls at once still make one LLM call, and a label never names two items.
- Education evidence has a level (`course` included) and a status → a course or an unfinished degree must never satisfy a degree requirement; 9 of 12 real CVs had incomplete degrees or courses.
- Certificate → CEFR is a code table (`config/data/levels.py`): scored exams by score (TOEFL iBT 1–6 since 2026 and the 0–120 concordance, IELTS with 7.0 as C1, the Cambridge English Scale), named exams by name (Cambridge grade A certifies the level above; CILS, CELI, CELPE-Bras), others by the level in their name (DELE, DELF/DALF, Goethe, telc); a known certificate beats the model's reading, an unknown one keeps it → thresholds come from ETS's April 2026 report and ielts.org, not memory (the B1 floor on 0–120 is 44, not the often quoted 42); a certificate without a score or level gives no level.
- The native language is never inferred from the country: a CV written in a language it does not list proposes it as native unless that language is English, and a CV in English asks "What is your native language?" until another language is at C2 or the user confirms one → writing a whole CV in a language is evidence about the person, living in a country is not (immigrants, Paraguay, Bolivia, Peru, Spain), and a wrong default accepted with "ok" would meet language requirements the person does not; many LATAM CVs in English list only "English (Fluent)", which left Spanish missing; a country-to-language table was already rejected in 4.4.
- Language levels taken from certificates are confirmed by the user, never assigned automatically, and entries are deduplicated per language → real CVs write "exam taken" or "course of CAE", which a certificate-to-CEFR table would overclaim.
- Language, education, soft and condition requirements are resolved in code without the LLM → structured and comparable.
- Atom links are deduplicated across the run, chunked and cached per `(atom_key, evidence_set_hash, version_hash)`; after an evidence change, a cached result is reused only if its level was `met` and every linked evidence item is unchanged and active → new evidence can upgrade a `partial`, removed evidence never leaves a stale `met`.
- LLM cache versions are an automatic hash of prompt + examples + schema + model + model parameters → changing any of them invalidates the cache.
- English as internal pivot language; quotes stay in the original language; drafts in the job's language → bilingual sources, consistent caching.
- No LLM search planner and no replan: the plan is the user's confirmed target roles (proposed by `profile_build` from the CV, confirmed in setup), and each adapter translates them by rule; it is stored in `search_runs` for audit → the roles are already decided with the user; Get on Board fetches whole categories and Google matches spellings and synonyms, so there are no queries to invent; with several users, an LLM writing queries per search would split the shared query index and spend more SerpApi credits; deferred until stored per-role counts show roles running dry.
- Google Jobs request keys ignore case and hyphens ("Front-End Developer" = "frontend developer") → users who type a role differently share one request; the query sent keeps the user's spelling.
- LangGraph only for the draft loop (writer → deterministic evidence check → LLM reviewer → editor, capped iterations); the screening pipeline is plain asyncio → a graph only where there is a real cycle.
- Drafts run under a DB lease (one row per user and job); an expired lease is resumed with `invoke(None)` on the same `thread_id`; finished threads are deleted after copying the result to `drafts` → LangGraph persists state but does not prevent duplicate execution or detect crashes, and no PII stays in checkpoint tables.
- If a draft does not fit under half the smallest host timeout, `draft_application` advances in bounded steps and returns `in_progress` → same protection as `screen_batch`; FastMCP background tasks are not used because durable work needs Redis.
- Human feedback in drafts becomes reviews with highest priority → one path for automatic and human corrections.
- Draft approval is data (a saved decision), not a boolean flag → a flag can be faked by the host model.
- `update_profile` is two-step: previews live in `profile_changes`, bound to the `profile_version` they were computed from; a new preview supersedes the previous one and stale previews are rejected (`PROFILE_CHANGED`) → explicit, safe confirmation without elicitation, and every profile write stays optimistic.
- An `update_profile` request is read next to the user's unexpired pending preview, when it was made against the same `profile_version`; the tool text and the recipe also say to send everything, never the correction alone → the first real demo lost an authorization, the modalities and a role on "the rest is fine", because the model saw only the saved profile; with the preview as context a short correction keeps what was shown (checked with the real model: without it those fields came back empty), and the host's habit of sending only the correction cannot be relied on.
- `build_profile` returns the profile as saved next to the CV's summary, and CV suggestions are shown (to the user and to the `update_profile` parser) only for fields not yet settled → the first terminal-client demo answered "what roles does my profile have?" with the CV's suggestions, because nothing returned the saved values, and an "ok" could have copied the CV's roles over the user's own; a new session or a returning user must see what they already decided.
- A study's outcome (`completed`, `in_progress`, `incomplete`) is an evidence edit like a job's end, `build_profile` asks for the ones the CV does not say, and level and outcome are part of the evidence hash → a completed degree could not be recorded at all, so it could never meet a degree requirement; the hash must change when the outcome does, or cached matching results would keep the old one.
- An LLM call never runs while the profile row is locked, with one stated exception: the lock on a CV row during its first reading, which is what makes two simultaneous calls produce one LLM call. Everything else: read without locks, call the model, then lock and compare the version, failing with `PROFILE_CHANGED` if it moved → a model answer takes seconds, and holding the profile lock meanwhile would block every other write of the user (a CV upload, an apply).
- A part of an `update_profile` diff that names a wrong evidence label (inactive, or the wrong kind: an ended job "confirmed" as ongoing) is taken out and shown as not applied with its reason, while the rest still previews → the model only sees active labels, so a wrong one is its mistake or an injection and never applies; the user answers every review question in one message and must not repeat the parts that were fine.
- HITL only through MCP prompts and conversation; no elicitation, no sampling → works in every host.
- One review stop per batch, with defaults ("ok") and aggregated gaps and profile questions → feedback must not be annoying.
- Memory in Postgres: semantic (profile, evidence), episodic (decisions, runs), procedural (exclusions confirmed by the user).
- No embeddings in v1 → structured matching is more accurate and explainable here.
- FastMCP 3.x instead of 4.x → stable since Feb 2026 and still patched, more community answers, coding assistants know its API; the server keeps no session state, so a later v4 upgrade is cheap.
- Streamable HTTP only, no stdio, `stateless_http=True` in production (passed to `run()`/`http_app()`); Opik threads use `run_id`/`draft_id`, never the MCP session id → same path everywhere and no dependency on session state.
- psycopg 3 for SQLAlchemy and the LangGraph checkpointer → one driver; checkpointer tables are excluded from Alembic autogenerate and created by `setup()` under the migrations lock.
- `run_jobs` carries `user_id`, kept consistent with its run by a composite FK → every private table has `user_id`: direct ownership checks, indexes and cascades.
- Pasted jobs are private (`owner_user_id`) and stay out of dedupe → a posting a recruiter sent privately is never shown to another user.
- CV enters only through `/upload` with a signed, expiring link generated by `build_profile` → one ingestion path, no arbitrary file reads.
- The upload token travels in the URL fragment (`/upload#t=…`) and the page's script sends it in a header; the PDF is the raw body read in chunks with a cap, not multipart → the fragment never reaches access logs or `Referer`, and Starlette's multipart parser spools parts over 1 MB to a temporary file.
- The CV is read by the LLM inside the `/upload` request, after the upload commits, in its own transaction; `build_profile` then answers from the stored reading and retries only a failed one → a reading takes 16–23 s on the CVs tested (about 200 output tokens/s) and a long CV could pass 50 s, beyond a host's 60 s cut, while a browser waits with no such limit; a provider outage never loses the uploaded CV.
- `build_profile` creates the account on first use (an upsert on `users.external_id`); every other tool still fails with `PROFILE_REQUIRED` without one → setting up a profile is how a new user arrives, so it cannot require one.
- CV stored in Postgres (`cv_files`), never on the container disk → Azure Container Apps filesystems are ephemeral.
- GeoNames lives in a Postgres table (`geo_places`), not in memory → scale-to-zero cold starts never re-parse 620k places.
- The GeoNames snapshot is filtered from the full dump by one rule: towns of 500+ people or seats of government, every neighbourhood (`PPLX`) and administrative areas down to the third level (provinces, partidos, comunas), Latin-script names only; ~21 MB, the one file excluded from the 1 MB commit hook → measured on 2026-12-02: 141 of 797 recorded postings name a neighbourhood or comuna (Las Condes 116, Santiago Centro, Providencia, Núñez, Vicente López…), and `cities500` lacked most of them because GeoNames gives them population 0 (Providencia too, so `cities5000` would lose it); the areas' admin codes nest (Bernal carries Partido de Quilmes' codes), which decides containment without polygons; a lookup takes 2 ms through a GIN index on the folded names, a load 35 s, only when the manifest's hash changes.
- A place a person names is resolved in code (`app/geo/resolve.py`) and confirmed, never guessed: text after a comma narrows homonyms ("San Martín, Mendoza"); entries within 10 km are one place (GeoNames lists Núñez as a point and as an area); the centre of a radius is a town or neighbourhood whenever one matches and never a province; an area with no town of its name counts only when named as one or bigger than every such town; a town and an area are never told apart by population (an area adds up its towns: "only Mendoza" asks city or province); one place with 10× the population of the next of its kind wins; anything else is a question; a name the snapshot lacks falls back to its hint, marked approximate ("Florida, Vicente López"); for "only X" the biggest area of the same place is taken (CABA, Partido de Quilmes, the barrio; Región Metropolitana for Santiago, generous but never the centre comuna alone) → checked on 36 real names against the full snapshot; each rule came from a case that went wrong without it (Belgrano vs Departamento de Belgrano, Almirante Brown, Esteban Echeverría known only as "Partido de…", the province of Buenos Aires centred 280 km from the city).
- Country names the hand-made table lacks come from GeoNames' country rows (246, in the snapshot, names in many languages: "Japan", "Japón", "Japão"), matched only as a whole name and only after the table, never inside a sentence; a name that is also a province or state of another country ("Georgia") names no country; a name that is a country is never a place → "Tokyo, Japan" was not found because "Japan" read as a place hint and GeoNames has villages called Japan in Indonesia, and "Japan only" would have mapped to Indonesia; growing the table instead would bring "Georgia", "Jordan" or "Chad" into the free-text matching of eligibility; one copy of the data, one update path (user decision on 2026-12-02 over a second table).
- Deterministic tables are Python modules (`config/data/`), not YAML → typed, testable, no loader.
- One usage/cost module for per-user quotas, global ceiling, SerpApi monthly cap, eval budget and cost display → one mechanism, five uses.
- Migrations, checkpointer setup and the GeoNames load run at container start under one advisory lock → works locally and with multiple replicas.
- Alembic runs on a synchronous engine (same psycopg 3 driver) while the app is async → startup scripts and test fixtures call it where an event loop may already be running, and `asyncio.run` inside it would fail.
- `read_cv_pages` (PDF → cleaned text → readability check) is the one path to a CV's text, used by the upload and by the profile eval → what the eval measures is exactly what the model reads in production.
- The terminal client prints the upload link itself from `build_profile`'s structured result, and `/prompt NAME` runs a server prompt as the user's message → the link carries a signed token in its fragment that a retyped copy could break; prompts are chosen by the user, like a host's slash command, never by the model.

### MCP interface
- 12 tools, 2 prompts, 4 resources (see `specs/system.md`).
- Domain errors become `ToolError("[CODE] message")` through a decorator applied by `register_mcp_tools`, not through middleware; the `tools/` functions end in `_tool` so the router's function can carry the public name → FastMCP masks every exception inside the tool call (`mask_error_details=True`), before any middleware runs, so a middleware only ever sees the generic message.
- Workflow recipe lives in one Python function used by the MCP prompts, the `get_workflow_instructions` tool and the server `instructions`; the skill calls the tool → single source of truth.
- Project skill `.claude/skills/laburo-match/SKILL.md` is the entry point ("find me jobs") → course lesson: abilities in MCP, procedures in skills, existing binaries via CLI.
- Anything the model must read also exists as a tool, not only as a resource → resources are host-controlled and unevenly supported.

### LLM
- OpenAI only, through `ChatOpenAI` built in `src/llm/factory.py` → fewest dependencies; changing the model is an env var, changing the provider touches one file.
- Responses API → GPT-6 models support function calling with reasoning only there.
- Base model `gpt-6-luna` for every task, with per-task overrides in `LLM_TASKS` and a separate client model setting → Luna is built for extraction/classification at low cost; drafts or the ReAct client may need a larger model if an eval says so.
- `llm.run` never sends `temperature` and uses reasoning effort `low` or `none` (never `minimal`) → `gpt-6-luna` rejects `temperature` and `minimal` with a 400; strict structured output, tool calling with reasoning and prompt caching (99% of a 3.2k-token prefix cached on the 2nd call) all work on the Responses API.
- Judge = base model by default; a larger model (e.g. Sol) is a candidate, adopted only if a judge-agreement experiment on the dev split justifies it → no cost commitment before evidence.
- No LiteLLM as a direct dependency; current Opik already excludes the compromised versions, and a uv constraint keeps them excluded as defense in depth → LiteLLM was compromised twice on PyPI in 2026.
- Eval criteria are binary (pass/fail) rubrics; deterministic criteria reuse the same functions as the draft reviewer → consistent, actionable, no duplicated logic.
- One eval = one module in `evals/suites/` plus a line in `SUITES`; `run_eval.py` keeps only the budget, cache, results file and exit code, and each suite owns its metrics and its gate (`profile_build`: zero personal identifiers in stored evidence) → about twelve evals with different gates are planned, and an `if` per dataset would grow one file every phase.
- Eval labels follow the output schema's own definitions (a job with no employer has `company: ""`), and the metric is judged on what code keeps, not on what the model proposed → the first profile run scored 8/11 because of a label that disagreed with the schema; the fix went in the label, not the prompt.

### Quality and operations
- Evaluation starts in phase 1 (idea validation) and grows every phase; datasets split into dev (tuning) and held-out test (milestones only) → no inflated results from tuning on the test set.
- Spikes have numeric go/no-go thresholds and a plan B, written before running them → results cannot move the goalposts.
- Every test gets a strict `FakeLLM` through an autouse fixture, and `llm.run` retries an invalid answer exactly once → no test can reach a real provider by accident, and a failing model cannot loop and burn money.
- Tests use FakeLLM + respx fixtures; one fixture set shared by tests, evals and demo mode → $0 CI, deterministic results.
- Tests run on a separate `laburo_test` database and abort on any other name → the real profile in the dev database is never touched.
- Fixtures from real postings are scrubbed of contact data (script + test) → no third-party PII in a public repo.
- Observability: Opik projects per environment, trace = tool call, LLM spans only from the LangChain tracer, funnel counters stored in `search_runs` → measurable cost and LLM-vs-deterministic share, no duplicate spans.
- No OpenTelemetry, Grafana, Redis, queues or PgBouncer → no benefit at this scale.
- Development in WSL2 → same environment as Docker and Azure; `make` and bash work for everyone.
