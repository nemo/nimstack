# naming-tool

Generates company name candidates from many models through OpenRouter, then checks
whether each `.com` can be registered or bought, scores the survivors, and runs a
USPTO trademark search on the best ones. Every run stays inside a dollar cap you set.

## Setup

```sh
npm install
mkdir -p ~/.config/naming
cp .env.example ~/.config/naming/.env   # OPENROUTER_API_KEY, FASTLY_API_KEY, optional SIGNA_API_KEY
```

Keys are read from `./.env` first, then `$NAMING_HOME/.env` (default `~/.config/naming/.env`).
The domain and trademark cache lives in `$NAMING_HOME/cache`, so it survives reinstalls.

Fastly's Domain Research API (the former Domainr) must be enabled on your Fastly account
(Products page). Each request type is free for the first 10,000 requests a month.

## Use

```sh
node bin/naming.mjs init my-brief.md        # example brief to edit
node bin/naming.mjs plan my-brief.md        # roster, budget split, matrix size; spends nothing
node bin/naming.mjs run my-brief.md         # full run → runs/<timestamp>-<title>/report.html
node bin/naming.mjs resume runs/<dir>       # continue after the cap, a crash or Ctrl-C
node bin/naming.mjs run my-brief.md --mock  # whole pipeline with fake providers, no keys
```

Options: `--cost <usd>` overrides the brief's cap (a resume may raise it), `--full-matrix`
puts every model on every angle, `--out <dir>` changes where run folders go.

## Pipeline

1. **Angles.** Every roster model proposes naming angles; the judge model merges near-duplicates
   (keeping who proposed what) and six built-in seed angles are always added.
2. **Plan.** From live OpenRouter prices, the planner sizes the angles × models matrix to fit the
   fan-out budget. Every angle gets at least two models, including a non-Claude model and one that
   didn't propose it; leftover money adds the least-used, cheapest models.
3. **Fan-out.** Every planned cell runs in parallel and returns about 20 names.
4. **Filter.** Normalize, dedup (counting how many models produced each name), keep a–z within the
   length bounds, and drop the brief's `avoid` terms.
5. **Domains (.com only).** RDAP (free) for every name; names RDAP doesn't know get a Fastly
   *precise* check (catches premium and reserved names); registered names get a Fastly *estimate*
   check for aftermarket offers. Results are cached for 7 days across runs and capped by
   `maxDomainChecks` (70% for the first pass, the rest for refine rounds; highest-consensus names first).
6. **Judge.** The judge scores available and buyable names 1–10 on fit, memorability, radio test
   and distinctiveness (weighted total), and flags resemblance to known brands.
7. **Refine.** The top names seed "more like these" rounds that also see what was taken.
8. **Trademarks.** The top `trademark.topN` names are searched for live US marks in the brief's
   classes (inferred by the judge if blank): Signa when `SIGNA_API_KEY` is set, otherwise the
   undocumented tmsearch.uspto.gov backend. A live identical mark in a target class moves a name
   to the conflict section; other live hits are flagged. This is not legal clearance.
9. **Report.** `report.html` (tiers: available, buyable with price, trademark conflicts, taken) and
   `results.csv`.

## Budget

`costLimitUsd` is a hard cap on OpenRouter spend. Phases get 5% angles, 60% fan-out, 7.5% initial
judging and 27.5% split across refine rounds (each generates and judges); unspent money rolls forward.
Each call reserves an upper-bound estimate (prompt plus full `max_tokens`) before it starts and
settles the real cost OpenRouter reports, so the cap holds even with calls in flight. When a phase
runs out it stops cleanly and the report is still written. Domain and trademark checks are limited
by count, not dollars.

## Run folder

`brief.md`, `roster.json`, `angles.json`, `plan.json`, `cells.json`, `refineN-*.json`,
`domains.json`, `judge.json`, `classes.json`, `trademarks.json`, `calls.jsonl` (every LLM call
with its cost), `state.json`, `report.html` and `results.csv`. A resume reuses every saved phase and only
redoes unfinished work.

## Development

```sh
npm test            # vitest
npm run typecheck
```
