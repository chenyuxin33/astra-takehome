#!/usr/bin/env bash
# Packages your submission into one timestamped tarball.
#
#   bash package_submission.sh
#
# Collects your git history, reports (whatever you named them), run logs,
# budget logs, and plots. Prints what it found and warns about anything we
# expect but couldn't find. Warnings don't stop the tarball from being
# written — read them and decide.

set -uo pipefail
cd "$(dirname "$0")"
# macOS tar would otherwise add AppleDouble "._*" entries for extended
# attributes, i.e. files that are not in the inventory.
export COPYFILE_DISABLE=1

STAMP="$(date +%Y%m%d_%H%M%S)"
NAME="astra_submission_${STAMP}"
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/astra_pkg.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/$NAME"

warned=0
BUNDLE_OK=0                  # set once repo.bundle is created and verified
warn() { printf 'WARN  %s\n' "$1"; warned=1; }
info() { printf '      %s\n' "$1"; }

echo "ASTRA take-home — packaging submission"
echo

# ------------------------------------------------------------------ git history
if [ -d .git ]; then
  ncommits="$(git rev-list --all --count 2>/dev/null || echo 0)"
  if [ "$ncommits" -eq 0 ]; then
    warn "no commits yet — there is no history to bundle, and we read the history"
  elif git bundle create "$STAGE/$NAME/repo.bundle" --all >/dev/null 2>&1; then
    info "git history: $ncommits commits bundled"
    if git bundle verify "$STAGE/$NAME/repo.bundle" >/dev/null 2>&1; then
      BUNDLE_OK=1
    else
      warn "git bundle verify failed — evaluation logs will be copied loose as well"
    fi
  else
    warn "git bundle failed — history will be missing from the tarball"
  fi
  git log --all --pretty=format:'%h|%at|%an|%s' > "$STAGE/$NAME/git_log.txt" 2>/dev/null
  if ! git diff --quiet 2>/dev/null || ! git diff --cached --quiet 2>/dev/null; then
    git diff HEAD > "$STAGE/$NAME/uncommitted.diff" 2>/dev/null
    warn "you have uncommitted changes — included as uncommitted.diff, but commit them if you can"
  fi
  if [ -n "$(git ls-files --others --exclude-standard 2>/dev/null)" ]; then
    warn "you have untracked files — the file copies below include them, but the git history does not"
  fi
else
  warn "no .git directory here — no history to include, and history is part of what we read"
fi

# ------------------------------------------------- reports, logs, plots, models
# Everything matching below is copied with its path preserved, so files with
# the same name in different question directories cannot collide.
LIST0="$STAGE/files0"        # null-delimited, for tar
LIST="$STAGE/files.txt"      # newline-delimited, for counting
CANDIDATES0="$STAGE/candidates0"

# .claude/ holds local coding-agent settings, not submission material.
find . \
    \( -name .git -o -name .venv -o -name venv -o -name env \
       -o -name __pycache__ -o -name checkpoints -o -name .claude \) -prune \
    -o -type f \
    \( -name '*.md' -o -name '*.pdf' -o -name '*.html' -o -name '*.ipynb' \
       -o -name '*.docx' -o -name '*.txt' \
       -o -name '*.jsonl' -o -name '*.jsonl.gz' -o -name '*.csv' -o -name '*.pkl' \
       -o -name '*.png' -o -name '*.jpg' -o -name '*.jpeg' -o -name '*.svg' \
       -o -name '*.gif' -o -name '*.mp4' \
       -o -name '*.json' -o -name '*.npy' -o -name 'neat_config.ini' \
       -o -path './agent_trace/*' \) \
    ! -name 'astra_submission_*.tar.gz' -print0 > "$CANDIDATES0"

# Per-run evaluation logs (runs/*/evaluations.jsonl[.gz]) are left out of the
# loose copies only when they are recoverable otherwise:
#   - tracked and unchanged at HEAD, and repo.bundle was created and verified;
#   - ignored (never committed), listed in a committed, unchanged
#     *_evaluations_manifest.json with a matching sha256 (hash record only).
# Anything else (untracked, modified, unverified bundle, missing or bad
# manifest entry) is copied loose with a warning. Every omission is listed in
# package_excluded.txt with its sha256, reason and recovery location.
EXCLUDED="$STAGE/$NAME/package_excluded.txt"
if command -v python3 >/dev/null 2>&1; then
  BUNDLE_OK="$BUNDLE_OK" python3 - "$CANDIDATES0" "$LIST0" "$EXCLUDED" "$STAGE/warnings" <<'PY'
import hashlib, json, os, re, subprocess, sys
from pathlib import Path

cand_path, keep_path, excl_path, warn_path = sys.argv[1:5]
bundle_ok = os.environ.get("BUNDLE_OK") == "1"
cands = [c for c in Path(cand_path).read_bytes().decode().split("\0") if c]
warnings = []

def git(*a):
    r = subprocess.run(["git", *a], capture_output=True)
    return r.stdout.decode() if r.returncode == 0 else None

in_repo = git("rev-parse", "--is-inside-work-tree") is not None
tracked = set((git("ls-files", "-z") or "").split("\0")) if in_repo else set()
changed = set((git("diff", "--name-only", "-z", "HEAD") or "").split("\0")) if in_repo else set()

def rel(p):
    return p[2:] if p.startswith("./") else p

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

# committed manifests of ignored evaluation logs
manifest = {}                          # path -> (sha256, manifest path)
for c in cands:
    r = rel(c)
    if not r.endswith("_evaluations_manifest.json"):
        continue
    if r not in tracked or r in changed:
        warnings.append(f"{r}: not committed unchanged at HEAD — its logs are copied loose")
        continue
    try:
        files = json.loads(Path(c).read_text())["files"]
        base = Path(r).parent.parent   # entries are relative to the question directory
        for entry in files.values():
            path, digest = str(base / entry["path"]), entry["sha256"]
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"bad sha256 for {path}")
            manifest[path] = (digest, r)
    except Exception as e:             # malformed: use none of its entries
        warnings.append(f"{r}: unreadable manifest ({e}) — its logs are copied loose")
        manifest = {k: v for k, v in manifest.items() if v[1] != r}

keep, excluded = [], []
for c in cands:
    r = rel(c)
    if Path(r).name not in ("evaluations.jsonl", "evaluations.jsonl.gz") or "/runs/" not in "/" + r:
        keep.append(c)
        continue
    if r in tracked and r not in changed:
        if bundle_ok:
            excluded.append((r, sha(c), "tracked and unchanged at HEAD", f"repo.bundle (HEAD:{r})"))
            continue
        warnings.append(f"{r}: bundle not verified — copied loose")
    elif r in tracked:
        warnings.append(f"{r}: modified since HEAD — copied loose")
    elif r in manifest:
        digest, mpath = manifest[r]
        if sha(c) == digest:
            excluded.append((r, digest, "ignored, never committed; sha256 matches the committed manifest",
                             f"not in this package; sha256 recorded in {mpath}"))
            continue
        warnings.append(f"{r}: sha256 differs from {mpath} — copied loose")
    else:
        warnings.append(f"{r}: untracked and not in a committed manifest — copied loose")
    keep.append(c)

Path(keep_path).write_bytes("\0".join(keep).encode() + (b"\0" if keep else b""))
with open(excl_path, "w") as fh:
    fh.write("# evaluation logs omitted from the loose copies\n# path\tsha256\treason\trecovery\n")
    for row in excluded:
        fh.write("\t".join(row) + "\n")
Path(warn_path).write_text("\n".join(warnings) + ("\n" if warnings else ""))
PY
  if [ $? -ne 0 ]; then
    warn "log filter failed — copying every matching file"
    cp "$CANDIDATES0" "$LIST0"; : > "$EXCLUDED"
  fi
  if [ -s "$STAGE/warnings" ]; then
    while IFS= read -r w; do warn "$w"; done < "$STAGE/warnings"
  fi
else
  warn "python3 not found — evaluation logs are not filtered; copying every matching file"
  cp "$CANDIDATES0" "$LIST0"; : > "$EXCLUDED"
fi
tr '\0' '\n' < "$LIST0" > "$LIST"
n_excl=$(grep -vc '^#' "$EXCLUDED" 2>/dev/null || true)

if [ -s "$LIST0" ]; then
  if ! tar -cf - --null -T "$LIST0" | tar -xf - -C "$STAGE/$NAME"; then
    warn "some files could not be copied — check the tar errors above before sending"
  fi
else
  warn "found no reports, logs, or plots at all — is this the right directory?"
fi

count() { grep -c -E "$1" "$LIST" 2>/dev/null || true; }
info "documents:   $(count '\.(md|pdf|html|ipynb|docx|txt)$') (.md/.pdf/.html/.ipynb/.docx/.txt)"
info "logs:        $(count '\.(jsonl|jsonl\.gz|csv)$') (.jsonl/.jsonl.gz/.csv)"
info "plots/media: $(count '\.(png|jpe?g|svg|gif|mp4)$')"
info "pickles:     $(count '\.pkl$')"
info "metadata:    $(count '\.(json|npy)$|neat_config\.ini$') (.json/.npy/neat_config.ini)"
info "evaluation logs left out (recoverable, see package_excluded.txt): $n_excl"
n_trace=$(count '^\./agent_trace/')
if [ "$n_trace" -gt 0 ]; then
  info "agent trace: $n_trace (optional, not graded — check you scrubbed any keys)"
fi

# -------------------------------------------------------- per-question checks
for qdir in q*/; do
  [ -d "$qdir" ] || continue
  q="${qdir%/}"

  # Existence checks use `find ... -print -quit` in a command substitution,
  # not `find | grep -q .`: under pipefail, grep -q exits at the first match,
  # find dies of SIGPIPE while still listing, and the pipeline reports failure.
  # A report: any document in the question directory that isn't the README.
  if [ -z "$(find "$qdir" -maxdepth 2 -type f \
        \( -name '*.md' -o -name '*.pdf' -o -name '*.html' -o -name '*.ipynb' \
           -o -name '*.docx' \) ! -name 'README.md' -print -quit 2>/dev/null)" ]; then
    warn "$q: no report found (any .md/.pdf/.html/.ipynb/.docx besides README.md counts)"
  fi

  case "$q" in
    q1_slimevolley|q2_backprop_neat)
      if [ -z "$(find "$qdir" -path '*/runs/*' -name 'fitness_history.csv' -print -quit 2>/dev/null)" ]; then
        warn "$q: no runs/*/fitness_history.csv — no training run recorded"
      fi
      ;;
    q3_*)
      if [ -z "$(find "$qdir" -path '*/runs/*' -name 'run_log.jsonl' -print -quit 2>/dev/null)" ]; then
        warn "$q: no runs/*/run_log.jsonl — no loop run recorded"
      fi
      if [ -z "$(find "$qdir" -path '*/runs/*' -name 'token_log.jsonl' -print -quit 2>/dev/null)" ]; then
        warn "$q: no runs/*/token_log.jsonl — token accounting is part of the submission"
      fi
      if [ -f "$qdir/student.py" ] \
         && grep -q 'TODO: replace everything between these markers' "$qdir/student.py"; then
        warn "$q: student.py still contains the placeholder — your own model is a deliverable"
      fi
      ;;
  esac
  if [ "$q" = "q1_slimevolley" ]; then
    if [ -z "$(find "$qdir" -path '*/runs/*' -name 'budget_log.jsonl' -print -quit 2>/dev/null)" ]; then
      warn "$q: no runs/*/budget_log.jsonl — step accounting is part of the submission"
    fi
  fi
done

# ------------------------------------------------------------------ inventory
# Every file in the tarball: path, bytes, sha256. The inventory cannot hash
# itself, so it lists itself without a digest.
INV="$STAGE/$NAME/package_inventory.txt"
( cd "$STAGE/$NAME" && {
    echo "# every file in this package: path<TAB>bytes<TAB>sha256"
    find . -type f ! -name package_inventory.txt | LC_ALL=C sort | while IFS= read -r f; do
      printf '%s\t%s\t%s\n' "${f#./}" "$(wc -c < "$f" | tr -d ' ')" \
        "$(shasum -a 256 "$f" | cut -d' ' -f1)"
    done
    printf 'package_inventory.txt\t-\t(this file)\n'
  } > package_inventory.txt )
info "inventory:   $(($(wc -l < "$INV") - 1)) files listed in package_inventory.txt"

# -------------------------------------------------------------------- tarball
OUT="${NAME}.tar.gz"
if ! tar -czf "$OUT" -C "$STAGE" "$NAME"; then
  echo
  echo "FAILED to write $OUT" >&2
  exit 1
fi

echo
echo "Wrote $OUT ($(du -h "$OUT" | cut -f1 | tr -d ' '))"
if [ "$warned" -ne 0 ]; then
  echo "There were warnings above. The tarball was still written — review them"
  echo "before you send it."
else
  echo "Everything expected was found. Email us the tarball."
fi
