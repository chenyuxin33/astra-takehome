"""Why were formal-run responses rejected? A read-only diagnostic.

    python rejected_candidates.py [--out diagnostics/rejected_candidates]

For every formal Gate A run (A_haiku_c4_r*, B_haiku_c8_r*), each raw provider
response in call_usage.jsonl is matched against the candidates the shipped
loop logged. A response whose extracted code is not among them was rejected
by the shipped loop; this script records why:

  no_code_block      extract_code found no ``` fence
  module_exception   exec of the extracted block raised (message recorded)
  missing_entry      encode/decode not defined or not callable
  runtime:<Error>    encode/decode raised on a PUBLIC image
  bad_latent         latent not 6 finite numbers
  bad_output         decode output not 256 finite numbers

For responses with more than one fenced block, the shipped `extract_code`
uses the FIRST block. The script also reports the later blocks, and scores
the first later block that compiles to (encode, decode) on PUBLIC - only if
the static scan is clean. These would-be scores are diagnostics about the
shipped loop's extraction rule; they are never candidates, never champions,
and nothing in the runs is modified. The shipped loop is not changed.

Model-written code is executed, so the script refuses to run while
OPENROUTER_API_KEY is set. HELD_OUT is not touched.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import audit_run  # noqa: E402
from analyze_ab import arm_of  # noqa: E402
from evo.loop import CODE_BLOCK, compile_candidate, extract_code  # noqa: E402
from tasks import ellipses  # noqa: E402


def classify(code: str) -> str:
    """Reproduce why the shipped loop/evaluator rejected this code."""
    try:
        exec(compile(code, "<candidate>", "exec"), {"__builtins__": __builtins__})
    except Exception as exc:
        return f"module_exception: {type(exc).__name__}: {str(exc)[:120]}"
    fns = compile_candidate(code, ellipses.ENTRY_POINT, isolated=ellipses.ISOLATED_NAMESPACES)
    if fns is None:
        return "missing_entry"
    enc, dec = fns
    for row in ellipses.PUBLIC:
        img = [float(a) for a in row]
        try:
            z = [float(a) for a in enc(list(img))]
            if len(z) != 6 or not all(math.isfinite(a) for a in z):
                return "bad_latent"
            q = [float(a) for a in dec(list(z))]
            if len(q) != 256 or not all(math.isfinite(a) for a in q):
                return "bad_output"
        except Exception as exc:
            return f"runtime:{type(exc).__name__}: {str(exc)[:120]}"
    return "evaluates (not rejected by the evaluator)"


def scan_run(d: Path) -> dict:
    use = [json.loads(x) for x in (d / "call_usage.jsonl").read_text().splitlines()]
    rl = [json.loads(x) for x in (d / "run_log.jsonl").read_text().splitlines()]
    logged = {c["code"] for r in rl for c in r["candidates"]}
    champion = rl[-1]["best"]
    man = json.loads((d / "manifest.json").read_text())
    out = {"run_id": d.name, "responses": len(use), "multi_block": 0, "rejected": []}
    for u in use:
        if u["status"] != "ok":
            continue
        blocks = CODE_BLOCK.findall(u["text"])
        out["multi_block"] += len(blocks) > 1
        code = extract_code(u["text"])
        if code is not None and code in logged:
            continue
        gen = (u["seq"] - 1) // man["candidates"]
        rec = {"seq": u["seq"], "generation": gen, "output_tokens": u["output_tokens"],
               "n_blocks": len(blocks)}
        if code is None:
            rec["reason"] = "no_code_block"
        else:
            v = audit_run.static_scan(code)
            rec["reason"] = f"static scan flagged; not executed: {v[:2]}" if v else classify(code)
            rec["first_block_chars"] = len(code)
        if len(blocks) > 1:
            for k, b in enumerate(blocks[1:], start=2):
                b = b.strip()
                v = audit_run.static_scan(b)
                fns = None if v else compile_candidate(b, ellipses.ENTRY_POINT,
                                                       isolated=ellipses.ISOLATED_NAMESPACES)
                if fns is None:
                    continue
                s = ellipses.evaluate(fns)
                rec["later_block"] = {"index": k, "chars": len(b), "would_be_public_score": s,
                                      "would_beat_run_champion": s > champion}
                break
        out["rejected"].append(rec)
    out["run_champion_public"] = champion
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs-dir", default=str(HERE / "runs"))
    ap.add_argument("--out", default=str(HERE / "diagnostics" / "rejected_candidates"))
    a = ap.parse_args()
    if "OPENROUTER_API_KEY" in os.environ:
        print("REFUSED: unset OPENROUTER_API_KEY first (this script executes model-written code)")
        return 1
    out = Path(a.out)
    if out.exists():
        print(f"REFUSED: {out} exists")
        return 1
    runs = sorted((d for d in Path(a.runs_dir).iterdir() if d.is_dir() and arm_of(d.name)[0]),
                  key=lambda d: (arm_of(d.name)[1], d.name))
    res = {"commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True,
                                    text=True).stdout.strip(),
           "runs": [scan_run(d) for d in runs]}
    tot = sum(r["responses"] for r in res["runs"])
    rej = [x for r in res["runs"] for x in r["rejected"]]
    mb = [x for x in rej if x["n_blocks"] > 1]
    res["totals"] = {"responses": tot, "rejected": len(rej),
                     "multi_block_responses": sum(r["multi_block"] for r in res["runs"]),
                     "rejected_multi_block": len(mb),
                     "rejected_multi_block_with_scorable_later_block":
                         sum("later_block" in x for x in mb),
                     "later_block_would_beat_run_champion":
                         sum(x.get("later_block", {}).get("would_beat_run_champion", False) for x in mb)}
    L = ["# Rejected formal-run responses (diagnostic; shipped loop unchanged)", "",
         f"commit `{res['commit']}`; generated by `rejected_candidates.py`.", "",
         "| run | responses | multi-block | rejected | reasons |", "|---|---|---|---|---|"]
    for r in res["runs"]:
        reasons = "; ".join(f"gen {x['generation']} seq {x['seq']}: {x['reason']}"
                            + (f" [later block would score {x['later_block']['would_be_public_score']:+.4f}]"
                               if "later_block" in x else "") for x in r["rejected"]) or "–"
        L.append(f"| {r['run_id']} | {r['responses']} | {r['multi_block']} | {len(r['rejected'])} | {reasons} |")
    t = res["totals"]
    L += ["", f"Totals: {t['rejected']} of {t['responses']} responses rejected; "
              f"{t['multi_block_responses']} multi-block responses, {t['rejected_multi_block']} of them "
              f"rejected because the first block was used; {t['rejected_multi_block_with_scorable_later_block']} "
              f"had a scorable later block; {t['later_block_would_beat_run_champion']} would have beaten "
              f"their run's champion.", "",
          "Would-be scores are diagnostics of the extraction rule only - never candidates or champions."]
    out.mkdir(parents=True)
    (out / "results.json").write_text(json.dumps(res, indent=1) + "\n")
    (out / "summary.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
