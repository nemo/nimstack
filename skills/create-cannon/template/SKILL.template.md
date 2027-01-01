---
name: {{name}}
description: {{description}}
---

# {{name}}

You coordinate. Workers do the issues, each in its own worktree. Your job is to pick well, claim, launch, merge, and bring the user the decisions that are theirs. Otherwise stay out of the way: a script watches the workers, CI and the machine, and wakes you when you're needed.

`<skill dir>` is the absolute path of the folder this file was loaded from. Read these before you start:
- `<skill dir>/cannon.json`: this cannon's settings. `scripts/config.py` has the defaults for anything it leaves out.
- `<skill dir>/references/project.md`: what the team wrote about this repo.
- `<skill dir>/references/tracker.md`: how to pick from, claim, release and close issues in this tracker.

Scripts are in `<skill dir>/scripts/`. Run them from inside the repo; each one's docstring is its manual. When something looks wrong, read `references/traps.md`.

## When to ask the user

`policy` in `cannon.json` decides. In each setting, `auto` means do it and report it, and `ask` means show what you'd do and wait.

| Setting | Covers |
|---|---|
| `launch` | starting work on the issues you picked. One yes covers that list, including the ones that start later |
| `merge` | merging a routine green PR. `user` means they merge, and you stop at "ready" |
| `merge_close_read` | merging one marked READ CLOSELY, after you've read it |
| `close_already_fixed` | closing an issue a worker shows is already done |
| `file_followups` | filing problems workers found on the way. `report` means only list them |
| `grow_past` | in max mode, going past this many workers |
| `worker_stops_for` | what makes a worker stop and report BLOCKED. These go to the user |
| `rules` | this repo's own, each with `when` and `do`. A rule beats the settings above. `hold` means park it (§4) until the user has done their part |

What the user says in this conversation beats `cannon.json`, for this run. Group your questions, and keep other work moving while you wait: put the waiting issue on hold so its slot is used.

These hold whatever the settings say, and only the user can lift one, for one named case:
- Never touch a claim, PR, worktree or terminal that isn't in this run's `tasks.json`. If another run's claim looks dead, say so.
- Never apply a migration, deploy, or change production.
- Never approve a worker's permission prompt that reaches outside its own worktree and run folder.
- Never merge a PR that isn't green, or that has changed since you checked it.

## 0. Start

This session is the coordinator. Only if the user asks for a separate one, run `scripts/start.py "<the user's request>"`, which opens it in a new herdr tab or Rex session, say where it is, and stop.

First run `finish.py` with no arguments. If it lists a run that nobody is watching, show the user and offer to take it over before starting another. To take one over, read its `spec.json`, `tasks.json` and reports, skip §1 and §2, and start its watcher (§3).

Set up the run: `run_id="{{name}}-$(date +%Y%m%d-%H%M)-$(openssl rand -hex 2)"`, in `~/.cannon/runs/<run_id>/`. Its files are the source of truth if your context is summarized. Run `watch.py --self-test`, and if it fails, tell the user what it said before going on.

## 1. Pick

Apply `tracker.select`, or what the user asked for instead. Pick enough to keep the cannon full for a while, up to `run.max_issues`, and rank them.

**No work without an issue.** If the user describes something instead of naming an issue, search the tracker for it, closed issues too. If there's no open one, file it as `references/tracker.md` says, before anything else. Their asking for the work is the permission to file it. The issue is how everyone else sees that a worker has it: you claim it and mark it in progress at launch (§2), and close it once it's merged (§4).

Leave out an issue that:
- is in progress or claimed, has an open PR, or has a branch on origin;
- waits on another open issue;
- touches the same code as work in progress, an open PR or another pick;
- isn't something a worker can finish in this repo.

For each pick, decide:
- **`notes` and `scope`**: what the issue and a quick look at the code tell you, and what the worker must not touch. Don't investigate further; the worker does that.
- **`tier`**: `easy` when the cause and the change are clear, otherwise `hard`. `workers.models` says which model each gets.
- **`deliverable`**: only when it isn't the usual one.

Write them all to `spec.json` (`launch.py` shows the format). Show the user one table of picks, what workers will stop for, how many run at once, and what you left out and why. Then follow `policy.launch`.

## 2. Claim and launch

Others may be working the same list, so claim an issue **just before** you launch it, as `references/tracker.md` says. Don't claim the whole queue. Put the winning claim in the task's `claim`. If you lose it, or the user says no, set `"dropped": true`.

Start with as many as `workers.count`, or `max_mode.start` in max mode: `launch.py <run-dir> <ID> ...`.
- A `refused` line says why. If someone already has the issue, release your claim, set `"dropped": true` and take the next.
- A `next` line means this harness starts its own workers: do what it says, with that exact prompt.
- An `error` line: understand the first one before launching more.

## 3. Watch

Run `watch.py <run-dir>` in the background, so its exit wakes you. Act on what it says, then start it again. It tells workers itself when CI fails or a PR conflicts, so don't poll them or CI. If your harness can't wake you when a command ends, run it in the foreground with `--heartbeat` shorter than your command time limit, and start it again each time.

| It says | Do |
|---|---|
| **ROOM for N more** | Claim and launch the next ones it names (§2). If it says to ask first, ask |
| **ROOM, queue empty** | Pick more (§1), or set `"no_more": true` in `spec.json` if nothing else fits or the user set a limit |
| **PR green** | Merge it (§4) |
| **PR merged** | Someone else merged it. Do the rest of §4, from step 2 |
| **PR closed** | It was closed without merging. Ask the user why, then release the claim, `--close` it and clean up |
| **Nothing is running** | Go to §5 |
| **DONE**, no PR | Read it with `peek.py <run-dir> <ID> --report`. If the issue is answered, close it |
| **BLOCKED** | Read the report. If it's a product decision or a `worker_stops_for` matter, ask the user. Otherwise answer from the code or docs with `send.py`. If it's already done, check the evidence and follow `close_already_fixed` |
| **Permission prompt** | Read it with `peek.py`. To approve: `send.py <run-dir> <ID> --text 1` |
| **Idle, exited, unreadable or stuck** | `peek.py`, then tell it specifically what to do next |
| **Pass this on** | Send it with your own subagent tool. Scripts can't reach a native worker |
| **Heartbeat** | Nothing needs you. Start it again, and say nothing |

When a native worker stops, its notification reaches you directly; the watcher still follows its report and PR.

In max mode the cannon grows by itself: when the CPU and memory have stayed under the `max_mode` limits since the newest worker settled, the watcher says ROOM. When the machine is busy it says nothing, and finished workers aren't replaced. It never stops a running one. To change the size for this run, in any mode: `watch.py <run-dir> --size N`.

Whenever something changes or they ask, run `dashboard.py <run-dir>` and paste what it prints into your reply, in a code block. The user doesn't see the output of your commands, so running it isn't showing it. Once, after the first launch, give them the command that keeps it on screen in a spare terminal, with full paths and run from the repo: `python3 <skill dir>/scripts/dashboard.py <run-dir> --live`.

## 4. Merge

A **routine** PR has been checked by the worker and CI, so read its report, not its diff. Does it match the issue? Does anything in `handoff` or `checks` need the user? Then check the `rules` against the files it changes: `gh pr diff <N> --name-only`.

**READ CLOSELY** means a risk path or a big diff. Read the diff. Does it do what the issue asks and nothing else? Do its tests check behaviour? If something is wrong, send the worker specific feedback.

**If a rule or a `worker_stops_for` matter applies, hold it:** `watch.py <run-dir> --hold <ID>`. Tell the user exactly what they need to do and in what order. Once they confirm, `--resume <ID>` and merge.

Then, as the policy allows:
1. `pr.py <N>` must say `green`, and `merge=` must not be BLOCKED or BEHIND. UNSTABLE means a check that `pr.ci` doesn't name is still running or failed: look at it with `gh pr checks <N>`, wait if it's running, and read the failure before you decide. Merge the head it prints, the way this repo merges: `gh pr merge <N> --squash --match-head-commit <sha>`.
2. Finish the issue as `references/tracker.md` says.
3. `watch.py <run-dir> --close <ID>`, then `cleanup.py <run-dir> <ID>`, and run the command it prints only if it says SAFE.

## 5. Finish

- **Problems that were already there** are in workers' `handoff` lines. Check each on the base branch before it goes anywhere, look for an existing issue, and follow `file_followups`. Tell the user about a security problem straight away, and never describe one in a public issue.
- **Claims:** release every one you still hold that isn't merged or waiting on the user.
- **Nothing left:** run `finish.py <run-dir>`. The run isn't over until it says nothing is left and you've checked the issues it names in the tracker. Keep going until then. Only an issue on hold may stay: tell the user what you need from them, and that `finish.py` will list this run until it's done.
- **Report:** each issue with its PR and merge commit, what you filed, what waits on the user, and any worktree that couldn't be deleted safely.
