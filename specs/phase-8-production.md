# Phase 8 — Production

## Goal
Phase 7 closed (PR #7 merged, 2fbc353): the system is measured, with an evaluation report. Phase 8 makes it **usable by other people over the internet**: a live URL on Azure with login, each user's data isolated and deletable, and cost bounded per user and per day. Before that, the guidance block agreed after the phase 7 session: a new user learns what the system can do from the system itself, without reading a README. Exit criterion (§21): live demo URL with auth.

What exists: the startup advisory lock (`src/db/startup.py`: migrations, checkpointer, GeoNames load); the Host/Origin guard with the public host of `PUBLIC_BASE_URL` and `stateless_http` in production (`http_options()` in `src/server.py`); an atomic capped counter (`reserve()` in `src/core/usage.py`, table `usage_counters`); the price of every model call (`src/llm/runner.py`, sent only to its span today); FastMCP 3.4.11's `DescopeProvider` (resource server with Dynamic Client Registration); a non-root Dockerfile with base images pinned by digest; CI with lint, the dependency audit (four orjson advisories ignored by ID), tests and gitleaks. Spike 1.8: Azure Container Apps over HTTPS works, cold start 23–26 s, a new session id on every call in stateless mode. Missing: auth, per-user limits and the global ceiling (`DAILY_COST_CEILING_USD` is a setting nobody reads), `delete_my_data`, privacy text, Azure infrastructure, CD and measurements on Azure.

## Decisions taken with the plan (approved 2026-12-15)
1. **Guidance first, then production** (agreed 2026-12-15 after the phase 7 session): capabilities once per conversation as example phrases, one line with the natural next step when a step ends, otherwise nothing. Not doing: an in-chat tutorial, a returning-user status summary, server memory of what was explained.
2. **Postgres on Azure Database for PostgreSQL Flexible Server** (user decision): same cloud as the app, TLS and firewall, the major validated in spike 1.2. Neon stays plan B only if the account's free tier does not cover it.
3. **Open sign-up with limits** (user decision): anyone with the URL can sign in through Descope (course evaluators and friends need no invitation); cost is bounded by per-user daily limits and a global daily cost ceiling, both enforced in server code.
4. **Every operational limit is a setting** (user decision): limits on external APIs, requests and model calls are env variables with today's values as defaults. Domain rules stay constants (fit bands, geographic thresholds, letter rules, CV quality thresholds), and so do the tasks' `max_output_tokens` in `LLM_TASKS`: they are part of the version hash, so moving them to the env would make the cache depend on the machine.
5. **Per-user limits are keyed by the user's HMAC hash**, not by `user_id`: the hash is not personal data, so `delete_my_data` does not remove it and deleting one's data does not reset the day's quota.
6. **Infrastructure as documented `az` commands**, run once by hand (`docs/azure-deployment.md`); no Bicep or Terraform: one app, one database, one person deploying.
7. **CD with OIDC**: GitHub Actions gets a short-lived Azure token through a federated credential bound to `main`; no long-lived secret in GitHub. The image is a public GHCR package, like the repository.
8. **No SBOM or image scanning** (user decision): dropped from the phase.
9. **The usability check is the user's own run** with a new Descope account, reading no README (user decision): no friend is asked to test.

## Thresholds, written before measuring (C5)
- **Call budget**: `SCREEN_ROUND_SECONDS` goes above 25 only if a call started on a scaled-to-zero app (cold start included) finishes without a host cut in both Claude Desktop and Claude Code at the new value, three times each; tried at 40, then 30.
- **Concurrency**: `LLM_CONCURRENCY` stays 45 if a first screening round on Azure judges at least 80 % of the jobs the same round judges locally (~30) and the container's CPU stays under 90 %; otherwise it is lowered until both hold.
- **Replicas**: scale to zero by default; `min-replicas 1` only during demo or evaluation windows (the Container Apps free grant does not cover one replica all month).

## Tasks (each ends with its test passing and a small commit)

### 8.0 Start
- [x] Branch `phase-8-production` from `main` after PR #7; this spec.

### A. Guidance without a README
- [x] A1 Example phrases of what the system can do, once per conversation, in the recipe and the server instructions; also on "what can I do?" and at first contact. Five lines: "find me jobs"; "tell me about the 3: what I meet and what I'm missing" or "how much do they pay in the 2?"; "write the letter for the 4"; "don't show me jobs that ask for Java", "exclude company X" or "nothing that mentions crypto"; or paste the text of any posting.
- [x] A2 The recipe stops repeating the verb menu on every `list_jobs` page.
- [x] A3 One next-step line when a step ends, phrased as something the user can say: setup ends ("now you can say 'find me jobs'"); screening totals, once ("want to see what I left out and why?"); screening questions (half a line on why answering helps: better fit and letters); no new jobs ("new postings appear every day: try again in a few days"); saved ("want me to write the letter for this one?"); after a draft ("when you send it, tell me 'I sent it', or paste it if you changed it").
- [x] A4 Empty results name the top discard reason and the lever with concrete values and an exact phrase, never "raise" or "lower" (too old: "published more than 60 days ago, many are closed; to see them anyway say 'also show postings up to 90 days old'").
- [x] A5 A discard with a reason offers the matching filter: company, level (both exist), technology (avoided stack), topic or word (keyword).
- [x] A6 `sent_letter` marks the job `applied` in code (reverses the 2026-12-14 decision; CLAUDE.md in the same commit): the client model ignored the hint, and only applied jobs' letters teach the next ones.
- [x] A7 Profile: `build_profile` returns projects and the "about me"; `top_skills` ordered by how many open jobs ask for them (the CV review's count), not alphabetically; a told skill merges into an existing skill of the same name; the user's current duplicates are merged (Python ×4, Angular ×2, C# ×2, "ASP .NET"/"ASP.NET").
- [x] A8 Every user-visible text says concrete values, never field names: `PREFILTER_REASON_TEXT` ("published more than 60 days ago", "asks for Java, which you said you don't want"…) and every error message (what to do next).
- [x] A9 Terminal client never waits in silence: the welcome line gives an example ("find me jobs"); "connecting…" at start (a sleeping Azure app adds ~25 s); "thinking…" while its model decides; one line per tool saying what it does ("→ checking jobs, up to 25 s…") before the call.
- [x] A10 Progress in other hosts: first a 10-minute local check, `ctx.report_progress` in `screen_batch` alone, seen from Claude Code and Claude Desktop; only if at least one shows the message, add it to `draft_application`, `search_jobs`, `analyze_posting`, `build_profile` (a CV read again) and `list_jobs` (a refresh), and note in C4 which hosts show it. None shows it → dropped, and the decision says why. Result (2026-12-15): Claude Code shows the message and a percentage; done for screen_batch (count), draft_application (steps), search_jobs and analyze_posting (one message, no total); build_profile and list_jobs left out (rarely slow).
- [x] A11 A call never exceeds its time because of a source, nor holds a DB connection while a source answers: `screen_batch` stops refreshing sources (added when it showed a shortlist; since 2026-12-04 it shows no job, and `list_jobs` confirms before showing); Get on Board gets Google Jobs' rule (no page starts after a time limit, a 429 wait only if it fits; a setting), so a category cut short stays unconfirmed and is left out with the existing warning; `fetch_all` releases the session before asking the sources. Tests: a slow fake Get on Board keeps the call within its limit; no connection is held while a source answers. Found on 2026-12-15 reading the waits: on Azure the IP's 20 requests per 5 s is shared by every user, so 429s grow, and a cold start (~25 s) plus a refresh passes a host's 60 s.

### B. Multi-user
- [x] B1 **Descope auth, fail-closed**: with `APP_ENV=production`, `create_mcp_server` mounts `DescopeProvider(base_url=PUBLIC_BASE_URL, config_url=DESCOPE_CONFIG_URL)`, and startup fails without that configuration. `get_current_user_id()` reads the token's `sub` (`users.external_id`; `build_profile`'s upsert already creates the account). `/health` and `/upload` stay outside OAuth (`/upload` has its signed token). Tests: production without auth config does not start; a token of user A never reaches user B's data.
- [x] B2 **Per-user daily limits** (production, user decision on 2026-12-15 replacing the counts per tool): model spending $0.50 per user per UTC day (`USER_DAILY_COST_USD`), 10 searches (`USER_DAILY_SEARCHES`, SerpApi credits), 3 new CVs (`USER_DAILY_CV_UPLOADS`, storage), 10 accounts (`MAX_USERS`, `SERVER_FULL`); `USAGE_LIMIT` says it resumes at 00:00 UTC; listing and saving never stop. `core/spending.py`, `tests/integration/test_usage_limits.py`.
- [x] B3 **Global daily cost ceiling**: every model answer adds its cost to the user's counter and the server's (`cost:all`); `DAILY_COST_CEILING_USD` $1.50 → `SERVICE_PAUSED`. A call already running may pass it a little: accepted. Provider-side monthly limit on the production key: $20 with an alert at $10 (C0).
- [x] B4 **`delete_my_data(confirmation_code)`**, two calls (user decision on 2026-12-15 over a fixed phrase, which a posting could carry): the first deletes nothing and returns counts and a 6-character code (HMAC of user and 10-minute window); the second, with the code the user typed, deletes the draft threads, then the `users` row and its cascade (profile, evidence, CVs, runs, decisions, drafts, pasted postings). Shared jobs and usage counters stay. `tests/integration/test_delete_my_data.py`: nothing of the user left, the other user and the shared jobs intact, a wrong or expired code deletes nothing.
- [ ] B5 **Operational limits as settings**, today's values as defaults, in `system.md` §6 and `.env.sample`: the per-user limits and the ceiling (B2, B3); LLM request timeout (45 s) and retries (2); HTTP read and connect timeouts (10 / 5 s); Google Jobs pages per role (3), refresh days (6), timeout (20 s), `MAX_SEARCHED_ROLES` (5); Get on Board pages per category (5) and 429 backoff (5 / 30 s); `EXTRACTION_EXPECTED_SECONDS` (15), `DRAFT_CALL_SECONDS` (25), `MAX_DRAFT_ITERATIONS` (2); input sizes: CV (5 MB, 10 pages, 10 s parse), posting text (30,000), question (500), feedback (1,000), sent letter (8,000). A contract test checks every setting is in `.env.sample`.
- [x] B4b **`users.email`** (user decision on 2026-12-15): the email the user logged in with, from the token's `email` claim, written by `build_profile`'s upsert (a new one replaces the old, a missing one erases nothing), NULL locally; never logged or traced; deleted with the account. `tests/integration/test_auth.py`.
- [ ] B6 **Privacy** section in the README: the system assists and the user decides, it never applies on its own; eligibility is an estimate, not legal advice; CV text is sent to OpenAI; Descope and our `users` table keep the login email; how to delete one's data. The full README is phase 9.

### C. Azure
- [x] Azure budget alert: USD 20 per month (done by the user).
- [ ] C0 Prerequisites: the account's Flexible Server free tier confirmed; a production OpenAI key with its own spend limit ($20 a month, alert at $10); **orjson**: if a fixed release exists, `uv lock --upgrade-package orjson` and remove the four `--ignore-vuln` flags; if not, decided with the user before deploying.
- [ ] C1 Infrastructure (`docs/azure-deployment.md`, `az` commands): resource group; Flexible Server B1ms (same major as local, TLS required, firewall); Container Apps environment and app (HTTPS ingress, scale to zero, Container Apps secrets, health probes with room for the first GeoNames load); production Opik project.
- [ ] C2 Descope: project and MCP Server with Dynamic Client Registration, open sign-up; `DESCOPE_CONFIG_URL`; check that the access token carries `email` (add it to the token template if not), or `users.email` stays NULL.
- [ ] C3 **CD** (`.github/workflows/cd.yml`): on push to `main` after CI: build, push to GHCR (tag = commit SHA), deploy with `azure/container-apps-deploy-action` through OIDC, `/health` smoke test; Actions pinned by SHA.
- [ ] C4 Hosts: Claude Code (`--transport http`, OAuth) and Claude Desktop (custom connector with the Azure URL). The user runs the whole flow with a new Descope account and no README (setup, CV through `/upload`, search, save, letter); the session is read in Opik for stuck turns. Also note whether each host shows the progress lines (Claude Code did locally on 2026-12-15; Claude Desktop not yet) and that they still arrive with `stateless_http` on Azure.
- [ ] C5 Measurements on Azure against the thresholds above: cold start with the real image (and the first start with the GeoNames load); call budget 25 / 30 / 40 s from a cold app; `LLM_CONCURRENCY` on the container's CPU; replicas.

### D. Carried from phase 7
- [ ] D1 **Letter experiment with sent letters**, once the user has 3 letters they corrected and sent: Luna with the 3 letters as examples vs Sol with them, plus Sol with 3 examples vs 2 (`MAX_STYLE_EXAMPLES`); the user reads blind; the rule is written before the run (Luna replaces Sol only on a tie). About USD 1.
- [ ] D2 Read `cached_tokens` of `draft_write` (Sol) in Opik on a real letter.

### E. Close
- [ ] E1 Specs updated with each contract change in the same commit (auth, `delete_my_data`, `USAGE_LIMIT`/`SERVICE_PAUSED`, §6 settings); new decisions in CLAUDE.md; PR with CI green; Current phase → 9.

## Risks reviewed
- Open sign-up: cost is bounded by the daily limits times the users and by the global ceiling; SerpApi has its own quota guard (skipped below 50 searches left).
- Get on Board: 20 requests per 5 s per IP, now shared by every user of the server; the query index already reads each category at most once a day.
- First start on Azure: the GeoNames load (~35 s) delays the first health probe; probes get the margin.
- Azure's ~50 connections: `DB_POOL_SIZE` 10 × replicas, at most 3 replicas.

## Definition of done
- `make test` and `make lint` green, with output.
- `curl https://<app>/health` returns 200; a call without a token returns 401.
- The user's whole flow from Claude Desktop with a new Descope account, read in Opik.
- C5 figures written in this spec.
