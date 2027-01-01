# nimstack

Skills live in `skills/<name>/SKILL.md` (mine) and `skills.txt` (upstream). See README.md.

Before your first push from a clone, run `git config core.hooksPath .githooks`.

## Rules and what enforces them

| Rule | Enforced by |
| --- | --- |
| Don't push a skill change without updating `skills-lock.json`. Commit the skill, run `python3 scripts/lock.py`, commit the lock, then push. | `scripts/lock.py --check` in `.githooks/pre-push` (blocks the push) and in `.github/workflows/lock.yml` (CI) |
