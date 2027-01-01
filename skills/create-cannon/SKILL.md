---
name: create-cannon
description: Create a cannon, a skill inside the current repo that works through its issues in parallel, one agent per issue, each in its own worktree. Sets up where issues come from and which to pick, how many workers run (a number, or as many as the machine can take), where they run (herdr, Rex, Claude Code's own subagents, or headless claude or codex), and when to ask the user. Also changes or updates an existing cannon. Only when the user invokes /create-cannon.
disable-model-invocation: true
---

# create-cannon

You set up one cannon for this repo, then stop. The result is a project skill, `.claude/skills/<name>/`, that the user runs later with `/<name>`. It has its own copy of everything, so teammates don't need this skill. A repo can have several, such as one for bugs and one for dependency upgrades.

`<skill dir>` is the absolute path of the folder this file was loaded from.

If the user wants to change an existing cannon, see the end.

## 1. Look first

Find out what you can, so that you only ask what is the user's to decide:
- **Repo:** `gh repo view --json nameWithOwner,defaultBranchRef,visibility,viewerPermission,mergeCommitAllowed,squashMergeAllowed`. Workers push branches to this repo, so without write access a cannon can't work here (it doesn't use forks): say so and stop. If the base branch needs signed commits, check that signing is set up and doesn't ask for anything. Check whether git ignores `.claude/`, which would keep the cannon on this machine.
- **Tracker:** what CLAUDE.md, AGENTS.md or CONTRIBUTING.md say, issue ids in recent branches and commits, whether `gh issue list` has anything, and which tracker tools you have. Look at its real labels, states and projects, so the filter you suggest matches something. Read `<skill dir>/template/references/trackers/` `linear.md`, `github.md` or `other.md` before you write a filter. On a public GitHub repo it decides which issues are safe to pick.
- **CI:** the checks on a few recent merged PRs (`gh pr list --state merged --limit 5 --json statusCheckRollup`), and which are required.
- **Setup:** what a fresh worktree needs before tests run: install commands, `.env` files, submodules.
- **How work is done here:** a skill or document a worker should follow, and what it says never to do.
- **Risky paths:** migrations, auth, billing, CI and infrastructure.
- **Where workers can run:** `HERDR_ENV=1` means herdr, `REX_BLOCK` means Rex, `CLAUDECODE=1` means Claude Code.

## 2. Ask

Ask in as few rounds as you can, with multiple choice where the harness has it. Put your suggestion first, and say what you found that led to it. Cover:

1. **What it works on**, and so its name and the exact filter. Say how many issues match right now.
2. **How many workers.** A number, or `"max"`: start small, and add workers while the CPU and memory have room, up to a ceiling. In max mode, also ask for the ceiling.
3. **Where they run**, as an order of preference; the first that works in a session is used.

   | | What you get |
   |---|---|
   | `herdr`, `rex` | A terminal per worker that you can watch and type in |
   | `native` | Claude Code's own subagents, each in its own worktree. Nothing to install, but they end with the session |
   | `headless` | `claude -p` or `codex exec` in the background. Works anywhere. You follow them through a log |

4. **What workers may do without asking.** Say plainly that they run unattended, on text other people wrote. `guarded` is Claude Code's auto mode, or Codex's sandbox with network access. `bypass` removes the prompts and the sandbox. Suggest `guarded`, above all on a public repo.
5. **When to ask them.** Go through the `policy` settings below, and ask whether this repo needs rules of its own, such as "a PR with a migration waits until I've applied it".

Don't ask about the rest. Choose it, and show it in the summary.

## 3. Write it

Write the settings to a file in a temporary folder. Leave out anything that is the default; those are in `<skill dir>/template/scripts/config.py`.

```json
{
  "name": "bug-cannon",
  "description": "Fix a batch of bugs from <tracker> in parallel, one worker per issue. Use when the user says \"bug-cannon\" or asks to burn down the bug backlog.",
  "repo": "owner/name",
  "base_branch": "main",
  "tracker": {"kind": "linear", "select": "Team ABC, label Bug, in Backlog or Todo, no project. Highest priority first, then oldest.", "team": "ABC"},
  "workers": {
    "backends": ["herdr", "rex", "native", "headless"],
    "harness": "auto",
    "count": "max",
    "models": {"claude": {"easy": "sonnet", "hard": "opus"}},
    "effort": null,
    "permissions": "guarded",
    "mcp_config": null,
    "args": [],
    "setup": ["ln -s \"$CANNON_MAIN/.env\" .env", "npm ci"]
  },
  "max_mode": {"start": 2, "ceiling": 10, "cpu_busy_below": 75, "memory_free_above": 20, "settle_seconds": 240},
  "run": {"max_issues": null},
  "policy": {
    "launch": "ask",
    "merge": "ask",
    "merge_close_read": "ask",
    "close_already_fixed": "ask",
    "file_followups": "ask",
    "grow_past": null,
    "worker_stops_for": ["a database migration", "a breaking API change"],
    "rules": [{"when": "the PR adds a migration", "do": "hold"}]
  },
  "brief": {
    "procedure": "Follow docs/contributing.md.",
    "deliverable": "an open PR that resolves the issue, with tests for what changed",
    "never": ["Never commit generated files in dist/."]
  },
  "pr": {"ci": ["test", "lint"], "risk_paths": ["db/migrations/*", "*/auth/*"], "large_lines": 300},
  "cleanup_ignore": ["package-lock.json"]
}
```

- `tracker.kind` is `linear`, `github` or anything else. For anything else, how to reach it goes in `references/project.md`. `select` is read by an agent, so plain words or a query both work. If it's a query, keep the query apart from the prose, so it can be run as it is. Any other key under `tracker` is a note to the coordinator.
- `harness` is the agent CLI workers run on: `auto` (the coordinator's own), `claude`, `codex` or `pi`. `models` is by harness. Without one, workers use that CLI's default.
- `policy` values are `ask` or `auto`; `merge` and `merge_close_read` can also be `user` (they merge), and `file_followups` can be `report` (only list them). A rule's `do` is `auto`, `ask` or `hold`.
- `mcp_config` names a file of MCP servers, kept beside `cannon.json`. Claude workers then load only those, so include the tracker's.
- `setup` runs in each new worktree, and stops at the first command that fails. `CANNON_MAIN` is the main checkout.
- `procedure` should name a file by path. A worker may be a different CLI from the one that knows your skills by name.
- `pr.ci` is `"any"` (everything that reports must pass), `"none"`, or the checks or workflows that must. Name them if the repo has checks that are always red or don't matter. Names must match exactly, and must run on every PR: one with a path filter leaves some PRs waiting forever. Include security scans such as CodeQL if they run on every PR.
- If a rule depends on what a PR changes, add those paths to `risk_paths` too, so the diff gets read.
- In path patterns `*` also matches `/`, so `*/auth/*` covers any depth below the top level. One starting with `!` takes paths back out: `!*.test.ts`.

Show the user a short summary in words, not the JSON: what it picks, how many at once, where, with what permissions, and when it will ask. Once they agree:

```bash
python3 "<skill dir>/scripts/create.py" <settings.json>
```

It also links the skill from `.agents/skills/`, where Codex looks. Then put what the settings can't say in `.claude/skills/<name>/references/project.md`.

## 4. Check it

The scripts are in `.claude/skills/<name>/scripts/`. From the repo:
1. `watch.py --self-test`.
2. Run the filter for real, and show the user the top few issues it would pick. If they look wrong, fix `select`. One that may already be fixed is fine: the worker checks that first.
3. Write a one-task `spec.json` in a temporary folder for the first of them (the format is at the top of `launch.py`), and read what `launch.py <folder> --dry-run <ID>` prints, as the worker would. It starts nothing and claims nothing.
4. Try the `setup` commands in a throwaway worktree, with `CANNON_MAIN` set, and remove it afterwards. Every worker depends on them.
5. `pr.py <number>` on a recently merged PR. It should say `CI=green`. If it says `pending` and names a check, that name in `pr.ci` is wrong.

Tell the user how to run it, and that the first run is best kept small. Leave committing to them unless they ask, and don't start the cannon.

## Changing one

- **A setting:** edit its `cannon.json`, then run any of its scripts, which check it. After changing `name`, `description` or `tracker.kind`, also run the update below.
- **A newer version of this skill:** `python3 "<skill dir>/scripts/create.py" --update <name>`. It keeps `cannon.json` and `project.md`. If it says a file was edited, show the user the difference and move the edit into one of those two before using `--force`.
