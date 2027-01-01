---
name: naming
description: Explore names for a company, product or brand with many models at once, then check which .com domains are free or buyable and run a USPTO trademark search on the best ones. Use when the user wants name ideas checked against domain availability, asks to "find a name", "name this company", or run a naming exploration, brief or shortlist.
---

# naming

A cost-capped pipeline in `tool/`, next to this file.
Roughly a dozen OpenRouter models propose naming angles and then generate names for each one.
The tool filters them and checks every `.com` (RDAP plus Fastly Domain Research, covering
premium and aftermarket prices). A judge model scores the survivors, two "more like these"
rounds refine the list, and the top names get a USPTO search. The output is a run folder with
`report.html` (tiers: available, buyable with price, trademark conflicts, taken) and `results.csv`.

`tool/README.md` has the full pipeline and budget rules. Read it only when you need detail
beyond this file.

`<skill dir>` below is the absolute path of the folder containing this `SKILL.md`. It depends on where the skill is installed (user level or inside a project), so fill it in from the path this file was loaded from.
Run the commands from the user's project, not from the skill folder.

## One-time setup

```bash
T="<skill dir>/tool"
[ -d "$T/node_modules/yaml" ] || (cd "$T" && npm ci --omit=dev)
ls ~/.config/naming/.env
```

The tool needs Node 22.18+ (it runs TypeScript directly). Keys are read from `./.env` first,
then `~/.config/naming/.env` (override the folder with `NAMING_HOME`):

- `OPENROUTER_API_KEY` (required)
- `FASTLY_API_KEY` (required). Domain Research must be enabled on the Fastly account. It is
  free for the first 10,000 requests a month per request type.
- `SIGNA_API_KEY` (optional). Without it, the USPTO search uses the tmsearch.uspto.gov backend.

If the keys are missing, ask the user to put them in `~/.config/naming/.env`, using
`<skill dir>/tool/.env.example` as the template. Never ask them to paste keys into the chat.

## Workflow

1. **Gather context before writing the brief.** Read what the user points you to: their
   description, websites, docs, meeting notes. Pull out who the customer is, what the company
   does, the vibe or metaphors they like, names they admire, and names or words to stay away
   from (including the old brand, competitors and sibling brands).

2. **Write the brief** as `briefs/<slug>.md` in the current project, or in a folder the user
   names. Start from `<skill dir>/tool/examples/brief.example.md`. YAML frontmatter, then short prose:

   | Field | Default | Notes |
   | --- | --- | --- |
   | `title` | required | Used for the run folder name. |
   | `costLimitUsd` | 5 | Hard cap on OpenRouter spend. Real spend usually lands at 40–70% of it. |
   | `trademarkClasses` | inferred | Nice classes, e.g. `[35, 42]` for a marketing agency with software. |
   | `avoid` | `[]` | **Substring** filter: `ai` would kill "raintree", `pear` would kill "pearl". Use only distinctive words here and put softer avoids in the prose. |
   | `minLength` / `maxLength` | 4 / 12 | Letters, a–z only. |
   | `maxDomainChecks` | 1500 | Raise to about 6000 for a real run, or most names never get checked. |
   | `refineRounds`, `refineTopN` | 2, 15 | |
   | `trademark.topN` | 30 | How many top names get a USPTO search. |
   | `judgeWeights`, `roster` | see example | Rarely changed. |

   Keep the prose short: who we are, who we serve, what we do, the vibe, what the name should
   convey, what to avoid, and names we like the feel of.

3. **Show the brief to the user and wait for alignment before spending money.** Name the
   choices they may want to change: the vibe, the length cap, the avoid list and the budget.

4. **Preview the plan.** It spends nothing:
   `node "<skill dir>/tool/bin/naming.mjs" plan briefs/<slug>.md`.
   It prints the roster, the budget split and the matrix size.

5. **Run it in the background.** A $10 run takes about 25 minutes.

   ```bash
   mkdir -p runs
   node "<skill dir>/tool/bin/naming.mjs" run briefs/<slug>.md --out runs > runs/<slug>.log 2>&1
   ```

   - `--cost <usd>` overrides the brief's cap.
   - If a run stops on the cap, a crash or Ctrl-C, continue it with
     `node "<skill dir>/tool/bin/naming.mjs" resume runs/<dir>`. It reuses every saved phase, and you may raise `--cost`.
   - `--mock` runs the whole pipeline with fake providers: no keys, no spend.

6. **Report back.** Read `results.csv`. Its columns include `tier`, `judge_total`, `price`,
   `tm_level` and `judge_rationale`. Give the user:
   - the top available names with their scores,
   - the buyable names under a price they would accept,
   - trademark conflicts to drop and flags to review,
   - spend against the cap, the number of names checked, and any models that dropped out.

   Then open `report.html` (`xdg-open` on Linux, `open` on macOS). Offer a follow-up run that
   pushes in whatever direction the results under-served, for example shorter coined names when
   the list skews to compounds.

## Notes

- Trademark results are a screen, not legal clearance. Say so when recommending a name.
- Some models occasionally run out of tokens or time out. After two failures the tool drops
  that model and continues. Mention it, but it is not a reason to rerun.
- Domain verdicts are cached for 7 days and trademark results for 30 days, in
  `~/.config/naming/cache`. Repeat runs re-check little.
