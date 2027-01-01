#!/usr/bin/env python3
"""Say which workers' worktrees are safe to delete, and print the command for each. Deletes nothing.

  cleanup.py <run-dir> [ID ...]

SAFE means every commit is on origin or in a merged PR, and the only local changes are files named
in cannon.json `cleanup_ignore`, which installs rewrite.
"""
import fnmatch
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as settings  # noqa: E402
import workers  # noqa: E402


def check(config, t, path):
    """What would be lost by deleting this worktree, as a list."""
    def git(*args):
        return settings.run(['git', '-C', path, *args])
    lost, head = [], git('rev-parse', 'HEAD').stdout.strip()
    git('fetch', '-q', 'origin')
    unpushed = git('rev-list', '--count', 'HEAD', '--not', '--remotes=origin')
    if unpushed.returncode or unpushed.stdout.strip() != '0':
        # A squash merge with branch deletion leaves no remote ref, but the merged PR has the head.
        merged = settings.run_json(['gh', 'pr', 'list', '--repo', config['repo'], '--head', t['branch'], '--state', 'merged', '--json', 'headRefOid']) or []
        if head not in {p['headRefOid'] for p in merged}:
            lost.append(f"{unpushed.stdout.strip() or '?'} commits not on origin")
    status = git('status', '--porcelain')
    changed = [line[3:] for line in status.stdout.splitlines()]
    lost += [f for f in changed if not any(fnmatch.fnmatch(os.path.basename(f), g) for g in config['cleanup_ignore'])]
    return lost if not status.returncode else ['git status failed']


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    config, r = settings.load(), settings.Run(args[0])
    for t in r.pick(args[1:]):
        path = workers.worktree(t['branch'])
        if not path:
            print(f"{t['id']}: no worktree has {t['branch']} (already deleted?)")
            continue
        if workers.observe(r, t)[0] == 'working':
            print(f"{t['id']}: KEEP, it is still working")
            continue
        lost = check(config, t, path)
        print(f"{t['id']}: KEEP, would lose: {', '.join(lost[:8])}" if lost else f"{t['id']}: SAFE\n  {workers.delete_command(t, path)}")


if __name__ == '__main__':
    main()
