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

_To be completed after the measured session (end of phase 7): one session in the terminal client covering every tool, read with `make figures --since <start>`._

The session will fill in:

- Server cost per model task and per tool.
- Cost of a search (the first and a repeated one) and per job.
- Share of eligibility verdicts with no new model call; share of requirements resolved by code or by the link cache; share of cached prompt tokens.
- Tool times (p50, p95, max) against the 60 s host cut.
- The terminal client's orchestration cost per turn.
- SerpApi credits used.
- Letters sent as written, and feedback rounds per sent letter.
- A typical month's cost.

**First reading** (12-12 to 12-14, before the session: one search, n = 1, not yet representative):

- One search judged 442 jobs and cost $0.07 on the server: 296 left out by the prefilter, 146 with cached extractions, 200 linking calls.
- All 203 model calls hang from their tool's trace.
- 0 of 209 traces and spans carry text (the default, without `OBS_CAPTURE_PII`).
- The slowest tool call took 15.4 s.
- The whole evaluation so far is 61 saved eval runs, $1.49 in all.

## What the evaluation cost

61 eval runs from 11-27 to 12-14 cost $1.49 in all, measured by the runs' own budget guard. Cached answers cost nothing on rerun. The test-split milestone (eligibility, baseline, matching, drafts) cost $0.61 with a dev drafts rerun included.

## Known limits

- **Matching:** a split can drop a name from a list (the HubSpot case). A technology's years can be counted from every job of an activity it is part of; a letter caps them by the jobs that technology was used at.
- **Letters:** two safe-side false alarms of the checks, which the editor fixes.
  - A job title quoted in part can name a technology the job's requirements do not ask for.
  - A true years-of-experience sentence can match a requirement written with exactly its words.
- **Eligibility:** verdicts are estimates from the posting's text, never legal advice. Places the map lacks, and regions such as "Americas", stay `doubtful`.
- **Data size:** 10 to 50 items per dataset. Each figure states its n, and a percentage on a few items is read as counts.
