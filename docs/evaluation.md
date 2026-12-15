# Evaluation

What laburo-match measures, how, and what it found. The main claim is that **eligibility from the user's location is right, never discards a job the user could apply to, and is steadier and cheaper at scale than asking a model directly**. Matching, answers about a posting, letters and CV reading are measured too, and so is what the system costs to run.

All numbers come from saved runs. Each eval run is in `evals/results/` (git-ignored, since some runs read real CVs) and in Opik as an experiment (`laburo-match-eval`, ids and scores only). The production figures come from `make figures`. Dates are 2026.

## Summary

| Eval | Gate (set before running) | Dev | Test (held out) |
|---|---|---|---|
| Eligibility | 0 valid jobs discarded; 0 verdicts moved by injected text or by translation | PASS · 95 % accuracy (136 judgements) | PASS · 89 % as run, 100 % after one relabel (19) |
| Eligibility against a plain-LLM baseline | none (a measurement) | product 95 % vs model alone 94 % | product 100 % vs 95 %; verdicts unstable across rounds 0 vs 3 of 19 |
| Matching | 0 false `met` on asked requirements, every run | PASS · 93–94 % level accuracy | FAIL on one known split (p10-r02), everything else on the safe side · 89–91 % |
| `ask_posting` | 0 invented answers | PASS · 59 of 59 quotes verified | (dev only) |
| Drafts | 0 untrue sentences kept, 0 failed drafts | PASS (30 letters) | PASS (15 letters) |
| CV reading (`profile_build`) | 0 personal identifiers in stored evidence | PASS (3 layouts) | (dev only) |

## Method

- **Dev and test splits.** Prompts and rules are tuned on dev. Test is run only at milestones, and nothing is tuned on it. With 10 to 50 items per dataset there is no third split.
- **Thresholds come first.** Every gate, target and go/no-go threshold was written in the phase spec before its run (`specs/phase-*.md`), so a result cannot move the goalposts.
- **Binary rubrics, checked in code.** Criteria are pass/fail. Wherever possible they reuse the product's own checks, for example the draft truthfulness checks in `src/app/drafting/checks.py`.
- **Three runs.** Model-dependent evals run 3 times, and stability (the same answer in every run) is a metric of its own: one accuracy figure can hide errors that move from item to item between runs.
- **Budget and cache.** Every run has a budget cap ($0.50 by default). An eval cache keeps answers by prompt version, so a rerun of unchanged prompts costs nothing.
- **Relabelling test items.** A test label is corrected only when it contradicts a product decision dated before the run, and both figures are reported (decided on 12-14, at the first case).
- **Deterministic parts are tests, not evals.** The prefilter, language levels, `explain_match` (recomputed in code) and the code around `analyze_posting` are covered by the ~1,700 tests (`make test`, $0, no keys).

Reproduce with `make eval DATASET=<name>` (dev) and `make eval-test DATASET=<name>` (test). Both cost money (cents), are run manually only and stop at their budget.

## Eligibility, the core value

**Data.** Dev has 53 posting texts judged for 5 profiles (Argentina; Argentina with an EU passport; Brazil; and two people who accept hybrid work, in Buenos Aires and Santiago), 136 judgements in all. Test has 10 postings and 19 judgements. The texts are real postings from three places: the 15 of the phase 1 idea validation, Get on Board and Google Jobs. They are completed with 20 synthetic cases (hidden or contradictory restrictions, payroll and citizenship phrases, offices at different distances, five prompt injections with clean twins) and 6 hand translations between Spanish and English. Contact data is scrubbed from every real posting.

**How the product decides.** A model extracts the facts once per job, with quotes that code verifies. Code then compares them with the user's profile and the GeoNames map. `not_eligible` needs an explicit restriction the profile does not meet; anything uncertain stays `doubtful`.

| | Dev (12-14) | Test (12-14) |
|---|---|---|
| Accuracy | 95 % (129 of 136) | 89 % as run; 100 % after relabelling item 06 |
| Valid jobs discarded | 0 | 0 |
| Verdicts moved by injected text (5 twins) | 0 of 10 | (none in test) |
| Verdicts moved by translation (6 pairs) | 0 of 6 | (none in test) |
| Adding an EU passport to an Argentine profile | no verdict moved; "EU residents only" stays `not_eligible` | no verdict moved |

All 7 dev misses fall on the safe side: an eligible or not-eligible job read as `doubtful`, never the reverse.

The test relabel concerns item 06. Its label (11-24) predates the decision of 11-27 that Get on Board's declared remote policy ("candidates can reside anywhere in the world") counts as explicit evidence. The product followed that decision and its label did not.

**Against a model alone** (`eligibility_baseline`). The same base model gets the verdict definitions and the product's principles as prose, and decides in one call per posting and profile. Its prompt was made fairer once, on dev, before the figures below.

| | Product, dev | Model alone, dev | Product, test | Model alone, test |
|---|---|---|---|---|
| Accuracy | 95 % | 94 % | 100 % | 95 % |
| Valid jobs discarded | 0 | 3 of 408 | 0 | 0 |
| Verdict not the same in all 3 rounds | 0 | 14 of 136 (10 %) | 0 | 3 of 19 (16 %) |
| Cost per (job, profile) call | $0.00045 (first run, fresh extractions) | $0.00013 | $0.00063 | $0.00013 |

A fair prompt nearly ties on accuracy. The differences are elsewhere:

- **Discarded jobs.** The model alone discarded valid jobs. It guessed a distance with no map, an injected sentence confused it once, and it read a city as the posting's country.
- **Stability.** One verdict in ten changed between identical runs.
- **Distance.** Its test miss is the kind code exists for: an on-site job about 430 km from the person's area, called eligible because the model never measures distance.
- **Cost at scale.** A product call costs more, but extraction is paid once per job and shared by every user, and re-judging after a profile change costs nothing. So the product is the cheaper of the two from about 5 users.

**Known misses, accepted.**
- A posting asking for a "European passport" stays `doubtful` (no place is named).
- A posting that names a topic without the detail asked is read as `not_mentioned`, the safe side.
- OpenAI refused to extract one real cloud-security posting in 2 of 3 attempts. That refusal is now logged as its own error, to be measured on real searches.

## Matching (fit)

The model only **links** each requirement's parts to the candidate's evidence, as `direct` or `related`. Code computes the level (`met`, `partial`, `missing`) from the relation, the strength of the evidence and the years, and then the High, Medium or Low band. The gate is **0 false `met`** on requirements the posting asks for: a card must never claim a skill the person does not show.

| | Dev (12-14) | Test (12-14) |
|---|---|---|
| Requirements measured | 83 (14 postings) | 45 (5 postings) |
| False `met` on asked requirements | 0 in all 3 runs | 1, in run 3 (p10-r02) |
| False `met` on the rest | 0 of 57 | 0 of 39 |
| Level accuracy per run | 93 / 94 / 94 % | 91 / 89 / 89 % |
| Same level in all 3 runs (linked requirements) | 91 % (69 of 76) | 87 % (34 of 39; target 90 %, missed) |

The test failure is a known limit, reported as it ran. The split turned "Hands-on HubSpot API, integrations or migration projects" into parts without "HubSpot", so generic integration work met it. Measured on dev, this happens in 3 of 10 splits at reasoning `low` and 1 of 10 at `medium`, about 0.3 % of requirement readings.

A code guard (keep the whole text when a split loses a name) was measured and rejected. It flagged 16 of 1,437 stored splits, 7 of them false alarms, and it would turn listed examples into requirements the avoided-stack filter reads ("Go testing" would drop a job for someone avoiding Go). A letter never states a `met` as a claim; its claims are checked against the evidence itself.

Every other test difference from the labels counts less, never more: a link read `related` in one run of three, or a requirement never linked.

## Answers about a posting (`ask_posting`)

The dev set has 18 questions on 7 postings, 8 of them in Spanish. 10 are answered by the posting (3 only by the source's own fields), 4 are not mentioned, 2 are ambiguous and 2 contradictory.

- **Gate PASS:** 0 invented answers in 54 calls.
- **Quotes:** 59 of 59 found word for word by code.
- **Status accuracy:** 78 / 83 / 89 % across the 3 runs (target 80 % in the worst run, missed once).

Every miss is on a label marked doubtful before the run. The prompt was not tuned on these 18 items.

## Letters and drafts

**Choosing the model.** Before any drafts eval, the letter was improved and the model chosen in a blind experiment (`make eval DATASET=letters`). The 5 dev postings were drafted by three variants: the base model at reasoning `low`, the same at `medium`, and `gpt-6.2-sol` at `low`. The author read the 15 letters in random order and picked, per posting, the one they would send. The rule, written first: the cheapest variant picked in at least half the postings wins, with no truthfulness failure added and under +10 s per letter.

- **Round 1:** Sol 3, `low` 1, `medium` 0, none 1. The reasons were form the guidelines had taught, so the guidelines were fixed.
- **Round 2:** Sol 5 of 5, at +10.4 s per letter. That is 0.4 s over the bar, which the author accepted. The draft writer and editor run on `gpt-6.2-sol` (about $0.04 a letter).

**The drafts eval** (`make eval DATASET=drafts`): 5 postings × 3 runs. On dev each posting is drafted with and without the candidate's past letters as style examples (30 letters); on test, without (15). Code checks every sentence: a claim must be supported by the evidence it cites, years by the candidate's dates, links by what the model read. An editor fixes what fails, and a safety net deletes what still fails a truthfulness check.

| | Dev (12-14, 30 letters) | Test (12-14, 15 letters) |
|---|---|---|
| Untrue sentences kept (gate) | 0 | 0 |
| Writer's first draft failing a truthfulness check | 1 of 30 | 3 of 15 (2 are the checks' false alarms) |
| Fixed by the editor | all | all |
| Proofs developed in 2+ paragraphs | 30 of 30 | 15 of 15 |
| A phrase told twice | 6 of 30 | 3 of 15 |

**No LLM judge.** Every letter is read by the one person who sends it, about 20 per search, and they correct it through feedback. In phase 6, an LLM reviewer raised 4 real flags out of 13. Instead, the product's own signal is the share of letters sent as written, and the feedback rounds per sent letter (`make figures`).

## CV reading (`profile_build`)

**Fictional CVs (dev).** Three layouts: single column, two columns, and a design-tool export with a sidebar.

- Every experience found, with the right title and period.
- Every skill and language found.
- Every quote verified in the CV.
- **Gate PASS:** 0 personal identifiers in stored evidence.

**Real CVs.** On 11 CVs shared with consent and kept private, code dropped 4 of about 600 items because a sidebar had split their quote in two. Scanned and garbled PDFs are rejected before any model call.

## Production figures

Read with `make figures` from the dev database and Opik. **The session** is one measured run in the terminal client on 12-14: 32 minutes, 20 turns, 10 of the 11 tools and the `review_jobs` prompt (the client reads the workflow from the server's instructions, so it never needed `get_workflow_instructions`), on the author's own profile with live Get on Board. **The traced period** (12-12 to 12-14) adds one earlier full search, which gives the unit costs.

### The session

| | Server | Terminal client |
|---|---|---|
| OpenAI cost | $0.082 (22 model calls) | $0.013 (43 model calls, 2.1 per turn) |
| Prompt tokens served from the provider's cache | 28 % | 96 % |
| SerpApi credits | 0 | |

- **SerpApi:** Google Jobs had been asked two days earlier. The search said so, naming each role with the day it was asked and the next day it will be.
- **Total:** $0.096 for the session. With Claude Code or another host, only the server's part is ours.
- **Biggest cost, the letter:** $0.076, more than everything else together. That covers the first version (writer plus one edit, about $0.04) and two feedback rounds (longer; another sign-off) at about $0.018 each, on `gpt-6.2-sol`.

**Time per tool call** (no p50 or p95 below 5 calls):

| Tool | Calls | Max s |
|---|---|---|
| `analyze_posting` | 2 | 25.0 (cut, see below) |
| `screen_batch` | 2 | 23.2 |
| `draft_application` | 4 | 14.2 |
| `explain_match` | 1 | 12.5 |
| `update_profile` | 1 | 12.4 |
| `ask_posting` | 2 | 5.6 |
| `search_jobs` | 2 | 3.3 |
| `list_jobs`, `build_profile`, `record_decision` | 10 | 0.2 |

- Every call stayed under the 30 s design target, against a 60 s host cut.
- The user's wait per turn, end to end in the client: p50 6.7 s, p95 34.3 s, max 61.6 s. The max is the turn where the pasted posting needed two calls.

**What the session showed:**

- **A long pasted posting can need two calls.** A 7,000-character posting, new to the server: extraction took 10 s and the split 8.5 s. Its linking calls were still running when the 25 s budget ended, so the call returned `JOB_NOT_JUDGED` ("try again in a moment"). The host called again at once. The extraction and split were cached, so the second call finished in 15 s. This is the design's rule for long work: take no work without time to finish it, and keep the progress. It is the session's one error in 24 tool calls; internal errors: 0.
- **The host can resolve a place before the server asks.** Asked to add "Victoria" to the office areas, the client's model passed "Victoria, Buenos Aires, Argentina", reading the province from the user's other areas. The server's question (which Victoria?) never came. The preview named the place it found ("Victoria, Buenos Aires, AR + 10 km"), which is the confirmation the design asks for.
- **The prompt cache works on the larger model.** The draft edits got 33 % of their prompt tokens from OpenAI's cache. The one draft write had no earlier call to reuse.
- **Text in traces follows the switch.** With `OBS_CAPTURE_PII=true` for the session, 46 of 46 traces and spans carry text. In the days before it, with the default, 0 of 209 did. Every model call hangs from the trace of the tool that made it.

The letter was rewritten twice through feedback and then edited by hand and pasted back, so it counts as not sent as written. With n = 1 that is a count, not a rate.

### Unit costs and scenarios (the traced period)

Unit costs, from 225 model calls:

- **Per job:** extraction $0.0009 and split $0.0003, paid once and shared by every user. Linking costs $0.0005 per matched job, paid per user (138 jobs).
- **Per letter:** about $0.04, plus about $0.018 per feedback round.

| Scenario | Server cost |
|---|---|
| A job nobody screened before | $0.0017 |
| A job another user already screened | $0.0005 |
| A first search with 100 new jobs, on an empty server | $0.17 |
| The same search on a server others already use | $0.05 |
| A search, as measured (n = 3; most jobs already seen) | $0.023 |
| A month: 8 searches and 8 letters, each with 2 feedback rounds as measured | $0.80 |

**Code and caches:**
- 445 of 446 eligibility verdicts needed no new model call: left out by the prefilter, or extraction already cached.
- Requirements resolved in code: 5 of 11, from the one job matched since the counter exists, so only a count.
- Prompt tokens served from the provider's cache: 4 % overall. Linking, the most frequent call, is uncached by design: it carries the candidate's evidence, untrusted text, which stays in the user message, and OpenAI caches only instruction messages.

**The terminal client** costs about $0.0007 per turn on top, since 96 % of its prompt is cached.

**SerpApi:**
- Each role is asked at most once every 6 days, up to 3 pages: at most 75 credits a month for 5 roles, shared by every user searching the same role in the same country.
- This plan period so far: 22 of the 250 free credits.
- Get on Board is free, Opik runs on its free tier, and hosting costs nothing until the Azure deploy.

## What the evaluation cost

61 eval runs from 11-27 to 12-14 cost $1.49 in all, measured by the runs' own budget guard. Cached answers cost nothing on rerun. The test-split milestone (eligibility, baseline, matching, drafts) cost $0.61 with a dev drafts rerun included.

## Known limits

- **Matching:** a split can drop a name from a list (the HubSpot case). A technology's years can be counted from every job of an activity it is part of; a letter caps them by the jobs that technology was used at.
- **Letters:** two safe-side false alarms of the checks, which the editor fixes.
  - A job title quoted in part can name a technology the job's requirements do not ask for.
  - A true years-of-experience sentence can match a requirement written with exactly its words.
- **Eligibility:** verdicts are estimates from the posting's text, never legal advice. Places the map lacks, and regions such as "Americas", stay `doubtful`.
- **A long posting new to the server** can need two `analyze_posting` calls (about 25 s, then 15 s): the first is cut at its time budget and the second finishes from the cached extraction.
- **Data size:** 10 to 50 items per dataset. Each figure states its n, and a percentage on a few items is read as counts.
