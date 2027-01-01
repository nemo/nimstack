"""The cannon's settings (../cannon.json) and a run's files. Every other script goes through here.

A run directory, ~/.cannon/runs/<run_id>/, holds:
  spec.json        the ranked queue, written by the coordinator (launch.py documents it)
  tasks.json       what was launched
  state.json       what the watcher has already reported, plus closed/held flags and the size cap
  <ID>/            that worker's prompt, setup log, report.md, and, when headless, its log
"""
import json
import os
import re
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, '..', 'cannon.json')
HOME = os.path.expanduser(os.environ.get('CANNON_HOME', '~/.cannon'))

BACKENDS = ('herdr', 'rex', 'native', 'headless')
HARNESSES = ('auto', 'claude', 'codex', 'pi')
CHOICES = {
    'launch': ('ask', 'auto'),
    'merge': ('ask', 'auto', 'user'),
    'merge_close_read': ('ask', 'auto', 'user'),
    'close_already_fixed': ('ask', 'auto'),
    'file_followups': ('ask', 'auto', 'report'),
}
DEFAULTS = {
    'base_branch': 'main',
    'workers': {
        'backends': ['herdr', 'rex', 'native', 'headless'],  # the first one usable here wins
        'harness': 'auto',                                   # the one the coordinator runs on
        'count': 3,                                          # a number, or "max"
        'models': {},                                        # {"claude": {"easy": "sonnet", "hard": "opus"}}
        'effort': None,
        'permissions': 'guarded',                            # or "bypass"
        'mcp_config': None,                                  # Claude: load only the MCP servers in this file, which sits beside cannon.json
        'args': [],
        'setup': [],
    },
    'max_mode': {'start': 2, 'ceiling': 10, 'cpu_busy_below': 75, 'memory_free_above': 20, 'settle_seconds': 240},
    'run': {'max_issues': None},
    'policy': {
        'launch': 'ask', 'merge': 'ask', 'merge_close_read': 'ask', 'close_already_fixed': 'ask',
        'file_followups': 'ask', 'grow_past': None, 'worker_stops_for': [], 'rules': [],
    },
    'brief': {'procedure': '', 'deliverable': 'an open PR that resolves the issue, with tests for what changed', 'never': []},
    'pr': {
        'ci': 'any',                                         # "any", "none", or a list of check/workflow names
        'risk_paths': [], 'large_lines': 300,
        'not_code': ['*.md', '*.mdx', '*.txt', '*.lock', '*package-lock.json', '*pnpm-lock.yaml'],
    },
    'cleanup_ignore': ['package-lock.json'],
}


def problems(c):
    """What is wrong with a merged config, as a list of sentences."""
    out = []
    for path in ('name', 'description', 'repo', 'tracker.kind', 'tracker.select'):
        node = c
        for key in path.split('.'):
            node = node.get(key) if isinstance(node, dict) else None
        if not node:
            out.append(f'{path} is required')
    out += [f'{k} is not a setting' for k in sorted(set(c) - set(DEFAULTS) - {'name', 'description', 'repo', 'tracker'})]
    if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', c.get('name') or 'x'):
        out.append('name must be lowercase words joined by hyphens')
    for section, default in DEFAULTS.items():
        if isinstance(default, dict):
            out += [f'{section}.{k} is not a setting' for k in sorted(set(c[section]) - set(default))]
    w, m, p = c['workers'], c['max_mode'], c['policy']
    out += [f'workers.backends: {b!r} is not one of {BACKENDS}' for b in w['backends'] if b not in BACKENDS]
    if not w['backends']:
        out.append('workers.backends is empty')
    if w['harness'] not in HARNESSES:
        out.append(f'workers.harness must be one of {HARNESSES}')
    if w['count'] != 'max' and not (type(w['count']) is int and w['count'] > 0):
        out.append('workers.count must be a positive number or "max"')
    if w['permissions'] not in ('guarded', 'bypass'):
        out.append('workers.permissions must be "guarded" or "bypass"')
    if not 0 < m['start'] <= m['ceiling']:
        out.append('max_mode.start must be between 1 and max_mode.ceiling')
    if not (0 < m['cpu_busy_below'] <= 100 and 0 <= m['memory_free_above'] < 100):
        out.append('max_mode thresholds are percentages')
    out += [f'policy.{k} must be one of {v}' for k, v in CHOICES.items() if p[k] not in v]
    for r in p['rules']:
        if not (isinstance(r, dict) and r.get('when') and r.get('do') in ('auto', 'ask', 'hold')):
            out.append(f'policy.rules: {r!r} needs "when", and "do" as auto, ask or hold')
    if not (c['pr']['ci'] in ('any', 'none') or (isinstance(c['pr']['ci'], list) and c['pr']['ci'])):
        out.append('pr.ci must be "any", "none" or a list of check names')
    return out


def merge(raw):
    """The settings with every default filled in, one level deep."""
    return {**raw, **{k: {**d, **raw.get(k, {})} if isinstance(d, dict) else raw.get(k, d) for k, d in DEFAULTS.items()}}


def load(path=CONFIG_PATH):
    with open(path, encoding='utf-8') as f:
        config = merge(json.load(f))
    wrong = problems(config)
    if wrong:
        raise SystemExit('cannon.json:\n  ' + '\n  '.join(wrong))
    return config


# ---- small helpers -------------------------------------------------------------------------

def run(cmd, timeout=90, cwd=None):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    except (subprocess.TimeoutExpired, FileNotFoundError) as error:
        return subprocess.CompletedProcess(cmd, 1, '', str(error))


def run_json(cmd, timeout=90):
    """Parsed stdout, or None when the command failed."""
    p = run(cmd, timeout)
    try:
        return json.loads(p.stdout) if p.returncode == 0 else None
    except ValueError:
        return None


def slug(text):
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')


def read_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_json(path, data):
    """Replace the file in one step, so a reader never sees half of it."""
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(path + '.tmp', path)


# ---- a run's files -------------------------------------------------------------------------

class Run:
    def __init__(self, path):
        self.dir = os.path.abspath(os.path.expanduser(path))
        if not os.path.exists(self.file('spec.json')):
            raise SystemExit(f'{self.dir} has no spec.json')

    def file(self, *parts):
        return os.path.join(self.dir, *parts)

    def spec(self):
        return read_json(self.file('spec.json'), {})

    def tasks(self):
        return read_json(self.file('tasks.json'), [])

    def state(self):
        return read_json(self.file('state.json'), {})

    def save_state(self, state):
        write_json(self.file('state.json'), state)

    def flag(self, task_id, **flags):
        state = self.state()
        state.setdefault(task_id, {}).update(flags)
        self.save_state(state)

    def watched(self):
        """Whether a watcher is on this run, in words. One that stopped may only be handing over to its coordinator."""
        seen = self.state().get('_cannon', {}).get('watched')
        if not seen:
            return 'never watched'
        try:
            os.kill(seen['pid'], 0)
            alive = time.time() - seen['at'] < 600  # otherwise another process may have its number
        except OSError:
            alive = False
        return 'being watched now' if alive else f"last watched {(time.time() - seen['at']) // 60:.0f} min ago"

    def task_file(self, task_id, name):
        folder = self.file(slug(task_id))
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, name)

    def pick(self, ids):
        """The launched tasks with these ids, or all of them. An unknown id is an error, never "all"."""
        tasks = self.tasks()
        unknown = set(ids) - {t['id'] for t in tasks}
        if unknown:
            raise SystemExit(f"not launched in this run: {', '.join(sorted(unknown))}")
        return [t for t in tasks if not ids or t['id'] in ids]

    def active(self):
        """Launched tasks that still take up a slot."""
        state = self.state()
        return [t for t in self.tasks() if not (state.get(t['id'], {}).keys() & {'closed', 'held'})]

    def queued(self):
        """Spec tasks not launched and not dropped, in rank order."""
        launched = {t['id'] for t in self.tasks()}
        return [t for t in self.spec().get('tasks', []) if t['id'] not in launched and not t.get('dropped')]

    def report(self, task_id):
        """{kind, line, text, stamp} from the worker's report file, or None."""
        path = self.file(slug(task_id), 'report.md')
        if not os.path.exists(path):
            return None
        with open(path) as f:
            text = f.read()
        m = re.match(r'\s*(DONE|BLOCKED)\b', text)
        if not m:
            return None  # still being written
        line = re.search(r'(?m)^(?:summary|reason):[ \t]*(.+)$', text)
        return {'kind': m.group(1), 'line': line.group(1).strip()[:200] if line else '', 'text': text,
                'stamp': os.stat(path).st_mtime_ns}
