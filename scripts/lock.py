#!/usr/bin/env python3
"""Keep skills-lock.json in step with the skills in this repo.

    python3 scripts/lock.py          # rewrite the entries for ./skills/*
    python3 scripts/lock.py --check  # exit 1 if skills-lock.json is stale
    python3 scripts/lock.py --upstream  # also refresh the skills.txt entries (needs npx)

Each ./skills/<name> entry is pinned to the last commit that touched the folder
(an older pin is kept while its content is unchanged), with the content hash the `skills` CLI computes (hashSkillFiles in skills 1.13).
Both come from committed files, so commit the skill first, then run this and
commit the lock. The check also fails when a skill named in skills.txt has no
entry, or an entry has neither a ./skills folder nor a skills.txt line: after
editing skills.txt, run --upstream. It installs each skills.txt line into a
temporary project and takes the entries the `skills` CLI writes there, keeping
the old entry while the content is unchanged. --check can't tell that an upstream
skill has moved on; .github/workflows/refresh-locks.yml runs --upstream weekly.
"""
import hashlib, json, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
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


def manifest_lines(text: str) -> list[list[str]]:
    return [words for line in text.splitlines() if len(words := line.split("#")[0].split()) > 1]


def line_names(words: list[str]) -> set[str]:
    return {words[words.index("--rename") + 1]} if "--rename" in words else set(words[1:])


def install_line(words: list[str]) -> dict[str, dict[str, str]]:
    """Install one skills.txt line into an empty project and return its lock entries."""
    source, *rest = words
    cut = rest.index("--rename") if "--rename" in rest else len(rest)
    command = ["npx", "-y", "skills", "add", source, "-y", "-a", "claude-code", "codex", *rest[cut:], "-s", *rest[:cut]]
    with tempfile.TemporaryDirectory() as project:
        done = subprocess.run(command, cwd=project, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        lock = Path(project) / "skills-lock.json"
        entries = json.loads(lock.read_text())["skills"] if lock.exists() else {}
    if done.returncode or entries.keys() != line_names(words):
        sys.exit(f"{' '.join(command)} did not install {sorted(line_names(words))}:\n{done.stdout}{done.stderr}")
    return entries


def upstream_entries(lines: list[list[str]], locked: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    with ThreadPoolExecutor(4) as pool:
        fresh = {name: entry for entries in pool.map(install_line, lines) for name, entry in entries.items()}

    def unpinned(entry: dict[str, str]) -> dict[str, str]:
        return {k: v for k, v in entry.items() if k != "commit"}

    out = {}
    for name, entry in fresh.items():
        old = locked.get(name, {})
        # A changed entry keeps its old key order, so the diff shows only what changed.
        out[name] = old if unpinned(old) == unpinned(entry) else {k: entry[k] for k in [*old, *entry] if k in entry}
    return out


def main() -> None:
    check = "--check" in sys.argv
    # --check judges what is committed, since that is what a push sends.
    lock = json.loads(git("show", "HEAD:skills-lock.json") if check else LOCK.read_text())
    lines = manifest_lines(git("show", "HEAD:skills.txt").decode() if check else (ROOT / "skills.txt").read_text())
    names = {name for words in lines for name in line_names(words)}
    own = own_entries(lock["skills"])
    upstream = upstream_entries(lines, lock["skills"]) if "--upstream" in sys.argv else lock["skills"]
    wanted = {**{k: v for k, v in upstream.items() if k not in own}, **own}
    lock_new = {**lock, "skills": dict(sorted(wanted.items()))}
    problems = [f"{n} is in skills.txt but not in skills-lock.json" for n in sorted(names - wanted.keys())]
    problems += [f"{n} is in skills-lock.json but in neither skills/ nor skills.txt" for n in sorted(wanted.keys() - own.keys() - names)]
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
