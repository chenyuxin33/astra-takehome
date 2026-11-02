"""Gate A analysis: arm A (Haiku, 4 candidates) vs arm B (Haiku, 8 candidates).

    python analyze_ab.py                          # full analysis, pairs 1..5
    python analyze_ab.py --allow-partial          # interim (e.g. after A1/B1)
    python analyze_ab.py --check-run runs/<id>    # per-run plan-stop check

Statistic definitions are fixed in GATE_A_DRAFT.md ("Exact definitions").
The script refuses to run while OPENROUTER_API_KEY is set, because the audit
executes model-written champions. It reads PUBLIC (via the audit re-score) and
the seed-300 validation set only; it never touches HELD_OUT.

Exit codes: 0 ok; 1 identity/artifact failure or missing runs; 4 plan stop
(a run cost more than 1.5x its arm's estimate).

Identity check. Every formal manifest must agree on every field except
run_id, run_dir, candidates, command, started_utc, spend_guard, git_dirty
and git_commit. Further:
  - candidates 4 for arm A, 8 for arm B; client, model, reasoning,
    generations and cap equal the expected values;
  - the command is safe_run.py with exactly those settings and the run's ID;
  - git_dirty may list only untracked run/audit/batch/analysis output;
  - different commits are allowed only if they do not differ in the code
    the run depends on (CODE_PATHS).
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

ARMS = {
    "A": {"pattern": re.compile(r"^A_haiku_c4_r(\d+)$"), "candidates": 4, "expected_usd": 0.42},
    "B": {"pattern": re.compile(r"^B_haiku_c8_r(\d+)$"), "candidates": 8, "expected_usd": 0.84},
}
PAIRS = range(1, 6)
COST_STOP = 1.5
BOOT_N, BOOT_SEED = 10_000, 20261102
ALLOWED_DIFF = {"run_id", "run_dir", "candidates", "command", "started_utc",
                "spend_guard", "git_dirty", "git_commit"}
DIRTY_OK = ("?? q3_v3/runs/", "?? q3_v3/audits/", "?? q3_v3/diagnostics/formal_batches/",
            "?? q3_v3/analysis/")
CODE_PATHS = ["q3_v3/evo", "q3_v3/tasks", "q3_v3/data.py", "q3_v3/safe_run.py",
              "q3_v3/spend_audit.py", "q3_v3/audit_run.py", "q3_v3/splits.py"]


class AnalysisError(RuntimeError):
    pass


# ------------------------------------------------------------- statistics
def describe(xs) -> dict:
    x = np.asarray(xs, dtype=float)
    if len(x) == 0:
        return {"n": 0}
    q1, q3 = np.percentile(x, [25, 75])
    return {"n": int(len(x)), "median": float(np.median(x)), "mean": float(x.mean()),
            "min": float(x.min()), "max": float(x.max()), "q1": float(q1), "q3": float(q3),
            "iqr": float(q3 - q1)}


def permutation_test(a, b) -> dict:
    """Exact two-sided test of mean(B) - mean(A) over all relabellings."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    pool = np.concatenate([a, b])
    obs = float(b.mean() - a.mean())
    total = hits = 0
    for idx in itertools.combinations(range(len(pool)), len(a)):
        mask = np.zeros(len(pool), bool)
        mask[list(idx)] = True
        stat = pool[~mask].mean() - pool[mask].mean()
        total += 1
        hits += abs(stat) >= abs(obs) - 1e-12
    return {"statistic": obs, "p_two_sided": hits / total, "n_relabellings": total}


def bootstrap_median_diff(a, b, n=BOOT_N, seed=BOOT_SEED) -> dict:
    a, b = np.asarray(a, float), np.asarray(b, float)
    rng = np.random.default_rng(seed)
    ia = rng.integers(0, len(a), size=(n, len(a)))
    ib = rng.integers(0, len(b), size=(n, len(b)))
    d = np.median(b[ib], axis=1) - np.median(a[ia], axis=1)
    lo, hi = np.percentile(d, [2.5, 97.5])
    return {"ci95": [float(lo), float(hi)], "n_resamples": n, "seed": seed}


def compare(a, b) -> dict:
    out = {"A": describe(a), "B": describe(b)}
    if len(a) and len(b):
        out["effect_B_minus_A"] = {"median": out["B"]["median"] - out["A"]["median"],
                                   "mean": out["B"]["mean"] - out["A"]["mean"]}
    if len(a) >= 2 and len(b) >= 2:
        out["permutation"] = permutation_test(a, b)
        out["bootstrap"] = bootstrap_median_diff(a, b)
    else:
        out["inference"] = "not computed: needs n >= 2 in both arms"
    return out


# ------------------------------------------------------------- runs
def arm_of(name: str):
    for arm, spec in ARMS.items():
        m = spec["pattern"].match(name)
        if m:
            return arm, int(m.group(1))
    return None, None


def discover(runs_dir: Path) -> tuple[dict, list[str]]:
    found, other = {}, []
    for d in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
        arm, k = arm_of(d.name)
        if arm:
            found[(arm, k)] = d
        elif d.name.startswith(("A_", "B_")):
            other.append(d.name)            # looks formal but is not a recognised ID
    return found, other


def _git(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True)


def identity_failures(manifests: dict, expect: dict) -> list[str]:
    fails = []
    for name, m in manifests.items():
        arm, _ = arm_of(name)
        if m.get("run_id") != name:
            fails.append(f"{name}: manifest run_id {m.get('run_id')!r}")
        if m.get("candidates") != ARMS[arm]["candidates"]:
            fails.append(f"{name}: candidates {m.get('candidates')} != {ARMS[arm]['candidates']}")
        for k, v in expect.items():
            if m.get(k) != v:
                fails.append(f"{name}: {k} {m.get(k)!r} != expected {v!r}")
        cmd = m.get("command", [])[1:]
        want = ["safe_run.py", "--client", expect["client"], "--generations",
                str(expect["generations"]), "--candidates", str(ARMS[arm]["candidates"]),
                "--run-id", name]
        head, rest = cmd[:len(want)], cmd[len(want):]
        if head[:1]:
            head = [Path(head[0]).name, *head[1:]]
        if head != want or not (rest == [] or (len(rest) == 2 and rest[0] == "--runs-dir")):
            fails.append(f"{name}: command {cmd} is not {want} (+ optional --runs-dir)")
        for e in m.get("git_dirty", []):
            if not e.startswith(DIRTY_OK):
                fails.append(f"{name}: dirty tree entry {e!r}")
    names = sorted(manifests)
    keys = set().union(*(manifests[n].keys() for n in names)) - ALLOWED_DIFF if names else set()
    for k in sorted(keys):
        vals = {json.dumps(manifests[n].get(k), sort_keys=True) for n in names}
        if len(vals) > 1:
            fails.append(f"field {k!r} differs between runs: {sorted(vals)[:3]}")
    commits = sorted({manifests[n].get("git_commit") for n in names})
    for c in commits[1:]:
        r = _git("diff", "--quiet", commits[0], c, "--", *CODE_PATHS)
        if r.returncode != 0:
            fails.append(f"commits {commits[0][:8]} and {c[:8]} differ in run code ({r.returncode})")
    return fails


def run_row(d: Path) -> dict:
    import audit_run
    import spend_audit
    import splits
    from tasks import ellipses
    row = {"run_id": d.name}
    res_p = d / "result.json"
    row["status"] = json.loads(res_p.read_text())["status"] if res_p.exists() else "no result.json"
    rep = audit_run.audit(d)
    row["audit_verdict"] = rep["verdict"]
    row["audit_failures"] = rep["failures"]
    try:
        led = spend_audit.run_ledger(d)
        row.update(est_usd=led["est_usd"], tokens_in=led["real_in"] + led["unlogged_in"],
                   tokens_out=led["real_out"] + led["unlogged_out"],
                   unlogged_calls=led["unlogged_calls"], mock_tokens=led["mock_tokens"])
    except Exception as exc:
        row["ledger_error"] = repr(exc)
        raise
    if rep["verdict"] == "PASS":
        best = (d / "best.py").read_text()
        row["public_score"] = rep["champion_score_public"]
        _, _, val = splits.load("validation")
        row["validation_score"] = ellipses.evaluate(audit_run._compile(best), images=val)
        row["champion_is_seed"] = rep["champion_is_seed"]
        rl = [json.loads(x) for x in (d / "run_log.jsonl").read_text().splitlines()]
        man = json.loads((d / "manifest.json").read_text())
        valid = sum(r["valid_this_gen"] for r in rl if r["generation"] >= 0)
        row["valid_rate"] = valid / (man["generations"] * man["candidates"])
        final = rl[-1]["best"]
        row["last_improvement_gen"] = next(r["generation"] for r in rl if r["best"] == final)
    return row


def check_run(d: Path) -> int:
    import spend_audit
    arm, _ = arm_of(d.name)
    if arm is None:
        print(f"CHECK FAILED: {d.name} is not a recognised formal run ID")
        return 1
    man = json.loads((d / "manifest.json").read_text())
    if man["candidates"] != ARMS[arm]["candidates"]:
        print(f"CHECK FAILED: {d.name} ran with {man['candidates']} candidates")
        return 1
    est = spend_audit.run_ledger(d)["est_usd"]
    limit = COST_STOP * ARMS[arm]["expected_usd"]
    print(f"{d.name}: estimated ${est:.4f}; plan-stop threshold ${limit:.4f} "
          f"({COST_STOP}x the ${ARMS[arm]['expected_usd']:.2f} estimate)")
    if est > limit:
        print("PLAN STOP: run cost exceeds 1.5x its estimate; do not start the next run")
        return 4
    return 0


def analyze(runs_dir: Path, expect: dict, allow_partial: bool) -> dict:
    found, other = discover(runs_dir)
    missing = [f"{arm}{k}" for k in PAIRS for arm in ARMS if (arm, k) not in found]
    extra = [f"{arm}{k}" for (arm, k) in found if k not in PAIRS]
    if extra:
        raise AnalysisError(f"run IDs outside pairs 1..5: {extra}")
    if missing and not allow_partial:
        raise AnalysisError(f"missing formal runs {missing} (use --allow-partial for an interim look)")
    manifests = {}
    for (arm, k), d in sorted(found.items()):
        p = d / "manifest.json"
        if not p.exists():
            raise AnalysisError(f"{d.name}: no manifest.json")
        manifests[d.name] = json.loads(p.read_text())
    fails = identity_failures(manifests, expect)
    if fails:
        raise AnalysisError("identity check failed:\n  " + "\n  ".join(fails))
    rows = [run_row(found[key]) for key in sorted(found, key=lambda t: (t[1], t[0]))]
    scores = {arm: [r["public_score"] for r in rows if r["run_id"].startswith(arm + "_")
                    and r["audit_verdict"] == "PASS"] for arm in ARMS}
    vals = {arm: [r["validation_score"] for r in rows if r["run_id"].startswith(arm + "_")
                  and r["audit_verdict"] == "PASS"] for arm in ARMS}
    return {"runs_dir": str(runs_dir), "expect": expect, "missing": missing,
            "unrecognised_formal_like": other, "rows": rows,
            "excluded": [{"run_id": r["run_id"], "status": r["status"],
                          "audit_verdict": r["audit_verdict"]}
                         for r in rows if r["audit_verdict"] != "PASS"],
            "public": compare(scores["A"], scores["B"]),
            "validation_secondary": compare(vals["A"], vals["B"]),
            "est_usd_total": sum(r.get("est_usd", 0.0) for r in rows)}


def summary(res: dict) -> str:
    L = ["# Gate A analysis: Haiku 4 vs 8 candidates", "",
         f"runs dir `{res['runs_dir']}`; missing: {res['missing'] or 'none'}; "
         f"excluded from statistics: {res['excluded'] or 'none'}", "",
         "| run | status | audit | PUBLIC | validation | est $ | valid rate | last impr. gen | seed champ |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in res["rows"]:
        f = lambda k, fmt: format(r[k], fmt) if k in r else "–"  # noqa: E731
        L.append(f"| {r['run_id']} | {r['status']} | {r['audit_verdict']} | {f('public_score', '+.6f')} | "
                 f"{f('validation_score', '+.6f')} | {f('est_usd', '.4f')} | {f('valid_rate', '.2f')} | "
                 f"{f('last_improvement_gen', 'd')} | {r.get('champion_is_seed', '–')} |")
    for label in ("public", "validation_secondary"):
        c = res[label]
        L += ["", f"## {label}", ""]
        for arm in ARMS:
            L.append(f"- {arm}: " + ", ".join(f"{k} {v:+.6f}" if isinstance(v, float) else f"{k} {v}"
                                              for k, v in c[arm].items()))
        if "effect_B_minus_A" in c:
            L.append(f"- effect B−A: median {c['effect_B_minus_A']['median']:+.6f}, "
                     f"mean {c['effect_B_minus_A']['mean']:+.6f}")
        if "permutation" in c:
            L.append(f"- permutation (mean diff): p = {c['permutation']['p_two_sided']:.4f} over "
                     f"{c['permutation']['n_relabellings']} relabellings")
            L.append(f"- bootstrap 95% CI, median diff: [{c['bootstrap']['ci95'][0]:+.6f}, "
                     f"{c['bootstrap']['ci95'][1]:+.6f}]")
        else:
            L.append(f"- {c.get('inference', '')}")
    L += ["", f"estimated cost of these runs: ${res['est_usd_total']:.4f} (settled cost unknown)"]
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs-dir", default=str(HERE / "runs"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--allow-partial", action="store_true")
    ap.add_argument("--check-run", default=None)
    ap.add_argument("--expect-client", default="llm")
    ap.add_argument("--expect-model", default="anthropic/claude-haiku-4.5")
    ap.add_argument("--expect-generations", type=int, default=12)
    a = ap.parse_args()
    if "OPENROUTER_API_KEY" in os.environ:
        print("REFUSED: unset OPENROUTER_API_KEY first (this script executes model-written code)")
        return 1
    if a.check_run:
        return check_run(Path(a.check_run))
    expect = {"client": a.expect_client, "model": a.expect_model, "reasoning": None,
              "generations": a.expect_generations, "cap": 500_000}
    try:
        res = analyze(Path(a.runs_dir), expect, a.allow_partial)
    except AnalysisError as exc:
        print(f"ANALYSIS FAILED: {exc}")
        return 1
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(a.out) if a.out else HERE / "analysis" / f"ab_{stamp}"
    if out.exists():
        print(f"REFUSED: {out} exists")
        return 1
    out.mkdir(parents=True)
    res["commit"] = _git("rev-parse", "HEAD").stdout.strip()
    (out / "results.json").write_text(json.dumps(res, indent=1) + "\n")
    (out / "summary.md").write_text(summary(res))
    print(summary(res))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
