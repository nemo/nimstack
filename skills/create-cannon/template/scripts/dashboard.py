#!/usr/bin/env python3
"""One line per worker, and how busy the machine is.

  dashboard.py <run-dir>               # once
  dashboard.py <run-dir> --live [15]   # redrawn every 15 seconds, for a spare terminal; Ctrl-C ends it
"""
import os
import shutil
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as settings  # noqa: E402
import pr  # noqa: E402
import resources  # noqa: E402
import workers  # noqa: E402


def stage(flags, p, state, report):
    """(one or two words, what it is waiting for or None)"""
    if p and p['status'] == 'merged':
        return ('merged', None) if flags.get('closed') else ('wrapping up', 'merged; the coordinator still has to close its issue and clean up')
    if flags.get('closed') or flags.get('held'):
        return ('closed', None) if flags.get('closed') else ('on hold', None)
    if state in ('approval', 'working', 'gone'):
        return {'approval': 'needs approval'}.get(state, state), None
    if not report:
        return 'running' if state == 'unknown' else state, None
    if report['kind'] == 'BLOCKED':
        return 'blocked', None
    if not p:
        return 'done', None
    since = f", {(time.time() - flags['pr_since']) // 60:.0f} min" if flags.get('pr_seen') == f"{p['status']}:{p['head']}" else ''
    return {
        'green': ('ready', 'ready to merge'),
        'pending': ('CI running', f"waiting on {p['checks'] or 'GitHub'}{since}"),
        'red': ('CI red', f"{p['checks']} failed{since}; the worker is told to fix it"),
        'conflict': ('conflict', f'conflicts with the base{since}; the worker is told to fix it'),
    }.get(p['status'], (p['status'], None))


def render(config, r, reading):
    state, tasks, rows = r.state(), r.tasks(), []
    wide = max([8, *(len(t['id']) for t in tasks)]) + 2
    for t in tasks:
        flags = state.get(t['id'], {})
        seen, text = ('closed', '') if flags.get('closed') else workers.observe(r, t)
        p, report = pr.for_branch(config, t['branch']), r.report(t['id'])
        minutes = int((datetime.now(timezone.utc) - datetime.fromisoformat(t['created_at'].replace('Z', '+00:00'))).total_seconds() // 60)
        said = [line.strip().lstrip('⏺ ') for line in text.splitlines() if line.strip().startswith('⏺ ') or (t['backend'] == 'headless' and line.strip())]
        word, waiting = stage(flags, p, seen, report)
        rows.append(f"{t['id']:<{wide}}{t['short']:<28}{word:<16}{'#' + str(p['number']) if p else '-':<8}"
                    f"{f'{minutes // 60}h{minutes % 60:02d}m':<8}{(waiting or (report['line'] if report else (said or [''])[-1]))[:70]}")
    count, cap = config['workers']['count'], state.get('_cannon', {}).get('cap')
    size = f'{cap} (set for this run)' if cap is not None else f"max, up to {config['max_mode']['ceiling']}" if count == 'max' else count
    return '\n'.join([
        f"{config['name']} {r.spec().get('run_id', '')} · {datetime.now().strftime('%H:%M')} · {len(r.active())} running of {size} · {len(r.queued())} queued"
        f" · CPU {reading['cpu']:.0f}% busy · memory {reading['free']:.0f}% free · {r.watched()}",
        f"{'TASK':<{wide}}{'SUMMARY':<28}{'STAGE':<16}{'PR':<8}{'AGE':<8}LATEST", *rows])


def main():
    args = sys.argv[1:]
    live = args[1:2] == ['--live']
    if not args or len(args) > (3 if live else 1):
        raise SystemExit(__doc__)
    config, r, sampler = settings.load(), settings.Run(args[0]), resources.Sampler()
    every = int(args[2]) if len(args) == 3 else 15
    time.sleep(1)
    while live:
        text, width = render(config, r, sampler.sample()), shutil.get_terminal_size().columns
        print('\x1b[H\x1b[J' + '\n'.join(line[:width] for line in text.splitlines()), flush=True)
        time.sleep(every)
    print(render(config, r, sampler.sample()))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
