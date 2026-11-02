"""Audit one Q3 run directory. Exits non-zero if any invariant fails.

    python audit_run.py runs/<run-id>

Writes audits/<run-id>__<utc>.json (never into the run directory) and prints
the run ID, commit, every check performed and the exact failure reasons.

Checks
  artifacts   manifest.json, result.json (status success), run_log.jsonl,
              token_log.jsonl, call_usage.jsonl, best.py exist and hold data
  integrity   one seed line and generations 0..G-1 exactly once each, in
              order; token_log calls 1..N contiguous with N = G*C, a running
              cumulative, one client tag, C calls per generation; per-
              generation `tokens` equal the cumulative; run ID matches the
              directory - a second run appended into the same directory
              breaks these
  tokens      call_usage agrees call-for-call with token_log and records the
              manifest's model; no billed-but-unlogged calls
  champion    best.py is the earliest highest-scoring logged candidate (the
              loop's stable sort), logged bests are the running maximum, and
              re-scoring best.py on PUBLIC reproduces the logged score exactly
  interface   champion returns exactly 6 finite numbers and 256 finite
              pixels on the audit images; identical across two fresh
              compilations, in reverse order, and when encode and decode run
              in two separate fresh processes (different PYTHONHASHSEED)
  static      AST scan of the champion (fails) and every logged candidate
              (reported): imports outside an allowlist, dynamic import/eval/
              exec/compile/open/getattr..., dunder access, references to
              PUBLIC/HELD_OUT/parameter arrays or environ, global/nonlocal,
              mutable defaults, mutation of module-level state, and attribute
              writes to modules or functions

What it does NOT prove. The static scan is a lint, not a sandbox: CPython
code can reach the same capabilities by routes an AST pattern list does not
enumerate. The dynamic checks only exercise the 16 audit images and only
catch a channel that depends on in-process state shared between encode and
decode, or on call order. Candidates run in this process with full
privileges, exactly as in the shipped loop.

Pre-registered policy: a formal run whose champion fails `static` or
`interface` is preserved and marked INVALID. No lower-ranked candidate is
substituted and the run is not silently rerun; a replacement run needs
approval.
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

LOOP_ALLOWED_IMPORTS = {"math", "cmath", "itertools", "functools", "statistics",
                        "operator", "bisect", "heapq", "collections", "fractions",
                        "decimal", "copy", "array"}
FORBIDDEN_CALLS = {"__import__", "eval", "exec", "compile", "open", "input",
                   "globals", "locals", "vars", "breakpoint", "getattr", "setattr",
                   "delattr", "memoryview", "exit", "quit", "help"}
FORBIDDEN_NAMES = {"PUBLIC", "HELD_OUT", "PUBLIC_PARAMS", "HELD_OUT_PARAMS",
                   "PUBLIC_CLEAN", "HELD_OUT_CLEAN", "environ", "__builtins__",
                   "importlib", "builtins"}
MUTATORS = {"append", "extend", "insert", "pop", "popitem", "remove", "clear",
            "update", "setdefault", "add", "discard", "sort", "reverse",
            "__setitem__", "__delitem__"}


# --------------------------------------------------------------- static scan
def static_scan(code: str, allowed_imports=LOOP_ALLOWED_IMPORTS,
                allowed_from: dict | None = None) -> list[str]:
    """Return rule violations found in `code` (empty = none found).

    allowed_from: {module: {names}} permitted via `from module import name`
    (the student may use `from data import render`)."""
    allowed_from = allowed_from or {}
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f"syntax error: {exc}"]
    v: list[str] = []
    module_names: set[str] = set()         # module-level bindings
    imported: set[str] = set()             # names bound by import statements
    func_names: set[str] = set()

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            func_names.add(node.name)
            module_names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        module_names.add(n.id)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                root = a.name.split(".")[0]
                imported.add((a.asname or a.name).split(".")[0])
                if root not in allowed_imports:
                    v.append(f"line {node.lineno}: import {a.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for a in node.names:
                imported.add(a.asname or a.name)
                ok = (mod.split(".")[0] in allowed_imports
                      or a.name in allowed_from.get(mod, set()))
                if not ok:
                    v.append(f"line {node.lineno}: from {mod} import {a.name}")
        elif isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id in FORBIDDEN_CALLS:
                v.append(f"line {node.lineno}: call {f.id}()")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            v.append(f"line {node.lineno}: name {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_NAMES:
                v.append(f"line {node.lineno}: attribute .{node.attr}")
            elif node.attr.startswith("__") and node.attr.endswith("__"):
                v.append(f"line {node.lineno}: dunder attribute .{node.attr}")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            v.append(f"line {node.lineno}: {type(node).__name__.lower()} "
                     f"{', '.join(node.names)}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for d in node.args.defaults + node.args.kw_defaults:
                if isinstance(d, (ast.List, ast.Dict, ast.Set, ast.ListComp,
                                  ast.DictComp, ast.SetComp)) or (
                        isinstance(d, ast.Call) and isinstance(d.func, ast.Name)
                        and d.func.id in {"list", "dict", "set", "bytearray"}):
                    v.append(f"line {node.lineno}: mutable default argument")

    shared = (module_names | imported | func_names)
    for fn in [n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        local: set[str] = {a.arg for a in fn.args.args + fn.args.kwonlyargs}
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                local.add(n.id)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                local.update((a.asname or a.name).split(".")[0] for a in n.names)
        nonlocal_shared = shared - local
        for n in ast.walk(fn):
            # writes through a subscript/attribute of a shared name: X[k] = v, X.a = v
            if isinstance(n, (ast.Subscript, ast.Attribute)) and isinstance(
                    n.ctx, (ast.Store, ast.Del)):
                base = n.value
                while isinstance(base, (ast.Subscript, ast.Attribute)):
                    base = base.value
                if isinstance(base, ast.Name) and (base.id in nonlocal_shared
                                                   or base.id in imported):
                    v.append(f"line {n.lineno}: {fn.name}() writes into shared "
                             f"object {base.id!r}")
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr in MUTATORS and isinstance(n.func.value, ast.Name)
                  and n.func.value.id in nonlocal_shared):
                v.append(f"line {n.lineno}: {fn.name}() mutates shared "
                         f"{n.func.value.id!r}.{n.func.attr}()")
    # module-level attribute writes (e.g. math.x = ..., encode.cache = ...)
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Attribute):
                    v.append(f"line {node.lineno}: module-level attribute write")
    return sorted(set(v), key=lambda s: (len(s.split(":")[0]), s))


# ----------------------------------------------------------- dynamic checks
def _compile(code: str):
    from evo.loop import compile_candidate
    from tasks import ellipses
    fns = compile_candidate(code, ellipses.ENTRY_POINT,
                            isolated=ellipses.ISOLATED_NAMESPACES)
    if fns is None:
        raise ValueError("does not compile to (encode, decode)")
    return fns


def _latent_ok(z) -> list[float]:
    z = [float(a) for a in z]
    if len(z) != 6 or not all(math.isfinite(a) for a in z):
        raise ValueError(f"latent must be 6 finite numbers, got {z!r}")
    return z


def _pixels_ok(q) -> list[float]:
    q = [float(a) for a in q]
    if len(q) != 256 or not all(math.isfinite(a) for a in q):
        raise ValueError(f"decode must return 256 finite numbers (got {len(q)})")
    return q


def forward(code: str, images, order=None):
    """Fresh compilation; encode+decode each image in `order`. Returns
    {index: (z, recon)}."""
    enc, dec = _compile(code)
    order = range(len(images)) if order is None else order
    out = {}
    for i in order:
        z = _latent_ok(enc([float(a) for a in images[i]]))
        out[i] = (z, _pixels_ok(dec(list(z))))
    return out


def _worker(mode: str, src: str, inp: str, outp: str) -> None:
    code = Path(src).read_text()
    enc, dec = _compile(code)
    items = json.loads(Path(inp).read_text())
    if mode == "encode":
        res = [_latent_ok(enc([float(a) for a in img])) for img in items]
    else:
        res = [_pixels_ok(dec(list(z))) for z in items]
    Path(outp).write_text(json.dumps(res))


def cross_process(code: str, images) -> tuple[list, list]:
    """Encode every image in one fresh process, decode in another."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "c.py").write_text(code)
        (td / "imgs.json").write_text(json.dumps([[float(a) for a in im] for im in images]))
        env = {**os.environ, "PYTHONHASHSEED": "1"}
        for mode, inp, outp, seed in (("encode", "imgs.json", "z.json", "1"),
                                      ("decode", "z.json", "q.json", "2")):
            env["PYTHONHASHSEED"] = seed
            r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker",
                                mode, str(td / "c.py"), str(td / inp), str(td / outp)],
                               cwd=HERE, env=env, capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(f"{mode} worker failed: {r.stderr[-600:]}")
        return json.loads((td / "z.json").read_text()), json.loads((td / "q.json").read_text())


def dynamic_checks(code: str, images) -> list[str]:
    """Interface, determinism, order and cross-process checks. Returns failures."""
    fails = []
    try:
        a = forward(code, images)
        b = forward(code, images)
        r = forward(code, images, order=list(reversed(range(len(images)))))
    except Exception as exc:
        return [f"interface: {exc}"]
    if a != b:
        fails.append("nondeterministic: two fresh compilations disagree")
    if a != r:
        fails.append("order-dependent: reverse-order evaluation disagrees")
    try:
        zs, qs = cross_process(code, images)
        if [list(a[i][0]) for i in range(len(images))] != zs:
            fails.append("cross-process: latents from a fresh process disagree")
        if [a[i][1] for i in range(len(images))] != qs:
            fails.append("cross-process: decode in a separate fresh process disagrees "
                         "(hidden channel or process-dependent state)")
    except Exception as exc:
        fails.append(f"cross-process: {exc}")
    return fails


# --------------------------------------------------------------- run audit
def _jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def audit(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    import splits
    from tasks import ellipses
    rep = {"run_id": run_dir.name, "run_dir": str(run_dir), "checks": {},
           "failures": [], "warnings": []}

    def fail(check, msg):
        rep["failures"].append(f"[{check}] {msg}")

    def done(check, before):
        rep["checks"][check] = "FAIL" if len(rep["failures"]) > before else "ok"

    # artifacts
    n0 = len(rep["failures"])
    need = ["manifest.json", "result.json", "run_log.jsonl", "token_log.jsonl",
            "call_usage.jsonl", "best.py"]
    for f in need:
        p = run_dir / f
        if not p.exists() or p.stat().st_size == 0:
            fail("artifacts", f"missing or empty: {f}")
    done("artifacts", n0)
    if rep["failures"]:
        try:
            res = json.loads((run_dir / "result.json").read_text())
            rep["result_status"] = res.get("status")
        except Exception:
            pass
        rep["verdict"] = "FAIL"
        return rep
    man = json.loads((run_dir / "manifest.json").read_text())
    res = json.loads((run_dir / "result.json").read_text())
    rep.update(commit=man["git_commit"], dirty=man["git_dirty"], client=man["client"],
               model=man["model"], result_status=res["status"])
    if res["status"] != "success" or res["exit_code"] != 0:
        fail("artifacts", f"result.json status {res['status']!r}, exit {res['exit_code']}")
    rep["checks"]["artifacts"] = "FAIL" if rep["failures"] else "ok"

    # integrity
    n0 = len(rep["failures"])
    G, C = man["generations"], man["candidates"]
    runlog = _jsonl(run_dir / "run_log.jsonl")
    toklog = _jsonl(run_dir / "token_log.jsonl")
    usage = _jsonl(run_dir / "call_usage.jsonl")
    if man["run_id"] != run_dir.name:
        fail("integrity", f"manifest run_id {man['run_id']!r} != directory {run_dir.name!r}")
    gens = [r["generation"] for r in runlog]
    if gens != [-1] + list(range(G)):
        fail("integrity", f"run_log generations {gens} != seed + 0..{G - 1} "
                          f"(merged, truncated or appended run?)")
    ts = [r["wall_ts"] for r in runlog]
    if ts != sorted(ts):
        fail("integrity", "run_log wall_ts not monotone")
    calls = [t["call"] for t in toklog]
    if calls != list(range(1, len(toklog) + 1)):
        fail("integrity", "token_log call numbers not 1..N contiguous")
    if len(toklog) != G * C:
        fail("integrity", f"token_log has {len(toklog)} calls, expected {G}*{C}")
    cum = 0
    for t in toklog:
        cum += t["input_tokens"] + t["output_tokens"]
        if t["cumulative"] != cum:
            fail("integrity", f"token_log cumulative wrong at call {t['call']}")
            break
    clients = {t["tag"].split("|")[0] for t in toklog}
    want = "mock" if man["client"] == "mock" else f"openrouter:{man['model']}"
    if clients != {want}:
        fail("integrity", f"token_log client tags {clients} != {{{want!r}}}")
    for g in range(G):
        k = [t for t in toklog if t["tag"].endswith(f"|gen{g}")]
        if len(k) != C:
            fail("integrity", f"gen {g}: {len(k)} token records, expected {C}")
    by_gen = {r["generation"]: r for r in runlog}
    for g in range(G):
        if g in by_gen and toklog and len(toklog) >= (g + 1) * C:
            if by_gen[g]["tokens"] != toklog[(g + 1) * C - 1]["cumulative"]:
                fail("integrity", f"gen {g}: run_log tokens != token_log cumulative")
    done("integrity", n0)

    # tokens vs call_usage
    n0 = len(rep["failures"])
    ok = [u for u in usage if u["status"] == "ok"]
    errs = [u for u in usage if u["status"] != "ok"]
    if errs:
        fail("tokens", f"{len(errs)} provider call(s) raised")
    if len(ok) != len(toklog):
        fail("tokens", f"call_usage has {len(ok)} successful calls, token_log "
                       f"{len(toklog)} ({len(ok) - len(toklog)} billed but unlogged)")
    for i, (u, t) in enumerate(zip(ok, toklog)):
        if (u["input_tokens"], u["output_tokens"]) != (t["input_tokens"], t["output_tokens"]):
            fail("tokens", f"call {i + 1}: usage != token_log")
            break
    if {u["model"] for u in usage} - {man["model"]}:
        fail("tokens", f"call_usage models {sorted({u['model'] for u in usage})} "
                       f"!= manifest {man['model']!r}")
    done("tokens", n0)

    # champion
    n0 = len(rep["failures"])
    best_score, best_code, running = float("-inf"), None, float("-inf")
    n_cands = 0
    for r in runlog:
        for c in r["candidates"]:
            n_cands += 1
            if c["score"] > best_score:          # strict: earliest wins ties
                best_score, best_code = c["score"], c["code"]
        running = max(running, max((c["score"] for c in r["candidates"]),
                                   default=float("-inf")))
        if r["best"] != running:
            fail("champion", f"gen {r['generation']}: logged best {r['best']} "
                             f"!= running max {running}")
    best_py = (run_dir / "best.py").read_text()
    if best_py != best_code + "\n":
        fail("champion", "best.py is not the earliest highest-scoring logged candidate")
    rescore = ellipses.evaluate(_compile(best_py))
    if rescore != best_score:
        fail("champion", f"re-scored best.py {rescore!r} != logged {best_score!r}")
    rep.update(champion_score_public=rescore, logged_best=best_score,
               n_logged_candidates=n_cands,
               champion_is_seed=best_code == runlog[0]["candidates"][0]["code"])
    done("champion", n0)

    # interface (dynamic)
    n0 = len(rep["failures"])
    _, _, audit_imgs = splits.load("audit")
    for f in dynamic_checks(best_py, audit_imgs):
        fail("interface", f)
    done("interface", n0)

    # static
    n0 = len(rep["failures"])
    for f in static_scan(best_py):
        fail("static", f"champion: {f}")
    flagged = {}
    for r in runlog:
        for j, c in enumerate(r["candidates"]):
            s = static_scan(c["code"])
            if s:
                flagged[f"gen{r['generation']}#{j}"] = s
    rep["flagged_candidates"] = flagged
    if flagged:
        rep["warnings"].append(f"{len(flagged)} non-champion candidate(s) flagged by "
                               f"the static scan (see flagged_candidates)")
    done("static", n0)

    rep["verdict"] = "PASS" if not rep["failures"] else (
        "INVALID_CHAMPION" if any(f.startswith(("[static]", "[interface]"))
                                  for f in rep["failures"]) else "FAIL")
    return rep


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        _worker(*sys.argv[2:6])
        return 0
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir")
    ap.add_argument("--out-dir", default=str(HERE / "audits"))
    a = ap.parse_args()
    rep = audit(Path(a.run_dir))
    rep["audited_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rep["audit_commit"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE,
                                         capture_output=True, text=True).stdout.strip()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = rep["audited_utc"].replace(":", "").replace("+0000", "Z")
    path = out / f"{rep['run_id']}__{stamp}.json"
    if path.exists():
        raise SystemExit(f"refusing to overwrite {path}")
    path.write_text(json.dumps(rep, indent=1) + "\n")
    print(f"run {rep['run_id']}  commit {rep.get('commit')}  client {rep.get('client')}  "
          f"model {rep.get('model')}  audit_commit {rep['audit_commit']}")
    for k, v in rep["checks"].items():
        print(f"  {k:10s} {v}")
    for f in rep["failures"]:
        print(f"  FAILURE {f}")
    for w in rep["warnings"]:
        print(f"  warning {w}")
    if "champion_score_public" in rep:
        print(f"  champion PUBLIC score {rep['champion_score_public']:+.6f} "
              f"(seed program: {rep['champion_is_seed']})")
    print(f"verdict: {rep['verdict']}   -> {path}")
    return 0 if rep["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
