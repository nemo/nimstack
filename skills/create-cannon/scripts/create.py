#!/usr/bin/env python3
"""Write a cannon into a repo as a project skill, or bring one up to date.

  create.py <settings.json>   # new cannon, from the settings (see ../SKILL.md)
  create.py --update <name>   # refresh its scripts and instructions; its settings and notes stay

Run it from anywhere inside the repo. The cannon is complete in itself: whoever clones the repo
can use it without this skill. `.cannon.json` in it records what was generated, so an update
can tell your edits from ours, and refuses to overwrite them (--force overwrites them).
"""
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, '..', 'template')
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(TEMPLATE, 'scripts'))
import config as settings  # noqa: E402

SKILL = os.path.join('.claude', 'skills')
MANIFEST = '.cannon.json'
NOTES = '''# Notes on this repo

Yours to edit: updates never touch this file. The coordinator reads it before picking, and can
quote from it in a worker's `notes`. Put here what the settings can't say, such as which areas
clash when two workers touch them, how deploys work, or how to read and update the tracker.
'''


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def generated(config):
    """{path: content} of everything in the skill that updates own."""
    out = {'scripts/.gitignore': '__pycache__/\n'}
    for folder in ('scripts', 'references'):
        for name in sorted(os.listdir(os.path.join(TEMPLATE, folder))):
            path = os.path.join(TEMPLATE, folder, name)
            if os.path.isfile(path) and not name.startswith('.'):
                with open(path) as f:
                    out[f'{folder}/{name}'] = f.read()
    trackers = os.path.join(TEMPLATE, 'references', 'trackers')
    kind = config['tracker']['kind']
    with open(os.path.join(trackers, f'{kind}.md' if kind in ('linear', 'github') else 'other.md')) as f:
        out['references/tracker.md'] = f.read()
    with open(os.path.join(TEMPLATE, 'SKILL.template.md')) as f:
        # A JSON string is a valid YAML one, so any description is safe in the frontmatter.
        out['SKILL.md'] = f.read().replace('{{name}}', config['name']).replace('{{description}}', json.dumps(config['description'], ensure_ascii=False))
    return out


def write(folder, files, force):
    """Write the generated files, and remove ones we no longer generate. Refuses to lose edits."""
    old = settings.read_json(os.path.join(folder, MANIFEST), {}).get('files', {})

    def current(path):
        full = os.path.join(folder, path)
        if not os.path.exists(full):
            return None
        with open(full) as f:
            return digest(f.read())
    edited = [p for p in sorted({*old, *files}) if current(p) not in (None, old.get(p), digest(files.get(p, '')))]
    if edited and not force:
        raise SystemExit('edited since it was generated, so not updated: ' + ', '.join(edited)
                         + '\nMove the edits into cannon.json or references/project.md, or pass --force to lose them.')
    for path in set(old) - set(files):
        if current(path):
            os.remove(os.path.join(folder, path))
    for path, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(folder, path)), exist_ok=True)
        with open(os.path.join(folder, path), 'w') as f:
            f.write(text)
    settings.write_json(os.path.join(folder, MANIFEST), {
        'by': 'https://github.com/nemo/nimstack (create-cannon)', 'version': digest(json.dumps(files, sort_keys=True)),
        'files': {p: digest(t) for p, t in sorted(files.items())}})


def link_for_codex(root, name):
    """Codex reads .agents/skills. Returns a line about it."""
    link, target = os.path.join(root, '.agents', 'skills', name), os.path.join(root, SKILL, name)
    if os.path.realpath(link) == os.path.realpath(target):
        return 'Codex finds it through .agents/skills'
    if os.path.lexists(link):
        return f'.agents/skills/{name} is something else, so it was left alone: Codex will not find this cannon'
    os.makedirs(os.path.dirname(link), exist_ok=True)
    os.symlink(os.path.relpath(target, os.path.dirname(link)), link)
    return f'linked from .agents/skills/{name} for Codex'


def main():
    force, args = '--force' in sys.argv, [a for a in sys.argv[1:] if a != '--force']
    update = args[:1] == ['--update']
    if len(args) != 1 + update:
        raise SystemExit(__doc__)
    root = settings.run(['git', 'rev-parse', '--show-toplevel']).stdout.strip()
    if not root:
        raise SystemExit('not inside a git repo')
    if update:
        folder = os.path.join(root, SKILL, args[1])
        if not os.path.exists(os.path.join(folder, MANIFEST)):
            raise SystemExit(f'{folder} is not a cannon made by this skill')
        config = settings.load(os.path.join(folder, 'cannon.json'))
        if config['name'] != args[1]:
            raise SystemExit(f"its cannon.json is named {config['name']!r}: rename the folder or the setting so they match")
    else:
        config = settings.load(args[0])
        folder = os.path.join(root, SKILL, config['name'])
        if os.path.lexists(folder):
            raise SystemExit(f'{folder} already exists. Pick another name, or use --update if it is a cannon.')
        os.makedirs(os.path.join(folder, 'references'))
    write(folder, generated(config), force)
    if not update:
        with open(args[0]) as f:
            settings.write_json(os.path.join(folder, 'cannon.json'), json.load(f))
        with open(os.path.join(folder, 'references', 'project.md'), 'w') as f:
            f.write(NOTES)
    print(f"{'updated' if update else 'created'} {os.path.relpath(folder, root)}")
    print(link_for_codex(root, config['name']))
    if subprocess.run(['git', 'check-ignore', '-q', folder], cwd=root).returncode == 0:
        print('this repo ignores that folder, so the cannon stays on this machine unless you change .gitignore')


if __name__ == '__main__':
    main()
