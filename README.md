# Laburo Match (MCP Server)

![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)
[![CI](https://github.com/paciniadriano/laburo-match/actions/workflows/ci.yml/badge.svg)](https://github.com/paciniadriano/laburo-match/actions/workflows/ci.yml)
![FastMCP 3.x](https://img.shields.io/badge/FastMCP-3.x-purple.svg)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

> *"Laburo" is Argentine slang for "job".*

## Project Overview

Laburo Match is an MCP server for people looking for a job from wherever they live. It finds remote, hybrid and on-site jobs, tells you which ones you can actually apply to from your country, measures how well you fit each one with evidence quoted from your own CV (a PDF), and helps you prepare the application without inventing anything about you. Eligibility is computed in code from verified quotes of the posting, so a model's guess can never discard a good job; fit is shown as High/Medium/Low with every requirement traced to the line of your CV that supports it.

It is a **multi-user** system: each user logs in, and their profile, verdicts, decisions and letters are theirs alone, while the job postings, and the model's reading of each one, are shared, so the server can serve many job seekers at a bounded cost. It can be used from any MCP host (Claude, Claude Code, Cursor, or the terminal client in this repo) by chatting: *"find me jobs"*, *"tell me about number 3: what I meet and what I'm missing"*, *"write the letter for number 4"*. (The numbers in these examples refer to positions in the job list.)

Today it reads two job sources and is aimed at tech jobs, my own field. Both are starting points: a new source plugs in as one adapter file, and nothing in the profile, eligibility, fit or letters depends on the kind of work.

## Two ways to try it

| | A. On Azure (nothing to install) | B. Locally (your machine) |
|---|---|---|
| What you need | A Claude, Claude Code or Cursor account; you log in with your email | Docker, uv, make and your own OpenAI API key |
| Server | `https://laburo-match.jollyflower-a9dc6d86.brazilsouth.azurecontainerapps.io/mcp` | `http://localhost:8000/mcp` |
| Job sources | Live: Get on Board and Google Jobs | Recorded postings (fixtures), unless you set `LIVE_SOURCES` |
| Login | Descope (sign-up is open) | None |
| Cost to you | None: the server pays, within daily limits | Your OpenAI usage (a full search and a letter cost cents) |

### A. On Azure

The server scales to zero when idle: the first call after a quiet period takes about 30 seconds while it wakes up. Each user can spend up to $0.50 of model usage per day and the whole server $1.50; it accepts up to 10 accounts. If you hit a limit, the tools say so and when it resets (00:00 UTC).

**Claude apps (Desktop, Cowork, web, mobile).**

*Option 1: with one link (the easiest).*

Open **[this link](https://claude.ai/customize/connectors?modal=add-custom-connector&connectorName=Laburo%20Match&connectorUrl=https%3A%2F%2Flaburo-match.jollyflower-a9dc6d86.brazilsouth.azurecontainerapps.io%2Fmcp)** while logged in to claude.ai. It opens the *Add custom connector* dialog with the name and the URL already filled in: add it, then **Connect** and sign up or log in with your email in the Descope window.

*Option 2: by hand.*

1. In Claude Desktop open **Plugins** in the sidebar → **Add** → **Add custom connector** (on claude.ai the same dialog is under **Customize → Connectors → Add custom connector**; menu names move between versions).
2. Name it `Laburo Match`, paste the server URL (`https://laburo-match.jollyflower-a9dc6d86.brazilsouth.azurecontainerapps.io/mcp`), then **Connect** and sign up or log in with your email in the Descope window.

*Then, in a chat,* say *"set up my profile"* or *"find me jobs"*. The server's two MCP prompts are listed in the **+ → Plugins** menu as *Set up my profile* and *Find and review jobs*. If Laburo Match is not being called, check that it is turned on: **+ → Plugins → Connectors → Laburo Match**.

The connector lives on your claude.ai account, so Claude Desktop, Cowork and the web app all get it. On the Free plan Claude allows one custom connector.

**Claude Code.**
```bash
claude mcp add --transport http laburo-match-azure https://laburo-match.jollyflower-a9dc6d86.brazilsouth.azurecontainerapps.io/mcp
```
Run it from a folder outside any clone of this repo (inside one, the project's local server loads too), since the entry is saved for the folder you add it from (`--scope user` adds it everywhere). Then type `/mcp` inside Claude Code, pick `laburo-match-azure` and **Authenticate**: a browser opens on the Descope login.

**Cursor.** Add this to `~/.cursor/mcp.json` (or add it under **Settings → Tools & MCP**); Cursor opens the Descope login the first time it connects:
```json
{
  "mcpServers": {
    "laburo-match-azure": {
      "url": "https://laburo-match.jollyflower-a9dc6d86.brazilsouth.azurecontainerapps.io/mcp"
    }
  }
}
```

**Terminal client.** Not on this route: the client in `client/` is a local tool whose model runs on your machine with your own key. Use it with route B.

### B. Locally

Follow [Setup Instructions](#setup-instructions) and [Running the Server](#running-the-server), then connect any of these to `http://localhost:8000/mcp` (no login):

- **Claude Code:** open Claude Code inside the cloned folder. The committed [`.mcp.json`](.mcp.json) declares the server, and the project skill (`.claude/skills/laburo-match/`) starts the workflow when you ask for jobs. Approve the project server when Claude Code asks.
- **Cursor:** open the cloned folder. The committed [`.cursor/mcp.json`](.cursor/mcp.json) declares the server (enable it under **Settings → Tools & MCP** if Cursor asks), and Cursor also loads the project skill from `.claude/skills/`. See [Connecting from an MCP Client](#connecting-from-an-mcp-client).
- **Terminal client:** `make client` ([details](#terminal-client)).
- **Claude apps (Desktop, Cowork, web):** use [route A](#a-on-azure). A custom connector is reached from Anthropic's cloud and never sees your `localhost`.

On Windows with the server in WSL2 or Docker, Windows apps reach it through `localhost` as well.

## Architecture & System Design

```mermaid
flowchart TB
    subgraph Hosts
        CD[Claude apps]
        CC[Claude Code + skill]
        CU[Cursor + skill]
        TC[Terminal client<br/>ReAct loop]
    end
    Hosts -- "MCP over Streamable HTTP<br/>(Descope OAuth on Azure)" --> R

    subgraph Server["FastMCP 3.x server"]
        R["routers/<br/>13 tools · 2 prompts · 3 resources · /upload"]
        T["tools/<br/>one file per tool"]
        A["app/<br/>profile · search · screening · eligibility<br/>matching · jobs · drafting · decisions · geo"]
        L["llm/<br/>llm.run(task) · LLM_TASKS registry"]
        G["drafting graph<br/>LangGraph functional API"]
        R --> T --> A
        A --> L
        A --> G --> L
    end
    subgraph APIs
      S1[Get on Board API]
      S2[Google Jobs via SerpApi]
    end
    A --> APIs
    L --> O[OpenAI Responses API]
    A --> DB[(PostgreSQL<br/>profiles · jobs · runs · decisions<br/>drafts · checkpoints · GeoNames)]
    L -. traces .-> OP[Opik]
```

**Shape: an agent on the outside, workflows on the inside.** The host (Claude, Cursor, or the terminal client's ReAct loop) is the agent: it talks to the person, decides which tool to call and stops where the workflow says to wait for them. Inside the server, every tool is a workflow whose path is decided by code, and the model only does bounded steps with structured output: read a posting into facts, split a requirement into parts, link a part to the user's evidence, write a letter's sentences. This keeps cost predictable, makes each step testable with a fake model, and lets every step be evaluated on its own.

**Three layers.** `routers/` holds only the MCP contract: names, parameter types and the docstrings the host model reads. `tools/` holds one file per tool, written as the ordered steps of that tool (validate → call named functions → shape the result). `app/` holds the business logic by domain, each with its own SQL. All model calls go through one function, `llm.run(task_name, …)`, driven by a registry of tasks (`src/llm/tasks.py`) with their prompt, output schema, model and reasoning effort; a task's cache version is a hash of all of them, so changing a prompt invalidates exactly its cached answers.

**The main flow.** `build_profile` returns a signed upload link; the CV (PDF only) is parsed in a subprocess, checked for readability, and read by the model into evidence items (jobs, studies, projects, skills, languages), each kept only if its quote is found in the CV. `update_profile` turns the user's answers into a preview they confirm. `search_jobs` asks the sources for each target role and applies the cheap filters in code (country and modality the source declares, exclusions, seniority floor, max age). `screen_batch` then judges the jobs in rounds of about 25 seconds, because hosts cut a tool call at about 60 seconds: each job's facts are extracted once and shared by every user, eligibility is computed in code from the user's country, citizenships, authorizations and office areas, and fit comes from linking each requirement's parts to the evidence, with levels and bands computed in code. `list_jobs` shows pages of cards; `explain_match`, `ask_posting` and `ask_jobs` answer questions; `draft_application` writes a letter for a job the user saved, checked sentence by sentence against the evidence.

**State and scale.** The server keeps nothing in memory between requests: runs, claims, previews, drafts and leases live in Postgres, so any replica can answer any call and Azure can scale to zero. Concurrent `screen_batch` calls claim jobs with `SELECT … FOR UPDATE SKIP LOCKED`; profile writes use optimistic versions; no database connection is held while the model or a job source answers, so 45 model calls in flight share a pool of 10 connections. Drafts run under a database lease and a LangGraph Postgres checkpointer, so a call cut by the host resumes from the last finished step instead of paying again.

**Built for many users.** Every private table carries the `user_id`, which comes only from the login token (`"local"` on a local server without login), never from a tool argument, so a host cannot ask for someone else's data, and tests check the isolation with two users. Jobs from the sources are public and shared: a posting is read by the model once and its facts serve every user, while eligibility and fit, which depend on the person, are computed per user in code. A posting someone pastes is private to them. Cost is bounded per user and for the whole server (a daily model budget per user, a ceiling for the server, counts on searches, CV uploads and accounts), and each user can delete everything the server keeps about them.

**Job sources: two today, more by design.** Jobs come from Get on Board's public API and from Google Jobs through SerpApi. Sources are generic: adding one is one adapter file in [`src/sources/`](src/sources/) that declares its `SPEC`, one line in [`registry.py`](src/sources/registry.py) and its recorded fixtures, with no change in search, screening, listing or the database. The condition is that a source be trustworthy and legal to read: a public API or a licensed provider whose terms allow this use, respecting its rate limits and attribution rules. Sites whose terms forbid automated reading are never scraped; [`src/config/data/known_sites.py`](src/config/data/known_sites.py) is the single list of them (LinkedIn, Indeed, Bumeran, ZonaJobs, Computrabajo), and postings from anywhere else are pasted by the user.

**External dependencies.** OpenAI (every model call), Get on Board's public API (free) and Google Jobs through SerpApi (paid, with a quota guard read from the provider), Descope for login in production, Opik for traces, and a pinned GeoNames snapshot in Postgres for resolving places and distances. The full specification, with every decision and its reason, is in [`specs/system.md`](specs/system.md) and [`CLAUDE.md`](CLAUDE.md).

## Project Structure

The course's reference structure maps onto this project as follows:

| Course reference | Here | Notes |
|---|---|---|
| `src/server.py` | [`src/server.py`](src/server.py) | `create_mcp_server()`: FastMCP app, lifespan (DB pools, HTTP client), auth, middleware; [`src/main.py`](src/main.py) runs it over HTTP |
| `src/routers/` | [`src/routers/`](src/routers/) | `tools.py`, `resources.py`, `prompts.py`, plus `ui.py` (`/upload`), `health.py`, `progress.py`, `context.py`, `error_mapping.py` |
| `src/tools/`, `resources/`, `prompts/` | [`src/tools/`](src/tools/), [`src/resources/`](src/resources/), [`src/prompts/`](src/prompts/) | One file per tool and resource. `src/prompts/` holds host-facing texts (the workflow recipe); the model's task prompts live in [`src/llm/prompts/`](src/llm/prompts/) |
| `src/app/` | [`src/app/`](src/app/) | Business logic by domain, each with its own SQL |
| `src/utils/` | [`src/core/`](src/core/) | Helpers shared by several domains: errors, clock, text matching, observability, usage limits, security |
| `src/config/settings.py` | [`src/config/settings.py`](src/config/settings.py) | pydantic-settings; `constants.py` and `data/` hold the deterministic tables |

### Full layout

```
src/
  server.py, main.py     # FastMCP app and process entry point
  routers/               # MCP contract only (tools, resources, prompts, /upload, /health)
  tools/                 # one file per tool, written as its ordered steps
  resources/             # profile://me, pipeline://me, jobs://{job_id}
  prompts/               # workflow recipe (MCP prompts, server instructions), letter guidelines
  app/
    profile/             # CV parsing and reading, evidence, previews, CV review
    search/              # search plan, source fetching, query index, prefilters
    screening/           # rounds, claims, cards, listing, staleness
    jobs/                # job store, extraction, freshness, Q&A over postings, pasted jobs
    eligibility/         # verdict rules, requirements, places, office reach
    matching/            # requirement split, linking, levels, bands, common gaps
    drafting/            # LangGraph draft workflow, checks, safety net, lease, checklist
    decisions/ account/ geo/
  sources/               # getonbrd.py, google_jobs.py (one adapter each) + registry
  llm/                   # llm.run, task registry, OpenAI backend, versioning, prompts/
  models/                # Pydantic contracts: tool results, LLM outputs, profile blocks
  db/                    # engine, sessions, tables, startup (migrations + GeoNames under one lock)
  config/                # settings, constants, data/ tables (countries, locations, levels…)
  core/                  # shared helpers (the course's utils/)
  ui/upload.html         # CV upload page
client/                  # terminal MCP client (ReAct loop, display, input)
tests/                   # unit/, integration/, contract/, e2e/, fakes/ (~1,900 tests)
evals/                   # datasets/{dev,test}/, metrics/, suites/, run_eval.py
fixtures/                # recorded API responses, contact data scrubbed
data/                    # GeoNames snapshot, fictional sample CV
alembic/                 # migrations
docs/                    # evaluation report, Azure deployment
specs/                   # system specification and one spec per phase
.claude/skills/          # the Laburo Match skill for Claude Code
```

### Dataset Sources

| Dataset | Where | Format | Source and license |
|---|---|---|---|
| GeoNames snapshot: ~970k places (towns, neighbourhoods, administrative areas) with nested area codes, for resolving offices and commute areas | [`data/geonames/`](data/geonames/) (`places.tsv.gz` + `MANIFEST.json` with its hash) | gzipped TSV, loaded into the `geo_places` table at start when its hash changes | Filtered from [GeoNames](https://www.geonames.org/)' full dump by `make update-geonames`; **CC BY 4.0** |
| Recorded job postings: every Get on Board tech category and a few Google Jobs searches | [`fixtures/`](fixtures/) | JSON as the APIs returned it, contact data scrubbed (`scripts/scrub_fixtures.py`, checked by a test) | Get on Board public API and SerpApi; replayed by tests, evals and the local route |
| Evaluation datasets: hand-labelled postings, requirements, questions and drafts, split into dev and held-out test | [`evals/datasets/`](evals/datasets/) | JSON | Labelled by the author from the recorded postings |
| Sample CV and profile (fictional person) | [`data/samples/`](data/samples/) | PDF, JSON | Written for this project; `make seed` loads the profile |

## Features

### Mandatory Features

**1. MCP Server Built in Python using FastMCP**
- [`src/server.py`](src/server.py) builds the server with FastMCP 3.x (`create_mcp_server()`), served over Streamable HTTP ([`src/main.py`](src/main.py)), with `strict_input_validation`, masked error details, Host/Origin protection, and Descope auth in production.

**2. At Least 1 MCP Tool**: 13 tools, registered in [`src/routers/tools.py`](src/routers/tools.py), implemented in [`src/tools/`](src/tools/), each with MCP annotations (read-only, destructive, idempotent, open-world):

| Tool | What it does |
|---|---|
| `build_profile` | Starts or reviews the profile: a signed CV upload link, then what the CV shows and the questions to ask |
| `update_profile` | Turns the user's words into a preview to confirm, then applies it (see HITL below) |
| `search_jobs` | Asks the sources for the user's target roles and filters in code what the profile rules out |
| `screen_batch` | Judges eligibility and fit in rounds of ~25 s; returns totals, discard reasons and questions |
| `list_jobs` | Pages of job cards: to review, filtered, saved, applied, archived |
| `explain_match` | Requirement by requirement: what the user meets, partly meets or misses, with evidence |
| `ask_posting` | Answers a question about one job from its posting, with verified quotes |
| `ask_jobs` | Asks one question over every job ("which ones have a social impact?") |
| `analyze_posting` | Judges a posting the user pasted, kept private to them |
| `record_decision` | Saves, archives or marks jobs applied; reports a wrong verdict or fit |
| `draft_application` | Letter, answers to the posting's questions, CV suggestions and a checklist, for a saved job |
| `delete_my_data` | Deletes everything the server keeps about the user, with a typed confirmation code |
| `get_workflow_instructions` | The full workflow recipe, for hosts that do not show MCP prompts |

**3. At Least 1 MCP Prompt with User Feedback Workflow**: 2 prompts in [`src/routers/prompts.py`](src/routers/prompts.py), texts in [`src/prompts/workflow.py`](src/prompts/workflow.py). The same recipe feeds the server instructions and `get_workflow_instructions`, so every host gets one source of truth; it marks each place where the host must **STOP** and wait for the person.
- **`setup_profile`** (*Set up my profile*): `build_profile` → the user uploads their CV → the host shows what the CV shows and asks every question in one message (**feedback**) → `update_profile` previews the answers → the user confirms or corrects (**confirmation**) → apply.
- **`review_jobs`** (*Find and review jobs*): `search_jobs` → `screen_batch` until no job is left → the host asks the search's questions before showing any job (**feedback**: gaps the CV does not show, profile fields still unknown) → `list_jobs` → "Which ones do you save? I archive the rest" (**selection**) → `explain_match`, `ask_posting` or `ask_jobs` on request → `draft_application` for a saved job → the user corrects the letter through feedback (**review**) and, once sent, pastes back the version they sent.

### Custom Features

16 of the course's custom features are implemented. Each quotes the course's description, then how this project implements it.

**1. MCP client application**
- **Description:** *Implement an MCP client application that demonstrates how to use your MCP server programmatically (not just through Cursor) and with custom orchestration/planning.*
- **Implementation:** [`client/`](client/) is a terminal chat over the server (`make client`). [`client/agent.py`](client/agent.py) is a ReAct loop written by hand (the model asks for a tool, the client calls it over MCP, the model reads the result, up to 12 steps); [`client/display.py`](client/display.py) prints cards, totals and drafts itself and gives the model only a reduced result (`for_model`), so the model does not repeat or reword what the user already sees; `/prompt review_jobs` runs a server prompt as the user's message; status lines show which tool is running and its progress notifications.

**2. Third-party APIs**
- **Description:** *Integrate third-party APIs (e.g., web crawling, web search, weather data, financial data, social media APIs, etc.) to extend your server's functionality.*
- **Implementation:** [`src/sources/getonbrd.py`](src/sources/getonbrd.py) (Get on Board's public jobs API: categories from the target roles, 24 h refresh on read as its terms require, backoff on 429) and [`src/sources/google_jobs.py`](src/sources/google_jobs.py) (Google Jobs through SerpApi: one query per role and market, a shared query index refreshed weekly with Google's own date filter, the account's remaining searches checked before spending). Sources are generic: one adapter file and one registry line, with no change in the pipeline.

**3. MCP resources**
- **Description:** *Implement useful MCP resources that provide contextual information or data to enhance your agent's capabilities.*
- **Implementation:** [`src/resources/`](src/resources/), registered in [`src/routers/resources.py`](src/routers/resources.py): `profile://me` (the confirmed profile and what the CV shows, no contact data), `pipeline://me` (saved, applied and archived jobs) and `jobs://{job_id}` (one posting as its source gave it, with link and apply email). Anything the model must read also exists as a tool, since hosts support resources unevenly.

**4. Workflow patterns (sequential, parallel, conditional)**
- **Description:** *Implement at least 2-3 distinct workflow patterns in your MCP server (e.g., sequential workflows, parallel workflows, conditional branching, etc).*
- **Implementation:**
  - **Sequential (prompt chaining):** each job goes through extraction (LLM) → eligibility rules (code) → requirement split (LLM) → linking to evidence (LLM) → levels and band (code); [`src/app/screening/screen.py`](src/app/screening/screen.py), [`src/app/matching/`](src/app/matching/).
  - **Parallel:** `screen_batch` runs up to `LLM_CONCURRENCY` jobs at once inside a time-bounded round ([`src/app/screening/round.py`](src/app/screening/round.py)), and `ask_jobs` asks every job in parallel ([`src/app/jobs/qa.py`](src/app/jobs/qa.py)).
  - **Conditional branching:** the draft workflow runs the editor only when a code check fails, and a safety net deletes sentences that still fail truthfulness ([`src/app/drafting/graph.py`](src/app/drafting/graph.py)); eligibility follows precedence rules (explicit, inferred, contradictory) to `eligible`, `doubtful` or `not_eligible` ([`src/app/eligibility/rules.py`](src/app/eligibility/rules.py)); a job already extracted skips the model entirely.

**5. Advanced agentic pattern**
- **Description:** *Implement at least one advanced agentic pattern such as ReAct (Reasoning and Acting), Plan-and-Execute, or other agent orchestration patterns. You could build agents within workflows, use agents as tools, or create nested agentic systems.*
- **Implementation:** **ReAct** in the terminal client ([`client/agent.py`](client/agent.py)), reasoning over the server's tools. Inside the server, the draft is an **evaluator-optimizer loop** built with LangGraph's functional API ([`src/app/drafting/graph.py`](src/app/drafting/graph.py)): writer → deterministic checks ([`checks.py`](src/app/drafting/checks.py)) → editor with the failures as instructions, capped iterations, an edit kept only if it lowers the failure count. Each model step is a `@task` saved by a Postgres checkpointer, so a call the host cuts resumes from the last finished step; a database lease ([`lease.py`](src/app/drafting/lease.py)) keeps two calls off one draft.

**6. Long-term memory (episodic, procedural, semantic)**
- **Description:** *Implement at least 3 long-term memory patterns (e.g. episodic, procedural, and semantic memory) to make your agent stateful and context-aware across sessions.*
- **Implementation:** all in Postgres, per user:
  - **Semantic:** the profile and the evidence items read from the CV or told by the user (jobs, studies, projects, skills with where they were used, languages with CEFR levels, an "about me") ([`src/app/profile/`](src/app/profile/)).
  - **Episodic:** searches and their verdicts (`search_runs`, `run_jobs`), decisions on each job (`decisions`), the letters the user sent and the gaps already asked, so a question is never asked twice ([`src/app/screening/`](src/app/screening/), [`src/app/decisions/`](src/app/decisions/)).
  - **Procedural:** how to work for this user: exclusions they confirmed (companies, keywords, avoided stack, seniority floor), and their writing habits and letter length learned from the letters they sent ([`src/app/drafting/habits.py`](src/app/drafting/habits.py)).

**7. Human-in-the-loop: AI Generation → Validation**
- **Description:** *Implement human-in-the-loop validation through an "AI Generation → Validation" pattern where the system generates content or decisions and explicitly waits for human review and approval before proceeding. This should go beyond the basic feedback step in prompts and focus on the overall UX of your application (e.g., suggesting edits to a document as diffs, generating a report draft and asking for approval before sending, suggesting multiple options and waiting for user selection, previewing changes before applying them).*
- **Implementation:** the wait is **enforced in server code, not in the prompt**: no wording a host model writes can skip it. That is the difference with the basic feedback step.
  - **Profile changes are previewed before they are applied** ([`src/tools/update_profile.py`](src/tools/update_profile.py)). The model reads the user's words into a diff; code keeps only what it can accept and stores the diff as a pending preview in `profile_changes`, bound to the `profile_version` it was read against and valid for 60 minutes. The host gets `status: "preview"`, a `change_id`, the `changes` as before → after lines, `evidence_changes` ("E3 English: level C1, confirmed by you"), what each office area covers, `not_applied` (parts taken out, each with its reason), `not_understood` (in the user's words) and notes. Nothing is written until a second call with `apply=true` and that `change_id`; a new preview supersedes the pending one; applying an expired, superseded or someone else's preview fails with `NO_PENDING_CHANGE`, and a profile that changed since the preview was read (a new CV, another device) fails with `PROFILE_CHANGED`, because the write only succeeds at the version the preview saw (optimistic concurrency).
  - **Choosing among options:** each page of job cards ends with "Which ones do you save? I archive the rest and show you the next ones"; nothing is archived until the user names the ones they save.
  - **CV reading → proposal → confirmation:** at setup, what the CV shows (roles, levels, languages, ongoing jobs) is proposed, never saved, until the user confirms it through the preview above.
  - **Letters:** written only for a job the user saved or applied to; otherwise the tool fails with `APPROVAL_REQUIRED`, and approval is data (a saved decision), not a flag the host could fake. The user iterates with `feedback`; the system never sends anything; the version they edited by hand and sent comes back through `sent_letter`, which teaches the next letters ([`src/tools/draft_application.py`](src/tools/draft_application.py)).
  - **Deleting data:** `delete_my_data` first lists what is stored and returns a 6-character code (an HMAC of the user and a 10-minute window, nothing stored); it deletes only when called with the code the user typed ([`src/app/account/deletion.py`](src/app/account/deletion.py)).

**8. Context-Augmented Generation (CAG)**
- **Description:** *Implement Context-Augmented Generation (CAG). Only if it makes sense for your use case.*
- **Implementation:** questions about postings are answered with the whole posting in context, never with retrieved fragments ([`src/app/jobs/qa.py`](src/app/jobs/qa.py), prompt in [`src/llm/prompts/job_qa.py`](src/llm/prompts/job_qa.py)). `ask_posting` gives the model the posting's full text (up to 30,000 characters, more than any real posting) and, as its own quotable block, what the source declares on its form (pay, modality, the countries it hires from, perks), then the question; an answer's quotes are kept only if found verbatim in that context, so the model cannot state what the posting does not say. `ask_jobs` asks one question over all the user's jobs ("which ones have a social impact?", "which ones pay in dollars?"): each posting goes whole into its own call, all in parallel within one round's time, and code gathers the jobs whose posting answers it (at most 30) and counts the rest. Retrieval was considered and rejected: similar text is not an answer, "not mentioned" looks like "no" to an embedding, and a keyword prefilter misses other wordings; several postings per call saved about $0.003 and mixed the answers.

**9. Observability with Opik**
- **Description:** *Add agent observability using a tool like Opik to track LLM calls, monitor token usage, log agent traces, and analyze the behavior of your AI app.*
- **Implementation:** [`src/core/observability.py`](src/core/observability.py): one trace per tool call, one span per model call opened by `llm.run`, named after its task, with input, output and cached tokens, the price, the task's version hash and attempts; separate projects per environment; users appear only as an HMAC hash, and text reaches Opik only with `OBS_CAPTURE_PII=true` (off by default). Eval runs are published as Opik experiments ([`evals/opik_experiment.py`](evals/opik_experiment.py)), and `make figures` reads production costs and timings back from Opik. Opik is optional: without `OPIK_API_KEY` nothing leaves the server.

**10. Evaluation layer**
- **Description:** *Implement an evaluation layer for your custom business use case by collecting a dataset of 20-30 samples and building a custom evaluator (e.g., LLM Judge) to measure the performance of your AI app (e.g., AI evals for your research agent).*
- **Implementation:** [`evals/`](evals/): six suites with hand-labelled datasets split into dev (for tuning) and a held-out test split (milestones only), binary gates written before each run, a cost budget per run and a cache. The evaluators are custom code ([`evals/metrics/`](evals/metrics/)), reusing the same functions as the product's checks; an LLM judge was tried for letters and dropped, since it raised 4 real flags out of 13. Report: [`docs/evaluation.md`](docs/evaluation.md).

  | Eval | Samples (dev / test) | Gate | Result |
  |---|---|---|---|
  | Eligibility | 53 postings / 10, judged for several profiles | 0 valid jobs discarded; 0 verdicts moved by injected text or translation | PASS: 95 % accuracy dev, 100 % test after one relabel |
  | Matching | 116 requirements / 51 | 0 false `met` | PASS dev (93–94 % level accuracy); test FAIL on one known split, the rest on the safe side (89–91 %) |
  | `ask_posting` | 28 questions × 3 runs | 0 invented answers | PASS: 59 of 59 quotes verified |
  | Drafts | 5 postings / 5, 3 runs each | 0 untrue sentences kept | PASS (30 letters dev, 15 test) |
  | CV reading | real and fictional CVs | 0 personal identifiers in evidence | PASS |

**11. Custom data**
- **Description:** *Integrate custom data or datasets relevant to your domain (e.g., proprietary knowledge bases, industry-specific documents, curated collections of examples, historical data, user-generated content). Your agent should be able to process, analyze, or generate insights from this custom data to provide domain-specific value.*
- **Implementation:** a pinned GeoNames snapshot filtered for this use ([`data/geonames/`](data/geonames/), [`src/app/geo/`](src/app/geo/)) resolves "Palermo and up to 10 km around" or "only zona sur" into office areas and measures whether an office is reachable; hand-made tables of countries, place names, CEFR certificates and seniority words ([`src/config/data/`](src/config/data/)); the recorded postings ([`fixtures/`](fixtures/)); and each user's own CV and the postings they paste, processed into evidence and verdicts. See [Dataset Sources](#dataset-sources).

**12. Code quality, CI and Docker**
- **Description:** *Set up comprehensive code quality tools including pre-commit hooks, linting with ruff, and code formatting to maintain professional code standards. Then, setup a CI pipeline in your GitHub by writing an appropriate YAML file in the .github folder. Containerize your MCP server using Docker and provide a Dockerfile and instructions for running the server in a container.*
- **Implementation:** [`.pre-commit-config.yaml`](.pre-commit-config.yaml) (ruff check, ruff format, gitleaks, a guard against private files, whitespace and size checks); pyright in basic mode; [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs gitleaks, ruff, pyright, a dependency audit (pip-audit) and every test on a real Postgres, with actions pinned by commit SHA; [`Dockerfile`](Dockerfile) (non-root, base images pinned by digest) and [`docker-compose.yml`](docker-compose.yml); `make up` runs it ([Running the Server](#running-the-server)).

**13. Authentication with Descope**
- **Description:** *Implement MCP server authentication using a service like Descope to secure access to your agent's tools and prompts.*
- **Implementation:** [`src/server.py`](src/server.py) mounts FastMCP's `DescopeProvider` in production: the server is an OAuth resource server, and Descope runs login, sign-up and dynamic client registration, so any MCP host registers itself. It fails closed: production does not start without `DESCOPE_CONFIG_URL` and https, and no tool runs as the local user there (`LOGIN_REQUIRED`). A user is the token's `sub`; every query is scoped to that user. Tested over real HTTP with FastMCP's `StaticTokenVerifier` ([`tests/integration/test_auth.py`](tests/integration/test_auth.py)).

**14. Database and docker-compose**
- **Description:** *Integrate a database backend (e.g., SQLite for lightweight applications or PostgreSQL for production-grade systems) to persist data, user interactions, or agent state. Provide setup instructions and include a docker-compose.yml file for easy database deployment alongside your MCP server.*
- **Implementation:** PostgreSQL with SQLAlchemy 2 async and psycopg 3, Alembic migrations ([`alembic/`](alembic/)), tables in [`src/db/models/`](src/db/models/); the LangGraph checkpointer shares the database. [`docker-compose.yml`](docker-compose.yml) starts Postgres (with the `laburo` and `laburo_test` databases) and the server; at start, migrations, the checkpointer setup and the GeoNames load run under one advisory lock ([`src/db/startup.py`](src/db/startup.py)), so several replicas never race.

**15. Cloud deployment**
- **Description:** *Deploy your MCP server to a cloud platform like Google Cloud Platform (GCP), AWS, or Azure, and provide deployment instructions and configuration files in your repository.*
- **Implementation:** live on Azure Container Apps (scale to zero, HTTPS) with Azure Database for PostgreSQL Flexible Server. [`docs/azure-deployment.md`](docs/azure-deployment.md) has every `az` command; [`.github/workflows/cd.yml`](.github/workflows/cd.yml) builds the image after CI passes on `main`, pushes it to GitHub Container Registry and deploys it with OIDC (a short-lived Azure token, no stored secret), then checks `/health`.

**16. Structured outputs**
- **Description:** *Use structured outputs in your LLM calls with Pydantic models to ensure consistent, validated responses from your agent.*
- **Implementation:** every model call returns a Pydantic model ([`src/models/`](src/models/): job facts, requirement splits, links, CV readings, profile diffs, draft sentences, posting answers), sent to OpenAI as a strict JSON schema and validated in [`src/llm/openai_backend.py`](src/llm/openai_backend.py); an invalid answer is retried exactly once. The model refers to evidence only by ID and to postings only by quotes, which code then verifies. Tool results are typed Pydantic models too.

## Setup Instructions

This section is for route B (local). Route A needs no setup: see [Two ways to try it](#two-ways-to-try-it).

### Prerequisites

- Linux, macOS or Windows with **WSL2** (keep the clone in the Linux filesystem, e.g. `~/projects`, not under `/mnt/c`)
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python 3.14 for this project by itself
- [Docker](https://docs.docker.com/get-docker/) with Compose (Docker Desktop with WSL2 integration on Windows)
- `make` and `git`
- An [OpenAI API key](https://platform.openai.com/api-keys)

### Installation

1. Clone the repository:
   ```bash
   git clone https://github.com/paciniadriano/laburo-match.git
   cd laburo-match
   ```

2. Install dependencies exactly as locked, and the git hooks:
   ```bash
   make setup          # uv sync --frozen && pre-commit install
   ```

3. Set up environment variables. The real `.env` lives **outside the project folder**, so no key can ever be committed; `ENV_FILE_PATH` points to it:
   ```bash
   mkdir -p ~/.config/laburo-match
   cp .env.sample ~/.config/laburo-match/.env
   echo 'export ENV_FILE_PATH=~/.config/laburo-match/.env' >> ~/.bashrc
   export ENV_FILE_PATH=~/.config/laburo-match/.env
   ```
   Then edit `~/.config/laburo-match/.env` and fill in at least `OPENAI_API_KEY` and `UPLOAD_SIGNING_SECRET` (see below).

### Environment Variables

[`.env.sample`](.env.sample) lists every variable with fake values and a comment each. For the local route you only need to change two:

```bash
# Required
OPENAI_API_KEY=sk-...                 # Get from: https://platform.openai.com/api-keys
UPLOAD_SIGNING_SECRET=...             # Any random string; generate one with:
                                      #   python3 -c "import secrets; print(secrets.token_urlsafe(32))"

# Already correct for docker-compose (leave as they are)
DATABASE_URL=postgresql+psycopg://laburo:laburo@localhost:5432/laburo
TEST_DATABASE_URL=postgresql+psycopg://laburo:laburo@localhost:5432/laburo_test

# Optional
LIVE_SOURCES=                         # Empty = replay recorded postings. "getonbrd" = live Get on Board (free, no key).
                                      # "getonbrd,google_jobs" also searches Google Jobs (spends SerpApi searches).
SERPAPI_API_KEY=                      # Only with google_jobs in LIVE_SOURCES. Get from: https://serpapi.com/manage-api-key
                                      # (free plan: 250 searches/month)
OPIK_API_KEY=                         # Traces in Opik. Get from: https://www.comet.com/opik (free account, API key in settings)
OPIK_WORKSPACE=                       # Your Opik workspace name
LLM_BASE_MODEL=gpt-6-luna             # Every task but the letter's (see Models below)
LLM_CLIENT_MODEL=                     # Model of the terminal client (empty = the base model)
LLM_DRAFT_MODEL=gpt-6.2-sol           # The letter writer and editor (see Models below)

# Production only (Azure); leave empty locally
DESCOPE_CONFIG_URL=                   # Descope's OpenID discovery URL of your MCP server
APP_ENV=local                         # "production" turns on login, https and the daily limits
PUBLIC_BASE_URL=http://localhost:8000 # The server's public URL (upload links, login audience)
```

**Models.** Every task but the letter runs on `gpt-6-luna`, a model built for extraction and classification at low cost (reading postings and CVs, splitting and linking requirements, answering questions about a posting); the [evals](#custom-features) measured those tasks with it. The letter writer and editor run on `gpt-6.2-sol`, chosen in a blind reading set up to favour the cheaper model: the rule, written before running, gave the win to the cheapest model whose letters were worth sending, and only Sol's were. Those letters had no examples of the user's writing, as for someone who has just started; from there each letter learns the user's voice from the letters they send, their "about me" and what they tell in their own words, while the code checks keep every letter truthful whatever the model. To spend less, set `LLM_DRAFT_MODEL=gpt-6-luna`: it works, but letters were measured with Sol. A model without a price in [`src/core/usage.py`](src/core/usage.py) fails with `UNKNOWN_MODEL_PRICE`, because the cost limits need it.

The other variables in `.env.sample` are operational limits (time budgets, concurrency, pool size, daily cost limits) with working defaults.

## Running the Server

### As a Command-Line Tool

With Docker (Postgres and the server; the first start loads the GeoNames snapshot, about a minute):

```bash
make up                                  # docker compose up -d --build --wait
curl http://localhost:8000/health        # {"status": "ok"}
make down                                # stop (the database volume is kept)
```

Or with uv, the database in Docker and the server on your machine:

```bash
make db                                  # Postgres only
make migrate                             # migrations, checkpointer, GeoNames load
make dev                                 # uv run python -m src.main → http://localhost:8000/mcp
```

The MCP endpoint is `http://localhost:8000/mcp`. To try it without your own CV, `make seed` loads the fictional sample profile; to go through the upload instead, use [`data/samples/sample_cv.pdf`](data/samples/sample_cv.pdf) when `build_profile` gives you the link.

### Example Queries

Type these in any connected host (they work in English, Spanish or any language the model speaks):

```text
# Set up your profile (build_profile → upload → questions → update_profile)
Set up my profile

# Search, judge and list jobs (search_jobs → screen_batch → list_jobs)
Find me jobs

# One job in depth (explain_match, ask_posting)
Tell me about number 3: what I meet and what I'm missing
How much do they pay in number 2?

# A question over every job (ask_jobs)
Which of my jobs have a social impact?

# Decisions (record_decision)
Save 1 and 4

# Preferences (update_profile)
Don't show me jobs that ask for Java
Nothing that mentions crypto

# Applying (draft_application)
Write the letter for number 4
Make it shorter and mention my React Native project

# A posting from anywhere (analyze_posting): paste its whole text
Can I apply to this? <paste the posting>

# Your CV (build_profile's cv_review)
How can I improve my CV?

# The agentic prompts, by name
/prompt setup_profile        (terminal client; in Claude, the + menu)
/prompt review_jobs
```

### Terminal client

`make client` opens a chat with the server in any terminal (VS Code's or Cursor's integrated terminal, Windows Terminal with WSL, macOS Terminal…); the server must be running: `make up`, or `make db` + `make dev`. It uses your `OPENAI_API_KEY` for its own model. Enter sends; Alt+Enter adds a line break; a pasted posting stays one message, shown as `[Pasted text #1: 62 lines, …]` until it is sent; `/prompt review_jobs` runs the review workflow.

Terminals send the same keys for Enter and Shift+Enter. To break lines with Shift+Enter in VS Code or Cursor, add this to the editor's `keybindings.json`:

```json
{
  "key": "shift+enter",
  "command": "workbench.action.terminal.sendSequence",
  "args": { "text": "\u001b\r" },
  "when": "terminalFocus"
}
```

### Other Commands

```bash
make test                         # every test on the laburo_test database ($0, no keys)
make lint                         # ruff + pyright
make eval DATASET=eligibility     # an eval on the dev split (costs real money; $0.50 cap per run)
                                  # DATASET = eligibility | matching | ask_posting | profile_build | drafts | letters
make eval-test DATASET=matching   # the held-out test split (milestones only)
make figures                      # the evaluation report's figures from the DB, Opik and saved runs (free)
make record-fixtures              # record Get on Board categories as scrubbed fixtures (free)
make update-geonames              # rebuild the GeoNames snapshot (420 MB download)
make psql                         # SQL prompt on the dev database
```

### Connecting from an MCP Client

The server speaks Streamable HTTP only, so MCP clients connect by URL instead of launching a process (the `command: uv` form does not apply). The project-level config for Cursor is committed as [`.cursor/mcp.json`](.cursor/mcp.json):

```json
{
  "mcpServers": {
    "laburo-match": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

Claude Code uses the same shape in [`.mcp.json`](.mcp.json) (with `"type": "http"`). No key goes in these files: the server reads its own keys from the `.env` at `ENV_FILE_PATH`. For the hosted server use the https URL instead, and for the Claude apps a custom connector (see [route A](#a-on-azure)).

**Authentication.** Locally there is no login: every call runs as the local user. In production (`APP_ENV=production`) the server requires a Descope OAuth token; hosts get one through the login window the first time they connect.

## Testing

```bash
make db           # the tests need Postgres (they use the separate laburo_test database)
make test         # unit, integration, contract and e2e tests with a fake model: $0, no keys
make test-fast    # unit and contract tests only, no database
make lint         # ruff + pyright
```

Every test gets a strict fake model through an autouse fixture, so no test can reach OpenAI by accident; job sources are replayed with respx from the recorded fixtures; tests abort if the database name does not end in `_test`. CI runs the same on every push. Model quality is measured separately by the evals ([Evaluation layer](#custom-features), [`docs/evaluation.md`](docs/evaluation.md)).

## Troubleshooting

### Issue: `set ENV_FILE_PATH to your real .env` when running `make up`
**Solution:** export it in the shell you run `make` from (`export ENV_FILE_PATH=~/.config/laburo-match/.env`), and add it to `~/.bashrc` so new terminals have it.

### Issue: `make up` fails because port 8000 or 5432 is in use
**Solution:** another server or Postgres is running. Stop it (`make down` in another clone, or your local Postgres service) and try again.

### Issue: the first `make up` or `make migrate` takes about a minute
**Solution:** expected: the GeoNames snapshot (~970k places) is loaded once, and again only when its hash changes.

### Issue: a Claude custom connector cannot reach `http://localhost:8000/mcp`
**Solution:** expected: Claude connects to custom connectors from Anthropic's cloud, so it only reaches a public https server. Use [route A](#a-on-azure) for the Claude apps, and Claude Code, Cursor or the terminal client locally.

### Issue: the host offers to read my CV from a file attached to the chat
**Solution:** a CV reaches Laburo Match only through the upload link `build_profile` returns, which parses the PDF, checks it is readable and keeps the links behind its words. Ask for the link.

### Issue: the connector shows a ⚠️ in Claude, or Claude Code lists the server as needing authentication
**Solution:** the login expired. Reconnect it (in Claude, from the connector's entry; in Claude Code, `/mcp` → the server → Authenticate) and log in again with the same email: your profile and jobs are kept.

### Issue: a tool answers `PROFILE_REQUIRED`, `USAGE_LIMIT` or `JOB_NO_LONGER_LISTED`
**Solution:** set up your profile first; you reached the day's limit on the hosted server (it resets at 00:00 UTC); the source stopped listing that job, so it can no longer be shown.

## Limitations

- **Eligibility is an estimate** read from the posting's text, never legal advice; the employer has the final word.
- **Where it searches:** Get on Board is a Latin American job board, and Google Jobs is searched only in the countries its adapter lists (Spanish-speaking countries, Brazil and the US). Someone elsewhere gets only the Get on Board jobs open to their country; adding a country is a row in that table, and adding a source is one adapter, as long as the source is trustworthy and its terms allow reading it (see [Architecture](#architecture--system-design)).
- **Tech jobs first, because that is my field:** the Get on Board categories the adapter asks for, the recorded postings and the evals are tech ones. The profile, eligibility, fit and letters do not depend on the kind of work, and Google Jobs already searches any role, so another field needs its Get on Board categories in the adapter's word table (or a source of its own) and eval cases of its own, not a new design.
- **No posting web pages are read**, neither by the server nor by the host's web tools, to avoid legal problems with what job sites allow. A posting from another site is pasted as text. Letting the host open the link and pass its text was tried first, and it did not work: the host's web tool returned a model's summary of the page instead of its text, and a summary can drop the one sentence that decides whether the user can apply.
- **Fit counts what the CV shows:** a skill the CV does not tie to a job or project counts less until the user tells where they used it.
- **Hosts cut a tool call at about 60 seconds**, so long work runs in rounds the host calls again; a server asleep on Azure adds ~25 s to the first call.

## Privacy

Laburo Match assists; you decide. It never applies to a job, never sends an email and never contacts an employer or recruiter: marking a job "applied" is only your own record, and a letter is a draft you send yourself.

Whether you can apply to a job is an estimate read from the posting's text, not legal advice. The employer has the final word.

**What the server keeps about you**, in its database, until you delete it:
- your profile and what was read from your CV (contact details such as email, phone and address are left out of it);
- what you tell the assistant about yourself: skills and where you used them, your answers to its questions, your "about me" and your writing style;
- the CV files you uploaded, as PDFs, with their full text;
- your searches and verdicts, the jobs you saved, archived or applied to, your letters, and the postings you pasted (those are visible to you only);
- the email you log in with, as your login provider gives it.

**Who else sees what:**
- **OpenAI** receives the text the model works on: your CV when it is read and each time a letter is written, what you tell about yourself, the postings, your questions and your letters. It processes them under its API terms, which say how long it keeps them and whether they are used for training.
- **Descope** runs the login and keeps your email and login details.
- **Opik**, where the server's traces go, receives timings, costs and a code that stands for you (a keyed hash), never your text, while `OBS_CAPTURE_PII` is off, as it is in production.
- **Whoever runs the server** can read its database. Ask them before you share a CV you would not show them.
- **Your own computer:** an assistant that can write files (Claude Code, for one) also saves each letter in `~/laburo-cartas/` so you can edit it there. Your assistant writes those files, never the server, and deleting your data does not remove them: delete the folder yourself when you no longer need it.

**Deleting your data:** ask the assistant to delete your data. It shows what is stored and a 6-character code; when you type the code, everything listed above that the server keeps is deleted at once. What stays: the jobs from Get on Board and Google Jobs, which are public and shared by every user; your daily usage counters and the server's traces, which name you only by that hash; the database's automatic backups until they expire; and your Descope login, which the person who runs the server can remove.

## License

The code is licensed under the MIT License: see [LICENSE](LICENSE).

The data keeps its own terms:
- Place data © [GeoNames](https://www.geonames.org/), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); the snapshot in `data/geonames/` is filtered from it.
- Job postings come from [Get on Board](https://www.getonbrd.com/) (shown with attribution and a link to the original posting, which is also its apply route) and from Google Jobs through [SerpApi](https://serpapi.com/); the recorded fixtures remain under their sources' terms.
