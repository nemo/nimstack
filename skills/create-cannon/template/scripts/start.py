#!/usr/bin/env python3
"""Open a fresh coordinator in a new herdr tab or Rex session, and hand it the request.

  start.py "<what the user asked for>"

Only for when the user asks for a separate coordinator: normally the session they ran the skill in
coordinates. A fresh one costs less to run, because it doesn't re-read a long conversation on
every call. It needs herdr or Rex.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as settings  # noqa: E402
import workers  # noqa: E402


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    config = settings.load()
    name, kind = config['name'], workers.harness({'workers': {'harness': 'auto'}})
    root = settings.run(['git', 'rev-parse', '--show-toplevel']).stdout.strip()
    # The user's own default model coordinates; only workers get one picked for them.
    args = workers.agent_args({**config, 'workers': {**config['workers'], 'models': {}, 'effort': None, 'args': []}}, kind, {}, settings.HOME)
    skill = os.path.join(os.path.dirname(settings.HERE), 'SKILL.md')
    prompt = f'Coordinate a {name} run, following {skill}. You are the separate coordinator the user asked for, so do not open another. The request: {sys.argv[1]}'
    if os.environ.get('HERDR_ENV') == '1':
        tab, error = workers.herdr('tab', 'create', '--workspace', os.environ['HERDR_WORKSPACE_ID'], '--cwd', root, '--label', name, '--focus')
        place = tab and tab['root_pane']['pane_id']
        error = error or workers.start_in_pane(place, f"{name[:20]}-{settings.slug(place)}", kind, args, prompt)
    elif os.environ.get('REX_BLOCK'):
        with tempfile.NamedTemporaryFile('w', suffix='.md', delete=False) as f:
            f.write(prompt)
        made, error = workers.start_in_rex(name, root, kind, args, f.name)
        place = made.get('session')
    else:
        raise SystemExit('not inside herdr or Rex: coordinate from this session')
    print(error or f'coordinator running in {place}')
    raise SystemExit(1 if error else 0)


if __name__ == '__main__':
    main()
