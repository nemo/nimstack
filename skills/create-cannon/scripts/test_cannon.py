#!/usr/bin/env python3
"""python3 test_cannon.py — everything runs in temporary repos, against stand-ins for gh, herdr, rex, claude and codex."""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, '..', 'template', 'scripts')
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
import config as settings  # noqa: E402
import dashboard  # noqa: E402
import pr  # noqa: E402
import resources  # noqa: E402
import watch  # noqa: E402
import workers  # noqa: E402

BASIC = {'name': 'demo', 'description': 'Does "things": all of them', 'repo': 'o/r', 'tracker': {'kind': 'github', 'select': 'label:x'}}


def cfg(**over):
    return settings.merge({**BASIC, **over})


class Config(unittest.TestCase):
    def test_the_least_you_can_write_is_valid(self):
        self.assertEqual(settings.problems(cfg()), [])

    def test_mistakes_are_named(self):
        for over, expected in [
            ({'workers': {'count': 0}}, 'workers.count'), ({'workers': {'count': True}}, 'workers.count'),
            ({'workers': {'cuont': 3}}, 'workers.cuont'), ({'policies': {}}, 'policies'),
            ({'workers': {'backends': ['tmux']}}, 'tmux'), ({'policy': {'merge': 'yes'}}, 'policy.merge'),
            ({'policy': {'rules': [{'when': 'x', 'do': 'skip'}]}}, 'policy.rules'), ({'name': 'Bug Cannon'}, 'name'),
            ({'max_mode': {'start': 9, 'ceiling': 3}}, 'max_mode.start'), ({'pr': {'ci': []}}, 'pr.ci'), ({'tracker': {'kind': 'github'}}, 'tracker.select'),
        ]:
            with self.subTest(over=over):
                self.assertTrue(any(expected in p for p in settings.problems(cfg(**over))), settings.problems(cfg(**over)))


class AgentArgs(unittest.TestCase):
    def test_mcp_config_is_found_in_the_skill_folder_wherever_the_script_runs(self):
        config = settings.merge({'workers': {'mcp_config': 'mcp.json'}})
        old = os.getcwd()
        try:
            os.chdir(tempfile.gettempdir())
            args = workers.agent_args(config, 'claude', {})
        finally:
            os.chdir(old)
        self.assertEqual(os.path.realpath(args[args.index('--mcp-config') + 1]),
                         os.path.realpath(os.path.join(SCRIPTS, '..', 'mcp.json')))


class Room(unittest.TestCase):
    MAX = cfg(workers={'count': 'max'})

    def room(self, active, cpu=20, free=60, pressure=False, readings=5, since_launch=600, cap=None, config=None, brief=False):
        now = 10000
        samples = [{'at': now - 60 * i, 'cpu': cpu, 'free': free, 'pressure': pressure, 'brief': brief} for i in reversed(range(readings))]
        return resources.room(config or self.MAX, active, samples, now - since_launch, now, cap)[0]

    def test_a_fixed_size_refills_whatever_the_load(self):
        self.assertEqual(self.room(1, cpu=99, free=1, config=cfg(workers={'count': 3})), 2)
        self.assertEqual(self.room(3, config=cfg(workers={'count': 3})), 0)

    def test_max_grows_with_room_and_stops_without(self):
        self.assertEqual(self.room(4, cpu=20, free=60), 2)
        self.assertEqual(self.room(4, cpu=60, free=60), 1)
        self.assertEqual(self.room(4, cpu=80, free=60), 0)
        self.assertEqual(self.room(4, cpu=20, free=15), 0)
        self.assertEqual(self.room(4, pressure=True), 0)
        self.assertEqual(self.room(9), 1)
        self.assertEqual(self.room(10), 0)

    def test_max_starts_small_but_not_under_pressure(self):
        self.assertEqual(self.room(0, readings=1, cpu=99), 2)
        self.assertEqual(self.room(0, readings=1, pressure=True), 0)

    def test_max_waits_until_the_newest_worker_has_settled(self):
        self.assertEqual(self.room(3, since_launch=60), 0)
        self.assertEqual(self.room(3, since_launch=300), 0)  # settled 60s ago: too few readings since
        self.assertGreater(self.room(3, since_launch=400), 0)

    def test_a_size_set_for_the_run_replaces_the_configured_one(self):
        self.assertEqual(self.room(0, cap=0), 0)
        self.assertEqual(self.room(3, cap=5, config=cfg(workers={'count': 3})), 2)

    def test_brief_readings_decide_nothing(self):
        self.assertEqual(self.room(3, brief=True), 0)

    def test_a_reading_covers_the_time_since_the_last_long_one(self):
        earlier = {'at': time.time() - 100, 'ticks': resources.cpu_ticks(), 'samples': []}
        sampler = resources.Sampler(earlier)
        self.assertFalse(sampler.sample()['brief'])
        self.assertTrue(sampler.sample()['brief'])
        self.assertTrue(sampler.sample()['brief'])
        self.assertEqual(len(resources.Sampler(sampler.saved()).samples), 2)
        self.assertEqual(resources.Sampler({**earlier, 'at': time.time() - 9999}).samples, [])

    def test_counters_that_wrap(self):
        wrapped = 2 ** 32
        self.assertAlmostEqual(resources.busy_percent((wrapped - 50, [wrapped - 50, 0, 0, 0]), (0, [0, 50, 0, 0])), 50)


def check(name, conclusion, workflow='CI', started='2027-01-01T00:00:00Z'):
    return {'name': name, 'workflowName': workflow, 'conclusion': conclusion, 'startedAt': started}


class Ci(unittest.TestCase):
    def test_any(self):
        self.assertEqual(pr.ci([], 'any')[0], 'pending')
        self.assertEqual(pr.ci([check('a', 'SUCCESS'), check('b', 'SKIPPED')], 'any')[0], 'green')
        self.assertEqual(pr.ci([check('a', 'SUCCESS'), check('b', '')], 'any')[0], 'pending')
        self.assertEqual(pr.ci([check('a', 'FAILURE'), check('b', '')], 'any'), ('red', ['a']))
        self.assertEqual(pr.ci([{'context': 'deploy', 'state': 'ERROR'}], 'any'), ('red', ['deploy']))

    def test_named(self):
        rollup = [check('test', 'SUCCESS', 'CI'), check('flaky', 'FAILURE', 'Other')]
        self.assertEqual(pr.ci(rollup, ['CI'])[0], 'green')
        self.assertEqual(pr.ci(rollup, ['CI', 'lint']), ('pending', ['lint']))
        self.assertEqual(pr.ci([], 'none')[0], 'green')

    def test_a_rerun_replaces_the_failure(self):
        rollup = [check('a', 'SUCCESS', started='2027-01-01T01:00:00Z'), check('a', 'FAILURE')]
        self.assertEqual(pr.ci(rollup, 'any')[0], 'green')

    def test_merge_state(self):
        def status(state='OPEN', merge='CLEAN'):
            return pr.describe(cfg(), {'state': state, 'mergeStateStatus': merge, 'number': 1, 'url': '', 'headRefOid': 'a', 'statusCheckRollup': [check('a', 'SUCCESS')]})['status']
        self.assertEqual([status(), status(merge='DIRTY'), status(merge='UNKNOWN'), status('MERGED')], ['green', 'conflict', 'pending', 'merged'])

    def test_close_read(self):
        c = cfg(pr={'risk_paths': ['db/*', '!*.md'], 'large_lines': 100})

        def close(path, lines):
            return pr.review(c, [{'path': path, 'additions': lines, 'deletions': 0}])['close_read']
        self.assertEqual([close('src/a.py', 100), close('src/a.py', 101), close('docs/a.md', 900), close('db/x/y.sql', 1), close('db/a.md', 1)], [False, True, False, True, False])


class RoomEvent(unittest.TestCase):
    def event(self, launched, queued, now=10000, spec=(), **over):
        with tempfile.TemporaryDirectory() as d:
            ids = [str(i) for i in range(launched + queued)]
            settings.write_json(f'{d}/spec.json', {'tasks': [{'id': i} for i in ids], **dict(spec)})
            settings.write_json(f'{d}/tasks.json', [{'id': i, 'created_at': '1970-01-01T00:00:00Z'} for i in ids[:launched]])
            settings.write_json(f'{d}/state.json', {'_cannon': self.saved})
            samples = [{'at': now - 60 * i, 'cpu': 50, 'free': 60, 'pressure': False, 'brief': False} for i in range(5)]
            out = watch.room_event(cfg(**over), settings.Run(d), samples, now)
            self.saved = settings.read_json(f'{d}/state.json', {}).get('_cannon', {})
            return out

    def setUp(self):
        self.saved = {}

    def test_it_names_the_next_tasks_and_repeats_only_after_a_while(self):
        self.assertIn('ROOM for 2 more', self.event(1, 3))
        self.assertIsNone(self.event(1, 3, now=10060))
        self.assertIn('queue: 1, 2.', self.event(1, 3, now=10000 + watch.REPEAT_ROOM_SECONDS))

    def test_limits(self):
        self.assertIn('ROOM for 1 more', self.event(1, 3, run={'max_issues': 2}))
        self.assertIsNone(self.event(2, 3, run={'max_issues': 2}))
        self.assertIsNone(self.event(1, 0, spec={'no_more': True}))

    def test_growing_past_the_line_asks_unless_the_user_set_a_size(self):
        big = {'workers': {'count': 'max'}, 'policy': {'grow_past': 4}}
        self.assertNotIn('ASK', self.event(3, 3, **big))
        self.assertIn('ASK THE USER FIRST: this goes past 4', self.event(4, 3, **big))
        self.saved = {'cap': 8}
        self.assertNotIn('ASK', self.event(4, 3, **big))


class PrAction(unittest.TestCase):
    def act(self, s, status, head='abc', now=0):
        return watch.pr_action({'number': 1, 'status': status, 'head': head, 'checks': 't'}, s, now)

    def test_each_state_is_reported_once_per_head(self):
        s = {}
        self.assertEqual([self.act(s, x) and self.act(s, x) for x in ('pending', 'green')], [None, None])
        s = {}
        self.assertEqual(self.act(s, 'green')[0], 'wake')
        self.assertIsNone(self.act(s, 'pending'))
        self.assertIsNone(self.act(s, 'green'))
        self.assertEqual(self.act(s, 'green', head='def')[0], 'wake')

    def test_red_goes_to_the_worker_until_it_keeps_failing(self):
        s = {}
        self.assertEqual([self.act(s, 'red', head=h)[0] for h in 'abcd'], ['tell', 'tell', 'tell', 'wake'])

    def test_stuck_and_hung_wake_once(self):
        for status, limit in (('red', watch.STUCK_SECONDS), ('pending', watch.CI_HUNG_SECONDS)):
            s = {}
            self.act(s, status)
            self.assertIsNone(self.act(s, status, now=limit - 1))
            self.assertEqual(self.act(s, status, now=limit + 1)[0], 'wake')
            self.assertIsNone(self.act(s, status, now=limit + 99))


class Dashboard(unittest.TestCase):
    CARDS = [
        {'id': 'A-1', 'short': 'finished', 'word': 'merged', 'pr': 6, 'age': '1h00m', 'latest': 'all done'},
        {'id': 'A-2', 'short': 'coding', 'word': 'working', 'pr': None, 'age': '8m', 'latest': 'Writing the test'},
        {'id': 'A-30', 'short': 'stuck', 'word': 'blocked', 'pr': None, 'age': '12m', 'latest': 'Retry for 24 h or 72 h?'},
        {'id': 'A-4', 'short': 'checking', 'word': 'CI running', 'pr': 7, 'age': '34m', 'latest': 'waiting on CodeQL'},
    ]

    def test_what_needs_you_comes_first_and_finished_ones_take_one_line(self):
        lines = dashboard.cards(self.CARDS, 50)
        self.assertEqual([x[:6].split()[0] for x in lines if x[0] != ' '], ['✕', '◐', '…', '✓'])
        self.assertEqual(len(lines), 7)
        self.assertTrue(all(len(x) == 50 for x in lines if x[0] != ' '), lines)
        self.assertRegex(lines[0], r'^✕ A-30  stuck +blocked · 12m$')
        self.assertRegex(lines[4], r'^… A-4   checking +#7  CI running · 34m$')
        self.assertNotIn('all done', ' '.join(lines))

    def test_it_fits_any_width_and_colour_adds_no_width(self):
        for width in (20, 40, 120):
            plain = dashboard.cards(self.CARDS, width)
            self.assertTrue(all(len(x) <= width for x in plain), plain)
            self.assertEqual([re.sub(r'\x1b\[\d*m', '', x) for x in dashboard.cards(self.CARDS, width, colour=True)], plain)

    def test_bars(self):
        self.assertEqual([dashboard.bar(x) for x in (0, 38, 100)], ['░' * 10, '████░░░░░░', '█' * 10])


class Screens(unittest.TestCase):
    def test_samples(self):
        for pattern, sample, want in workers.SCREENS:
            self.assertEqual(bool(pattern.search(sample)), want, sample)


GH = '''#!/bin/sh
case "$1 $2" in
 "pr list") cat "$FAKE/prs.json";;
 "pr view") echo '{"files":[{"path":"a.py","additions":1,"deletions":0}]}';;
esac
'''
# Claude and Codex stand-ins log their arguments and stdin; the first turn ends when $FAKE/go exists.
CLAUDE = '''#!/bin/sh
echo "$@" >> "$FAKE/claude.args"
text=$(cat | tr '\\n' ' ' | cut -c1-60)
case "$*" in *--resume*) ;; *) while [ ! -e "$FAKE/go" ]; do sleep 0.05; done;; esac
printf '{"type":"assistant","message":{"content":[{"type":"text","text":"got: %s"}]}}\\n' "$text"
'''
CODEX = '''#!/bin/sh
echo "$@" >> "$FAKE/codex.args"
cat > /dev/null
echo '{"type":"thread.started","thread_id":"th-1"}'
echo '{"type":"item.completed","item":{"type":"agent_message","text":"hello"}}'
'''
REX = '''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
open(os.environ['FAKE'] + '/rex.args', 'a').write(json.dumps(a) + '\\n')
if a[0] == 'new': print(json.dumps({'session_id': 's1'}))
elif a[:2] == ['block', 'ls']: print('b1')
elif a[0] == 'capture': print(open(os.environ['FAKE'] + '/screen').read())
elif a[:2] == ['block', 'call']: print(json.dumps({'records': []}))
elif a[0] == 'ls': print(json.dumps({'sessions': [{'label': '9 taken'}]}))
'''
HERDR = '''#!/usr/bin/env python3
import json, os, subprocess, sys
a = sys.argv[1:]
open(os.environ['FAKE'] + '/herdr.args', 'a').write(json.dumps(a) + '\\n')
out = {}
if a[:2] == ['worktree', 'create']:
    v = dict(zip(a[2::2], a[3::2])); path = os.environ['FAKE'] + '/herdr-wt'
    subprocess.run(['git', '-C', v['--cwd'], 'worktree', 'add', '-q', '-b', v['--branch'], path, v['--base']], check=True, capture_output=True)
    out = {'worktree': {'path': path}, 'workspace': {'workspace_id': 'w1'}, 'root_pane': {'pane_id': 'w1:p1'}}
elif a[:2] == ['tab', 'create']: out = {'root_pane': {'pane_id': 'w0:p2'}}
elif a[:2] == ['workspace', 'list']: out = {'workspaces': []}
elif a[:2] == ['agent', 'get']: out = {'agent': {'agent_status': 'idle'}}
if a[:2] == ['pane', 'read']: print(open(os.environ['FAKE'] + '/screen').read())
else: print(json.dumps({'result': out}))
'''


class InARepo(unittest.TestCase):
    """A real git repo with a real origin, a cannon created in it, and the stand-ins first on PATH."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.repo, self.fake = f'{self.tmp}/repo', f'{self.tmp}/fake'
        os.makedirs(self.fake)
        for name, text in (('gh', GH), ('claude', CLAUDE), ('codex', CODEX), ('rex', REX), ('herdr', HERDR)):
            self.put(f'{self.fake}/{name}', text)
            os.chmod(f'{self.fake}/{name}', 0o755)
        self.put(f'{self.fake}/prs.json', '[]')
        self.put(f'{self.fake}/screen', 'nothing going on')
        keep = {k: v for k, v in os.environ.items() if not k.startswith(('HERDR', 'REX', 'CLAUDE', 'CODEX', 'GIT_'))}
        self.env = {**keep, 'FAKE': self.fake, 'PATH': f"{self.fake}:{os.environ['PATH']}", 'CANNON_HOME': f'{self.tmp}/home', 'PYTHONDONTWRITEBYTECODE': '1'}
        self.sh(f'git init -q --bare origin.git && git init -q -b main repo && cd repo && git config user.email a@b.c && git config user.name t'
                f' && git remote add origin {self.tmp}/origin.git && git commit -q --allow-empty -m one && git push -q origin main', cwd=self.tmp)

    def put(self, path, text):
        with open(path, 'w') as f:
            f.write(text)

    def get(self, path):
        with open(path) as f:
            return f.read()

    def sh(self, command, cwd=None, ok=True):
        p = subprocess.run(command, shell=True, cwd=cwd or self.repo, env=self.env, capture_output=True, text=True)
        if ok:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def create(self, ok=True, **over):
        self.put(f'{self.tmp}/settings.json', json.dumps({**BASIC, **over}))
        return self.sh(f'{sys.executable} {HERE}/create.py {self.tmp}/settings.json', ok=ok)

    def cannon(self, script, *args, ok=True):
        return self.sh(f'{sys.executable} .claude/skills/demo/scripts/{script}.py {self.tmp}/run ' + ' '.join(args), ok=ok)

    def spec(self, *ids, **extra):
        os.makedirs(f'{self.tmp}/run', exist_ok=True)
        tasks = [{'id': i, 'title': 'T', 'branch': f"fix-{i}", 'short': 's', 'notes': 'n', 'scope': 'c', 'claim': 'x', **extra} for i in ids]
        self.put(f'{self.tmp}/run/spec.json', json.dumps({'run_id': 'demo-1', 'tasks': tasks}))

    def report(self, i, text):
        self.put(f"{self.tmp}/run/{i}/report.md", text)

    def until(self, test):
        for _ in range(100):
            if test():
                return
            time.sleep(0.05)
        self.fail('timed out')


class Create(InARepo):
    def test_it_is_complete_and_found_by_both_harnesses(self):
        self.create()
        skill = f'{self.repo}/.claude/skills/demo'
        head = self.get(f'{skill}/SKILL.md').split('---')[1]
        self.assertEqual(json.loads(re.search(r'description: (.*)', head).group(1)), BASIC['description'])
        self.assertNotIn('{{', self.get(f'{skill}/SKILL.md'))
        self.assertTrue(self.get(f'{skill}/references/tracker.md').startswith('# GitHub Issues'))
        self.assertEqual(json.loads(self.get(f'{skill}/cannon.json')), BASIC)
        self.assertTrue(os.path.exists(f'{self.repo}/.agents/skills/demo/SKILL.md'))
        for named in set(re.findall(r'`(?:<skill dir>/)?((?:scripts|references)/[\w.-]+)[ `]', self.get(f'{skill}/SKILL.md'))):
            self.assertTrue(os.path.exists(f'{skill}/{named}'), named)
        self.assertIn('already exists', self.create(ok=False))

    def test_your_settings_stay_readable(self):
        self.create(pr={'ci': ['Tests — all']})
        self.assertIn('"Tests — all"', self.get(f'{self.repo}/.claude/skills/demo/cannon.json'))

    def test_bad_settings_write_nothing(self):
        self.assertIn('workers.count', self.create(ok=False, workers={'count': -1}))
        self.assertFalse(os.path.exists(f'{self.repo}/.claude'))

    def test_update_keeps_what_is_yours_and_refuses_to_lose_edits(self):
        self.create()
        skill, update = f'{self.repo}/.claude/skills/demo', f'{sys.executable} {HERE}/create.py --update demo'
        self.put(f'{skill}/references/project.md', 'mine')
        self.put(f'{skill}/cannon.json', json.dumps({**BASIC, 'tracker': {'kind': 'linear', 'select': 'y'}}))
        self.sh(update)
        self.assertEqual(self.get(f'{skill}/references/project.md'), 'mine')
        self.assertTrue(self.get(f'{skill}/references/tracker.md').startswith('# Linear'))
        self.put(f'{skill}/scripts/watch.py', '# mine')
        self.assertIn('scripts/watch.py', self.sh(update, ok=False))
        self.assertEqual(self.get(f'{skill}/scripts/watch.py'), '# mine')
        self.sh(update + ' --force')
        self.assertIn('Block until', self.get(f'{skill}/scripts/watch.py'))

    def test_update_leaves_other_skills_alone(self):
        os.makedirs(f'{self.repo}/.claude/skills/other')
        self.assertIn('not a cannon', self.sh(f'{sys.executable} {HERE}/create.py --update other', ok=False))


class Headless(InARepo):
    def start(self, kind, **workers_config):
        self.create(workers={'backends': ['headless'], 'harness': kind, 'setup': ['echo "$CANNON_MAIN" > made', 'false', 'echo no > never'], **workers_config})
        self.spec('1', '2')
        return json.loads(self.cannon('launch', '1').splitlines()[-1])

    def test_a_claude_worker_from_launch_to_cleanup(self):
        out = self.start('claude')
        self.assertNotIn('error', out)
        tree = f"{self.tmp}/home/worktrees/repo/fix-1"
        self.until(lambda: os.path.exists(f'{self.tmp}/run/1/setup.log') and 'CANNON_SETUP_EXIT=1' in self.get(f'{self.tmp}/run/1/setup.log'))
        self.assertEqual(self.get(f'{tree}/made').strip(), self.repo)
        self.assertFalse(os.path.exists(f'{tree}/never'))
        self.assertEqual(self.sh('git -C ' + tree + ' rev-parse --abbrev-ref @{u}', ok=False).count('no upstream'), 1)
        prompt = self.get(f'{self.tmp}/run/1/prompt.md')
        self.assertNotIn('{{', prompt)
        self.assertIn('also working on 2,', prompt)

        # A message waits for the turn to end, and then the watcher delivers it.
        self.assertIn('queued', self.cannon('send', '1', '--text', '"COORDINATOR: hi"'))
        self.put(f'{self.fake}/go', '')
        self.until(lambda: os.path.exists(f'{self.tmp}/run/1/exit'))
        self.cannon('watch', '--poll 1 --heartbeat 0')
        self.until(lambda: 'got: COORDINATOR: hi' in self.cannon('peek', '1'))
        args = self.get(f'{self.fake}/claude.args')
        self.assertIn('--permission-mode auto', args)
        self.assertEqual(len(set(re.findall(r'--(?:session-id|resume) (\S+)', args))), 1)
        self.assertIn('exited 0 with no report', self.cannon('watch', '--poll 1 --heartbeat 0'))

        self.sh(f'rm {tree}/made')
        self.assertIn('SAFE', self.cannon('cleanup', '1'))
        self.sh(f'git -C {tree} commit -q --allow-empty -m work')
        self.assertIn('1 commits not on origin', self.cannon('cleanup', '1'))
        self.sh(f'git -C {tree} push -q origin HEAD')
        remove = self.cannon('cleanup', '1').splitlines()[-1]
        self.sh(remove)
        self.assertFalse(os.path.exists(tree))

    def test_a_codex_worker_resumes_its_thread(self):
        self.assertNotIn('error', self.start('codex'))
        self.until(lambda: os.path.exists(f'{self.tmp}/run/1/exit'))
        self.assertIn('resumed', self.cannon('send', '1', '--text', 'more'))
        self.until(lambda: 'resume' in self.get(f'{self.fake}/codex.args'))
        self.assertRegex(self.get(f'{self.fake}/codex.args'), r'exec resume .*workspace-write.* th-1 -')

    def test_refusals_create_nothing(self):
        self.start('codex', count=2)
        self.assertIn('already launched', self.cannon('launch', '1'))
        self.spec('1', '2', claim='')
        self.assertIn('not claimed', self.cannon('launch', '2'))
        self.spec('1', '2')
        self.put(f'{self.fake}/prs.json', '[{"url":"http://pr"}]')
        self.assertIn('open PR', self.cannon('launch', '2'))
        self.put(f'{self.fake}/prs.json', '[]')
        self.sh('git push -q origin main:fix-2')
        self.assertIn('exists on origin', self.cannon('launch', '2'))
        self.sh('git push -q origin :fix-2 && git branch fix-9 && git worktree add -q ../w9 fix-9')
        self.spec('1', '9')
        self.assertIn('already has branch', self.cannon('launch', '9'))
        self.cannon('watch', '--size 1')
        self.assertIn('full at 1', self.cannon('launch', '9'))
        self.assertIn('not in spec.json', self.cannon('launch', '5', ok=False))
        self.assertEqual(len(json.loads(self.get(f'{self.tmp}/run/tasks.json'))), 1)

    def test_reports_prs_and_room(self):
        self.start('codex', count=2)
        self.until(lambda: os.path.exists(f'{self.tmp}/run/1/exit'))
        watching = ('watch', '--poll 1 --heartbeat 0')
        self.report('1', 'BLOCKED\nreason: which one?\n')
        out = self.cannon(*watching)
        self.assertIn('1: BLOCKED: which one?', out)
        self.assertIn('ROOM for 1 more', out)
        self.assertIn('queue: 2', out)
        self.assertIn('heartbeat', self.cannon(*watching))
        self.cannon('send', '1', '--text', 'that-one')
        self.assertFalse(os.path.exists(f'{self.tmp}/run/1/report.md'))
        self.until(lambda: os.path.exists(f'{self.tmp}/run/1/exit'))

        def set_pr(head, conclusion):
            self.put(f'{self.fake}/prs.json', json.dumps([{'number': 7, 'url': 'u', 'state': 'OPEN', 'headRefOid': head, 'mergeStateStatus': 'CLEAN', 'statusCheckRollup': [check('t', conclusion)]}]))
        self.report('1', 'DONE\nsummary: fixed\n')
        set_pr('aaa', 'FAILURE')
        self.assertIn('heartbeat', self.cannon(*watching))  # the worker is told, not the coordinator
        self.until(lambda: self.get(f'{self.fake}/codex.args').count('resume') == 2)
        self.until(lambda: os.path.exists(f'{self.tmp}/run/1/exit'))
        set_pr('bbb', 'SUCCESS')
        self.assertIn('1: PR #7 green, routine', self.cannon(*watching))
        self.cannon('watch', '--close', '1')
        self.assertRegex(self.cannon('dashboard'), r'✓ 1  s +#7  closed')
        self.assertIn('not launched', self.cannon('watch', '--close', '3', ok=False))

    def test_the_live_dashboard_redraws_until_it_is_stopped(self):
        self.start('codex')
        p = subprocess.Popen([sys.executable, '.claude/skills/demo/scripts/dashboard.py', f'{self.tmp}/run', '--live', '1'],
                             cwd=self.repo, env={**self.env, 'COLUMNS': '40'}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))  # a background shell ignores it
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.kill)
        seen = ''
        while seen.count('CPU') < 2:
            line = p.stdout.readline()
            self.assertTrue(line, seen)
            seen += line
            self.assertLessEqual(len(line.rstrip('\n').replace('\x1b[H\x1b[J', '')), 40)
        p.send_signal(signal.SIGINT)
        rest = p.stdout.read()
        self.assertEqual(p.wait(10), 0, rest)
        self.assertNotIn('Traceback', rest)

    def test_a_run_is_over_only_when_nothing_is_left(self):
        self.start('codex')
        self.until(lambda: os.path.exists(f'{self.tmp}/run/1/exit'))
        unfinished = f'{sys.executable} .claude/skills/demo/scripts/finish.py'
        home = f'{self.tmp}/home/runs/demo-20270101-0900-ab12'
        os.makedirs(os.path.dirname(home), exist_ok=True)
        os.symlink(f'{self.tmp}/run', home)

        out = self.cannon('finish', ok=False)
        self.assertIn('1: not closed', out)
        self.assertIn('2: claimed but never launched', out)
        out = self.sh(unfinished)
        self.assertIn('demo-20270101-0900-ab12', out)
        self.assertIn('never watched', out)
        self.report('1', 'DONE\nsummary: fixed\n')
        self.put(f'{self.fake}/prs.json', json.dumps([{'number': 7, 'url': 'u', 'state': 'MERGED', 'headRefOid': 'a', 'mergeStateStatus': 'UNKNOWN', 'statusCheckRollup': []}]))
        self.assertIn('1: PR #7 merged', self.cannon('watch', '--poll 1 --heartbeat 0'))
        self.assertIn('wrapping up', self.cannon('dashboard'))
        self.assertIn('last watched 0 min ago', self.sh(unfinished))

        self.cannon('watch', '--hold', '1')
        self.assertIn('1: on hold', self.cannon('finish', ok=False))
        self.spec('1')
        self.cannon('watch', '--close', '1')
        self.assertIn('1: its worktree is still there', self.cannon('finish', ok=False))
        self.assertIn('queue is empty', self.cannon('watch', '--poll 1 --heartbeat 0'))  # asks for more work once, then says what is left
        self.assertIn('1: its worktree is still there', self.cannon('watch', '--poll 1 --heartbeat 0'))
        os.remove(f'{self.tmp}/home/worktrees/repo/fix-1/made')
        self.sh(self.cannon('cleanup', '1').splitlines()[-1])
        self.assertIn('Nothing is left', self.cannon('finish'))
        self.assertIn('No unfinished runs', self.sh(unfinished))

    def test_the_dashboard_says_what_a_finished_worker_waits_for(self):
        self.start('codex')
        self.until(lambda: os.path.exists(f'{self.tmp}/run/1/exit'))
        self.report('1', 'DONE\nsummary: fixed\n')
        for conclusion, expected in (('', 'waiting on CodeQL'), ('FAILURE', 'CodeQL failed'), ('SUCCESS', 'ready to merge')):
            self.put(f'{self.fake}/prs.json', json.dumps([{'number': 7, 'url': 'u', 'state': 'OPEN', 'headRefOid': conclusion, 'mergeStateStatus': 'CLEAN',
                                                          'statusCheckRollup': [check('CodeQL', conclusion)]}]))
            self.assertIn(expected, self.cannon('dashboard'))

    def test_an_empty_queue_is_mentioned_once(self):
        self.create(workers={'backends': ['headless'], 'harness': 'codex'})
        self.spec()
        self.assertIn('queue is empty', self.cannon('watch', '--poll 1 --heartbeat 0'))
        self.assertNotIn('queue is empty', self.cannon('watch', '--poll 1 --heartbeat 0'))


class Terminals(InARepo):
    def calls(self, tool):
        return [json.loads(line) for line in self.get(f'{self.fake}/{tool}.args').splitlines()]

    def go(self, ids=('1',), **env):
        self.env.update(env)
        self.create(workers={'harness': 'claude', 'permissions': 'bypass'})
        self.spec('1', '9')
        return self.cannon('launch', *ids)

    def test_rex(self):
        out = self.go(('1', '9'), REX_BLOCK='me')
        self.assertIn('"session": "s1"', out)
        self.assertIn('already labelled', out)
        new = next(c for c in self.calls('rex') if c[0] == 'new')
        self.assertEqual(new[1:4], ['1 s', '--cwd', f'{self.tmp}/home/worktrees/repo/fix-1'])
        self.assertIn('--dangerously-skip-permissions', new[-1])
        self.assertIn('sent', self.cannon('send', '1', '--text', '"two words"'))
        self.assertEqual(self.calls('rex')[-2:], [['send', '-b', 'b1', 'two words'], ['send-key', '-b', 'b1', 'enter']])
        self.put(f'{self.fake}/screen', 'Do you want to proceed?\n❯ 1. Yes')
        self.assertIn('permission prompt', self.cannon('watch', '--poll 1 --heartbeat 0'))
        self.assertIn('answer that first', self.cannon('send', '1', '--text', '"two words"', ok=False))
        self.cannon('send', '1', '--text', '1')
        self.assertEqual(self.calls('rex')[-1], ['send', '-b', 'b1', '1'])
        self.assertIn('session kill s1', self.cannon('cleanup', '1'))

    def test_herdr(self):
        self.assertIn('"ws": "w1"', self.go(HERDR_ENV='1'))
        sent = next(c for c in self.calls('herdr') if c[:2] == ['agent', 'prompt'])
        self.assertIn('Resolve issue 1,', sent[-1])
        self.cannon('send', '1', '--text', '1')
        self.assertEqual(self.calls('herdr')[-1], ['agent', 'send-keys', 'w1:p1', '1'])
        self.put(f'{self.fake}/screen', 'Teach auto mode?\n❯ 1. Yes\n  2. Not now')
        self.cannon('send', '1', '--text', 'hi')
        self.assertEqual(self.calls('herdr')[-2:], [['agent', 'send-keys', 'w1:p1', 'esc'], ['agent', 'prompt', 'w1:p1', 'hi']])
        self.assertIn('herdr worktree remove --force --workspace w1', self.cannon('cleanup', '1'))

    def test_a_fresh_coordinator(self):
        self.create(workers={'harness': 'claude', 'models': {'claude': {'hard': 'haiku'}}})
        self.assertIn('not inside herdr or Rex', self.sh(f'{sys.executable} .claude/skills/demo/scripts/start.py "go"', ok=False))
        self.env.update(HERDR_ENV='1', HERDR_WORKSPACE_ID='w0', CLAUDECODE='1')
        self.assertIn('running in w0:p2', self.sh(f'{sys.executable} .claude/skills/demo/scripts/start.py "go"'))
        started, prompted = self.calls('herdr')[1:3]
        self.assertNotIn('haiku', started)
        self.assertIn(f'{self.repo}/.claude/skills/demo/SKILL.md', prompted[-1])

    def test_native(self):
        out = json.loads(self.go(CLAUDECODE='1'))
        self.assertIn('isolated in its own worktree', out['next'])
        self.assertIn('git switch -c fix-1 --no-track origin/main', self.get(f'{self.tmp}/run/1/prompt.md'))
        self.assertNotIn('"next"', self.get(f'{self.tmp}/run/tasks.json'))
        self.report('1', 'DONE\nsummary: ok\n')
        self.put(f'{self.fake}/prs.json', json.dumps([{'number': 7, 'url': 'u', 'state': 'OPEN', 'headRefOid': 'a', 'mergeStateStatus': 'DIRTY', 'statusCheckRollup': []}]))
        self.assertIn('pass this on', self.cannon('watch', '--poll 1 --heartbeat 0'))


if __name__ == '__main__':
    unittest.main()
