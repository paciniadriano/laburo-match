# Phase 9 — Delivery

## Goal
Phase 8 closed (PR #21 merged, 5d28961): the server is live on Azure with Descope login, per-user limits and CD. Phase 9 delivers the course project: the README from the course template with every placeholder replaced, a fresh-clone test as an evaluator would run it, and the submission `.txt`. Today's README has 43 lines (intro, terminal client, privacy); the material for the rest exists in `specs/system.md`, `docs/evaluation.md`, `docs/azure-deployment.md` and CLAUDE.md. Exit criterion (§21): submitted.

## Decisions taken with the plan (2026-12-21)
1. **Custom features claimed: 16**, each with its files: MCP client app, third-party APIs, resources, workflow patterns (sequential, parallel, conditional), advanced agentic pattern (ReAct client + LangGraph evaluator-optimizer draft loop), 3 long-term memories, HITL generation → validation, Opik, eval layer with custom evaluators (the course's LLM judge is an "e.g."; we use code evaluators, LLM judge dropped by decision), custom data, code quality + CI + Docker, Descope auth, DB + docker-compose, cloud deploy, structured outputs, **CAG** (user decision: only `ask_posting` / `ask_jobs`: each posting whole in context with the source's declared block, quotes verified in code, no retrieval; several postings = one call per posting in parallel, never mixed; the writer and the guidelines are not claimed). Not claimed: RAG, multi-agent, multimodal (the PDF becomes text, no multimodal call).
2. **License MIT** for the code (user decision); the README says GeoNames data is CC BY (attribution) and recorded Get on Board / Google Jobs postings keep their sources' terms.
3. **No demo video, no screenshots** (user decision): a mermaid architecture diagram and badges (CI, Python 3.14, MIT).
4. **Two routes, kept apart in the README** (user decision): **A. On Azure, nothing to install** (the public URL, Descope login, the server's keys; the phase 8 limits bound the cost: $0.50/user/day, $1.50 server, 10 accounts) and **B. Locally** (clone, Docker, your own OpenAI key). Each route says, host by host, how to connect: Claude Code, the terminal client, Cursor, and the Claude apps (Desktop, Cowork, web).
5. **Host configs, checked against current docs (2026-12-21)**:
   - **Claude Code**: local = the committed `.mcp.json` (`"type": "http"`, `http://localhost:8000/mcp`; already correct; the project skill comes with the clone); Azure = `claude mcp add --transport http laburo-match-azure https://<app>/mcp`, then `/mcp` to log in (another name, so it does not clash with the project's local entry).
   - **Cursor**: `mcpServers` → `{"url": …}` (Cursor's real key; the course's sample writes `mcp_servers` with a stdio `command`, but the server is Streamable HTTP only). Local = a committed `.cursor/mcp.json` with `http://localhost:8000/mcp`; Azure = the same block with the https URL (Cursor runs OAuth with dynamic client registration; its desktop callback is `http://localhost:8787/callback`, so Descope's DCR must accept it — untested, checked in C3).
   - **Claude apps (Desktop, Cowork, web, mobile)**: only through Azure: Customize → Connectors → Add custom connector with the https URL (connectors live on the claude.ai account, so Desktop and Cowork get it too; the Free plan allows one custom connector). Claude connects from Anthropic's cloud, so a custom connector can never reach `localhost`; the `npx mcp-remote` bridge (spike 1.3) is left out of the README (user decision, 2026-12-21: the Claude apps are used only with the hosted server; an untested route is a risk and the course asks for none).
   - **Terminal client**: local only (`make client`): it shows the server used programmatically with its own ReAct loop, which is what the course feature asks; against Azure it would still need the evaluator's OpenAI key (the loop runs on their machine) plus OAuth in the client, so it saves no one anything (user decision).
6. **`.env` stays outside the project folder** (`ENV_FILE_PATH`), as the course's "no keys in the project folder" asks; the README says so where the template says `cp .env.example .env`. `.env.sample` keeps its name (course wording).

## Tasks

### 9.0 Start
- [x] Branch `phase-9-delivery` from `main`; this spec.

### A. Small files
- [x] A1 `LICENSE` (MIT, Adriano Pacini, 2026); one CLAUDE.md decision line (MIT for code; data keeps its own terms).
- [x] A2 `.cursor/mcp.json` (HTTP url, same as `.mcp.json`).
- [x] A3 `specs/system.md` §3: custom features list updated to the 16 claimed (drops "LLM judge", adds CAG); README row ticked. §4 hosts table updated with both routes per host.
- [x] A4 ~~Terminal client against Azure~~ dropped (user decision, 2026-12-21): the client is for local use; see decision 5.

### B. README from the template (every placeholder replaced; sections in the template's order)
- [x] B1 Title, badges, Project Overview (2–4 sentences: eligibility from where you live, fit with cited evidence, applications without inventing), then **"Two ways to try it"** right after the overview: a short table (route × what you need: A Azure = a Claude/Cursor/Claude Code account and a login, no keys; B Local = Docker, uv, an OpenAI key) and, per route, one subsection per host with its exact config or command (decision 5). The template's "Connecting from an MCP Client" section holds the Cursor JSON blocks (local and Azure) and points back here.
- [x] B2 Architecture & System Design: mermaid diagram (host → FastMCP routers → tools → app; sources, llm, geo, drafting/LangGraph; Postgres, Opik) and 250–500+ words: three layers, workflows where code controls the path and the LLM does bounded steps, search → screen_batch rounds (60 s host timeout), extraction once per job shared by users, eligibility computed in code, linking + code levels, drafts with checks and lease, statelessness, scale-to-zero. Link to `specs/system.md` for detail.
- [x] B3 Project Structure: the real layout (from CLAUDE.md's tree), mapping the course's reference (`src/utils/` → `src/core/`; `src/prompts/` holds host-facing texts, LLM prompts in `src/llm/prompts/`). Dataset Sources: GeoNames snapshot (CC BY, `make update-geonames`), recorded fixtures (scrubbed), sample CV, eval datasets.
- [x] B4 Features: the 3 mandatory ones (FastMCP server `src/server.py`; 13 tools listed with one line each; prompts `review_jobs` / `setup_profile` and their feedback steps) and the 16 custom ones, each with the course's description and our implementation + files. CAG paragraph as decided.
  - **HITL "AI Generation → Validation"** opens with `update_profile` in two steps, the course's own example ("previewing changes before applying them"): the LLM generates the diff, stored as a preview in `profile_changes` bound to the `profile_version` it was computed from; it is applied only with its `change_id` after the user confirms; a stale preview is rejected (`PROFILE_CHANGED`), a new one supersedes the previous, and invalid parts are shown as "not applied" with their reason. Said explicitly: **the wait is enforced in server code, not in the prompt** — that is the difference with the basic feedback step. Written from the real preview format, read in the code first (`src/tools/update_profile.py`, `src/app/profile/preview.py`, `changes.py`, `apply.py`, `diff.py`; errors in `src/core/errors.py`), never paraphrased from the spec. Then the other cases:
    - the inbox selection ("Which ones do you save? I archive the rest…"), the course's "suggesting multiple options and waiting for user selection";
    - CV reading → proposal → confirmation in setup (`build_profile` → questions → `update_profile` preview → apply);
    - the letter: only for saved or applied jobs (`APPROVAL_REQUIRED` otherwise; approval is data, a saved decision, not a flag the host could fake), iterated with `feedback`, never sent by the system, and the version the user edited comes back through `sent_letter`;
    - `delete_my_data` with the code the user types (HMAC of the user and a 10-minute window, nothing stored).
- [x] B5 Setup: prerequisites (WSL2/Linux or macOS, uv, Docker, make, Python 3.14 via uv), clone, `make setup`, env file outside the repo (`cp .env.sample ~/.config/laburo-match/.env`, `export ENV_FILE_PATH=…`), Environment Variables table: required (`OPENAI_API_KEY`, `UPLOAD_SIGNING_SECRET`, DB URLs as in the sample), optional (`SERPAPI_API_KEY` only with `LIVE_SOURCES=google_jobs`; `OPIK_*`; `DESCOPE_CONFIG_URL` production only), each with where to get it; `LIVE_SOURCES` empty = recorded fixtures, so an evaluator needs only an OpenAI key; operational limits pointed to `.env.sample`.
- [x] B6 Running: `make up` (Docker) or `make db && make migrate && make dev` (`uv run python -m src.main`); connecting: the Cursor JSON blocks and a pointer to "Two ways to try it" (the terminal client's existing keyboard section kept there); example queries copy-pasteable (the capability phrases); other commands (`make eval`, `make figures`, `make record-fixtures`…); authentication (Descope in production, none locally).
- [x] B7 Testing (`make test` $0, no keys, `laburo_test`; `make test-fast`; `make lint`; evals summary table linking `docs/evaluation.md`), Troubleshooting (ENV_FILE_PATH not set, port 8000/5432 taken, first start slow while GeoNames loads, WSL ↔ Windows localhost, Claude Desktop Store config path, a CV attached to the chat never reaches the server), Limitations (eligibility is an estimate; LATAM-centred sources; postings are pasted, no page reading; host timeouts), Privacy (kept), Contributing (removed or one line), License + attributions (GeoNames, Get on Board).

### C. Fresh-clone test as an evaluator
- [x] C1 Stop the dev stack (`make down` in the repo), clone the pushed branch into `~/laburo-prueba/`, use a separate env file from `.env.sample` (`ENV_FILE_PATH` set only in that shell), follow the README literally: `make setup`, `make up`, `/health`, `make test`, `make lint`. Findings fixed in the README or code.
- [x] C2 **Route B, every host** on the fresh stack with the sample CV and fixtures (OpenAI key, a few cents; ask the user first): terminal client (`make client`), Claude Code (`.mcp.json`), Cursor (`.cursor/mcp.json`, never tried before). Per host: connects, lists the tools, one call (`build_profile`) answers.
- [x] C3 **Route A, every host** read from the README as a newcomer: Claude app custom connector (user, in Desktop/Cowork), Claude Code (`claude mcp add --transport http`, `/mcp` login), Cursor (https block, OAuth through Descope: the open risk). Per host: login works and one call answers. A host that cannot log in is written in the README as not supported on that route, with the reason.

### D. Close
- [x] D1 PR with CI green, merged (CD deploys); repo is public (`gh repo view`).
- [x] D2 Submission file `laburo-match-submission.txt` outside the repo, in the course's format (the repository line, the five mandatory requirements, the 16 custom features as named in the README); the user attaches it in the course after the merge.
- [x] D3 Current phase → "Delivered" in CLAUDE.md; Stopped at line.

### Results
- 2026-12-21 Cursor (never tried before), on Windows with the project opened through WSL: local through `.cursor/mcp.json` (13 tools, `build_profile` answered) and Azure through the global `mcp.json` block (Descope login through the browser and back, 13 tools, `build_profile` answered): both work as the README says. Cursor also ran the project skill: it loads `.claude/skills/` for compatibility (Cursor's skills docs), so the skill must not assume Claude Code's tool names.
- 2026-12-21 the project skill reviewed: it named the tool by the local server's name (`mcp__laburo-match__…`), which does not exist under the hosted entry `laburo-match-azure`; its description lacked `ask_jobs`, "which roles suit me" and deleting data; its "not available" line assumed the local route. Fixed.

- 2026-12-21 C1 on a fresh clone of the pushed branch (`~/laburo-prueba/laburo-match`, its own env file from `.env.sample` with a generated signing secret, `COMPOSE_PROJECT_NAME=laburo-prueba` so the test never touches the dev volume: compose names it after the folder): `make setup` ok; `make up` healthy in 52 s with the GeoNames load, `/health` `{"status":"ok"}`; `make test` 1907 passed in 130 s; `make lint` clean (ruff, format, pyright 0 errors). Claude Code through the clone's `.mcp.json`: a new local user, `build_profile` returned the upload link.

- 2026-12-21 C2 on the fresh clone with a real OpenAI key in the test env file: the terminal client ran the whole setup with the fictional sample CV and a search; Claude Code and Cursor connect locally as the README says. Found: the client printed the upload link and its model wrote it again under it (`for_model` reduced cards and drafts but not `build_profile`'s link); fixed in 2dd87cb, the model gets the result without `upload_url`.

- 2026-12-21 C3, Claude Desktop with the existing custom connector (user): connectors are created under Plugins → Add → Add custom connector and used in a chat from + → Plugins → Connectors, where the two prompts also appear; the connector showed a warning until it was reconnected (expired login), now a troubleshooting entry. Cursor on Azure passed earlier. README updated to the real menus.

- 2026-12-21 C3, Claude Code on Azure (user): `claude mcp add --transport http` from a folder outside the clone, `/mcp` → Authenticate, Descope login, `build_profile` answered. Inside the clone the project's local entry loads too, so the README says where to run it and that the entry is saved per folder.

- 2026-12-23 pre-delivery review: gitleaks over every branch's history and the deployed server probed without a token (401 on `/mcp`, forged upload link refused, http redirected to https): nothing to fix; the author's employer and years left CLAUDE.md, comments, test examples and specs (the sample CV's employer instead); CLAUDE.md's command table matches the Makefile; `scripts/join_told_skills.py` kept (its tests are the unit tests of `absorb`, which `update_profile` uses).

## Definition of done
- README has no `[` placeholders from the template (`grep -n '\[Your\|\[your\|\[Provide\|\[API_KEY' README.md` empty) and every required section.
- Fresh clone: `make setup`, `make up`, `make test`, `make lint` green with output; one flow from a host.
- CI green on the merged PR; submission `.txt` ready.

## Verification
- `make test` and `make lint` on the branch; mermaid renders on GitHub (PR preview); every file path cited in the README exists (a one-off check script in the scratchpad that greps backticked paths and tests `ls`).
- Fresh-clone outputs pasted in the session (C1–C2).

Stopped at: phase 9 done; PR #22 merged (CD deploys). Left for the user: attach the submission file in the course.
