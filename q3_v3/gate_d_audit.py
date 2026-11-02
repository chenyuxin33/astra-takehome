"""Gate D audit for Q3: every required deliverable, its artifact, and the invariants behind it.

    python gate_d_audit.py                 # about a minute (runs the four test suites)
    python gate_d_audit.py --skip-tests

Read-only: it trains, selects and evaluates nothing, makes no API call, and
never reads HELD_OUT (held-out numbers are read from the committed
heldout/heldout_results.json; the one-shot lock is checked with the
evaluator's preflight, which refuses before any data access). Numbers quoted
in report.md and finding.md are cross-checked against the artifacts they come
from. Writes diagnostics/gate_d/<utc>/gate_d_audit.json, exits non-zero if
any check fails, and prints what remains before tag / push / package, which
this script never does.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PY = sys.executable
rows: list[dict] = []
caveats: list[str] = []


def check(req, name, ok, artifact, detail=""):
    rows.append({"requirement": req, "check": name, "ok": bool(ok), "artifact": artifact, "detail": detail})
    print(f"  [{'PASS' if ok else 'FAIL'}] {req}: {name}" + (f" — {detail}" if detail and not ok else ""))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def git(*a, cwd=HERE) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)


def num(x: float, places: int = 6) -> str:
    """Format as written in report.md (Unicode minus)."""
    return f"{x:.{places}f}".replace("-", "−")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-tests", action="store_true")
    a = ap.parse_args()
    if "OPENROUTER_API_KEY" in os.environ:
        print("REFUSED: unset OPENROUTER_API_KEY first")
        return 1
    report = (HERE / "report.md").read_text()
    finding = (HERE / "finding.md").read_text()
    race = json.loads((HERE / "diagnostics/race_public/race_table.json").read_text())
    rpub = {r["entry"]: r["public"] for r in race["rows"]}
    ab = json.loads((HERE / "analysis/ab_final/results.json").read_text())
    ho = json.loads((HERE / "heldout/heldout_results.json").read_text())
    hos = {e["name"]: e for e in ho["entries"]}
    man = json.loads((HERE / "heldout_manifest.json").read_text())

    print("D1  model and its race")
    stu = (HERE / "student.py").read_text()
    check("D1", "student.py implemented (scaffold placeholder marker gone)",
          "TODO: replace everything between these markers" not in stu, "student.py")
    check("D1", "student.py hash == frozen Gate C manifest",
          sha(HERE / "student.py") == next(e for e in man["entries"] if e["name"] == "student")["sha256"],
          "heldout_manifest.json")
    rp = (HERE / "diagnostics/race_public/race_py_stdout.txt").read_text()
    check("D1", "race.py table includes loop champions (all 10, selected A_haiku_c4_r3)",
          rp.count("champion (") == 10 and "champion (A_haiku_c4_r3)" in rp,
          "diagnostics/race_public/race_py_stdout.txt, race_table.md")
    check("D1", "report explains how the model works and where its error comes from",
          "## 2. My model" in report and "Where its error comes from" in report, "report.md §2")
    for label, key in (("student PUBLIC", "student (yours)"), ("selected champion PUBLIC",
                                                              "champion (A_haiku_c4_r3)  <- SELECTED")):
        check("D1", f"report quotes {label} = {rpub[key]:+.6f}", num(rpub[key]) in report, "report.md §1")

    print("D2  runs and spend")
    runs = sorted(p for p in (HERE / "runs").iterdir() if p.is_dir())
    missing = []
    for d in runs:
        have = all((d / f).exists() for f in ("run_log.jsonl", "token_log.jsonl", "best.py"))
        if not have:
            res = json.loads((d / "result.json").read_text()) if (d / "result.json").exists() else {}
            if not (res.get("status") == "error" and res.get("provider_calls_recorded") == 0):
                missing.append(d.name)
            else:
                caveats.append(f"{d.name}: failed before any provider call (no key); has manifest/result "
                               f"but no run_log/token_log/best.py by construction")
    check("D2", f"every run ({len(runs)}) has run_log/token_log/best.py, or is a recorded zero-call failure",
          not missing, "runs/*/", str(missing))
    import spend_audit
    rows_l, total = spend_audit.ledger(HERE / "runs")
    shp = (HERE / "diagnostics/spend_final/spend_py_shipped.txt").read_text()
    check("D2", "spend.py table saved (shipped) and model-aware ledger saved",
          "total" in shp and f"${total:.4f}" in (HERE / "diagnostics/spend_final/spend_audit.txt").read_text(),
          "diagnostics/spend_final/")
    check("D2", f"report quotes the ledger total ${total:.4f} and the shipped spend.py $6.09",
          f"{total:.4f}" in report and "$6.09" in report and "$6.0083" in finding, "report.md §4, finding.md")
    check("D2", "report explains the allocation, what it bought, and the model change",
          "How I divided the money" in report and "Changing models" in report, "report.md §4")
    auds = {}
    for p in sorted((HERE / "audits").glob("*__*.json")):
        j = json.loads(p.read_text())
        auds[j["run_id"]] = j["verdict"]
    formal = [d.name for d in runs if d.name[:2] in ("A_", "B_")]
    check("D2", "latest audit of every formal run is PASS",
          len(formal) == 10 and all(auds.get(r) == "PASS" for r in formal), "audits/")

    print("D3  run-to-run variance and one setting")
    pr = ab["primary"]
    check("D3", "default arm and changed arm each have >= 3 runs (5 + 5), primary COMPLETE",
          pr["status"] == "complete" and pr["stats"]["A"]["n"] == 5 and pr["stats"]["B"]["n"] == 5,
          "analysis/ab_final/")
    for k in ("median", "min", "max"):
        for arm in ("A", "B"):
            check("D3", f"report quotes arm {arm} {k} {pr['stats'][arm][k]:+.6f}",
                  num(pr["stats"][arm][k]) in report, "report.md §5")
    p = pr["stats"]["permutation"]
    check("D3", f"report quotes the exact permutation p = {round(p['p_two_sided'] * 252)}/252",
          f"{round(p['p_two_sided'] * 252)}/252" in report, "report.md §5")
    check("D3", "report states the difference does not survive the spread at n = 5",
          "No, at n = 5" in report, "report.md §5")

    print("D4  verdict on the incumbent")
    check("D4", "verdict with measurements in the report and its own artifact",
          "## 3. Verdict on the incumbent" in report and (HERE / "diagnostics/INCUMBENT_VERDICT.md").exists(),
          "report.md §3, diagnostics/INCUMBENT_VERDICT.md")
    check("D4", f"report quotes the incumbent's HELD_OUT {hos['vae_cached_incumbent']['score']:+.4f}",
          num(hos["vae_cached_incumbent"]["score"], 4) in report, "heldout/heldout_results.json")

    print("D5  finding")
    check("D5", "finding.md is written (template prompts gone)",
          "*One thing you noticed" not in finding and "## The evidence" in finding, "finding.md")
    check("D5", "finding states the hidden-reasoning explanation is unverified",
          "**It is unverified.**" in finding, "finding.md")
    check("D5", "finding states no extraction failure changed a champion",
          "no champion, and no A/B" in finding, "finding.md, diagnostics/rejected_candidates_final/")
    rc = json.loads((HERE / "diagnostics/rejected_candidates_final/results.json").read_text())["totals"]
    check("D5", f"finding's counts match the diagnostic (2 of {rc['responses']}, 0 champions changed)",
          rc["rejected_multi_block"] == 2 and rc["later_block_would_beat_run_champion"] == 0
          and f"2 of {rc['responses']}" in finding, "diagnostics/rejected_candidates_final/results.json")

    print("G   Gate C held-out and wording rules")
    check("G", "one-shot held-out results exist once, status ok, all recomputations agree",
          ho["status"] == "ok" and not ho["checks"] and all(e["agree"] for e in ho["entries"])
          and sorted(q.relative_to(HERE).as_posix() for q in HERE.rglob("heldout_results.json"))
          == ["heldout/heldout_results.json"], "heldout/")
    check("G", "held-out results reference the committed manifest",
          ho["manifest_sha256"] == sha(HERE / "heldout_manifest.json"), "heldout_manifest.json")
    sys.path.insert(0, str(HERE))
    import evaluate_heldout as EH
    try:
        EH.preflight(EH.MANIFEST, "HELD_OUT", EH.HELDOUT_DIR)
        locked = False
    except EH.Refused as exc:
        locked = "already exists" in str(exc)
    check("G", "the evaluator refuses a second held-out run", locked, "evaluate_heldout.py")
    for nm in ("student", "A_haiku_c4_r3"):
        check("G", f"report quotes HELD_OUT {nm} {hos[nm]['score']:+.6f}", num(hos[nm]["score"]) in report,
              "report.md §1")
    check("G", "oracle is called the clean-oracle noise reference, explicitly not a floor",
          "clean-oracle noise reference" in report and "is not a floor" in report, "report.md §1")
    check("G", "A/B on HELD_OUT is labelled descriptive only",
          "Arm A vs arm B on HELD_OUT: descriptive only" in report, "report.md §6.2")
    check("G", "image-level intervals are distinguished from run-to-run uncertainty",
          "### 6.3 Two different uncertainties" in report, "report.md §6.3")

    print("R   human-review demo (CLAUDE.md §9)")
    revs = sorted((HERE / "review").glob("final_*/review_summary.md")) if (HERE / "review").exists() else []
    ok_rev = bool(revs) and "Overall: PASS" in revs[-1].read_text()
    check("R", "committed review-demo run exists and passed", ok_rev,
          revs[-1].relative_to(HERE).as_posix() if revs else "review/final_*/")

    print("I   integrity")
    check("I", "shipped loop/client/budget/task/data unchanged since the starter commit",
          git("diff", "--quiet", "d49f304", "HEAD", "--", "evo", "tasks", "data.py", "spend.py", "race.py",
              "baselines.py", "vae.py", "plots.py", "baseline_cache").returncode == 0, "git")
    # The only permitted change to Q1/Q2 since the Q3 start is the author's Q2
    # time-spent line (6fd11c8); anything else fails.
    num_q12 = git("diff", "--numstat", "23f422f", "HEAD", "--", "q1_slimevolley", "q2_backprop_neat",
                  cwd=ROOT).stdout.split("\n")
    added = [l[1:] for l in git("diff", "-U0", "23f422f", "HEAD", "--", "q1_slimevolley", "q2_backprop_neat",
                                cwd=ROOT).stdout.splitlines()
             if l.startswith("+") and not l.startswith("+++") and l[1:].strip()]
    check("I", "Q1 and Q2 unchanged since the Q3 start, except the author's Q2 time-spent line",
          [l for l in num_q12 if l] == ["2\t0\tq2_backprop_neat/report.md"]
          and added == ["**Time spent:** approximately 6 hours."], "git", f"{num_q12} {added}")
    hits = git("grep", "-lE", r"sk-or-[A-Za-z0-9]|Bearer |OPENROUTER_API_KEY=[^.]", "--", ".").stdout.split()
    # excluded: redaction code/tests, the shipped `sk-or-...` placeholders, and this
    # script, whose own regex literal above matches the pattern (first audit run, 20261102T111644Z)
    hits = [h for h in hits if h not in ("safe_run.py", "test_q3.py", "README.md", "evo/llm_client.py",
                                         "gate_d_audit.py")]
    check("I", "no key-shaped string in tracked Q3 files (beyond shipped placeholders / redaction tests)",
          not hits, "git grep", str(hits))
    check("I", "package_submission.sh Q3 preconditions: report, run_log, token_log, no placeholder",
          (HERE / "report.md").exists() and list((HERE / "runs").glob("*/run_log.jsonl"))
          and list((HERE / "runs").glob("*/token_log.jsonl"))
          and "TODO: replace everything between these markers" not in stu, "package_submission.sh")
    if "_to be filled in by the author._" in report:
        caveats.append("report.md 'Time spent' line is a placeholder for the author to fill in")

    if not a.skip_tests:
        print("T   test suites")
        env = {k: v for k, v in os.environ.items() if k != "OPENROUTER_API_KEY"}
        for t in ("test_q3.py", "test_student.py", "test_ab.py", "test_gatec.py"):
            r = subprocess.run([PY, t], cwd=HERE, env=env, capture_output=True, text=True)
            last = (r.stdout.strip().splitlines() or [""])[-1]
            check("T", f"{t}: {last}", r.returncode == 0, t)
        r = subprocess.run([PY, "test_package_exclusions.py"], cwd=ROOT, env=env, capture_output=True, text=True)
        last = (r.stdout.strip().splitlines() or [""])[-1]
        check("T", f"test_package_exclusions.py (repo root): {last}", r.returncode == 0,
              "test_package_exclusions.py")

    ok = all(r["ok"] for r in rows)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = HERE / "diagnostics" / "gate_d" / stamp
    out.mkdir(parents=True)
    (out / "gate_d_audit.json").write_text(json.dumps(
        {"commit": git("rev-parse", "HEAD").stdout.strip(), "dirty": git("status", "--porcelain").stdout.splitlines(),
         "checks": rows, "caveats": caveats, "pass": ok}, indent=1) + "\n")
    print(f"\n{sum(r['ok'] for r in rows)}/{len(rows)} checks passed -> {out.relative_to(HERE)}")
    print("caveats:")
    for c in caveats:
        print(f"  - {c}")
    print("\nNot done by this script (needs approval): tag, push, package.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
