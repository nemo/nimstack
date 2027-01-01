#!/usr/bin/env python3
"""Block until the coordinator is needed, then exit. Polling costs no tokens; waking up does.

Run it in the background, so its exit is the wake-up:
  watch.py <run-dir> [--poll 60] [--heartbeat 1800]
  watch.py <run-dir> --close ID ...    # merged or abandoned: frees its slot
  watch.py <run-dir> --hold ID ...     # waiting on the user: frees its slot, keeps its worktree
  watch.py <run-dir> --resume ID ...   # end a hold
  watch.py <run-dir> --size N          # change the size for this run; 0 stops new launches
  watch.py --self-test                 # can this machine be measured, and do the screen patterns hold?

It wakes the coordinator when a worker reports BLOCKED, or DONE with no PR or a green one; when it
waits on a permission prompt, goes idle or exits without reporting, or disappears; when CI hangs
or a PR can't be got green; and when there is room for another worker and one is queued.
Or after --heartbeat seconds with none of those.

It tells a worker itself when its PR goes red or conflicts, without waking the coordinator.
"""
import hashlib
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as settings  # noqa: E402
import finish  # noqa: E402
import pr  # noqa: E402
import resources  # noqa: E402
import workers  # noqa: E402

CI_HUNG_SECONDS = 45 * 60
STUCK_SECONDS = 20 * 60  # a worker told about its PR that has neither pushed nor started work
REPEAT_ROOM_SECONDS = 15 * 60
MAX_NUDGES = 3
IDLE_POLLS = 5
TELL = {
    'red': 'COORDINATOR: CI failed on PR #{number} at {head}: {checks}. Find out why and fix it, or re-run it if the failure is not yours. '
           'Then push and write your report again.',
    'conflict': 'COORDINATOR: PR #{number} now conflicts with its base, so CI will not run on it. Merge the latest base branch, re-run your '
                'tests, push and write your report again.',
}


def pr_action(p, s, now):
    """What a reported PR's state calls for: ('wake'|'tell', message), or None. Updates s."""
    status, key = p['status'], f"{p['status']}:{p['head']}"
    if s.get('pr_seen') != key:
        s.update(pr_seen=key, pr_since=now, pr_flagged=False)
        if status == 'pending' or key == s.get('pr_reported'):
            return None  # nothing to act on yet, or back to what was already reported
        s['pr_reported'] = key
        if status in TELL:
            s['nudges'] = s.get('nudges', 0) + 1
            if s['nudges'] <= MAX_NUDGES:
                return 'tell', TELL[status].format(**{**p, 'head': p['head'][:9]})
            s['pr_flagged'] = True
            return 'wake', f"PR #{p['number']} is {status} again after {MAX_NUDGES} messages to the worker"
        return 'wake', f"PR #{p['number']} {status}"
    limit = CI_HUNG_SECONDS if status == 'pending' else STUCK_SECONDS if status in TELL else None
    if limit and now - s['pr_since'] > limit and not s['pr_flagged']:
        s['pr_flagged'] = True
        return 'wake', f"PR #{p['number']} has been {status} for over {limit // 60} minutes" + (f" on {p['checks']}" if p['checks'] else '')
    return None


def task_events(config, r, t, s, now):
    """This poll's wake-up lines for one worker. Updates s."""
    def is_new(key, text):
        digest = hashlib.sha1(text.encode()).hexdigest()
        fresh = s.get(key) != digest
        s[key] = digest
        return fresh

    if t['backend'] == 'headless':
        error = workers.deliver(config, r, t)
        if error:
            return [f'could not be resumed: {error}'] if is_new('deliver', error) else []
    state, text = workers.observe(r, t)
    s['gone'] = s.get('gone', 0) + 1 if state == 'gone' else 0
    if state == 'gone':
        return ['can\'t be read 3 times running (terminal closed?)'] if s['gone'] == 3 else []
    if state == 'approval':
        return ['waiting on a permission prompt; read it with peek.py'] if is_new('approval', text[-1500:]) else []
    if state == 'working':
        s['idle'] = 0
        return []

    report = r.report(t['id'])
    if not report:
        if state == 'unknown':
            return []  # a native worker: its own notification says when it stops
        if state.startswith('exited'):
            return [f'{state} with no report. It last said: {text[-300:].strip()}'] if is_new('exit', state + text[-300:]) else []
        s['idle'] = s.get('idle', 0) + 1
        return [f'idle for {IDLE_POLLS} polls with no report'] if s['idle'] == IDLE_POLLS and is_new('idle_screen', text[-1500:]) else []

    line = f"{report['kind']}: {report['line']}"
    if report['kind'] == 'DONE':
        found = pr.for_branch(config, t['branch'])
        if found is None:
            return []  # GitHub unreadable: try again next poll
        if found:
            action = pr_action(found, s, now)
            if action and action[0] == 'tell':
                ok, detail = workers.send(config, r, t, action[1])
                return [] if ok else [f'pass this on ({detail}): {action[1]}']
            if action and found['status'] == 'green':
                return [f"{action[1]}, {pr.verdict(config, found['number'])}. {line}"]
            return [action[1]] if action else []
    return [line] if is_new('report', str(report['stamp'])) else []


def room_event(config, r, samples, now):
    """The line that asks for more workers, or None. Repeats only after a launch or a while."""
    state, tasks, queued = r.state(), r.tasks(), r.queued()
    mine, spec = state.get('_cannon', {}), r.spec()
    active, limit = len(r.active()), config['run']['max_issues']
    last = max((datetime.fromisoformat(t['created_at'].replace('Z', '+00:00')).timestamp() for t in tasks), default=0)
    n, why = resources.room(config, active, samples, last, now, mine.get('cap'))
    if limit:
        n = min(n, limit - len(tasks))
    if n <= 0 or spec.get('no_more'):
        return None
    asked = f'{len(tasks)}:{active}:{len(queued)}'
    if mine.get('room_asked') == asked and (not queued or now - mine.get('room_at', 0) < REPEAT_ROOM_SECONDS):
        return None
    r.flag('_cannon', room_asked=asked, room_at=now)
    if not queued:
        return f'ROOM for {n} more ({why}), but the queue is empty: pick more, or set "no_more": true in spec.json'
    grow = config['policy']['grow_past']
    ask = f' ASK THE USER FIRST: this goes past {grow} workers.' if grow and active + n > grow and not mine.get('cap') else ''
    return f"ROOM for {n} more ({why}). Next in the queue: {', '.join(t['id'] for t in queued[:n])}.{ask}"


def self_test():
    failed = [s for p, s, want in workers.SCREENS if bool(p.search(s)) != want]
    for sample in failed:
        print(f'FAIL: Claude Code screen pattern on {sample!r}')
    sampler = resources.Sampler()
    time.sleep(1)
    reading = sampler.sample()
    if not (0 <= reading['cpu'] <= 100 and 0 < reading['free'] <= 100):
        failed.append(reading)
        print(f'FAIL: resource reading {reading}')
    print('self-test failed' if failed else 'self-test passed')
    raise SystemExit(1 if failed else 0)


def main():
    args = sys.argv[1:]
    if '--self-test' in args:
        self_test()
    if not args:
        raise SystemExit(__doc__)
    config, r = settings.load(), settings.Run(args[0])
    for name in ('--close', '--hold', '--resume'):
        if name in args:
            for t in r.pick(args[args.index(name) + 1:] or ['(no id given)']):
                state = r.state()
                s = state.setdefault(t['id'], {})
                s.pop('held', None)
                if name != '--resume':
                    s['closed' if name == '--close' else 'held'] = True
                r.save_state(state)
            return
    if '--size' in args:
        return r.flag('_cannon', cap=int(args[args.index('--size') + 1]))

    def opt(name, default):
        return int(args[args.index(name) + 1]) if name in args else default
    poll, heartbeat = opt('--poll', 60), opt('--heartbeat', 1800)
    events, start = [], time.time()
    sampler = resources.Sampler(r.state().get('_cannon', {}).get('sampler'))
    time.sleep(1)
    while True:
        sampler.sample()
        r.flag('_cannon', sampler=sampler.saved(), watched={'pid': os.getpid(), 'at': time.time()})
        for t in r.active():
            s = dict(r.state().get(t['id'], {}))
            events += [f"{t['id']}: {e}" for e in task_events(config, r, t, s, time.time())]
            # --close or --hold may have run meanwhile. Keep those flags.
            now = r.state().get(t['id'], {})
            r.flag(t['id'], **{k: v for k, v in s.items() if k not in ('closed', 'held')}, **{k: now[k] for k in ('closed', 'held') if k in now})
        more = room_event(config, r, sampler.samples, time.time())
        events += [more] if more else []
        if not events and not r.active():
            events = ['nothing is running: everything is closed or on hold', *finish.left(r)]
        if events or time.time() - start >= heartbeat:
            break
        time.sleep(poll)

    print('\n'.join(events) if events else 'heartbeat: nothing needs you')
    try:
        from dashboard import render
        print('\n' + render(config, r, sampler.samples[-1]))
    except Exception as error:  # the dashboard must never hide an event
        print(f'(dashboard failed: {error!r})')


if __name__ == '__main__':
    main()
