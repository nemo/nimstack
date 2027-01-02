# nimstack

My agent skills, installable on any machine with the [`skills` CLI](https://github.com/vercel-labs/skills).

## Install

Everything, for Claude Code and Codex, user-wide:

```sh
curl -fsSL https://raw.githubusercontent.com/nemo/nimstack/main/install.sh | bash
```

Options:

```sh
curl -fsSL .../install.sh | bash -s -- --project     # into the current project only
curl -fsSL .../install.sh | bash -s -- --dry-run     # print the commands, install nothing
NIMSTACK_AGENTS="claude-code cursor" bash install.sh # other agents
```

Just the skills that live in this repo:

```sh
npx skills add nemo/nimstack -g --all
```

Into a project from the lock file (pinned to exact commits): copy `skills-lock.json` into the project root, then run `npx skills install -a claude-code codex`. Without `-a`, the skills can land only in `.agents/skills`, where Claude Code doesn't look.

Update later with `npx skills update -g`.

## What's in it

| Where | Skills |
| --- | --- |
| `skills/` (mine) | `arena` (my version of pstack's), `ask-me` (resolves open decisions with multiple-choice questions), `pstack-claude-code` (maps pstack's Cursor names to Claude Code), `create-cannon` (creates a project skill that works through a repo's issues in parallel, one agent and worktree per issue, in herdr, Rex, Claude Code subagents or headless `claude`/`codex`; its tests are `python3 skills/create-cannon/scripts/test_cannon.py`), `clean-up-worktree` (tears down a merged herdr or Rex worktree), `naming` (multi-model company naming with .com and USPTO checks; bundles its tool in `skills/naming/tool`, keys in `~/.config/naming/.env`), `scalable` (fixes root causes and pushes hot paths toward hardware limits, keeping only measured gains), `tighten-up` (cuts abstractions, branches and LOC by 2-4x with strict types) |
| [pstack](https://github.com/cursor/plugins/tree/main/pstack) | architect, how, why, blast-radius, correct, bro, ketchup, ketchup-video, unslop, statechart, principle-separate-before-serializing-shared-state, create/maintain-verification-skill, create/maintain-formal-verification-skill |
| [mattpocock/skills](https://github.com/mattpocock/skills) | implement, tdd, codebase-design, domain-modeling, grill-me, grilling, wayfinder, writing-for-agents, matt-code-review (`code-review`, renamed) |
| other | goalcraft (grp06/goalcraft), find-skills (vercel-labs/skills), html-plan ([anthropics/claude-plugins-community](https://github.com/anthropics/claude-plugins-community/tree/main/html-plan)) |

## Changing the set

- **Add or remove an upstream skill:** edit `skills.txt` and the table above, then run `python3 scripts/lock.py --upstream`.
- **Make one of my own, or fork an upstream one:** put it in `skills/<name>/SKILL.md` and drop it from `skills.txt`. Commit it, then run `python3 scripts/lock.py` and commit `skills-lock.json`. A push with a stale lock is refused by the pre-push hook (`git config core.hooksPath .githooks`) and fails CI.
- **Refresh the upstream entries in the lock file:** `python3 scripts/lock.py --upstream`. `.github/workflows/refresh-locks.yml` runs it every Monday and opens a PR when an upstream skill's content has changed. Run it sooner with `gh workflow run refresh-locks.yml`.
