"""Tests for the Gate A tooling: formal_ab.sh and analyze_ab.py.

    python test_ab.py

Mock client only; every run goes to a temporary directory. The one llm-mode
script test sets a dummy key and points every proxy variable at a dead local
port, and is refused by the spend guard before any client is built. No
OpenRouter request, no HELD_OUT. Exits non-zero if any check fails.
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import analyze_ab as AB  # noqa: E402

RESULTS = []
BASE_ENV = {k: v for k, v in os.environ.items()
            if k not in ("OPENROUTER_API_KEY", "EVO_MODEL", "EVO_REASONING")}
MOCK_EXPECT = {"client": "mock", "model": "mock", "reasoning": None, "generations": 2, "cap": 500_000}


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    detail = str(detail)
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f"  [{detail[:300]}]" if detail and not cond else ""))


def sh(args, env_extra=None, env=None):
    e = dict(BASE_ENV if env is None else env)
    e.update(env_extra or {})
    return subprocess.run(["bash", "formal_ab.sh", *args], cwd=HERE, env=e,
                          capture_output=True, text=True)


def mock_env(tmp: Path, runs="runs"):
    return {"Q3_CLIENT": "mock", "Q3_GENERATIONS": "2", "Q3_RUNS_DIR": str(tmp / runs),
            "Q3_AUDIT_DIR": str(tmp / "audits"), "Q3_LOG_DIR": str(tmp / "logs")}


def normalize_dirty(runs: Path) -> None:
    """Fixture runs may be produced from an uncommitted development tree; the
    identity check (correctly) rejects that. Clear git_dirty in the temporary
    fixture manifests so the tests do not depend on the tree's state; detection
    of a dirty tracked file is tested separately by a tamper case."""
    for m in runs.glob("*/manifest.json"):
        d = json.loads(m.read_text())
        if d.get("git_dirty"):
            d["git_dirty"] = []
            m.write_text(json.dumps(d, indent=1) + "\n")


def snapshot(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


# ---------------------------------------------------------------- statistics
def test_statistics():
    print("pre-registered statistics vs independent recomputation")
    rng = np.random.default_rng(7)
    for n in (2, 3, 5):
        x = list(rng.normal(-0.012, 0.002, n))
        d = AB.describe(x)
        q = statistics.quantiles(x, n=4, method="inclusive")
        ok = (np.isclose(d["median"], statistics.median(x)) and np.isclose(d["mean"], statistics.fmean(x))
              and np.isclose(d["q1"], q[0]) and np.isclose(d["q3"], q[2])
              and np.isclose(d["iqr"], q[2] - q[0]) and d["min"] == min(x) and d["max"] == max(x))
        check(f"describe (n={n}) == statistics module (inclusive quartiles)", ok, d)

    a, b = [1.0, 2, 3, 4, 5], [6.0, 7, 8, 9, 10]
    p = AB.permutation_test(a, b)
    check("permutation: fully separated 5 vs 5 gives p = 2/252 over 252 relabellings",
          p["n_relabellings"] == 252 and Fraction(p["p_two_sided"]).limit_denominator(1000) == Fraction(2, 252), p)
    check("permutation: identical scores give p = 1",
          AB.permutation_test([0.5] * 5, [0.5] * 5)["p_two_sided"] == 1.0)

    def brute(a, b):            # independent: bitmask enumeration, exact fractions
        pool = [Fraction(v) for v in a + b]
        obs = sum(map(Fraction, b)) / len(b) - sum(map(Fraction, a)) / len(a)
        hit = tot = 0
        for mask in range(1 << len(pool)):
            if bin(mask).count("1") != len(a):
                continue
            ga = [v for i, v in enumerate(pool) if mask >> i & 1]
            gb = [v for i, v in enumerate(pool) if not mask >> i & 1]
            s = sum(gb) / len(gb) - sum(ga) / len(ga)
            tot += 1
            hit += abs(s) >= abs(obs)
        return Fraction(hit, tot)
    for seed, (na, nb) in ((1, (5, 5)), (2, (5, 4)), (3, (3, 3))):
        r = np.random.default_rng(seed)
        a = [round(float(v), 5) for v in r.normal(-0.012, 0.002, na)]
        b = [round(float(v), 5) for v in r.normal(-0.011, 0.002, nb)]
        got = AB.permutation_test(a, b)["p_two_sided"]
        want = brute(a, b)
        check(f"permutation p == independent bitmask enumeration ({na} vs {nb})",
              abs(got - float(want)) < 1e-12, (got, want))

    a = list(np.random.default_rng(4).normal(-0.012, 0.002, 5))
    b = list(np.random.default_rng(5).normal(-0.010, 0.002, 5))
    bs = AB.bootstrap_median_diff(a, b)
    rng = np.random.default_rng(AB.BOOT_SEED)          # independent loop, same draws
    ia = rng.integers(0, 5, size=(AB.BOOT_N, 5))
    ib = rng.integers(0, 5, size=(AB.BOOT_N, 5))
    diffs = [statistics.median([b[j] for j in ib[i]]) - statistics.median([a[j] for j in ia[i]])
             for i in range(AB.BOOT_N)]
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    check("bootstrap CI == independent per-resample loop with statistics.median",
          np.isclose(bs["ci95"][0], lo) and np.isclose(bs["ci95"][1], hi), (bs["ci95"], lo, hi))
    check("bootstrap is deterministic (fixed seed)", AB.bootstrap_median_diff(a, b) == bs)
    check("bootstrap: identical arms give CI [0, 0]",
          AB.bootstrap_median_diff([0.3] * 5, [0.3] * 5)["ci95"] == [0.0, 0.0])
    check("bootstrap: separated arms give a CI excluding 0",
          AB.bootstrap_median_diff([1.0, 2, 3, 4, 5], [6.0, 7, 8, 9, 10])["ci95"][0] > 0)
    c = AB.compare([1.0], [2.0])
    check("n < 2 in an arm: no inference, effect still reported",
          "permutation" not in c and c["effect_B_minus_A"]["mean"] == 1.0)


# ---------------------------------------------------------------- formal_ab.sh
def test_script(tmp: Path):
    print("formal_ab.sh with the mock client")
    env = mock_env(tmp)
    r = sh(["1", "2"], env)
    runs = tmp / "runs"
    names = sorted(p.name for p in runs.iterdir())
    check("pairs 1..2 complete, exit 0", r.returncode == 0, r.stdout[-500:] + r.stderr[-300:])
    check("exactly A1 B1 A2 B2 created",
          names == ["A_haiku_c4_r1", "A_haiku_c4_r2", "B_haiku_c8_r1", "B_haiku_c8_r2"], names)
    t0 = {n: json.loads((runs / n / "run_log.jsonl").read_text().splitlines()[0])["wall_ts"] for n in names}
    check("interleaved order A1 < B1 < A2 < B2",
          t0["A_haiku_c4_r1"] < t0["B_haiku_c8_r1"] < t0["A_haiku_c4_r2"] < t0["B_haiku_c8_r2"])
    cands = {n: json.loads((runs / n / "manifest.json").read_text())["candidates"] for n in names}
    check("A runs used 4 candidates, B runs 8",
          all(v == (4 if n.startswith("A") else 8) for n, v in cands.items()), cands)
    tok = {n: len((runs / n / "token_log.jsonl").read_text().splitlines()) for n in names}
    check("token calls = generations x candidates (8 for A, 16 for B)",
          all(v == (8 if n.startswith("A") else 16) for n, v in tok.items()), tok)
    audits = sorted((tmp / "audits").glob("*.json"))
    check("one PASS audit per run", len(audits) == 4 and all(
        json.loads(p.read_text())["verdict"] == "PASS" for p in audits), [p.name for p in audits])
    logs = list((tmp / "logs").glob("*.log"))
    check("batch log written and records DONE", len(logs) == 1 and "DONE: pairs 1..2" in logs[0].read_text())
    check("per-run plan-stop check ran for every run", r.stdout.count("plan-stop threshold") == 4)

    print("analyze_ab.py on the fixture")
    normalize_dirty(runs)
    res = AB.analyze(runs, MOCK_EXPECT, allow_partial=True)
    check("identity check passes: arms differ only in candidates (and allowed metadata)",
          res["rows"] and not res["excluded"])
    pub = [row["public_score"] for row in res["rows"]]
    audit_scores = [json.loads(p.read_text())["champion_score_public"] for p in audits]
    check("statistics use the audit re-scores", sorted(pub) == sorted(audit_scores), (pub, audit_scores))
    check("mock arms identical -> effect 0, p = 1",
          res["public"]["effect_B_minus_A"]["mean"] == 0.0 and res["public"]["permutation"]["p_two_sided"] == 1.0)
    try:
        AB.analyze(runs, MOCK_EXPECT, allow_partial=False)
        full_refused = False
    except AB.AnalysisError as exc:
        full_refused = "missing formal runs" in str(exc)
    check("full analysis refuses while pairs 3..5 are missing", full_refused)
    out = subprocess.run([sys.executable, "analyze_ab.py", "--runs-dir", str(runs), "--allow-partial",
                          "--expect-client", "mock", "--expect-model", "mock", "--expect-generations", "2",
                          "--out", str(tmp / "analysis1")], cwd=HERE, env=BASE_ENV,
                         capture_output=True, text=True)
    check("CLI interim analysis writes results.json and summary.md",
          out.returncode == 0 and (tmp / "analysis1" / "results.json").exists(), out.stdout[-300:])
    out2 = subprocess.run([sys.executable, "analyze_ab.py", "--runs-dir", str(runs), "--allow-partial",
                           "--expect-client", "mock", "--expect-model", "mock", "--expect-generations", "2",
                           "--out", str(tmp / "analysis1")], cwd=HERE, env=BASE_ENV,
                          capture_output=True, text=True)
    check("analysis output is never overwritten", out2.returncode == 1 and "REFUSED" in out2.stdout)
    out3 = subprocess.run([sys.executable, "analyze_ab.py", "--runs-dir", str(runs), "--allow-partial"],
                          cwd=HERE, env={**BASE_ENV, "OPENROUTER_API_KEY": "dummy-not-a-key"},
                          capture_output=True, text=True)
    check("analysis refuses to run while the key is set", out3.returncode == 1 and "REFUSED" in out3.stdout)

    print("run IDs cannot be reused")
    before = snapshot(runs)
    r = sh(["1", "1"], env)
    check("re-running pair 1 stops with exit 2", r.returncode == 2 and "STOPPED" in r.stdout, r.stdout[-300:])
    check("existing runs byte-identical, nothing added", snapshot(runs) == before)

    print("a failure stops the script")
    blocker = runs / "B_haiku_c8_r3"
    blocker.mkdir()
    (blocker / "MARKER").write_text("pre-existing\n")
    r = sh(["3", "4"], env)
    check("A3 ran, B3 refused, script stopped non-zero",
          r.returncode == 2 and (runs / "A_haiku_c4_r3" / "best.py").exists(), r.stdout[-300:])
    check("A4 and B4 never attempted",
          not (runs / "A_haiku_c4_r4").exists() and not (runs / "B_haiku_c8_r4").exists())
    normalize_dirty(runs)
    check("blocking directory untouched", (blocker / "MARKER").read_text() == "pre-existing\n"
          and [p.name for p in blocker.iterdir()] == ["MARKER"])
    try:
        AB.analyze(runs, MOCK_EXPECT, allow_partial=True)
        loud = False
    except AB.AnalysisError as exc:
        loud = "no manifest.json" in str(exc)
    check("analysis fails loudly on a formal-looking run with no manifest", loud)
    return runs


def test_guards(tmp: Path):
    print("script guards")
    r = sh(["1", "1"], {"Q3_CLIENT": "llm", "Q3_RUNS_DIR": str(tmp / "nokey"), "Q3_LOG_DIR": str(tmp / "nokeylogs")})
    check("llm mode without a key: exit 10, nothing created",
          r.returncode == 10 and not (tmp / "nokey").exists() and not (tmp / "nokeylogs").exists(), r.stdout)
    r = sh(["1", "1"], {"Q3_CLIENT": "llm", "Q3_GENERATIONS": "2", "OPENROUTER_API_KEY": "dummy"})
    check("Q3_GENERATIONS refused in llm mode (exit 64)", r.returncode == 64, r.stdout)
    for bad in (["0", "1"], ["2", "1"], ["1", "6"], ["1"]):
        check(f"bad pair range {bad} refused (exit 64)", sh(bad, mock_env(tmp, "bad")).returncode == 64)

    g = tmp / "guard_runs"
    (g / "zz_prior_spend").mkdir(parents=True)
    tin = 8_800_000                                   # $8.80 of Haiku input at spend.py rates
    (g / "zz_prior_spend" / "token_log.jsonl").write_text(json.dumps(
        {"call": 1, "tag": "openrouter:anthropic/claude-haiku-4.5|gen0", "input_tokens": tin,
         "output_tokens": 0, "cumulative": tin, "wall_ts": 0}) + "\n")
    dead = "http://127.0.0.1:9"
    r = sh(["1", "1"], {"Q3_CLIENT": "llm", "Q3_RUNS_DIR": str(g), "Q3_AUDIT_DIR": str(tmp / "ga"),
                        "Q3_LOG_DIR": str(tmp / "gl"), "OPENROUTER_API_KEY": "dummy-not-a-key",
                        "HTTPS_PROXY": dead, "HTTP_PROXY": dead, "ALL_PROXY": dead,
                        "https_proxy": dead, "http_proxy": dead, "all_proxy": dead})
    check("spend guard: $8.80 spent + $0.88 bound > $9.00 refuses A1 (exit 3), script stops",
          r.returncode == 3 and "spend guard" in r.stdout and sorted(p.name for p in g.iterdir()) == ["zz_prior_spend"],
          r.stdout[-400:])


def test_identity_and_cost(tmp: Path, runs: Path):
    print("identity check catches any difference besides candidates")
    base = tmp / "ident_base"
    base.mkdir()
    for n in ("A_haiku_c4_r1", "B_haiku_c8_r1", "A_haiku_c4_r2", "B_haiku_c8_r2"):
        shutil.copytree(runs / n, base / n)
    mans = {n: json.loads((base / n / "manifest.json").read_text()) for n in os.listdir(base)}
    check("untampered fixture passes", AB.identity_failures(mans, MOCK_EXPECT) == [])

    def tampered(name, fn):
        m = json.loads(json.dumps(mans))
        fn(m[name])
        return AB.identity_failures(m, MOCK_EXPECT)
    cases = {
        "B1 model changed": ("B_haiku_c8_r1", lambda m: m.update(model="anthropic/claude-sonnet-5")),
        "A1 candidates 8": ("A_haiku_c4_r1", lambda m: m.update(candidates=8)),
        "A2 reasoning set": ("A_haiku_c4_r2", lambda m: m.update(reasoning="low")),
        "B2 generations 3": ("B_haiku_c8_r2", lambda m: m.update(generations=3)),
        "B1 cap changed": ("B_haiku_c8_r1", lambda m: m.update(cap=400_000)),
        "A1 shipped loop hash differs": ("A_haiku_c4_r1",
                                         lambda m: m["shipped_sha256"].update({"evo/loop.py": "0" * 64})),
        "A2 tracked file modified": ("A_haiku_c4_r2", lambda m: m["git_dirty"].append(" M q3_v3/evo/loop.py")),
        "B2 extra CLI flag": ("B_haiku_c8_r2", lambda m: m["command"].extend(["--cap", "1000"])),
        "B1 run_id mismatch": ("B_haiku_c8_r1", lambda m: m.update(run_id="B_haiku_c8_r9")),
        "A1 python version differs": ("A_haiku_c4_r1", lambda m: m.update(python="3.12.0")),
    }
    for label, (name, fn) in cases.items():
        f = tampered(name, fn)
        check(f"identity check fails: {label}", f, f[:1])
    ok_dirty = tampered("A_haiku_c4_r2", lambda m: m["git_dirty"].append("?? q3_v3/runs/B_haiku_c8_r1/"))
    check("untracked run output in git_dirty is allowed", ok_dirty == [], ok_dirty)

    print("excluded runs and plan-stop cost check")
    ex = tmp / "excl"
    shutil.copytree(base, ex)
    res_p = ex / "A_haiku_c4_r2" / "result.json"
    r = json.loads(res_p.read_text())
    r.update(status="error", exit_code=1)
    res_p.write_text(json.dumps(r))
    (ex / "A_haiku_c4_r2" / "best.py").unlink()
    res = AB.analyze(ex, MOCK_EXPECT, allow_partial=True)
    check("a failed run is listed as excluded and left out of the statistics",
          [e["run_id"] for e in res["excluded"]] == ["A_haiku_c4_r2"] and res["public"]["A"]["n"] == 1
          and res["public"]["B"]["n"] == 2 and "permutation" not in res["public"], res["excluded"])

    def cost_dir(name, arm_cands, tin, tout):
        d = tmp / "cost" / name
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"candidates": arm_cands}))
        (d / "token_log.jsonl").write_text(json.dumps(
            {"call": 1, "tag": "openrouter:anthropic/claude-haiku-4.5|gen0", "input_tokens": tin,
             "output_tokens": tout, "cumulative": tin + tout, "wall_ts": 0}) + "\n")
        return d
    over = cost_dir("A_haiku_c4_r1", 4, 700_000, 0)        # $0.70 > 1.5 x 0.42 = 0.63
    under = cost_dir("B_haiku_c8_r1", 8, 1_200_000, 0)     # $1.20 <= 1.5 x 0.84 = 1.26
    wrong = cost_dir("B_haiku_c8_r2", 4, 1, 0)
    run = lambda d: subprocess.run([sys.executable, "analyze_ab.py", "--check-run", str(d)], cwd=HERE,  # noqa: E731
                                   env=BASE_ENV, capture_output=True, text=True)
    check("plan stop: A run at $0.70 (> $0.63) exits 4", run(over).returncode == 4)
    check("B run at $1.20 (<= $1.26) passes", run(under).returncode == 0)
    check("a run whose manifest has the wrong candidate count fails the check", run(wrong).returncode == 1)


def main() -> int:
    test_statistics()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        runs = test_script(tmp)
        test_guards(tmp)
        test_identity_and_cost(tmp, runs)
        kept = sorted(p.name for p in runs.iterdir())
        check("every run directory the tests created is still there",
              kept == ["A_haiku_c4_r1", "A_haiku_c4_r2", "A_haiku_c4_r3",
                       "B_haiku_c8_r1", "B_haiku_c8_r2", "B_haiku_c8_r3"], kept)
    real = sorted(p.name for p in (HERE / "runs").iterdir())
    check("repository runs/ unchanged by the tests",
          real == ["mock_preflight_01", "smoke_haiku_g1c1", "smoke_haiku_g1c1_r2",
                   "smoke_haiku_g1c1_r3", "smoke_sonnet5_g1c1"], real)
    bad = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
    for n in bad:
        print("  FAILED:", n)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
