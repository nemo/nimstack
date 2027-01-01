#!/usr/bin/env python3
"""Every worker, what it is doing or waiting for, and how busy the machine is. What needs the user comes first.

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


NEEDS, BUSY, WAITS, OVER = ('✕', 31), ('◐', 36), ('…', 33), ('✓', 32)  # mark and colour, in the order shown
KINDS = {'blocked': NEEDS, 'needs approval': NEEDS, 'on hold': NEEDS, 'gone': NEEDS, 'working': BUSY, 'running': BUSY, 'merged': OVER, 'closed': OVER}


def bar(percent):
    full = round(percent / 10)
    return '█' * full + '░' * (10 - full)


def cards(tasks, width, colour=False):
    """Two lines per worker, or one for a finished one."""
    def kind(t):
        return NEEDS if t['word'].startswith('exited') else KINDS.get(t['word'], WAITS)
    out, ids = [], max([len(t['id']) for t in tasks], default=0)
    for t in sorted(tasks, key=lambda t: [NEEDS, BUSY, WAITS, OVER].index(kind(t))):
        mark, code = kind(t)
        over = kind(t) is OVER
        right = (f"#{t['pr']}  " if t['pr'] else '') + t['word'] + ('' if over else f" · {t['age']}")
        room = max(0, width - len(right) - 2)
        line = (f"{mark} {t['id']:<{ids}}  {t['short']}"[:room].ljust(room) + '  ' + right)[:width]
        out.append(f'\x1b[{code}m{line[:1]}\x1b[m{line[1:]}' if colour else line)
        if t['latest'] and not over:
            out.append(f"  {t['latest']}"[:width])
    return out


def render(config, r, reading, width=100, colour=False):
    state, tasks = r.state(), []
    for t in r.tasks():
        flags = state.get(t['id'], {})
        seen, text = ('closed', '') if flags.get('closed') else workers.observe(r, t)
        p, report = pr.for_branch(config, t['branch']), r.report(t['id'])
        minutes = int((datetime.now(timezone.utc) - datetime.fromisoformat(t['created_at'].replace('Z', '+00:00'))).total_seconds() // 60)
        said = [line.strip().lstrip('⏺ ') for line in text.splitlines() if line.strip().startswith('⏺ ') or (t['backend'] == 'headless' and line.strip())]
        word, waiting = stage(flags, p, seen, report)
        tasks.append({'id': t['id'], 'short': t['short'], 'word': word, 'pr': p and p['number'],
                      'age': f'{minutes // 60}h{minutes % 60:02d}m' if minutes >= 60 else f'{minutes}m',
                      'latest': waiting or (report['line'] if report else (said or [''])[-1])})
    count, cap = config['workers']['count'], state.get('_cannon', {}).get('cap')
    size = f'{cap} (set for this run)' if cap is not None else f"max, up to {config['max_mode']['ceiling']}" if count == 'max' else count
    used = 100 - reading['free']
    return '\n'.join([line[:width] for line in (
        f"{config['name']} · {datetime.now().strftime('%H:%M')} · {len(r.active())} running of {size} · {len(r.queued())} queued · {r.watched()}",
        f"CPU {bar(reading['cpu'])} {reading['cpu']:.0f}%    memory used {bar(used)} {used:.0f}%",
        '')] + cards(tasks, width, colour))


def main():
    args = sys.argv[1:]
    live = args[1:2] == ['--live']
    if not args or len(args) > (3 if live else 1):
        raise SystemExit(__doc__)
    config, r, sampler = settings.load(), settings.Run(args[0]), resources.Sampler()
    every = int(args[2]) if len(args) == 3 else 15
    time.sleep(1)
    while live:
        size = shutil.get_terminal_size()
        lines = render(config, r, sampler.sample(), min(size.columns, 100), sys.stdout.isatty()).splitlines()
        if len(lines) >= size.lines:
            lines = [*lines[:size.lines - 2], '(more below: make this taller)'[:size.columns]]
        print('\x1b[H\x1b[J' + '\n'.join(lines), flush=True)
        time.sleep(every)
    print(render(config, r, sampler.sample()))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
