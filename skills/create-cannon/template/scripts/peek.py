#!/usr/bin/env python3
"""Read workers without disturbing them.

  peek.py <run-dir> [ID ...] [--lines 30]   # the last lines of each worker's terminal or log
  peek.py <run-dir> ID ... --report         # its whole report
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as settings  # noqa: E402
import workers  # noqa: E402


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    lines = 30
    if '--lines' in args:
        at = args.index('--lines')
        lines = int(args[at + 1])
        del args[at:at + 2]
    r = settings.Run(args[0])
    for t in r.pick([a for a in args[1:] if a != '--report']):
        print(f"===== {t['id']} =====")
        if '--report' in args:
            report = r.report(t['id'])
            print(report['text'] if report else '(no report yet)')
        elif t['backend'] == 'native':
            print('(a native worker: read it with your own subagent tools)')
        else:
            text = workers.read(r, t, 1200)
            print('(unreadable: terminal closed?)' if text is None else '\n'.join([x.rstrip() for x in text.splitlines() if x.strip()][-lines:]))


if __name__ == '__main__':
    main()
