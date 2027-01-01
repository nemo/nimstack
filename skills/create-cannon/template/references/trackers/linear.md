# Linear

Use the Linear MCP tools. `cannon.json` `tracker.select` says what to pick; `tracker` may also name the team, labels and states. Otherwise use the team's own In Progress and Done states.

## File

When the user asks for work that has no issue: create one in the team, in Backlog or the team's own unstarted state, with the labels `tracker.select` looks for. Say what's wrong or wanted, what you know (and whether anyone has confirmed it), and what done looks like. Then claim it like any other.

## Claim

1. Read the issue. If it has been started or closed, skip it.
2. Comment, with this exact first line:
   ```
   cannon:claim run=<run_id> prev_state=<its current state>
   ```
3. Move it to In Progress.
4. Read all its comments again. **The earliest active claim owns the issue.** A claim is active unless it has a `cannon:release` reply, or was made before the issue last entered a backlog, triage or unstarted state.
   - It's yours: put the comment's id in the task's `claim`.
   - It isn't: reply `cannon:release run=<run_id> reason=lost-claim-to-<owner>` to your own comment, leave the state alone, and take another issue.

If the repo also has an older tool that claims issues its own way, `project.md` says so: count its claims too.

## Release

Reply `cannon:release run=<run_id> reason=<why>` to your claim. Then put the issue back in `prev_state`, if nobody else has claimed it.

## Done

After the merge, set the issue to Done and attach the PR. Linear's GitHub integration often does neither, so check.

## Branch name

Use the issue's own `gitBranchName`.
