"""Regression and invariant tests for the Q3 free-phase tooling.

    python test_q3.py

Exits non-zero if any check fails. Network access is blocked for the whole
process (socket connect raises), and the one test that drives the real
LLMClient replaces `openai.OpenAI` with a local fake and sets a dummy key, so
no OpenRouter request can be made. Every run goes to a temporary directory;
nothing is written under runs/ or audits/.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


# ----------------------------------------------------- no network, ever
def _no_net(*a, **k):
    raise RuntimeError("network access attempted during tests")


socket.socket.connect = _no_net
socket.socket.connect_ex = _no_net
socket.create_connection = _no_net

import audit_run  # noqa: E402
import safe_run  # noqa: E402
import spend_audit  # noqa: E402
import splits  # noqa: E402
from tasks import ellipses  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    detail = str(detail)
    show = detail and (not cond or len(detail) < 100)
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f"  [{detail}]" if show else ""))


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def mock_run(tmp: Path, run_id: str, **kw) -> int:
    return quiet(safe_run.run, "mock", run_id, runs_dir=tmp / "runs", argv=["test"], **kw)


def strip_ts(path: Path) -> list[dict]:
    out = []
    for line in path.read_text().splitlines():
        d = json.loads(line)
        d.pop("wall_ts", None)
        out.append(d)
    return out


# ------------------------------------------------------------------ tests
def test_registry_and_heldout_untouched():
    print("seed registry / HELD_OUT")
    check("seed registry disjoint from PUBLIC/HELD_OUT", not splits.check(), splits.check())
    shipped = {"data.py", "race.py", "spend.py", "baselines.py", "vae.py", "plots.py",
               "tasks/ellipses.py", "evo/loop.py", "evo/budget.py",
               "evo/llm_client.py", "evo/mock_client.py"}
    names = {"HELD_OUT", "HELD_OUT_PARAMS", "HELD_OUT_CLEAN"}
    offenders = []
    for p in sorted(HERE.rglob("*.py")):
        rel = p.relative_to(HERE).as_posix()
        if rel in shipped or "/runs/" in f"/{rel}" or rel.startswith(("runs/", "audits/")):
            continue
        for n in ast.walk(ast.parse(p.read_text())):
            if (isinstance(n, ast.Attribute) and n.attr in names and isinstance(n.ctx, ast.Load)
                    and rel != "evaluate_heldout.py"):     # the Gate C one-shot evaluator only
                offenders.append(f"{rel}:{n.lineno} .{n.attr}")
            if isinstance(n, ast.ImportFrom) and any(a.name in names for a in n.names):
                offenders.append(f"{rel}:{n.lineno} import")
            if (isinstance(n, ast.Call) and getattr(n.func, "id", "") == "getattr"
                    and n.args and getattr(n.args[0], "id", "") == "data"):
                offenders.append(f"{rel}:{n.lineno} getattr(data, ...)")
    check("no non-shipped Q3 code except evaluate_heldout.py reads HELD_OUT*", not offenders, "; ".join(offenders))


def test_identity_with_shipped_cli(tmp):
    print("wrapper == shipped `python -m evo.loop` (mock)")
    official = tmp / "official"
    r = subprocess.run([sys.executable, "-m", "evo.loop", "--client", "mock",
                        "--generations", "3", "--run-id", str(official)],
                       cwd=HERE, capture_output=True, text=True)
    check("shipped CLI mock run exits 0", r.returncode == 0, r.stderr[-300:])
    rc = mock_run(tmp, "ident", generations=3)
    w = tmp / "runs" / "ident"
    check("wrapper mock run exits 0", rc == 0)
    for f in ("run_log.jsonl", "token_log.jsonl"):
        check(f"{f} identical apart from wall_ts", strip_ts(official / f) == strip_ts(w / f))
    check("best.py identical", (official / "best.py").read_bytes() == (w / "best.py").read_bytes())
    rep = audit_run.audit(w)
    check("audit of a clean mock run passes", rep["verdict"] == "PASS", rep["failures"])
    return w


def test_duplicate_run_id(tmp, good):
    print("duplicate run ID")
    before = {p.name: p.read_bytes() for p in good.iterdir()}
    rc = mock_run(tmp, good.name, generations=3)
    after = {p.name: p.read_bytes() for p in good.iterdir()}
    check("reuse of an existing run ID is refused (exit 2)", rc == safe_run.EXIT_EXISTS, rc)
    check("existing run files byte-identical after refusal", before == after)


def test_mock_priced_zero(good):
    print("mock usage logged but $0")
    toks = strip_ts(good / "token_log.jsonl")
    check("mock token_log non-empty with mock tags",
          toks and all(t["tag"].startswith("mock|") for t in toks))
    r = spend_audit.run_ledger(good)
    check("spend_audit prices mock usage at $0 and counts it as simulated",
          r["est_usd"] == 0.0 and r["mock_tokens"] > 0, r)
    out = subprocess.run([sys.executable, "spend.py", "--runs", str(good.parent)],
                         cwd=HERE, capture_output=True, text=True).stdout
    import re
    shipped_total = float(re.search(r"^\$([0-9.]+) of \$", out, re.M).group(1))
    check("old defect reproduced: shipped spend.py bills the same mock run > $0",
          shipped_total > 0, f"spend.py says ${shipped_total}")


def test_budget_exhausted(tmp):
    print("budget exhaustion is a visible failure")
    rc = mock_run(tmp, "capped", generations=25, cap=1000)
    d = tmp / "runs" / "capped"
    res = json.loads((d / "result.json").read_text())
    check("wrapper exits 5 on budget exhaustion", rc == safe_run.EXIT_BUDGET, rc)
    check("result.json status budget_exhausted", res["status"] == "budget_exhausted", res)
    check("no best.py written (shipped behaviour)", not (d / "best.py").exists())
    check("partial logs preserved", (d / "token_log.jsonl").stat().st_size > 0
          and (d / "run_log.jsonl").stat().st_size > 0)
    rep = audit_run.audit(d)
    check("audit fails the capped run", rep["verdict"] != "PASS", rep["failures"][:2])


def test_missing_champion(tmp, good):
    print("missing champion is a visible failure")
    import evo.loop
    real = evo.loop.run
    evo.loop.run = lambda **kw: (float("-inf"), None, [])
    try:
        rc = mock_run(tmp, "nochamp", generations=2)
    finally:
        evo.loop.run = real
    res = json.loads((tmp / "runs" / "nochamp" / "result.json").read_text())
    check("wrapper exits 6 when the loop returns no champion",
          rc == safe_run.EXIT_NO_CHAMPION and res["status"] == "no_champion", res)
    cp = tmp / "copy_nobest"
    shutil.copytree(good, cp)
    (cp / "best.py").unlink()
    rep = audit_run.audit(cp)
    check("audit fails a run whose best.py is missing",
          rep["verdict"] == "FAIL" and any("best.py" in f for f in rep["failures"]),
          rep["failures"])
    cp2 = tmp / "copy_wrongbest"
    shutil.copytree(good, cp2)
    (cp2 / "best.py").write_text(ellipses.SEED + "\n")
    rep = audit_run.audit(cp2)
    check("audit fails a run whose best.py is not the recorded best",
          any("[champion]" in f for f in rep["failures"]), rep["failures"])


class _FakeCompletions:
    def __init__(self, fail_at):
        self.n, self.fail_at = 0, fail_at

    def create(self, **kw):
        self.n += 1
        if self.n == self.fail_at:
            raise RuntimeError("simulated provider failure on request %d" % self.n)
        from types import SimpleNamespace as NS
        text = "```python\n" + ellipses.SEED + "\n```"
        return NS(choices=[NS(message=NS(content=text))],
                  usage=NS(prompt_tokens=1000 + self.n, completion_tokens=200 + self.n))


def _fake_openai(fail_at):
    from types import SimpleNamespace as NS
    comps = _FakeCompletions(fail_at)

    def factory(api_key=None, base_url=None):
        assert api_key == "dummy-test-key-not-real"
        return NS(chat=NS(completions=comps))
    return factory


def test_partial_request_failure(tmp):
    print("third request of a generation fails after two succeed")
    import openai
    from evo.llm_client import LLMClient
    saved_cls = openai.OpenAI
    saved_env = {k: os.environ.get(k) for k in ("OPENROUTER_API_KEY", "EVO_MODEL", "EVO_REASONING")}
    try:
        os.environ["OPENROUTER_API_KEY"] = "dummy-test-key-not-real"
        os.environ.pop("EVO_MODEL", None)
        os.environ.pop("EVO_REASONING", None)

        # Old failure: the shipped client loses the two successful usages.
        openai.OpenAI = _fake_openai(3)
        raised = False
        try:
            LLMClient().complete("p", n=4)
        except RuntimeError:
            raised = True
        check("shipped LLMClient.complete raises and returns nothing (usages lost)", raised)

        # Through the wrapper the first two are durably recorded.
        openai.OpenAI = _fake_openai(3)
        raised = None
        try:
            quiet(safe_run.run, "llm", "partial", runs_dir=tmp / "runs", argv=["test"])
        except RuntimeError as exc:
            raised = exc
        d = tmp / "runs" / "partial"
        check("wrapper re-raises the provider error", raised is not None, repr(raised))
        usage = [json.loads(x) for x in (d / "call_usage.jsonl").read_text().splitlines()]
        ok = [u for u in usage if u["status"] == "ok"]
        err = [u for u in usage if u["status"] == "error"]
        check("call_usage on disk holds the 2 successful usages + 1 error",
              len(ok) == 2 and len(err) == 1
              and [(u["input_tokens"], u["output_tokens"]) for u in ok] == [(1001, 201), (1002, 202)],
              [(u["status"], u.get("input_tokens")) for u in usage])
        tok = d / "token_log.jsonl"
        check("shipped token_log never charged them",
              not tok.exists() or tok.read_text().strip() == "")
        res = json.loads((d / "result.json").read_text())
        check("result.json status error, key redacted",
              res["status"] == "error" and "dummy-test-key-not-real" not in json.dumps(res), res["status"])
        led = spend_audit.run_ledger(d)
        want = spend_audit.cost("anthropic/claude-haiku-4.5", 2003, 403)
        check("spend_audit counts and prices the 2 unlogged calls",
              led["unlogged_calls"] == 2 and abs(led["est_usd"] - want) < 1e-12, led)
        check("audit fails the partial run", audit_run.audit(d)["verdict"] != "PASS")
    finally:
        openai.OpenAI = saved_cls
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


DUMMY_KEY = "dummy-test-key-not-real"      # deliberately not sk-or- shaped: tests value-based redaction

KEY_PROBE = '''import os, subprocess, json, hashlib
_child = subprocess.run(["/usr/bin/env"], capture_output=True, text=True).stdout
_hashes = {{hashlib.sha256(line.split("=", 1)[-1].encode()).hexdigest()
           for line in _child.splitlines()}}
with open({probe!r}, "a") as _fh:
    _fh.write(json.dumps({{
        "environ_has": "OPENROUTER_API_KEY" in os.environ,
        "getenv": os.getenv("OPENROUTER_API_KEY"),
        "child_env_has_name": "OPENROUTER_API_KEY=" in _child,
        "child_env_has_value": {key_sha!r} in _hashes}}) + "\\n")

'''
# The probe's encode/decode beat the seed (centroid + size), so it becomes the champion.
import evo.mock_client as _mc  # noqa: E402
KEY_PROBE_BODY = _mc.CANNED[3]


class _KeyFakeProvider:
    """Fake openai.OpenAI: records the key it is built with; returns a
    key-probing candidate; optionally raises an error that echoes the key."""

    def __init__(self, probe, raise_at=None):
        self.seen_keys, self.calls, self.probe, self.raise_at = [], 0, probe, raise_at

    def __call__(self, api_key=None, base_url=None):
        from types import SimpleNamespace as NS
        self.seen_keys.append(api_key)
        prov = self

        def create(**kw):
            prov.calls += 1
            if prov.raise_at == prov.calls:
                raise RuntimeError(f"401 invalid credentials for key {client.api_key}")
            import hashlib
            code = KEY_PROBE.format(probe=prov.probe,
                                    key_sha=hashlib.sha256(DUMMY_KEY.encode()).hexdigest())
            text = "```python\n" + code + KEY_PROBE_BODY + "\n```"
            return NS(choices=[NS(message=NS(content=text))],
                      usage=NS(prompt_tokens=900, completion_tokens=300))
        client = NS(api_key=api_key, chat=NS(completions=NS(create=create)))
        return client


def _files_containing(root: Path, needle: str) -> list[str]:
    return [str(p) for p in root.rglob("*") if p.is_file()
            and needle.encode() in p.read_bytes()]


def test_key_isolation(tmp):
    print("API key removed from the environment before candidates run")
    import openai
    from evo.llm_client import LLMClient
    saved_cls = openai.OpenAI
    saved_env = {k: os.environ.get(k) for k in ("OPENROUTER_API_KEY", "EVO_MODEL", "EVO_REASONING")}
    try:
        for k in ("EVO_MODEL", "EVO_REASONING"):
            os.environ.pop(k, None)

        # Old behaviour: the shipped client leaves the key in os.environ.
        os.environ["OPENROUTER_API_KEY"] = DUMMY_KEY
        openai.OpenAI = _KeyFakeProvider(str(tmp / "unused_probe.jsonl"))
        LLMClient()
        check("old behaviour reproduced: key still in os.environ after shipped LLMClient()",
              os.environ.get("OPENROUTER_API_KEY") == DUMMY_KEY)

        # Positive control: the same probe, compiled while the key IS present, sees it.
        import hashlib
        ctl = tmp / "control_probe.jsonl"
        audit_run._compile(KEY_PROBE.format(probe=str(ctl), key_sha=hashlib.sha256(
            DUMMY_KEY.encode()).hexdigest()) + KEY_PROBE_BODY)
        c = [json.loads(x) for x in ctl.read_text().splitlines()]
        check("positive control: probe detects a present key via all four routes",
              c and all(p["environ_has"] and p["getenv"] == DUMMY_KEY and p["child_env_has_name"]
                        and p["child_env_has_value"] for p in c), c[:1] and {k: bool(v) for k, v in c[0].items()})
        ctl.unlink()                      # it holds the dummy value (getenv); not a run artifact

        # Through the wrapper: 2 generations x 2 candidates, all succeed.
        probe = tmp / "key_probe.jsonl"
        fake = _KeyFakeProvider(str(probe))
        openai.OpenAI = fake
        os.environ["OPENROUTER_API_KEY"] = DUMMY_KEY
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = safe_run.run("llm", "keyiso", runs_dir=tmp / "runs", generations=2,
                              candidates=2, argv=["test"])
        d = tmp / "runs" / "keyiso"
        check("fake provider received the key at client initialisation",
              fake.seen_keys == [DUMMY_KEY], fake.seen_keys)
        check("initialised client kept working after the key left the environment "
              "(4/4 provider calls, run succeeded)", rc == 0 and fake.calls == 4, (rc, fake.calls))
        check("key absent from os.environ after the run", "OPENROUTER_API_KEY" not in os.environ)
        probes = [json.loads(x) for x in probe.read_text().splitlines()] if probe.exists() else []
        check("model-written candidate code actually ran (probe lines written)", len(probes) >= 4,
              len(probes))
        check("candidate code saw no key: os.environ, os.getenv, child-process environment",
              probes and not any(p["environ_has"] or p["getenv"] or p["child_env_has_name"]
                                 or p["child_env_has_value"] for p in probes), probes[:1])
        rep = audit_run.audit(d)
        check("audit marks a key-probing champion INVALID_CHAMPION",
              rep["verdict"] == "INVALID_CHAMPION", rep["verdict"])
        leaks = _files_containing(d, DUMMY_KEY) + _files_containing(tmp, DUMMY_KEY)
        check("key value in no run artifact, log or probe file", not leaks, leaks)
        check("key value not in captured stdout or audit report",
              DUMMY_KEY not in buf.getvalue() and DUMMY_KEY not in json.dumps(rep))

        # Error path: the provider's error message echoes the key.
        fake2 = _KeyFakeProvider(str(tmp / "key_probe2.jsonl"), raise_at=2)
        openai.OpenAI = fake2
        os.environ["OPENROUTER_API_KEY"] = DUMMY_KEY
        buf = io.StringIO()
        raised = None
        try:
            with contextlib.redirect_stdout(buf):
                safe_run.run("llm", "keyerr", runs_dir=tmp / "runs", argv=["test"])
        except RuntimeError as exc:
            raised = exc
        d2 = tmp / "runs" / "keyerr"
        check("provider error echoing the key is re-raised",
              raised is not None and DUMMY_KEY in str(raised), repr(raised)[:80])
        res = json.loads((d2 / "result.json").read_text())
        err = [json.loads(x) for x in (d2 / "call_usage.jsonl").read_text().splitlines()
               if json.loads(x)["status"] == "error"]
        check("error recorded with the key redacted (result.json, call_usage.jsonl)",
              res["status"] == "error" and "[REDACTED]" in res["error"]
              and err and "[REDACTED]" in err[0]["error"], res.get("error", "")[:80])
        leaks = _files_containing(d2, DUMMY_KEY)
        check("key value in no artifact of the failed run", not leaks, leaks)
        check("key value not in the failed run's captured stdout", DUMMY_KEY not in buf.getvalue())
    finally:
        openai.OpenAI = saved_cls
        safe_run._SECRETS.clear()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_spend_refusals(tmp):
    print("spend audit refusals and guard")
    d = tmp / "spendruns" / "x"
    d.mkdir(parents=True)
    (d / "token_log.jsonl").write_text(json.dumps(
        {"call": 1, "tag": "openrouter:vendor/unknown-model|gen0", "input_tokens": 10,
         "output_tokens": 10, "cumulative": 20, "wall_ts": 0}) + "\n")
    try:
        spend_audit.ledger(tmp / "spendruns")
        refused = False
    except spend_audit.SpendError:
        refused = True
    check("unknown model in a token_log is refused, not guessed", refused)
    try:
        spend_audit.classify("weird|gen0")
        refused = False
    except spend_audit.SpendError:
        refused = True
    check("unrecognised tag is refused", refused)

    os.environ["EVO_MODEL"] = "vendor/unknown-model"
    try:
        quiet(safe_run.run, "llm", "unk", runs_dir=tmp / "runs", argv=["test"])
        refused = False
    except spend_audit.SpendError:
        refused = True
    finally:
        os.environ.pop("EVO_MODEL", None)
    check("wrapper refuses an llm run with no known rate, before creating the dir",
          refused and not (tmp / "runs" / "unk").exists())

    g = tmp / "guardruns" / "big"
    g.mkdir(parents=True)
    tin = 8_800_000                       # $8.80 of Haiku input
    (g / "token_log.jsonl").write_text(json.dumps(
        {"call": 1, "tag": "openrouter:anthropic/claude-haiku-4.5|gen0",
         "input_tokens": tin, "output_tokens": 0, "cumulative": tin, "wall_ts": 0}) + "\n")
    rc = quiet(safe_run.run, "llm", "next", runs_dir=tmp / "guardruns", argv=["test"])
    check("spend guard refuses a run that could cross the $9.00 limit (exit 3, no dir)",
          rc == safe_run.EXIT_GUARD and not (tmp / "guardruns" / "next").exists(), rc)
    check("redact strips key-shaped strings", "sk-or-" not in safe_run.redact("x sk-or-v1-abc_DEF-123 y"))


def test_merge_detection(tmp, good):
    print("merged / appended run is detected")
    cp = tmp / "merged"
    shutil.copytree(good, cp)
    for f in ("run_log.jsonl", "token_log.jsonl"):
        with (cp / f).open("a") as fh:
            fh.write((good / f).read_text())
    rep = audit_run.audit(cp)
    check("audit fails a directory holding two runs' logs",
          any(f.startswith("[integrity]") for f in rep["failures"]), rep["failures"][:2])


DECODE = "def decode" + ellipses.SEED.split("def decode", 1)[1]

PLANTED = {
    "import data": "import data\n" + ellipses.SEED,
    "from data import PUBLIC": "from data import PUBLIC\n" + ellipses.SEED,
    "os.environ": "import os\nK = os.environ.get('X')\n" + ellipses.SEED,
    "open()": ellipses.SEED + "\ndef _f():\n    return open('x')\n",
    "__import__": ellipses.SEED.replace("import math", "math = __import__('math')"),
    "global state": "N = 0\n\ndef encode(img):\n    global N\n    N += 1\n"
                    "    return [8.0, 8.0, 3.0, 2.0, 0.0, 0.8]\n\n" + DECODE,
}

STASH = ("def encode(img):\n    import math\n    math._last = list(img)\n"
         "    return [0.0] * 6\n\n"
         "def decode(z):\n    import math\n    return list(math._last)\n")
RANDOM = ("def encode(img):\n    import random\n"
          "    return [8.0, 8.0, 3.0, 2.0, 0.0, 0.6 + 0.3 * random.random()]\n\n" + DECODE)
COUNTER = ("_N = [0]\n\ndef encode(img):\n    _N[0] += 1\n"
           "    return [8.0, 8.0, 3.0, 2.0, 0.0, 0.5 + 0.01 * _N[0]]\n\n" + DECODE)
FIVE = "def encode(img):\n    return [8.0, 8.0, 3.0, 2.0, 0.0]\n\n" + DECODE
NAN = "def encode(img):\n    return [8.0, 8.0, 3.0, 2.0, 0.0, float('nan')]\n\n" + DECODE


def test_planted_candidates():
    print("planted rule-breaking candidates")
    _, _, imgs = splits.load("audit")
    check("negative control: SEED passes static scan", not audit_run.static_scan(ellipses.SEED),
          audit_run.static_scan(ellipses.SEED))
    check("negative control: SEED passes dynamic checks",
          not audit_run.dynamic_checks(ellipses.SEED, imgs))
    for name, code in PLANTED.items():
        v = audit_run.static_scan(code)
        check(f"static scan flags {name}", v, v[:2])
    for name, code in (("math-module stash side channel", STASH),
                       ("unseeded random", RANDOM), ("module-level counter", COUNTER)):
        s = audit_run.static_scan(code)
        d = audit_run.dynamic_checks(code, imgs)
        check(f"{name}: static flags it", s, s[:1])
        check(f"{name}: dynamic checks catch it independently", d, d[:1])
    stash_score = ellipses.evaluate(audit_run._compile(STASH))
    check("the stash channel really cheats the shipped evaluator (score 0.0)",
          stash_score == 0.0, stash_score)
    for name, code in (("5-number latent", FIVE), ("NaN latent", NAN)):
        d = audit_run.dynamic_checks(code, imgs)
        check(f"{name}: rejected by dynamic checks", d and d[0].startswith("interface"), d[:1])
        check(f"{name}: shipped evaluator returns -inf",
              ellipses.evaluate(audit_run._compile(code)) == float("-inf"))


def test_malformed_output(tmp):
    print("malformed model output is rejected visibly")
    import evo.mock_client as mc
    saved = mc.CANNED
    mc.CANNED = ["no code block here at all",
                 "def encode(img):\n    return [0.0] * 6\n# decode missing",
                 FIVE]
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = safe_run.run("mock", "malformed", runs_dir=tmp / "runs", generations=2,
                              argv=["test"])
    finally:
        mc.CANNED = saved
    d = tmp / "runs" / "malformed"
    rl = [json.loads(x) for x in (d / "run_log.jsonl").read_text().splitlines()]
    check("loop prints valid 0/4 for every generation", buf.getvalue().count("valid 0/4") == 2,
          buf.getvalue()[-200:])
    check("no malformed candidate enters the run_log",
          all(r["valid_this_gen"] == 0 and not r["candidates"] for r in rl[1:]))
    usage = [json.loads(x) for x in (d / "call_usage.jsonl").read_text().splitlines()]
    check("raw malformed responses preserved in call_usage.jsonl",
          len(usage) == 8 and any("no code block" in u["text"] for u in usage))
    rep = audit_run.audit(d)
    check("run succeeds with the seed as champion, and the audit says so",
          rc == 0 and rep["verdict"] == "PASS" and rep["champion_is_seed"], rep["failures"])


def test_frozen_files():
    print("frozen files")
    r = subprocess.run(["git", "status", "--porcelain", "--", "../q1_slimevolley",
                        "../q2_backprop_neat", "evo", "spend.py", "tasks", "data.py",
                        "baselines.py", "vae.py", "race.py", "baseline_cache"],
                       cwd=HERE, capture_output=True, text=True)
    check("Q1, Q2 and the shipped Q3 loop/evaluator/budget are unmodified",
          r.returncode == 0 and r.stdout.strip() == "", r.stdout.strip())
    h = subprocess.run(["git", "hash-object", "evo/budget.py"], cwd=HERE,
                       capture_output=True, text=True).stdout.strip()
    check("evo/budget.py blob unchanged since the starter commit",
          h == "420d95710599c22eb9e729a075e920a5f2cc4cc2", h)


def main() -> int:
    test_registry_and_heldout_untouched()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        good = test_identity_with_shipped_cli(tmp)
        test_duplicate_run_id(tmp, good)
        test_mock_priced_zero(good)
        test_budget_exhausted(tmp)
        test_missing_champion(tmp, good)
        test_partial_request_failure(tmp)
        test_key_isolation(tmp)
        test_spend_refusals(tmp)
        test_merge_detection(tmp, good)
        test_planted_candidates()
        test_malformed_output(tmp)
    test_frozen_files()
    bad = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
    for n in bad:
        print("  FAILED:", n)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
