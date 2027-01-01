"""Where workers live. Start one, see what it is doing, talk to it, find what to delete.

  herdr     a herdr worktree and workspace, with the agent in its pane
  rex       a git worktree, and a Rex session whose terminal runs the agent
  headless  a git worktree, and a detached `claude -p` or `codex exec`; a message resumes it
  native    the coordinator's own subagent in its own worktree (Claude Code). Scripts can't start
            or message one, so launch.py prints what to do and the watcher asks you to pass things on.

A tasks.json entry holds id, short, branch, backend, harness and created_at, plus what its
backend needs: ws and term (herdr), session and block (rex), cli_session (headless Claude).
Ids only mean something on the machine that made them.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import time
import uuid

from config import HOME, run, run_json, slug

# ---- what Claude Code's screen shows -------------------------------------------------------
# herdr and Rex report an agent's state, but an agent waiting on its own background work looks
# idle to them. `watch.py --self-test` checks these against real screen text.
SPINNER = re.compile(r'^\s*\S\s+\S+…\s+\(', re.M)
BACKGROUND = re.compile(
    r'Waiting for \d+ (dynamic )?(workflow|background|task|agent)'
    r'|agents done ·'
    r'|\d+ (shells?|tasks?|agents?|monitors?) (still )?running'
    r'|· \d+ (monitor|shell)s?\b', re.I)
APPROVAL = re.compile(r'Do you want to (proceed|make this edit|create|allow)[^\n]*\?|❯ 1\. Yes(?!\s+2\. Not now)|(Trust this repository|one you trust)\?')
# A tip with a menu, not a question about the work. Typing over it would choose its first answer.
TIP = re.compile(r'❯ 1\. Yes\s+2\. Not now')
SCREENS = [
    (SPINNER, '· Nucleating… (7m 58s · ↓ 34.9k tokens', True),
    (SPINNER, '✶ Sautéing… (13s · ↓ 572 tokens)', True),
    (SPINNER, '✻ Sautéed for 55m 30s · done 5:22 PM', False),
    (BACKGROUND, '✻ Waiting for 1 dynamic workflow to finish', True),
    (BACKGROUND, '◯ review  Run review …   12/15 agents done · 30m 53s', True),
    (BACKGROUND, '⏵⏵ bypass permissions on · PR #550 · 1 monitor · ← for agents', True),
    (BACKGROUND, '✻ Sautéed for 1m · done 6:16 PM · 1 monitor still running', True),
    (BACKGROUND, '⏵⏵ bypass permissions on (shift+tab to cycle) · PR #548 · ← for agents', False),
    (APPROVAL, ' Dangerous rm operation on possibly-empty variable path: $SP/$name\n Do you want to proceed?\n ❯ 1. Yes\n   2. No', True),
    (APPROVAL, ' Trust this repository?\n\n /Users/me/repo\n ❯ No, exit\n   Yes, I trust this repository', True),
    (APPROVAL, '  Teach auto mode about your environment?\n\n  ❯ 1. Yes\n    2. Not now\n    3. Don\'t show again', False),
    (APPROVAL, '⏺ The gate is still running. Do you want me to proceed with evals? I will wait.', False),
]


def screen_state(text, reported):
    """'approval', 'working' or 'idle', from the screen's tail and what the terminal app reports."""
    tail = text[-1500:]
    if reported == 'blocked' or APPROVAL.search(tail):
        return 'approval'
    if reported == 'working' or SPINNER.search(tail) or BACKGROUND.search(tail):
        return 'working'
    return 'idle'


# ---- choosing -------------------------------------------------------------------------------

def harness(config):
    """The agent CLI workers run on."""
    chosen = config['workers']['harness']
    if chosen != 'auto':
        return chosen
    if os.environ.get('PI_CODING_AGENT') == 'true' or os.environ.get('AI_AGENT') == 'pi':
        return 'pi'
    if os.environ.get('CLAUDECODE') == '1':
        return 'claude'
    return 'codex' if any(k.startswith('CODEX_') for k in os.environ) else 'claude'


def why_not(backend, kind):
    """Why this backend can't be used from this session, or None."""
    if backend == 'herdr':
        return None if os.environ.get('HERDR_ENV') == '1' else 'not inside a herdr pane'
    if backend == 'rex':
        # An unrelated tool is also called `rex`, so being on PATH proves nothing.
        return None if os.environ.get('REX_BLOCK') else 'not inside a Rex terminal'
    if backend == 'native':
        return None if os.environ.get('CLAUDECODE') == '1' and kind == 'claude' else 'needs Claude Code for coordinator and workers'
    if kind not in ('claude', 'codex'):
        return f'{kind} has no headless mode here'
    return None if shutil.which(kind) else f'{kind} is not on PATH'


def backend(config):
    kind, reasons = harness(config), []
    for name in config['workers']['backends']:
        reason = why_not(name, kind)
        if not reason:
            return name
        reasons.append(f'{name}: {reason}')
    raise SystemExit('no configured worker backend works here:\n  ' + '\n  '.join(reasons))


def model_for(config, kind, task):
    return task.get('model') or config['workers']['models'].get(kind, {}).get(task.get('tier', 'hard'))


def agent_args(config, kind, task, folder=None):
    """The CLI's own flags for one worker. `folder` is its run folder, which a guarded one may write to."""
    w = config['workers']
    model = model_for(config, kind, task)
    effort, bypass = task.get('effort') or w['effort'], w['permissions'] == 'bypass'
    args = []
    if kind == 'claude':
        # --allowedTools and --mcp-config take several values, so neither can be last: it would swallow a prompt.
        # (--add-dir would open the run folder too, but asks the user to confirm each new folder.)
        args += ['--allowedTools', f'Read(/{folder}/**)', f'Edit(/{folder}/**)'] if folder else []
        if w['mcp_config']:
            args += ['--mcp-config', os.path.abspath(os.path.expanduser(w['mcp_config'])), '--strict-mcp-config']
        args += ['--model', model] if model else []
        args += ['--effort', effort] if effort else []
        args += ['--dangerously-skip-permissions'] if bypass else ['--permission-mode', 'auto']
    elif kind == 'codex':
        # All -c, because `codex exec resume` takes no -s or --add-dir.
        args += ['-m', model] if model else []
        args += ['-c', f'model_reasoning_effort="{effort}"'] if effort else []
        writable = [os.path.join(main_checkout(), '.git'), folder or HOME]  # commits from a worktree land in the main .git
        args += ['--dangerously-bypass-approvals-and-sandbox'] if bypass else [
            '-c', 'sandbox_mode="workspace-write"', '-c', 'sandbox_workspace_write.network_access=true',
            '-c', f'sandbox_workspace_write.writable_roots={json.dumps(writable)}']
    else:
        args += ['--model', model] if model else []
        args += ['--thinking', effort] if effort else []
    return args + w['args']


# ---- worktrees -----------------------------------------------------------------------------

def main_checkout():
    return os.path.dirname(run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir']).stdout.strip())


def worktree(branch):
    """The checkout that has this branch on this machine, or None."""
    path = None
    for line in run(['git', 'worktree', 'list', '--porcelain']).stdout.splitlines():
        if line.startswith('worktree '):
            path = line[len('worktree '):]
        elif line == f'branch refs/heads/{branch}':
            return path
    return None


def add_worktree(config, branch):
    """(path, error) for a new worktree on a new branch off the latest base."""
    root = main_checkout()
    path = os.path.join(HOME, 'worktrees', os.path.basename(root), slug(branch))
    # --no-track, so that a bare `git push` can't reach the base branch.
    p = run(['git', 'worktree', 'add', '--no-track', '-b', branch, path, f"origin/{config['base_branch']}"], timeout=300)
    return (path, None) if p.returncode == 0 else (None, p.stderr.strip()[-800:])


def setup_script(config, r, task_id):
    """The repo's setup commands as a script, run beside the agent. CANNON_MAIN is the main checkout."""
    path = r.task_file(task_id, 'setup.sh')
    with open(path, 'w') as f:
        f.write('\n'.join(['set -e', f'export CANNON_MAIN={shlex.quote(main_checkout())}', *config['workers']['setup']]) + '\n')
    return path


def detach(script, cwd):
    subprocess.Popen(['/bin/sh', '-c', script], cwd=cwd, start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---- herdr and Rex -------------------------------------------------------------------------

def herdr(*args, timeout=90):
    """(result, error): herdr prints JSON on stdout, or on stderr with exit 1."""
    p = run(['herdr', *args], timeout)
    if p.returncode:
        return None, (p.stderr or p.stdout).strip()[:800]
    try:
        return json.loads(p.stdout)['result'], None
    except (ValueError, KeyError):
        return None, f'unparseable herdr output: {p.stdout[:300]}'


def start_in_pane(pane, name, kind, args, prompt):
    """Start an agent in a herdr pane and give it its prompt. Returns an error, or None."""
    _, error = herdr('agent', 'start', name, '--kind', kind, '--pane', pane, '--timeout', '120000', '--', *args, timeout=180)
    if error and 'agent_not_ready' in error:
        return 'the agent stopped at a question while starting, usually whether to trust this repo. Only the user can answer that: ' \
               f'have them open `{kind}` in the main checkout once, then launch again'
    if error:
        return f'agent start: {error}'
    _, error = herdr('agent', 'prompt', pane, prompt)
    if error:
        return f'prompt: {error}'
    _, error = herdr('agent', 'wait', pane, '--until', 'working', '--until', 'blocked', '--timeout', '30000', timeout=60)
    return f'prompt sent but the agent never started working: {error}' if error else None


def rex_binary():
    bundled = os.path.join(os.environ.get('REX_BIN_DIR', ''), 'rex')
    return bundled if os.path.exists(bundled) else 'rex'


def rex(*args, timeout=90):
    """(stdout, error)"""
    p = run([rex_binary(), *args], timeout)
    return (p.stdout, None) if p.returncode == 0 else (None, (p.stderr or p.stdout).strip()[:800] or f'rex exited {p.returncode}')


def start_in_rex(label, path, kind, args, prompt_file):
    """Start an agent in a new Rex session. Returns ({session, block}, error)."""
    # The prompt is an argument, not typed, so nothing depends on when the agent is ready for input.
    command = f'{shlex.join([kind, *args])} "$(cat {shlex.quote(prompt_file)})"'
    out, error = rex('new', label, '--cwd', path, '--keep-open', '--json', '--', 'sh', '-c', command)
    if error:
        return {}, f'rex new: {error}'
    session = json.loads(out)['session_id']
    out, error = rex('api', 'call', 'session.list_blocks', json.dumps({'session_id': session}))
    blocks = json.loads(out).get('blocks', []) if not error else []
    if not blocks:
        return {'session': session}, f'the Rex session has no terminal: {error}'
    return {'session': session, 'block': blocks[0]['block_id']}, None


def rex_status(block):
    out, error = rex('block', 'call', '-b', block, 'program_status')
    states = {r.get('state') for r in json.loads(out).get('records', [])} if not error else set()
    return next((s for s in ('blocked', 'working') if s in states), None)


# ---- headless ------------------------------------------------------------------------------

def headless_run(config, r, t, path, prompt_file, resume):
    """Start one headless turn. Its exit status lands in the task's `exit` file when it ends."""
    log, done = r.task_file(t['id'], 'agent.log'), r.task_file(t['id'], 'exit')
    args = agent_args(config, t['harness'], t, os.path.dirname(log))
    if t['harness'] == 'claude':
        cmd = ['claude', '-p', *args, '--output-format', 'stream-json', '--verbose', '--resume' if resume else '--session-id', t['cli_session']]
    elif resume:
        with open(log) as f:
            thread = re.search(r'"thread_id":"([^"]+)"', f.read())
        if not thread:
            return 'Codex never reported a session to resume'
        cmd = ['codex', 'exec', 'resume', *args, '--json', thread.group(1), '-']
    else:
        cmd = ['codex', 'exec', *args, '--json', '-']
    if os.path.exists(done):
        os.remove(done)
    q = shlex.quote
    detach(f'echo $$ > {q(r.task_file(t["id"], "pid"))}; {shlex.join(cmd)} < {q(prompt_file)} >> {q(log)} 2>&1; echo $? > {q(done)}', path)
    return None


def headless_state(r, t):
    """'working', or 'exited <status>'."""
    done = r.task_file(t['id'], 'exit')
    if os.path.exists(done):
        with open(done) as f:
            return f'exited {f.read().strip()}'
    try:
        with open(r.task_file(t['id'], 'pid')) as f:
            os.kill(int(f.read()), 0)
        return 'working'
    except (OSError, ValueError):
        # No exit file and no process: it is still starting, or it was killed.
        age = time.time() - os.stat(r.task_file(t['id'], 'prompt.md')).st_mtime
        return 'working' if age < 30 else 'exited (killed)'


def headless_text(log):
    """What the agent said, one paragraph per message, from Claude's or Codex's JSON log."""
    said = []
    if not os.path.exists(log):
        return ''
    with open(log) as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                said.append(line.rstrip())  # an error the CLI printed
                continue
            if e.get('type') == 'assistant':
                said += [b['text'] for b in e['message']['content'] if b.get('type') == 'text']
            elif e.get('type') == 'result' and e.get('is_error'):
                said.append(f"error: {e.get('result') or e.get('subtype')}")
            elif (e.get('item') or {}).get('type') == 'agent_message' and e['type'] == 'item.completed':
                said.append(e['item']['text'])
            elif e.get('type') in ('error', 'turn.failed'):
                said.append(f'error: {line.strip()[:400]}')
    return '\n'.join(said)


def deliver(config, r, t):
    """Resume a finished headless worker with the messages waiting for it. Returns an error, or None."""
    inbox, taken = r.task_file(t['id'], 'inbox'), r.task_file(t['id'], 'message.md')
    path = worktree(t['branch'])
    if not os.path.exists(inbox) or headless_state(r, t) == 'working':
        return None
    if not path:
        return 'its worktree is gone'
    try:
        os.rename(inbox, taken)  # only one of send.py and watch.py can win this
    except FileNotFoundError:
        return None
    return headless_run(config, r, t, path, taken, resume=True)


# ---- the same four questions for every backend ----------------------------------------------

def start(config, r, task, prompt):
    """Start a worker. Returns the tasks.json fields, plus 'error' on failure or 'next' for a native one."""
    kind, where, base = harness(config), backend(config), config['base_branch']
    t = {'backend': where, 'harness': kind, 'branch': task['branch']}
    label = f"{task['id']} {task['short']}"
    prompt_file = r.task_file(task['id'], 'prompt.md')
    with open(prompt_file, 'w') as f:
        f.write(prompt)
    script, log = setup_script(config, r, task['id']), r.task_file(task['id'], 'setup.log')
    if where == 'native':
        model = model_for(config, kind, task)
        return {**t, 'next': f'Start a background subagent named {slug(task["id"])}, isolated in its own worktree'
                             f'{f", on model {model}" if model else ""}, with the prompt: Read {prompt_file} and do what it says.'}

    fetched = run(['git', 'fetch', '-q', 'origin', base], timeout=180)
    if fetched.returncode:
        return {**t, 'error': f'git fetch: {fetched.stderr.strip()[-400:]}'}
    if where == 'herdr':
        # --cwd names the repo; without it herdr uses the focused workspace's. It must be the
        # main checkout, because herdr refuses a linked worktree as the source.
        made, error = herdr('worktree', 'create', '--cwd', main_checkout(), '--branch', task['branch'], '--base', f'origin/{base}',
                            '--label', label, '--no-focus', timeout=300)
        if error:
            return {**t, 'error': error}
        path = made['worktree']['path']
        t.update(ws=made['workspace']['workspace_id'], term=made['root_pane']['pane_id'])
        # herdr makes the base the branch's upstream, so a bare `git push` would reach it.
        run(['git', '-C', path, 'branch', '--unset-upstream'])
    else:
        path, error = add_worktree(config, task['branch'])
        if error:
            return {**t, 'error': error}

    detach(f'sh {shlex.quote(script)} > {shlex.quote(log)} 2>&1; echo CANNON_SETUP_EXIT=$? >> {shlex.quote(log)}', path)
    args = agent_args(config, kind, task, os.path.dirname(log))
    if where == 'herdr':
        error = start_in_pane(t['term'], f"cannon-{slug(task['id'])}"[:32].rstrip('-'), kind, args, prompt)
    elif where == 'rex':
        made, error = start_in_rex(label, path, kind, args, prompt_file)
        t.update(made)
    else:
        t.update({k: task[k] for k in ('model', 'tier', 'effort') if task.get(k)}, cli_session=str(uuid.uuid4()))
        error = headless_run(config, r, {**t, 'id': task['id']}, path, prompt_file, resume=False)
    if error:
        return {**t, 'error': f'{error}. Its worktree is still there, and has to go before a retry: {delete_command(t, path)}'}
    return t


def read(r, t, lines=300):
    """The worker's recent text; None when it can't be read."""
    if t['backend'] == 'herdr':
        p = run(['herdr', 'pane', 'read', t['term'], '--source', 'recent-unwrapped', '--lines', str(lines)])
        return p.stdout if p.returncode == 0 else None
    if t['backend'] == 'rex':
        out, _ = rex('capture', '-b', t['block'], '--trim', '--unwrap')
        return None if out is None else '\n'.join(out.splitlines()[-lines:])
    if t['backend'] == 'headless':
        return headless_text(r.task_file(t['id'], 'agent.log'))
    return ''


def observe(r, t):
    """(state, text). State: working, approval, idle, gone, 'exited <status>', or unknown for a native worker."""
    if t['backend'] == 'native':
        return 'unknown', ''
    text = read(r, t)
    if text is None:
        return 'gone', ''
    if t['backend'] == 'headless':
        return headless_state(r, t), text
    if t['backend'] == 'rex':
        return screen_state(text, rex_status(t['block'])), text
    result, _ = herdr('agent', 'get', t['term'])
    return screen_state(text, ((result or {}).get('agent') or {}).get('agent_status')), text


def send(config, r, t, text):
    """Give a worker one paragraph. Returns (ok, detail)."""
    text, menu = ' '.join(text.split()), len(text) == 1 and text.isdigit()
    if t['backend'] == 'native':
        return False, 'native workers are messaged by the coordinator, with its own tool'
    if t['backend'] == 'headless':
        with open(r.task_file(t['id'], 'inbox'), 'a') as f:
            f.write(text + '\n\n')
        error = deliver(config, r, t)
        waiting = os.path.exists(r.task_file(t['id'], 'inbox'))
        return not error, error or ('queued until this turn ends; the watcher delivers it' if waiting else 'resumed with it')
    if not menu:
        state, screen = observe(r, t)
        if state == 'approval':
            return False, 'it is waiting on a prompt; answer that first'
        if TIP.search(screen[-1500:]):
            _, error = herdr('agent', 'send-keys', t['term'], 'esc') if t['backend'] == 'herdr' else rex('send-key', '-b', t['block'], 'escape')
            if error:
                return False, f'a tip is in the way and could not be closed: {error}'
            time.sleep(0.5)
    if t['backend'] == 'herdr':
        # `agent prompt` refuses an agent at a menu, so a menu answer ("1") is a key press.
        _, error = herdr('agent', 'send-keys' if menu else 'prompt', t['term'], text)
        return not error, error or 'sent'
    _, error = rex('send', '-b', t['block'], text)
    if not error and not menu:
        time.sleep(0.5)  # an Enter that arrives with the text is taken as part of a paste
        _, error = rex('send-key', '-b', t['block'], 'enter')
    return not error, error or 'sent'


def delete_command(t, path):
    """What removes this worker's checkout, terminal and branch. cleanup.py has already ruled it safe."""
    branch = f"git branch -D {shlex.quote(t['branch'])}"
    if t['backend'] == 'herdr':
        # --force because installs leave lockfile edits, which cleanup.py ruled the only changes.
        return f"herdr worktree remove --force --workspace {t['ws']} && {branch}"
    if t['backend'] == 'native':  # Claude Code made the worktree on a branch of its own, which stays behind
        branch += f" && git branch -D {shlex.quote('worktree-' + os.path.basename(path))}"
    # Twice, because an agent CLI locks the worktree it works in.
    remove = f'git worktree remove --force --force {shlex.quote(path)} && {branch}'
    return f"{shlex.quote(rex_binary())} session kill {shlex.quote(t['session'])} && {remove}" if t.get('session') else remove


def holder(task):
    """What on this machine already has this issue, or None."""
    path = worktree(task['branch'])
    if path:
        return f"worktree {path} already has branch {task['branch']}"
    labels = []
    if os.environ.get('HERDR_ENV') == '1':
        labels = [w.get('label', '') for w in (herdr('workspace', 'list')[0] or {}).get('workspaces', [])]
    elif os.environ.get('REX_BLOCK'):
        labels = [s.get('label') or '' for s in (run_json([rex_binary(), 'ls', '--json']) or {}).get('sessions', [])]
    return next((f'a workspace is already labelled "{x}"' for x in labels if x.split(' ')[0] == task['id']), None)
