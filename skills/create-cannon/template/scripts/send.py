#!/usr/bin/env python3
"""Give workers a message from the coordinator.

  send.py <run-dir> ID [ID ...] --text "COORDINATOR: ..."
  send.py <run-dir> --all --text "COORDINATOR: ..."        # every worker still running

It goes as one paragraph. Start it with "COORDINATOR:" so the worker knows who is speaking. A
single digit answers a permission menu ("1" is yes). A headless worker gets it when its current
turn ends, or at once if it has stopped.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as settings  # noqa: E402
import workers  # noqa: E402


def main():
    args = sys.argv[1:]
    if len(args) < 4 or '--text' not in args:
        raise SystemExit(__doc__)
    at = args.index('--text')
    text, rest = args[at + 1], args[1:at] + args[at + 2:]
    config, r = settings.load(), settings.Run(args[0])
    if not rest:
        raise SystemExit('name the workers, or pass --all')
    failed = False
    for t in r.active() if rest == ['--all'] else r.pick(rest):
        ok, detail = workers.send(config, r, t, text)
        failed |= not ok
        report = r.report(t['id'])
        if ok and report and report['kind'] == 'BLOCKED':
            # Answered: put it aside, so the watcher expects a new report instead of trusting this one.
            path = r.task_file(t['id'], 'report.md')
            os.replace(path, path.replace('report.md', 'report.answered.md'))
        print(f"{t['id']}: {detail if ok else 'FAILED: ' + detail}")
    raise SystemExit(1 if failed else 0)


if __name__ == '__main__':
    main()
