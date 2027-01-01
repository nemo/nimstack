# Traps

Each of these fails silently or looks like something else. The scripts handle the ones they can.

**Workers**
- **Permission prompts appear even with permissions bypassed**, for example for `rm` on a path built from a variable. The worker looks idle until someone answers. A headless worker can't be asked, so the call is refused and it carries on or reports BLOCKED.
- **Grey text in a worker's prompt box is Claude Code's suggestion.** Nobody typed it.
- **Claude Code sometimes shows a tip with a numbered menu**, such as "Teach auto mode about your environment?". It isn't a permission prompt, and Enter says yes to it. `send.py` closes it first.
- **"How is Claude doing this session?" doesn't block a worker.** Don't send it a digit: that answers the survey.
- **A headless worker can't be interrupted.** A message waits for its turn to end.
- **Each worker loads your whole MCP setup** unless `workers.mcp_config` names a smaller one. Keep the tracker in it if workers reach the tracker that way.
- **A worker on Codex in guarded mode can write to its worktree, this repo's `.git` and its own run folder.** An install that writes elsewhere, such as a global cache, fails.

**Terminals**
- **Pass `--cwd` to herdr worktree commands.** Without it they act on whichever workspace has focus, which may be another repo.
- **Never run `herdr server stop`**, or close a pane or session this run didn't start. Every other workspace lives in that server.
- **Two different tools are called `rex`.** The terminal is the one that sets `REX_BLOCK`.
- **Workspace, pane and session ids mean something only on the machine that made them.**

**GitHub**
- **A conflicted PR gets no CI**, so waiting never helps it.
- **`action_required` means the run never started.** Find out who or what pushed, then approve it: `gh api -X POST repos/<owner>/<repo>/actions/runs/<id>/approve`.
- **`gh pr list --json files` and `gh pr view --json files` stop at 100 files**, so a PR that big is always read closely.

**Merging**
- **Merging before a migration is applied can break production**, because the new code may read a column that isn't there yet.
- **Two green PRs can still break each other.** After merging one, the others' CI ran against an older base. If they touch the same area, have the worker merge the base again first.

**Max mode**
- **It counts everything on the machine, not just workers.** Your own build or a video call also holds it back, which is the point.
- **API rate limits don't show up in CPU or memory.** If workers report rate limit errors, lower the size: `watch.py <run-dir> --size N`.
