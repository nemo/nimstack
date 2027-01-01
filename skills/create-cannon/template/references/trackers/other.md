# Another tracker

`references/project.md` says how to reach this tracker: which tool or command reads, comments on and moves an issue, and what its states are called. If it doesn't, work that out with the user once and write it there.

The rules are the same everywhere.

## File

When the user asks for work that has no issue, create one in the state that means "not started", so that `tracker.select` would find it. Say what's wrong or wanted, what you know (and whether anyone has confirmed it), and what done looks like. Then claim it like any other.

## Claim

1. Read the issue. If it has been started or closed, skip it.
2. Leave a comment whose first line is `cannon:claim run=<run_id> prev_state=<its current state>`.
3. Move it to the state that means "being worked on".
4. Read its comments again. **The earliest active claim owns the issue.** A claim is active unless a later comment releases it, or the issue went back to an unstarted state after it. If it's yours, put the comment's id in the task's `claim`. If not, release your own claim, leave the state alone, and take another issue.

If the tracker has no comments, such as a file of tasks in the repo, a claim is a line in that file, committed and pushed to the base branch before you launch. Whoever's push is refused lost. Use the commit's sha as the `claim`.

## Release

Comment `cannon:release run=<run_id> reason=<why>`, then put the issue back where it was, if nobody else has claimed it.

## Done

After the merge, move the issue to done and link the PR.
