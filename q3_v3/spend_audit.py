"""Model-aware spend audit for Q3. Reads logs only; never talks to the network.

    python spend_audit.py                    # every run under runs/
    python spend_audit.py --settled-usd 1.23 # compare with the OpenRouter dashboard

Why this exists next to the shipped `spend.py` (which is left unchanged):

  * `spend.py` prices every token_log line at ONE model's rate. A mock run
    writes token_log.jsonl too (tag "mock|genN"), so `spend.py` bills
    simulated tokens at Haiku rates, and a mixed-model ledger is mispriced.
  * Here each record is priced by the model in its own tag
    ("openrouter:<slug>|genN"); mock-tagged usage is simulated and $0; an
    unknown tag or a model with no rate is an error, never a guess.
  * Runs made through `safe_run.py` also have call_usage.jsonl, written
    durably after EVERY provider call. The shipped loop charges token_log
    only after all n calls of a generation return, so a call that succeeded
    before a later call in the same generation raised is billed by the
    provider but missing from token_log. Those calls are counted here as
    "unlogged" and priced.

The rates are `spend.py`'s hard-coded table. They are a LOCAL ESTIMATE, not
proof of what OpenRouter charges: the provider-settled number comes from the
OpenRouter dashboard and is entered by hand with --settled-usd.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from spend import CREDIT, RATES  # noqa: E402  (read-only reuse of the shipped table)

DEFAULT_LIMIT = 9.00     # pre-registered safety limit on committed estimated spend


class SpendError(RuntimeError):
    """Unknown tag/model, or token_log and call_usage disagree."""


def rate(model: str) -> tuple[float, float]:
    if model not in RATES:
        raise SpendError(f"no rate for model {model!r}; add a verified rate "
                         f"before running it (refusing to guess)")
    return RATES[model]


def classify(tag: str) -> tuple[str, str | None]:
    """'mock|gen3' -> ('mock', None); 'openrouter:slug|gen0' -> ('real', slug)."""
    client = tag.split("|", 1)[0]
    if client == "mock":
        return "mock", None
    if client.startswith("openrouter:") and len(client) > len("openrouter:"):
        return "real", client[len("openrouter:"):]
    raise SpendError(f"unrecognised token_log tag {tag!r}")


def cost(model: str, tin: int, tout: int) -> float:
    rin, rout = rate(model)
    return tin / 1e6 * rin + tout / 1e6 * rout


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def run_ledger(run_dir: Path) -> dict:
    """Price one run. Raises SpendError on anything it cannot price exactly."""
    run_dir = Path(run_dir)
    tok = _jsonl(run_dir / "token_log.jsonl")
    usage = _jsonl(run_dir / "call_usage.jsonl")
    has_usage = (run_dir / "call_usage.jsonl").exists()

    r = {"run": run_dir.name, "token_log_calls": len(tok), "has_call_usage": has_usage,
         "mock_tokens": 0, "real_in": 0, "real_out": 0, "est_usd_token_log": 0.0,
         "unlogged_calls": 0, "unlogged_in": 0, "unlogged_out": 0,
         "est_usd_unlogged": 0.0, "error_calls": 0, "models": []}
    models = set()
    for rec in tok:
        kind, model = classify(rec["tag"])
        if kind == "mock":
            r["mock_tokens"] += rec["input_tokens"] + rec["output_tokens"]
            continue
        models.add(model)
        r["real_in"] += rec["input_tokens"]
        r["real_out"] += rec["output_tokens"]
        r["est_usd_token_log"] += cost(model, rec["input_tokens"], rec["output_tokens"])

    if has_usage:
        ok = [u for u in usage if u["status"] == "ok"]
        r["error_calls"] = sum(1 for u in usage if u["status"] != "ok")
        if len(ok) < len(tok):
            raise SpendError(f"{run_dir.name}: call_usage has {len(ok)} successful "
                             f"calls but token_log has {len(tok)}")
        for i, (u, t) in enumerate(zip(ok, tok)):
            if (u["input_tokens"], u["output_tokens"]) != (t["input_tokens"], t["output_tokens"]):
                raise SpendError(f"{run_dir.name}: call {i + 1} differs between "
                                 f"call_usage and token_log")
        for u in ok[len(tok):]:                 # billed, never charged to token_log
            r["unlogged_calls"] += 1
            if u["model"] == "mock":
                continue
            models.add(u["model"])
            r["unlogged_in"] += u["input_tokens"]
            r["unlogged_out"] += u["output_tokens"]
            r["est_usd_unlogged"] += cost(u["model"], u["input_tokens"], u["output_tokens"])
    r["models"] = sorted(models)
    r["est_usd"] = r["est_usd_token_log"] + r["est_usd_unlogged"]
    return r


def ledger(runs_dir: Path) -> tuple[list[dict], float]:
    runs_dir = Path(runs_dir)
    rows = []
    if runs_dir.exists():
        for d in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
            if (d / "token_log.jsonl").exists() or (d / "call_usage.jsonl").exists():
                rows.append(run_ledger(d))
    return rows, sum(r["est_usd"] for r in rows)


def projected_ok(runs_dir: Path, next_run_upper_usd: float,
                 limit: float = DEFAULT_LIMIT) -> tuple[bool, float]:
    """Global guard for the next run: estimated spend so far + an upper bound
    for the next run must stay within `limit`. Returns (ok, spent_so_far)."""
    _, spent = ledger(runs_dir)
    return spent + next_run_upper_usd <= limit, spent


def run_upper_bound(model: str, generations: int, candidates: int,
                    max_in_per_call: int = 8000, max_out_per_call: int = 2048) -> float:
    """Worst-case-ish cost of one run. Input: prompt header (~700 tokens) plus
    up to three programs of at most MAX_TOKENS each, rounded up to 8000.
    Output: llm_client.MAX_TOKENS. (Whether reasoning tokens can exceed
    MAX_TOKENS on OpenRouter is unverified; check in a smoke run.)"""
    return generations * candidates * cost(model, max_in_per_call, max_out_per_call)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", default=str(HERE / "runs"))
    ap.add_argument("--settled-usd", type=float, default=None,
                    help="provider-settled spend read off the OpenRouter dashboard")
    args = ap.parse_args()
    try:
        rows, total = ledger(Path(args.runs))
    except SpendError as exc:
        print(f"SPEND AUDIT FAILED: {exc}")
        return 1
    print(f"{'run':<28} {'models':<28} {'calls':>5} {'mock tok':>9} "
          f"{'real in':>9} {'real out':>8} {'unlogged':>8} {'est $':>7}")
    for r in rows:
        print(f"{r['run']:<28} {','.join(r['models']) or '-':<28} "
              f"{r['token_log_calls']:>5} {r['mock_tokens']:>9,} {r['real_in']:>9,} "
              f"{r['real_out']:>8,} {r['unlogged_calls']:>8} {r['est_usd']:>7.4f}")
    print(f"\nlocal estimated real spend: ${total:.4f} of ${CREDIT:.2f} "
          f"(spend.py rate table; mock usage counted at $0)")
    print(f"pre-registered safety limit on committed estimated spend: ${DEFAULT_LIMIT:.2f}")
    if args.settled_usd is None:
        print("provider-settled spend: not recorded (read it from the OpenRouter "
              "dashboard and pass --settled-usd)")
    else:
        print(f"provider-settled spend: ${args.settled_usd:.4f} "
              f"(settled - estimate = {args.settled_usd - total:+.4f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
