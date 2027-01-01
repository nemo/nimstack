#!/usr/bin/env python3
"""What state a PR is in, and whether its diff deserves a close read.

  pr.py <PR-number>

CI counts only by conclusion, on the current head. A conflicted PR gets no CI, so waiting never
helps it. cannon.json `pr.ci` says what has to pass: "any" (everything that reported, and at
least one thing did), "none" (this repo has no CI), or the names of checks or workflows.
"""
import fnmatch
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import load, run_json  # noqa: E402

FIELDS = 'number,url,state,headRefOid,mergeStateStatus,statusCheckRollup'
PASSED = {'SUCCESS', 'NEUTRAL', 'SKIPPED'}
WAITING = {'', 'PENDING', 'EXPECTED', 'QUEUED', 'IN_PROGRESS', 'WAITING', 'REQUESTED'}


def ci(rollup, wanted):
    """('green' | 'red' | 'pending', [the checks that failed, or that it is waiting on])"""
    if wanted == 'none':
        return 'green', []
    latest = {}
    for c in sorted(rollup, key=lambda c: c.get('startedAt') or ''):  # a re-run replaces the run before it
        name = c.get('name') or c.get('context') or '?'
        latest[c.get('workflowName') or '', name] = c.get('conclusion') or c.get('state') or ''
    if wanted != 'any':
        latest = {k: v for k, v in latest.items() if set(k) & set(wanted)}
        absent = [w for w in wanted if not any(w in k for k in latest)]
    else:
        absent = [] if latest else ['any check']
    failed = [name for (_, name), v in latest.items() if v not in PASSED | WAITING]
    if failed:
        return 'red', failed
    waiting = [name for (_, name), v in latest.items() if v in WAITING] + absent
    return ('pending', waiting) if waiting else ('green', [])


def describe(config, p):
    status, checks = ci(p.get('statusCheckRollup') or [], config['pr']['ci'])
    if p['state'] != 'OPEN':
        status = p['state'].lower()
    elif p['mergeStateStatus'] == 'DIRTY':
        status = 'conflict'
    elif p['mergeStateStatus'] == 'UNKNOWN' and status == 'green':
        status = 'pending'  # GitHub is still working out whether it merges
    return {'number': p['number'], 'url': p['url'], 'head': p['headRefOid'], 'merge': p['mergeStateStatus'],
            'status': status, 'checks': ', '.join(checks)}


def for_branch(config, branch):
    """The branch's newest PR; {} when it has none; None when GitHub could not be read."""
    prs = run_json(['gh', 'pr', 'list', '--repo', config['repo'], '--head', branch, '--state', 'all', '--json', FIELDS])
    return None if prs is None else describe(config, prs[0]) if prs else {}


def review(config, files):
    def matches(path, globs):
        def hit(wanted):
            return any(fnmatch.fnmatch(path, g) for g in wanted)
        return hit(g for g in globs if g[0] != '!') and not hit(g[1:] for g in globs if g[0] == '!')
    p = config['pr']
    risk = [f['path'] for f in files if matches(f['path'], p['risk_paths'])]
    lines = sum(f['additions'] + f['deletions'] for f in files if not matches(f['path'], p['not_code']))
    return {'risk': risk, 'lines': lines, 'close_read': bool(risk) or lines > p['large_lines'] or len(files) >= 100}  # gh lists at most 100


def verdict(config, number):
    data = run_json(['gh', 'pr', 'view', str(number), '--repo', config['repo'], '--json', 'files'])
    if data is None:
        return 'READ CLOSELY (its files could not be read)'
    r = review(config, data['files'])
    why = f"{len(data['files'])} files, {r['lines']} code lines, risk paths: {', '.join(r['risk'][:4]) or 'none'}"
    return f"{'READ CLOSELY' if r['close_read'] else 'routine'} ({why})"


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    settings = load()
    record = run_json(['gh', 'pr', 'view', sys.argv[1], '--repo', settings['repo'], '--json', FIELDS])
    if not record:
        raise SystemExit('could not read the PR from GitHub')
    info = describe(settings, record)
    passed, checks = ci(record.get('statusCheckRollup') or [], settings['pr']['ci'])
    print(f"#{info['number']} {info['status']}  head={info['head']}  merge={info['merge']}  CI={passed}" + (f" ({', '.join(checks)})" if checks else ''))
    print(verdict(settings, info['number']))
