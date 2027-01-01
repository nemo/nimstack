#!/usr/bin/env python3
"""One line per worker, and how busy the machine is: dashboard.py <run-dir>"""
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as settings  # noqa: E402
import pr  # noqa: E402
import resources  # noqa: E402
import workers  # noqa: E402


def stage(flags, p, state, report):
    if p and p['status'] == 'merged':
        return 'merged'
    if flags.get('closed') or flags.get('held'):
        return 'closed' if flags.get('closed') else 'on hold'
    if state in ('approval', 'working', 'gone'):
        return {'approval': 'needs approval'}.get(state, state)
    if report and report['kind'] == 'BLOCKED':
        return 'blocked'
    if report and p:
        return {'green': 'ready', 'pending': 'CI running', 'red': 'CI red'}.get(p['status'], p['status'])
    return 'done' if report else 'running' if state == 'unknown' else state


def render(config, r, reading):
    state, tasks, rows = r.state(), r.tasks(), []
    wide = max([8, *(len(t['id']) for t in tasks)]) + 2
    for t in tasks:
        flags = state.get(t['id'], {})
        seen, text = ('closed', '') if flags.get('closed') else workers.observe(r, t)
        p, report = pr.for_branch(config, t['branch']), r.report(t['id'])
        minutes = int((datetime.now(timezone.utc) - datetime.fromisoformat(t['created_at'].replace('Z', '+00:00'))).total_seconds() // 60)
        said = [line.strip().lstrip('⏺ ') for line in text.splitlines() if line.strip().startswith('⏺ ') or (t['backend'] == 'headless' and line.strip())]
        rows.append(f"{t['id']:<{wide}}{t['short']:<28}{stage(flags, p, seen, report):<16}{'#' + str(p['number']) if p else '-':<8}"
                    f"{f'{minutes // 60}h{minutes % 60:02d}m':<8}{(report['line'] if report else (said or [''])[-1])[:60]}")
    count, cap = config['workers']['count'], state.get('_cannon', {}).get('cap')
    size = f'{cap} (set for this run)' if cap is not None else f"max, up to {config['max_mode']['ceiling']}" if count == 'max' else count
    return '\n'.join([
        f"{config['name']} {r.spec().get('run_id', '')} · {datetime.now().strftime('%H:%M')} · {len(r.active())} running of {size} · {len(r.queued())} queued"
        f" · CPU {reading['cpu']:.0f}% busy · memory {reading['free']:.0f}% free",
        f"{'TASK':<{wide}}{'SUMMARY':<28}{'STAGE':<16}{'PR':<8}{'AGE':<8}LATEST", *rows])


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sampler = resources.Sampler()
    time.sleep(1)
    print(render(settings.load(), settings.Run(sys.argv[1]), sampler.sample()))
