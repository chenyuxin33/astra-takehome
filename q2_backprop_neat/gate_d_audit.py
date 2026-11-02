"""Gate D audit for Q2: every required deliverable, its artifact, and the invariants behind it.

    python gate_d_audit.py                 # about a minute (runs the test suites)
    python gate_d_audit.py --skip-tests    # everything except the four test suites

Read-only: it trains, selects and evaluates nothing, and never takes the
held-out split (report_heldout.py is re-run into a temporary file from the
committed heldout_results.json and compared byte for byte). Exits non-zero
if any deliverable is missing or any check fails, and prints what remains
before tagging (tag, push, package), which this script never does.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = sys.executable
rows: list[tuple[str, bool, str]] = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def run(*a, timeout=900):
    r = subprocess.run([PY, *a], cwd=HERE, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip().splitlines()


def main(argv) -> int:
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, capture_output=True,
                            text=True).stdout.strip()
    print(f"Q2 Gate D audit at {commit}\n")
    report = (HERE / "report.md").read_text()
    rep = json.loads((HERE / "heldout_report.json").read_text())
    man = json.loads((HERE / "heldout_manifest.json").read_text())
    res = json.loads((HERE / "heldout_results.json").read_text())

    print("deliverables (QUESTIONS.md Q2)")
    check("1 working refinement + held-out accuracy on all three datasets",
          all((HERE / f).exists() for f in ("refine.py", "main.py")) and set(rep["T1"]) == {"xor", "spiral", "spiral3"}
          and all(f"{rep['T1'][d]['single']['heldout_acc']:.3f}" in report for d in rep["T1"]),
          "refine.py, main.py; heldout_report.json T1; report.md section 2")
    t2 = [v["mean"] for d in rep["T2"].values() for v in d.values()]
    check("2 allocation study: 4 allocations x 2 strategies x 3 datasets x 5 seeds (+ plain), held-out mean ± sd",
          len(t2) == 27 and all(f"{m:.3f}" in report for m in t2) and man["counts"]["a1"] == 135,
          "runs/a1_*; heldout_report.json T2; report.md section 3")
    check("3 Lamarckian / Baldwinian: evidence, mechanism, pre-registered experiment",
          (HERE / "A2_PREREGISTRATION.md").exists() and (HERE / "runs" / "a2_analysis.json").exists()
          and [r["decision"] for r in rep["T3"]["final"]] == ["inconclusive", "inconclusive"]
          and "H3 and H4 are inconclusive" in report and man["counts"]["a2"] == 90,
          "A2_PREREGISTRATION.md; runs/a2_analysis.json; heldout_report.json T3; report.md section 4")
    t4 = [v["mean"] for d in rep["T4"].values() for v in d.values()]
    check("4 complexity frontier: >= 4 penalty strengths plus lam = 0, penalty defined",
          len(t4) == 36 and all(f"{m:.3f}" in report for m in t4) and "λ × (enabled connections)" in report,
          "runs/a3_lam*; heldout_report.json T4; report.md sections 1, 5")
    check("5 <= 6 connections beside unconstrained, per dataset",
          all(f"{rep['T5'][d]['best_single_le6']['heldout_acc']:.3f}" in report for d in rep["T5"])
          and all(rep["T5"][d]["best_single_le6"]["conns"] <= 6 for d in rep["T5"]),
          "runs/a3_cap6_*, frontier champions; heldout_report.json T5; report.md section 6")
    figs = sorted(p.name for p in (HERE / "figures").glob("*.png"))
    check("6 decision-boundary plots for each dataset, with what the shape says",
          "boundaries.png" in figs and len(figs) == 7 and "## 7. Decision boundaries" in report,
          f"figures/ ({len(figs)} png); report.md section 7")
    n_wrong = len(re.findall(r"^\d+\. \*\*", report.split("## 8.")[1].split("## 9.")[0], re.M))
    check("7 what went wrong (>= 2, with how found)", n_wrong >= 2 and (HERE / "WHAT_WENT_WRONG.md").exists(),
          f"report.md section 8: {n_wrong} items; WHAT_WENT_WRONG.md")
    check("budget.summary() reported with the results", "30,000/30,000" in report, "report.md section 2")

    print("\ninvariants")
    for prefix, n in (("a1_", 135), ("a3_", 180), ("a2_", 90)):
        code, out = run("audit_run.py", "--prefix", prefix)
        check(f"audit_run.py --prefix {prefix}: {n} runs, 0 with failures",
              code == 0 and out[-1] == f"{n} runs audited, 0 with failures", out[-1])
    sys.path.insert(0, str(HERE))
    import gatec_manifest as G
    rebuilt = G.build()
    rebuilt["supersedes"] = man.get("supersedes")
    ev_now = dict(rebuilt["heldout_access_evidence"])
    flags = ("heldout_results_exists", "heldout_failure_exists", "heldout_report_exists")
    rebuilt["heldout_access_evidence"].update({k: man["heldout_access_evidence"][k] for k in flags})
    check("heldout_manifest.json == a rebuild from the run artifacts (405 champions, frozen selections, code "
          "hashes); its held-out file flags are those at freeze time",
          G.dumps(rebuilt) == (HERE / "heldout_manifest.json").read_text() and len(man["runs"]) == 405
          and not any(man["heldout_access_evidence"][k] for k in flags),
          f"now: results {ev_now['heldout_results_exists']}, failure {ev_now['heldout_failure_exists']}, "
          f"report {ev_now['heldout_report_exists']}")
    frozen_code = subprocess.run(["git", "diff", "--quiet", "4ae2ed7", "--", *G.CODE], cwd=HERE).returncode == 0
    check("no frozen evaluation code (manifest code_sha256) changed since the held-out evaluation (4ae2ed7)",
          frozen_code and all(G.sha(HERE / f) == h for f, h in man["code_sha256"].items()))
    import hashlib
    check("heldout_results.json belongs to the manifest; 405 champions evaluated once; no failure record",
          res["manifest_sha256"] == hashlib.sha256((HERE / "heldout_manifest.json").read_bytes()).hexdigest()
          and set(res["runs"]) == set(man["runs"]) and not (HERE / "heldout_failure.json").exists())
    with tempfile.TemporaryDirectory() as tmp:
        sys.path.insert(0, str(HERE))
        import contextlib
        import io
        import report_heldout as RH
        with contextlib.redirect_stdout(io.StringIO()):
            code = RH.main([], out=Path(tmp) / "r.json")
        same = code == 0 and (Path(tmp) / "r.json").read_bytes() == (HERE / "heldout_report.json").read_bytes()
    check("report_heldout.py reproduces heldout_report.json byte for byte from the committed results", same)
    scaffold = subprocess.run(["git", "diff", "--quiet", "d49f304", "--", "budget.py", "datasets.py"],
                              cwd=HERE).returncode == 0
    check("budget.py and datasets.py unchanged since the scaffold (d49f304)", scaffold)
    forbidden = [p for p in ("significantly improve", "held-out optimal", "penalty helped", "causally isolated",
                             "never loaded") if p in report.lower()]
    check("report makes none of the excluded claims", not forbidden, str(forbidden))
    with tempfile.TemporaryDirectory() as tmp:
        code, out = run("review_demo.py", "--out", str(Path(tmp) / "demo"))
        check("review_demo.py exits 0 and writes review_summary.md", code == 0
              and (Path(tmp) / "demo" / "review_summary.md").exists(), out[-1][:90])
    if "--skip-tests" not in argv:
        for t, n in (("test_q2.py", 114), ("test_a2.py", 33), ("test_gatec.py", 22), ("test_packaging.py", 17)):
            code, out = run(t)
            check(f"{t}: {n}/{n}", code == 0 and out[-1].startswith(f"{n}/{n} checks passed"), out[-1][:60])

    tags = subprocess.run(["git", "tag", "--list", "q2-first-result"], cwd=HERE, capture_output=True,
                          text=True).stdout.strip()
    print(f"\nnot done by this audit (needs approval): tag q2-first-result ({'exists' if tags else 'absent'}), "
          f"push, package")
    bad = [r for r in rows if not r[1]]
    print(f"{len(rows) - len(bad)}/{len(rows)} Gate D checks pass at {commit}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
