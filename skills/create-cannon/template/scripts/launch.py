#!/usr/bin/env python3
"""Start one worker per named task, each in its own worktree.

  launch.py <run-dir> ID [ID ...]            # the tasks to start, once claimed
  launch.py <run-dir> --dry-run ID [ID ...]  # print the prompts, start nothing

<run-dir>/spec.json, written by the coordinator. `tasks` is the ranked queue: list everything
picked, then add each claim as you win it, just before launching.
{
  "run_id": "fix-20270101-0930-a3f9",
  "tasks": [
    {"id": "ABC-123", "title": "...", "url": "...", "branch": "<the tracker's branch name, or one you make>",
     "short": "stdout leak in ads lib",   # at most 26 characters
     "notes": "what we know", "scope": "what may and may not change",
     "claim": "<id of this run's winning claim comment>",
     "tier": "easy",                      # optional: easy or hard (default), see workers.models
     "model": "...", "effort": "...",     # optional, override the tier
     "deliverable": "...",                # optional, when it isn't the usual one
     "dropped": true}                     # lost claim, or the user said no
  ]
}

Safe to re-run: a launched task is skipped. A task is refused, and nothing is created, when it is
unclaimed, the cannon is full, or its branch or issue already has a worktree, a workspace, an open
PR or a branch on origin.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config as settings  # noqa: E402
import workers  # noqa: E402

TEMPLATE = os.path.join(HERE, '..', 'references', 'worker-prompt.md')
REQUIRED = ('id', 'title', 'branch', 'short', 'notes', 'scope')
MAX_SHORT = 26
SETUP = {
    'none': 'This repo has no setup step configured.',
    'native': 'First, put your worktree on the right branch: `git fetch origin {base} && git switch -c {branch} --no-track origin/{base}`. '
              'If that branch already exists, report BLOCKED. Then run `sh {script}` in the worktree to install what the repo needs.',
    'script': 'Setup is running in this worktree now. Its log is {log}, and ends with CANNON_SETUP_EXIT=<status>. If a dependency is missing, wait for that line.',
}


def prompt_for(config, r, task, where):
    brief, policy, base = config['brief'], config['policy'], config['base_branch']

    def bullets(items):
        return '\n'.join(f'- {x}' for x in items)
    others = [t['id'] for t in r.spec()['tasks'] if t['id'] != task['id'] and not t.get('dropped')]
    how = 'native' if where == 'native' else 'script' if config['workers']['setup'] else 'none'
    values = {
        'url': '', 'deliverable': brief['deliverable'], **task,
        'cannon': config['name'], 'run_id': r.spec()['run_id'], 'repo': config['repo'], 'base_branch': base,
        'procedure': brief['procedure'] or 'Follow the repo\'s own instructions (CLAUDE.md, AGENTS.md, CONTRIBUTING.md). Test what you change.',
        'stops': bullets([*policy['worker_stops_for'], 'a product decision the issue doesn\'t settle']),
        'never': bullets(brief['never']),
        'others': f"The same run is also working on {', '.join(others)}, each in its own worktree. Leave those alone." if others else '',
        'report': r.task_file(task['id'], 'report.md'),
        'setup': SETUP[how].format(base=base, branch=task['branch'], script=r.task_file(task['id'], 'setup.sh'), log=r.task_file(task['id'], 'setup.log')),
    }
    with open(TEMPLATE) as f:
        template = f.read()
    missing = sorted(set(re.findall(r'\{\{(\w+)\}\}', template)) - set(values))
    if missing:
        raise SystemExit(f'worker-prompt.md uses placeholders with no value: {missing}')
    return re.sub(r'\{\{(\w+)\}\}', lambda m: str(values[m.group(1)]), template)


def check(task):
    absent = [k for k in REQUIRED if not task.get(k)]
    if absent:
        raise SystemExit(f"{task.get('id', '?')}: spec task is missing {absent}")
    if len(task['short']) > MAX_SHORT:
        raise SystemExit(f"{task['id']}: short is {len(task['short'])} characters; keep it to {MAX_SHORT}")


def refusal(config, r, task):
    """Why this task must not start now, or None."""
    if not task.get('claim'):
        return 'not claimed yet'
    w, cap = config['workers'], r.state().get('_cannon', {}).get('cap')
    limit = cap if cap is not None else config['max_mode']['ceiling'] if w['count'] == 'max' else w['count']
    if len(r.active()) >= limit:
        return f'the cannon is full at {limit} workers'
    held = workers.holder(task)
    if held:
        return held
    prs = settings.run_json(['gh', 'pr', 'list', '--repo', config['repo'], '--head', task['branch'], '--state', 'open', '--json', 'url'])
    if prs is None:
        return 'could not list PRs with gh, so an existing PR cannot be ruled out'
    if prs:
        return f"open PR already exists: {prs[0]['url']}"
    remote = settings.run(['git', 'ls-remote', '--heads', 'origin', task['branch']])
    if remote.returncode:
        return f'could not read origin: {remote.stderr.strip()[:200]}'
    if remote.stdout.strip():
        return f"branch {task['branch']} already exists on origin"
    return None


def main():
    args = sys.argv[1:]
    ids = [a for a in args[1:] if not a.startswith('--')]
    if not ids:
        raise SystemExit(__doc__)
    config, r = settings.load(), settings.Run(args[0])
    by_id = {t['id']: t for t in r.spec()['tasks']}
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        raise SystemExit(f'not in spec.json: {", ".join(unknown)}')
    for i in ids:
        check(by_id[i])
    where = workers.backend(config)
    if '--dry-run' in args:
        for i in ids:
            print(f'===== {i} on {where} =====\n{prompt_for(config, r, by_id[i], where)}\n')
        return

    for i in ids:
        if i in {t['id'] for t in r.tasks()}:
            print(json.dumps({'id': i, 'skipped': 'already launched'}), flush=True)
            continue
        refused = refusal(config, r, by_id[i])
        if refused:
            print(json.dumps({'id': i, 'refused': refused}), flush=True)
            continue
        created = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        out = workers.start(config, r, by_id[i], prompt_for(config, r, by_id[i], where))
        if not out.get('error'):
            entry = {'id': i, 'repo': config['repo'], 'short': by_id[i]['short'], 'created_at': created, **out}
            entry.pop('next', None)
            settings.write_json(r.file('tasks.json'), [*r.tasks(), entry])
        print(json.dumps({'id': i, **out}), flush=True)


if __name__ == '__main__':
    main()
