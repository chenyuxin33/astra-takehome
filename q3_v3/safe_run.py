"""Safe wrapper around the shipped optimizer loop.

    python safe_run.py --client mock --run-id mock_preflight_01
    EVO_MODEL=... python safe_run.py --client llm --run-id A_haiku_default_r1

It runs the shipped `evo.loop.main()` itself, unchanged: same prompt,
evaluator, population, candidate selection, token accounting and cap. What
it adds:

  * refuses a run ID whose directory already exists (no appending/merging);
  * for --client llm, refuses to start if estimated spend so far plus an
    upper bound for this run would cross the safety limit (spend_audit.py);
  * writes manifest.json before the run (command, commit, dirty state,
    model, reasoning, generations, candidates, cap, hashes of the shipped
    loop files) and result.json after it (status, exit code, times);
  * records every provider call durably in call_usage.jsonl the moment it
    returns (or raises) - including calls the loop never charges because a
    later call in the same generation failed - with the raw response text;
  * removes OPENROUTER_API_KEY from os.environ (and the C environment that
    child processes inherit) right after the shipped LLMClient has built its
    OpenAI client, before any model-written candidate is compiled or run;
    the value is kept only to redact it from anything written. Not removed:
    the copy inside the OpenAI client object, and (macOS) the process's
    original environment block, which `ps -E` still shows after unsetenv;
  * tees the loop's stdout to stdout.log;
  * never reports success unless best.py exists: a budget-exhausted run
    (the shipped main() prints "[budget]" and returns 0 without best.py) or
    a run without a champion exits non-zero, and an exception is recorded
    and re-raised.

How the recording works: main() imports LLMClient / MockClient from their
modules at call time, so for the duration of the run those module
attributes point at subclasses that only add logging. RecordingLLMClient
overrides `_one` (one provider request); the shipped `LLMClient.complete`
is untouched and still calls `_one` n times. test_q3.py checks that a mock
run through this wrapper writes byte-identical run/token logs (apart from
wall-clock stamps) to `python -m evo.loop`.

Exit codes: 0 success, 2 run ID exists, 3 spend guard refused,
5 budget exhausted, 6 no champion; an exception propagates (exit 1).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import spend_audit  # noqa: E402

EXIT_OK, EXIT_EXISTS, EXIT_GUARD, EXIT_BUDGET, EXIT_NO_CHAMPION = 0, 2, 3, 5, 6

SHIPPED = ["evo/loop.py", "evo/budget.py", "evo/llm_client.py",
           "evo/mock_client.py", "tasks/ellipses.py", "data.py"]

_KEYLIKE = re.compile(r"sk-or-[A-Za-z0-9_\-]+")
KEY_VAR = "OPENROUTER_API_KEY"
_SECRETS: list[str] = []      # key values removed from os.environ, kept only for redaction


def redact(text: str) -> str:
    """Strip anything key-shaped, and the configured key's value (still in
    the environment, or already removed from it), from text we are about to
    write (error messages, tracebacks)."""
    text = _KEYLIKE.sub("[REDACTED]", text)
    for key in [*_SECRETS, os.environ.get(KEY_VAR)]:
        if key:
            text = text.replace(key, "[REDACTED]")
    return text


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args) -> str:
    return subprocess.run(["git", *args], cwd=HERE, capture_output=True,
                          text=True, check=True).stdout


class UsageRecorder:
    """Appends one JSON line per provider call and fsyncs it."""

    def __init__(self, path: Path):
        self.path = path
        self.seq = 0

    def write(self, rec: dict) -> None:
        self.seq += 1
        rec = {"seq": self.seq, "wall_ts": time.time(), **rec}
        with self.path.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            os.fsync(fh.fileno())


def _response_record(r, model, reasoning, client_name, prompt) -> dict:
    return {"status": "ok", "client": client_name, "model": model,
            "reasoning": reasoning, "input_tokens": int(r.input_tokens),
            "output_tokens": int(r.output_tokens),
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "prompt_chars": len(prompt), "text": r.text}


def recording_classes(recorder: UsageRecorder):
    from evo.llm_client import LLMClient
    from evo.mock_client import MockClient

    class RecordingLLMClient(LLMClient):
        def __init__(self, model=None):
            # The shipped client reads the key from the environment and hands
            # it to its OpenAI client. Once that is built, take the key out of
            # this process's environment (os.environ and, via unsetenv, the C
            # environment subprocesses inherit) before the loop compiles or
            # evaluates any model-written candidate. The OpenAI client keeps
            # its own copy, so later provider calls are unaffected.
            super().__init__(model)
            key = os.environ.pop(KEY_VAR, None)
            if key:
                _SECRETS.append(key)

        def _one(self, prompt):
            try:
                r = super()._one(prompt)
            except BaseException as exc:
                recorder.write({"status": "error", "client": self.name,
                                "model": self.model, "reasoning": self.reasoning,
                                "error": redact(repr(exc))[:2000]})
                raise
            recorder.write(_response_record(r, self.model, self.reasoning,
                                            self.name, prompt))
            return r

    class RecordingMockClient(MockClient):
        def complete(self, prompt, n=1, **kw):
            out = super().complete(prompt, n=n, **kw)
            for r in out:
                recorder.write(_response_record(r, "mock", None, self.name, prompt))
            return out

    return RecordingLLMClient, RecordingMockClient


class _Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, s):
        for st in self.streams:
            st.write(s)
        return len(s)

    def flush(self):
        for st in self.streams:
            st.flush()


def run(client: str, run_id: str, generations: int = 12, candidates: int = 4,
        cap: int = 500_000, runs_dir: Path | None = None,
        spend_limit: float = spend_audit.DEFAULT_LIMIT, argv: list[str] | None = None) -> int:
    runs_dir = Path(runs_dir) if runs_dir else HERE / "runs"
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", run_id):
        raise SystemExit(f"bad run id {run_id!r}")
    run_dir = runs_dir / run_id
    if run_dir.exists():
        print(f"REFUSED: run directory {run_dir} already exists; pick a new run ID "
              f"(existing runs are never appended to or overwritten)")
        return EXIT_EXISTS

    from evo.llm_client import DEFAULT_MODEL
    model = "mock" if client == "mock" else (os.environ.get("EVO_MODEL") or DEFAULT_MODEL)
    reasoning = None if client == "mock" else (os.environ.get("EVO_REASONING") or None)

    guard = None
    if client == "llm":
        upper = spend_audit.run_upper_bound(model, generations, candidates)  # raises on unknown model
        ok, spent = spend_audit.projected_ok(runs_dir, upper, spend_limit)
        guard = {"spent_before_est_usd": spent, "run_upper_bound_usd": upper,
                 "limit_usd": spend_limit}
        if not ok:
            print(f"REFUSED by spend guard: ${spent:.4f} spent + ${upper:.4f} upper "
                  f"bound > ${spend_limit:.2f}")
            return EXIT_GUARD

    run_dir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "run_id": run_id, "run_dir": str(run_dir), "client": client, "model": model,
        "reasoning": reasoning, "generations": generations, "candidates": candidates,
        "cap": cap, "command": [sys.executable, *(argv if argv is not None else sys.argv)],
        "cwd": os.getcwd(), "git_commit": git("rev-parse", "HEAD").strip(),
        "git_dirty": git("status", "--porcelain").splitlines(),
        "shipped_sha256": {f: sha256(HERE / f) for f in SHIPPED},
        "python": sys.version.split()[0], "platform": platform.platform(),
        "versions": _versions(), "spend_guard": guard, "started_utc": utc(),
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")

    recorder = UsageRecorder(run_dir / "call_usage.jsonl")
    RecLLM, RecMock = recording_classes(recorder)
    import evo.llm_client
    import evo.mock_client
    import evo.loop
    saved = (evo.llm_client.LLMClient, evo.mock_client.MockClient)
    loop_argv = ["evo.loop", "--client", client, "--generations", str(generations),
                 "--candidates", str(candidates), "--cap", str(cap),
                 # main() builds HERE/"runs"/<run-id>; an absolute path replaces it.
                 "--run-id", run_id if runs_dir == HERE / "runs" else str(run_dir.resolve())]
    t0 = time.time()
    result = {"run_id": run_id, "status": None, "exit_code": None}
    try:
        evo.llm_client.LLMClient, evo.mock_client.MockClient = RecLLM, RecMock
        with (run_dir / "stdout.log").open("w") as log_fh:
            out = _Tee(sys.stdout, log_fh)
            old_argv = sys.argv
            sys.argv = loop_argv
            try:
                with contextlib.redirect_stdout(out):
                    rc = evo.loop.main()
            finally:
                sys.argv = old_argv
    except BaseException as exc:
        result.update(status="error", exit_code=1, error=redact(repr(exc))[:2000],
                      traceback=redact(traceback.format_exc())[-8000:])
        _finish(run_dir, result, t0, recorder)
        raise
    finally:
        evo.llm_client.LLMClient, evo.mock_client.MockClient = saved

    stdout_text = (run_dir / "stdout.log").read_text()
    has_best = (run_dir / "best.py").exists() and (run_dir / "best.py").stat().st_size > 0
    if "[budget]" in stdout_text:
        result.update(status="budget_exhausted", exit_code=EXIT_BUDGET,
                      note="shipped main() caught BudgetExhausted and returned 0; "
                           "no best.py is written in that case")
    elif rc != 0:
        result.update(status="error", exit_code=rc or 1, note=f"loop main() returned {rc}")
    elif not has_best:
        result.update(status="no_champion", exit_code=EXIT_NO_CHAMPION,
                      note="loop finished but wrote no best.py")
    else:
        result.update(status="success", exit_code=EXIT_OK)
    _finish(run_dir, result, t0, recorder)
    if result["exit_code"] != 0:
        print(f"RUN FAILED: {run_id}: {result['status']} ({result.get('note', '')})")
    return result["exit_code"]


def _finish(run_dir: Path, result: dict, t0: float, recorder: UsageRecorder) -> None:
    result.update(ended_utc=utc(), duration_s=round(time.time() - t0, 3),
                  provider_calls_recorded=recorder.seq)
    (run_dir / "result.json").write_text(json.dumps(result, indent=1) + "\n")


def _versions() -> dict:
    v = {}
    for mod in ("numpy", "openai", "matplotlib"):
        try:
            v[mod] = __import__(mod).__version__
        except Exception as exc:  # recorded, not fatal: versions are metadata
            v[mod] = f"unavailable: {exc!r}"
    return v


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--client", choices=("mock", "llm"), required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--generations", type=int, default=12)
    ap.add_argument("--candidates", type=int, default=4)
    ap.add_argument("--cap", type=int, default=500_000)
    ap.add_argument("--runs-dir", default=None)
    ap.add_argument("--spend-limit", type=float, default=spend_audit.DEFAULT_LIMIT)
    a = ap.parse_args()
    return run(a.client, a.run_id, a.generations, a.candidates, a.cap,
               Path(a.runs_dir) if a.runs_dir else None, a.spend_limit)


if __name__ == "__main__":
    raise SystemExit(main())
