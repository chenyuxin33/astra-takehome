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
          res["rows"] and all(r["completed"] for r in res["rows"]))
    check("interim with no failure: primary PENDING, no primary numbers",
          res["primary"]["status"] == "pending" and "stats" not in res["primary"], res["primary"])
    pub = [row["public_score"] for row in res["rows"]]
    audit_scores = [json.loads(p.read_text())["champion_score_public"] for p in audits]
    check("statistics use the audit re-scores", sorted(pub) == sorted(audit_scores), (pub, audit_scores))
    sc = res["survivor_conditioned_secondary"]
    check("mock arms identical -> effect 0, p = 1 (survivor-conditioned secondary, labelled)",
          sc["public"]["effect_B_minus_A"]["mean"] == 0.0 and sc["public"]["permutation"]["p_two_sided"] == 1.0
          and sc["label"].startswith("SURVIVOR-CONDITIONED"))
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

    print("formal failures (amendment 1) and plan-stop cost check")
    ex = tmp / "excl"
    shutil.copytree(base, ex)
    res_p = ex / "A_haiku_c4_r2" / "result.json"
    r = json.loads(res_p.read_text())
    r.update(status="error", exit_code=1)
    res_p.write_text(json.dumps(r))
    (ex / "A_haiku_c4_r2" / "best.py").unlink()
    res = AB.analyze(ex, MOCK_EXPECT, allow_partial=True)
    c = res["completion"]["A"]
    check("an errored run is a formal failure of arm A: primary INCOMPLETE, no primary numbers",
          res["primary"]["status"] == "incomplete" and "stats" not in res["primary"]
          and c["attempted"] == 2 and c["completed"] == 1 and c["failed"] == 1
          and c["failure_rate_of_attempted"] == 0.5 and c["failures"][0]["status"] == "error", c)
    sc = res["survivor_conditioned_secondary"]["public"]
    check("survivor-conditioned secondary uses completed runs only (A n=1, B n=2)",
          sc["A"]["n"] == 1 and sc["B"]["n"] == 2 and "permutation" not in sc)
    ex_row = next(r for r in res["rows"] if r["run_id"] == "A_haiku_c4_r2")
    rl = [json.loads(x) for x in (ex / "A_haiku_c4_r2" / "run_log.jsonl").read_text().splitlines()]
    check("exploratory value = last completed generation's logged best, re-scored",
          ex_row["exploratory"]["available"] and ex_row["exploratory"]["public_rescore"] == rl[-1]["best"],
          ex_row["exploratory"])
    check("exploratory statistics include it (A n=2) and are labelled EXPLORATORY",
          res["exploratory_sensitivity"]["public"]["A"]["n"] == 2
          and res["exploratory_sensitivity"]["label"].startswith("EXPLORATORY"))
    check("no best.py is ever written for the failed run", not (ex / "A_haiku_c4_r2" / "best.py").exists())

    inv = tmp / "invalid"
    shutil.copytree(base, inv)
    d = inv / "B_haiku_c8_r2"
    lines = [json.loads(x) for x in (d / "run_log.jsonl").read_text().splitlines()]
    best, where = float("-inf"), None
    for li, rr in enumerate(lines):
        for ci, cc in enumerate(rr["candidates"]):
            if cc["score"] > best:
                best, where = cc["score"], (li, ci)
    li, ci = where
    lines[li]["candidates"][ci]["code"] = "import os\n" + lines[li]["candidates"][ci]["code"]
    (d / "run_log.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    (d / "best.py").write_text(lines[li]["candidates"][ci]["code"] + "\n")
    res = AB.analyze(inv, MOCK_EXPECT, allow_partial=True)
    row = next(r for r in res["rows"] if r["run_id"] == "B_haiku_c8_r2")
    check("an INVALID_CHAMPION run is a formal failure (primary INCOMPLETE)",
          row["audit_verdict"] == "INVALID_CHAMPION" and not row["completed"]
          and res["primary"]["status"] == "incomplete", row["audit_verdict"])
    check("its rule-breaking candidate is never executed for the exploratory value",
          not row["exploratory"]["available"] and "static" in row["exploratory"]
          and res["exploratory_sensitivity"]["failed_runs_without_a_value"] == ["B_haiku_c8_r2"],
          row["exploratory"])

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


def test_budget_exhaustion_and_complete(tmp: Path):
    print("a real budget-exhausted B run (shipped 500K cap) under amendment 1")
    env = mock_env(tmp, "cap_runs")
    env["Q3_GENERATIONS"] = "50"          # mock: 4 candidates finish (~278K), 8 exhaust after 361 calls
    r = sh(["1", "1"], env)
    runs = tmp / "cap_runs"
    b1 = runs / "B_haiku_c8_r1"
    res_b = json.loads((b1 / "result.json").read_text())
    check("A1 completes; B1 exhausts the shipped cap; script stops with exit 5",
          r.returncode == 5 and (runs / "A_haiku_c4_r1" / "best.py").exists()
          and res_b["status"] == "budget_exhausted" and not (b1 / "best.py").exists(), r.stdout[-300:])
    normalize_dirty(runs)
    before = snapshot(runs)
    expect = dict(MOCK_EXPECT, generations=50)
    res = AB.analyze(runs, expect, allow_partial=True)
    c = res["completion"]["B"]
    check("primary INCOMPLETE; no primary numbers computed",
          res["primary"]["status"] == "incomplete" and "stats" not in res["primary"])
    check("completion reported: B attempted 1, completed 0, failed 1 (budget_exhausted), rate 1.0; A 1/1",
          c["attempted"] == 1 and c["completed"] == 0 and c["failure_rate_of_attempted"] == 1.0
          and c["failures"][0]["status"] == "budget_exhausted"
          and res["completion"]["A"]["completion_rate_of_attempted"] == 1.0, res["completion"])
    sc = res["survivor_conditioned_secondary"]["public"]
    check("survivor-conditioned secondary: A n=1, B n=0", sc["A"]["n"] == 1 and sc["B"]["n"] == 0)
    rl = [json.loads(x) for x in (b1 / "run_log.jsonl").read_text().splitlines()]
    ex = next(r for r in res["rows"] if r["run_id"] == "B_haiku_c8_r1")["exploratory"]
    check("exploratory value from B1's last completed generation (re-scored == logged)",
          ex["available"] and ex["last_completed_generation"] == rl[-1]["generation"]
          and ex["public_rescore"] == rl[-1]["best"] and rl[-1]["generation"] < 49, ex)
    check("analysis leaves the run directories byte-identical (no champion written)",
          snapshot(runs) == before)
    text = AB.summary(res)
    check("summary labels: INCOMPLETE, SURVIVOR-CONDITIONED SECONDARY, EXPLORATORY ... NOT champions",
          "INCOMPLETE" in text and "SURVIVOR-CONDITIONED SECONDARY" in text and "NOT champions" in text)

    print("a complete 5-pair mock experiment")
    full = tmp / "full_runs"
    r = sh(["1", "5"], mock_env(tmp, "full_runs"))
    check("pairs 1..5 complete (exit 0, 10 runs)", r.returncode == 0 and len(list(full.iterdir())) == 10,
          r.stdout[-300:])
    normalize_dirty(full)
    res = AB.analyze(full, MOCK_EXPECT, allow_partial=False)
    check("primary COMPLETE with statistics; equals the survivor-conditioned numbers when nothing failed",
          res["primary"]["status"] == "complete" and res["primary"]["stats"]["A"]["n"] == 5
          and res["primary"]["stats"] == res["survivor_conditioned_secondary"]["public"]
          and not res["exploratory_sensitivity"]["applies"])


def main() -> int:
    real_before = sorted(p.name for p in (HERE / "runs").iterdir())
    test_statistics()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        runs = test_script(tmp)
        test_guards(tmp)
        test_identity_and_cost(tmp, runs)
        test_budget_exhaustion_and_complete(tmp)
        kept = sorted(p.name for p in runs.iterdir())
        check("every run directory the tests created is still there",
              kept == ["A_haiku_c4_r1", "A_haiku_c4_r2", "A_haiku_c4_r3",
                       "B_haiku_c8_r1", "B_haiku_c8_r2", "B_haiku_c8_r3"], kept)
    real = sorted(p.name for p in (HERE / "runs").iterdir())
    check("repository runs/ unchanged by the tests", real == real_before, real)
    bad = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
    for n in bad:
        print("  FAILED:", n)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
