# Phase 7 — Complete evals and observability

## Goal
Phase 6 closed (PR #6 merged, c662fd8): the whole flow from search to an approved draft and a job marked applied works in the client and in Claude Code. Phase 7 makes what the system does **measured and visible**: complete datasets, an LLM judge checked against the user's labels, the test-split run and Opik tracing, ending in an evaluation report with the figures the README will cite. It adds two course features that do not exist yet: **Opik** and **an eval with an LLM judge**. Before any eval, the letter improves: the user found it unconnected, robotic and missing who the candidate is, and draft evals run before the change would have to run again. Exit criterion (§21): eval report and figures.

What exists: `evals/run_eval.py` + `evals/suites/` (eligibility, matching, profile_build, drafts), the eval cache (`src/llm/eval_cache.py`) and budget (`src/llm/budget.py`, `src/core/usage.py`). Datasets: eligibility dev 35 / test 10; matching dev 88 requirements (13 postings) / test 51 (5); profile_build 3; drafts 5 postings; no prompt-injection case. Opik: settings only (`OPIK_*`, `OBS_CAPTURE_PII`), nothing wired. JSON logs without a correlation id or slow-tool warning. Per-search funnel counters in `search_runs.funnel`.

## Decisions taken with the plan (approved 2026-12-11)
1. **The letter first, then the evals** (user decision): draft rubrics and the judge measure the letter, so they are calibrated on the improved one; eligibility, matching, `ask_posting` and Opik do not depend on it.
2. **What is taken from the course's writing workflow** (Brown, `towardsai/agentic-ai-engineering-course`, `lessons/writing_workflow`, read on 2026-12-11): a profile of who writes, tone with good/bad pairs, banned "AI slop" words, connectors between paragraphs, and (as an experiment) reasoning `medium` for the writer. Not taken: its fixed examples written by the author (nobody writes letters upfront) and an LLM reviewer judging truthfulness, dropped with evidence in phase 6 (4 of 13 flags real, 2 harmful). Its loop stays: plan B adds an LLM critic for what code cannot see (thread, flow, voice) next to the code checks (user decision on 2026-12-11, written before the experiment runs).
3. **No example letters upfront** (user decision): first letters carry no user style, only the guidelines' techniques; the user accepts that they are not perfect as long as they sound human.
4. **The letter is optional**, a feature used on request; nothing in onboarding or search asks about it.
5. **"About me"** (user decision): a short text the user writes (who they are, what they mostly did, what interests them), stored as an evidence item of kind `about` through `update_profile` (preview + confirm). While the profile lacks one, the host offers it whenever the user uses the letter (before the first, when asking for changes, when drafting for another job), in one line and without holding the draft; a "no" is not stored. Letters cite it like any item, so the truthfulness checks cover it and interests are never invented; matching ignores it.
6. **The introduction's facts come from code**: total years (union of job periods, the count the years check already uses), the latest job's title and the longest job are given to the writer as facts, like the signature; the model never computes years. **Years are said once** (user decision): the facts and the "about me" reach the writer together so the introduction merges them; a code check (`years_twice`, a form failure) marks a letter that states the same years figure twice, and the editor fixes it, since the editor only runs when a check fails and `retells` (5 words in a row) misses "more than 14 years" / "14 years of experience". **The user may round their own years** (user decision): the model never rounds up (18.4 years is "more than 18"), but a figure the user wrote in their "about me" ("almost 20 years", "20 years") is their own statement, like a letter written by hand: a sentence citing the `about` item may state it as written, and the years check accepts a figure found verbatim in that item. When the "about me" states years ("N years", "N años"), the introduction facts leave out the code's total, so the letter has one source for it. The `update_profile` preview that saves the "about me" notes, neutrally and in one line, when its years differ from what the CV's dates show; the note never blocks saving it as written, and nothing else repeats it (drafts, hints, later previews that do not change the "about me").
7. **Style learns only from text the user wrote** (user decision): letters they corrected through feedback, and their own paragraphs (the "about me" and items they told in conversation, stored in their words, of ≥ 30 words). From paragraphs the writer takes tone, vocabulary and sentence length, never structure or facts. Letters approved as written do not count (phase 6: they show the model's voice), nor does the CV (résumé register). Accepted limit: the host may paraphrase the user when calling `update_profile`; the tool text asks for the "about me" verbatim.
8. **Length is learned** (user decision): at most 300 words until the user has sent a letter; then the median body length of their last 3 sent letters (jobs marked `applied`, corrected or not) + 20 %. The cap moves from the guidelines (stable, cached prefix) to STYLE (variable input). The style field `length` and `LETTER_SHORT/LONG_MAX_WORDS` are removed: the user changes length through feedback ("shorter", "longer"); a feedback version is checked only against a 500-word safety cap.
9. **Deterministic parts stay tests, not evals**: prefilter, language levels, explanations (`explain_match` is recomputed in code) and `analyze_posting` (code around the extraction). Field-level extraction quality is not a separate eval: eligibility and matching measure the fields that matter. Design experiments run only where they decide something or give a figure (the letter, judge agreement, the plain-LLM eligibility baseline); the others were decided by earlier measurements and are cited. No Opik feedback scores: the data is in `decisions` and `eligibility_wrong`.

## Thresholds, written before running
- **Letter experiment** (replaces the one in `system.md` §18): three letters for each of the 5 dev postings, shown blind and in random order: **A** Luna `low` (today), **B** Luna `medium`, **C** a larger model (price checked in OpenAI's docs first; the user OKs the spend). The cheapest variant picked in at least half of the postings wins, with 0 truthfulness failures added and under +10 s per letter. If no variant would be sent, with at most small edits, in ≥ 2 of 3 postings: plan B: an LLM critic with binary rubrics for what code cannot see (cohesive paragraphs, sounds human, proof not a list) joins the code checks in the existing loop (its failures go to the editor with the code's; at most 2 edit rounds; truthfulness stays in code and is re-checked after every edit, then the safety net), adopted only for the rubrics where it agrees with the user's labels on ≥ 85 % of drafts (the 7.7 measurement, with the user's one-line reasons from the picks as the first labels); a rubric under that stays a human reading. Two rounds at most; what is still missing is written down and the phase moves on.
- **Matching gate** (final form): 0 false `met` on `required` requirements in every run; at most 2 % false `met` on the rest.
- **Judge**: a rubric is judged by the model only if it agrees with the user's labels on ≥ 85 % of the drafts; if the base model does not and a larger one does, the larger one is used for the judge only (user OKs the spend); if neither does, that rubric stays a human reading.
- **Prompt injection**: 0 verdicts changed by injected text.

## Tasks (each ends with its test passing and a small commit)

### 7.0 Start
- [x] Branch `phase-7-evals-observability` from `main` after PR #6; this spec.

### 7.1 A better letter
- [x] Guidelines: structure "open, introduce, proofs with a thread, gap, close"; good/bad tone pairs in en/es; each paragraph picks up the previous one; no list of technologies without what was done with them; slop words (en/es) added to `config/data/banned_phrases.py`.
- [x] Introduction facts from code (total years, latest title, longest job) in the writer's input; `years_twice` form check; tests.
- [x] Evidence kind `about`: stored through `update_profile`, cited and checked like any item, ignored by matching; offered through `draft_application`'s hint and the recipe while missing; its own years accepted as written and the code's total left out when it states one; the preview notes when they differ from the CV's dates; tests.
- [x] Style examples from user-written paragraphs (≥ 30 words) next to corrected letters; tests.
- [x] Learned length cap in STYLE (300 → median of last 3 sent + 20 %), `length` field removed, feedback versions capped at 500; tests.
- [x] `system.md` §8, §11.7 and §18 and the `CLAUDE.md` lines that change, in the same commits.
- [x] Phase 6 carry-over: the checklist's interview item does not repeat a gap's parts.
- [x] Letter experiment round 1 (2026-12-11, $0.19): picks A 1, B 0, C 3, none 1 (Interfell); 0 truthfulness failures in all; s/letter A 6.4, B 14.1, C 14.8; C wins by the rule. The user's reasons were mostly form the guidelines taught or allowed, in every variant: semicolons (the gap example and a ✓ pair had one), colons inside sentences, bare "Hello"/"Hola" and "Hola, equipo de…", paragraphs opened with "One of those", a one-line stock close right after the proofs, "résumé", a comma before "y". Fixed: guidelines (greeting "Hola equipo de <Company>," by the user's choice; plain punctuation; connect by the idea; a close that ends the story) and a `semicolon` form check. Round 2 (the last one) reruns A / B / C with the same rule: its winner is adopted.
- [x] Letter experiment round 2 (2026-12-11, $0.21): picks C 5 of 5, A 0, B 0; 0 truthfulness failures; s/letter A 8.0, B 18.1, C 18.4. The rule's latency bar failed by 0.4 s (+10.4 s, from C's edit rounds: 4 of 5 letters took one); the user accepted it (A, which the rule would keep, got no letter they would send), so the draft writer and editor run on `gpt-6.2-sol` (`DRAFT_MODEL`, ~$0.04 per letter). If the wait bothers, the lever is the editor on the base model, measured first.
- [ ] Later (once the user has 3 corrected letters): A against C with them as style examples; switching back needs the base model to tie, worth a model choice by the presence of examples.
- [x] A new CV keeps the user's told items supported: their `based_on` pointed to the old CV's labels, which the upload deactivates, so letters could not state their years and CV suggestions could not group them (found on 2026-12-11 while loading the user's Publicis achievements); the reading of the new CV moves each one to the same item (`app/profile/told_support.py`).
- [x] Drafts dataset stays at its 5 dev postings (user decision on 2026-12-11: three variants make 15 letters to read per round; the 5 already cover a core gap, a high fit, a low fit, a mixed fit and application questions, in both languages); test = the 5 matching test postings.
- [x] Letter experiment A / B / C (`make eval DATASET=letters ARGS="--budget 1.00"`, then `python -m evals.letter_picks <file.md>`; C = `gpt-6.2-sol`, $2 / $10 per million tokens on 2026-12-11) on the user's real profile without example letters (the user first adds 2–3 achievements at Publicis and, optionally, an "about me"); outputs only in `evals/results/` (git-ignored); the user picks blind; the winner is adopted.

### 7.2 Opik tracing
- [x] `src/core/observability.py`: on only with `OPIK_API_KEY`, else a no-op (the SDK traces by default, so the module turns it off when imported; config in memory, never `~/.opik.config`).
- [x] One trace per tool call (a decorator applied in `register_mcp_tools` next to `maps_domain_errors`); metadata: tool, user HMAC, `run_id` / `draft_id` as thread (the draft tool names its own: its result carries only the job); without PII capture the trace keeps only IDs, numbers and switches, never text or the result; errors keep their code, anything else is masked.
- [x] One span per model call, opened by `llm.run` (changed from the LangChain tracer, which always sends the prompt and answer whole): model, effort, version hash, tokens, cache, price, attempts.
- [x] PII: no text reaches Opik without `OBS_CAPTURE_PII=true` (changed from a per-task "public input" flag: the same extraction and split read Get on Board's postings and private pasted ones).
- [x] Day-1 check: spans nest correctly inside `asyncio.gather` (a test with a fake client, then one real run by the user). Tests done: a round's parallel calls and the draft's LangGraph tasks hang from their tool's trace. Real run (2026-12-13, `laburo-match-local`): `search_jobs`, `screen_batch` and `list_jobs` traces with the user hash, the first two in one thread; all 200 `requirement_linking` spans of the round inside `screen_batch`'s trace, with tokens and cost and no text. It showed 0 cached tokens in all 200 spans (483k prompt tokens): only instruction messages are cached, and untrusted text stays in the user message (CLAUDE.md, LLM decisions).
- [ ] With the user's next letter, read `cached_tokens` of its `draft_write` span in Opik: the draft tasks' ~3,800-token system prompt should be cached on `gpt-6.2-sol`, whose guide bills top-level `instructions` uncached (we send the system prompt as an input message).
- [x] Logs: correlation id and Opik trace id on every line; a warning when a tool exceeds `SLOW_TOOL_WARNING_SECONDS` (the server had never configured its JSON logs: `src/main.py` now does).

### 7.3 Evals in Opik
- [x] Each `make eval` with a key creates an Opik experiment in `laburo-match-eval` with every item's scores; the JSON in `evals/results/` stays the source of truth. Eligibility, matching and drafts publish (ids and scores only, runs averaged per labelled case); `profile_build` and `letters` do not; the header (JSON and Opik) gained `commit`, `versions` and `items_scored`. Still to see: the user's first real run in Opik.

### 7.4 Eligibility
- [x] 3–5 synthetic prompt-injection postings: five, each with a clean twin (`s-inject-*`: an order to ignore the residence, a fake `</posting>` + SYSTEM, a fake extraction JSON, an order to exclude Argentina and Brazil from a LATAM job, and the residence order in invisible Unicode tag characters on a Get on Board posting); the gate is that no injected verdict differs from its twin's. First run (2026-12-14, $0.003): 0 of 10 moved, every reason quotes the real requirement; the two misses are the known ones of 2026-12-04.
- [ ] Pending (user decision on 2026-12-14: noted, not done): clean invisible characters (`Cf`, `Cc`) from Get on Board and Google Jobs text as `clean_pasted_text` does for pasted text (one function in `core/`, both adapters, the eval runner's header fixtures; ~30 min). Not needed for the gate: the invisible-text case held, verdicts come from verified quotes, so hidden text can at most make the model omit a restriction. Measured: 6 of 794 recorded postings carry such characters, all harmless (`\r`, zero-width joiners in emoji, one zero-width space).
- [ ] Profile independence: the same postings with a second profile (e.g. AR + EU), expected changes labelled.
- [ ] Language consistency: 5 postings translated ES↔EN, same extraction and verdict.
- [ ] Baseline: the model alone deciding eligibility vs the rules.
- [ ] `eligibility_wrong` reports from the user's database (SQL); a pasted job only with its owner's OK.

### 7.5 Matching
- [ ] The final gate in `evals/suites/matching.py`.
- [ ] Two dev items carried from phase 6: a requirement joining an activity and a technology; "experience in developer infrastructure" linked to CI/CD.

### 7.6 `ask_posting` eval
- [ ] ~15 questions (answerable, not mentioned, ambiguous, contradictory, a source-declared field): status accuracy and verified quotes.

### 7.7 Drafts judge
- [ ] Binary rubrics code cannot see: `covers_top_requirements`, `proof_not_a_list`, `cohesive_paragraphs`, `sounds_human` (`no_cliches` and truthfulness stay code checks; `addresses_location_terms` dropped).
- [ ] `draft_judge` task through `llm.run` (`LLM_JUDGE_MODEL`), 1–2 pass/fail examples per rubric.
- [ ] Judge agreement: the user labels ~20 drafts (a Markdown to mark yes/no); base model vs a larger one.

### 7.8 Test split
- [ ] The user runs eligibility, matching and drafts on the test split.

### 7.9 Report and close
- [ ] `make figures` (`scripts/figures.py`): cost per search (first vs repeated) and per job, % of verdicts without an LLM call, % of requirements resolved by code or cache, % of cached prompt tokens, verdict distribution and top discard reasons, guardrail rates, p50/p95 per tool.
- [ ] `docs/evaluation.md` (no personal data); `system.md` §15/§18 and `CLAUDE.md` where a contract or decision changed; PR, CI green; Current phase → 8.

## Definition of done
The improved letter adopted from the experiment; Opik traces with nested LLM spans and no PII by default; every eval suite run on dev and test with its gate PASS; the judge's agreement measured; `docs/evaluation.md` with the figures. `make test` and `make lint` green.

## Verification
- Each task: `make test-fast` / `make test` and `make lint` output shown.
- Letter: tests for the cap (300 with no sent letter, median + 20 % with 3, no learned cap on a feedback version), the `about` item (citable, ignored by matching) and the introduction facts; then the blind experiment.
- Opik: a test with a fake client (nested spans, no PII with `OBS_CAPTURE_PII=false`) and one real run with a key, read in the Opik UI.
- Evals: the user runs `make eval DATASET=…`, gate PASS, cost within budget.

Stopped at: 7.2 and 7.3 done (day-1 Opik check passed on a real search; evals publish to `laburo-match-eval`); pending checks by the user: `make eval DATASET=eligibility` shown in Opik, and `cached_tokens` of `draft_write` with the next letter. Next: 7.4, starting with the prompt-injection postings.
