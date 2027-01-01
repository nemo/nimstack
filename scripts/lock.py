#!/usr/bin/env python3
"""Keep skills-lock.json in step with the skills in this repo.

    python3 scripts/lock.py          # rewrite the entries for ./skills/*
    python3 scripts/lock.py --check  # exit 1 if skills-lock.json is stale

Each ./skills/<name> entry is pinned to the last commit that touched the folder
(an older pin is kept while its content is unchanged), with the content hash the `skills` CLI computes (hashSkillFiles in skills 1.13).
Both come from committed files, so commit the skill first, then run this and
commit the lock. The check also fails when a skill named in skills.txt has no
entry, or an entry has neither a ./skills folder nor a skills.txt line: after
editing skills.txt, regenerate the upstream entries as the README says.
"""
import hashlib, json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "skills-lock.json"
EXCLUDE_FILES = {"metadata.json"}
EXCLUDE_DIRS = {".git", "__pycache__", "__pypackages__"}


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def skill_hash(commit: str, folder: str) -> str:
    entries = []
    for path in git("ls-tree", "-r", "-z", "--name-only", commit, "--", folder).split(b"\0"):
        if not path:
            continue
        rel = path[len(folder) + 1:]
        *dirs, name = rel.split(b"/")
        if name.decode() in EXCLUDE_FILES or any(d.decode() in EXCLUDE_DIRS for d in dirs):
            continue
        content = git("show", f"{commit}:{path.decode()}")
        if b"\0" not in content:
            content = content.replace(b"\r\n", b"\n")
        entries.append((rel, content))
    h = hashlib.sha256()
    for rel, content in sorted(entries):
        h.update(rel + b"\0" + str(len(content)).encode() + b"\0" + content)
    return h.hexdigest()


def own_entries(locked: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    out = {}
    for skill_md in sorted((ROOT / "skills").glob("*/SKILL.md")):
        folder = f"skills/{skill_md.parent.name}"
        commit = git("log", "-1", "--format=%H", "HEAD", "--", folder).decode().strip()
        if not commit:
            sys.exit(f"{folder} is not committed. Commit it, then run scripts/lock.py.")
        digest = skill_hash(commit, folder)
        old = locked.get(skill_md.parent.name, {})
        if old.get("computedHash") == digest and old.get("commit") and skill_hash(old["commit"], folder) == digest:
            commit = old["commit"]  # an older pin with the same content is still right
        out[skill_md.parent.name] = {
            "source": "nemo/nimstack",
            "commit": commit,
            "sourceType": "github",
            "skillPath": f"{folder}/SKILL.md",
            "computedHash": digest,
        }
    return out


def upstream_names() -> set[str]:
    names = set()
    for line in git("show", "HEAD:skills.txt").decode().splitlines():
        words = line.split("#")[0].split()
        if "--rename" in words:
            names.add(words[words.index("--rename") + 1])
        else:
            names.update(words[1:])
    return names


def main() -> None:
    check = "--check" in sys.argv
    # --check judges what is committed, since that is what a push sends.
    lock = json.loads(git("show", "HEAD:skills-lock.json") if check else LOCK.read_text())
    own = own_entries(lock["skills"])
    wanted = {**{k: v for k, v in lock["skills"].items() if k not in own}, **own}
    lock_new = {**lock, "skills": dict(sorted(wanted.items()))}
    problems = [f"{n} is in skills.txt but not in skills-lock.json" for n in sorted(upstream_names() - wanted.keys())]
    problems += [f"{n} is in skills-lock.json but in neither skills/ nor skills.txt" for n in sorted(wanted.keys() - own.keys() - upstream_names())]
    if check:
        stale = sorted(n for n in own if lock["skills"].get(n) != own[n])
        problems += [f"{n}: skills-lock.json is stale. Run python3 scripts/lock.py and commit skills-lock.json." for n in stale]
        if problems:
            sys.exit("\n".join(problems))
        print("skills-lock.json is up to date.")
        return
    LOCK.write_text(json.dumps(lock_new, indent=2) + "\n")
    if problems:
        sys.exit("\n".join(problems))


if __name__ == "__main__":
    main()
