"""Regression test: package_submission.sh must not ship local coding-agent settings (.claude/).

    python test_package_exclusions.py

Builds a throwaway git repository in a temporary directory containing a
report, a Q3-style run, and `.claude/` folders (top level and nested) with
files the packager's patterns would otherwise collect (.json, .md). Packages
it twice:
  - with the script as it was before the fix (from git, commit 6fd11c8):
    the old behaviour is reproduced, .claude/ files end up in the tarball;
  - with the current script: no .claude/ path in the tarball or its
    inventory, while the report and run logs are still packaged.
Also checks the other prunes still hold (.git, .venv, __pycache__).
Never touches the real repository's working tree. Exits non-zero on failure.
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD_REV = "6fd11c8"            # last commit before .claude/ was pruned
rows: list[tuple[str, bool]] = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok)))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail and not ok else ""))


def git(*a, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd,
                          capture_output=True, text=True, check=True)


def fixture(root: Path, script: bytes) -> None:
    files = {
        "README.md": "fixture\n",
        "q3_v3/report.md": "# report\n",
        "q3_v3/student.py": "def encode(img):\n    return [0.0] * 6\n",
        "q3_v3/runs/r1/run_log.jsonl": '{"generation": 0}\n',
        "q3_v3/runs/r1/token_log.jsonl": '{"call": 1}\n',
        ".gitignore": ".claude/\n.venv/\n__pycache__/\nastra_submission_*.tar.gz\n",
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    (root / "package_submission.sh").write_bytes(script)
    git("init", "-q", cwd=root)
    git("add", "-A", cwd=root)
    git("commit", "-q", "-m", "fixture", cwd=root)
    # ignored local material that must never ship
    for rel in (".claude/settings.local.json", ".claude/notes.md", "q3_v3/.claude/agent.json",
                ".venv/lib/x.json", "q3_v3/__pycache__/x.txt"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text('{"permissions": {"allow": []}}\n')


def package(root: Path) -> tuple[list[str], str, subprocess.CompletedProcess]:
    r = subprocess.run(["bash", "package_submission.sh"], cwd=root, capture_output=True, text=True)
    tars = sorted(root.glob("astra_submission_*.tar.gz"))
    if r.returncode != 0 or len(tars) != 1:
        return [], "", r
    with tarfile.open(tars[0]) as t:
        names = [m.name.split("/", 1)[1] for m in t.getmembers() if m.isfile() and "/" in m.name]
        inv = t.extractfile(next(m for m in t.getmembers()
                                 if m.name.endswith("/package_inventory.txt"))).read().decode()
    return names, inv, r


def main() -> int:
    old = subprocess.run(["git", "show", f"{OLD_REV}:package_submission.sh"], cwd=HERE,
                         capture_output=True).stdout
    new = (HERE / "package_submission.sh").read_bytes()
    check("the fix is present in the current script and absent from the old one",
          b"-name .claude" in new and b"-name .claude" not in old and old)

    with tempfile.TemporaryDirectory() as td:
        a = Path(td) / "old"
        a.mkdir()
        fixture(a, old)
        names, inv, r = package(a)
        leaked = sorted(n for n in names if ".claude/" in n)
        check("old script reproduces the leak: .claude/ files are packaged",
              r.returncode == 0 and len(leaked) == 3, f"{leaked} {r.stdout[-300:]}")

        b = Path(td) / "new"
        b.mkdir()
        fixture(b, new)
        names, inv, r = package(b)
        check("current script packages successfully", r.returncode == 0 and names, r.stdout[-400:] + r.stderr[-400:])
        check("no .claude/ path anywhere in the tarball (top level or nested)",
              not [n for n in names if ".claude" in n], [n for n in names if ".claude" in n])
        check("no .claude/ path in package_inventory.txt", ".claude" not in inv)
        check("other prunes still hold: no .git/, .venv/, __pycache__/ entries",
              not [n for n in names if n.startswith((".git/", ".venv/")) or "__pycache__/" in n])
        check("report and run logs are still packaged",
              {"q3_v3/report.md", "q3_v3/runs/r1/run_log.jsonl", "q3_v3/runs/r1/token_log.jsonl",
               "repo.bundle"} <= set(names), sorted(names)[:12])

    bad = [n for n, ok in rows if not ok]
    print(f"\n{len(rows) - len(bad)}/{len(rows)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
