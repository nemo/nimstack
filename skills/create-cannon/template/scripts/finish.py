#!/usr/bin/env python3
"""What still has to be done before a run is over.

  finish.py <run-dir>   # what is left in this run; exits 1 while anything is
  finish.py             # this cannon's runs on this machine that were never finished

It sees this machine, not the tracker, so it ends by naming the issues to check there.
"""
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as settings  # noqa: E402
import workers  # noqa: E402


def left(r):
    """One line per thing nobody has wrapped up yet."""
    state, out, launched = r.state(), [], {t['id'] for t in r.tasks()}
    for t in r.tasks():
        flags = state.get(t['id'], {})
        if flags.get('held'):
            out.append(f"{t['id']}: on hold until the user has done their part")
        elif not flags.get('closed'):
            out.append(f"{t['id']}: not closed. Merge or settle its PR, finish its issue, then watch.py --close")
        elif workers.worktree(t['branch']):
            out.append(f"{t['id']}: its worktree is still there. Run cleanup.py")
    return out + [f"{t['id']}: claimed but never launched. Launch it, or release the claim and set \"dropped\": true"
                  for t in r.spec().get('tasks', []) if t.get('claim') and not t.get('dropped') and t['id'] not in launched]


def unfinished(config):
    """[(run, what is left)] for this cannon in this repo, newest first."""
    out = []
    for path in sorted(glob.glob(os.path.join(settings.HOME, 'runs', '*')), reverse=True):
        if re.match(re.escape(config['name']) + r'-\d{8}-', os.path.basename(path)) and os.path.exists(os.path.join(path, 'spec.json')):
            r = settings.Run(path)
            if all(t.get('repo', config['repo']) == config['repo'] for t in r.tasks()):
                out.append((r, left(r)))
    return [(r, lines) for r, lines in out if lines]


def main():
    if len(sys.argv) > 2 or sys.argv[1:2] == ['--help']:
        raise SystemExit(__doc__)
    config = settings.load()
    if len(sys.argv) == 1:
        runs = ['\n  '.join([f'{r.dir} ({r.watched()})', *lines]) for r, lines in unfinished(config)]
        print('\n\n'.join(runs) or 'No unfinished runs.')
        return
    r = settings.Run(sys.argv[1])
    lines = left(r)
    if lines:
        raise SystemExit('Not over yet:\n  ' + '\n  '.join(lines))
    print('Nothing is left on this machine. In the tracker, check that each of these is done or its claim released: '
          + (', '.join(t['id'] for t in r.spec().get('tasks', []) if t.get('claim')) or 'none'))


if __name__ == '__main__':
    main()
