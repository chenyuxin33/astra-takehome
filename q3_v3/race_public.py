"""The Q3 race on PUBLIC: the shipped race.py, plus the entries it does not include.

    python race_public.py [--out diagnostics/race_public]

1. Runs the shipped `race.py` unchanged, with every formal Gate A champion,
   from inside the output directory (race.py writes its PNGs to the current
   directory). Its stdout is saved verbatim as race_py_stdout.txt.
2. Adds, using the same shipped evaluator: the frozen honest VAE, the seed
   program and the PUBLIC oracle (true clean render; noise floor, reference
   only).
3. Writes race_table.md with PUBLIC and fresh-validation (seed 300) scores
   side by side, the selected champion (GATE_C_PLAN.md) marked.

PUBLIC only; HELD_OUT is not touched. Refuses while OPENROUTER_API_KEY is set
(it executes model-written champions) and refuses to overwrite its output.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import baselines  # noqa: E402
import data  # noqa: E402
import splits  # noqa: E402
from evo.loop import compile_candidate  # noqa: E402
from tasks import ellipses  # noqa: E402
from vae import VAE  # noqa: E402

SELECTED = "A_haiku_c4_r3"
FORMAL = [f"A_haiku_c4_r{k}" for k in range(1, 6)] + [f"B_haiku_c8_r{k}" for k in range(1, 6)]
HONEST = HERE / "frozen" / "honest_vae_k6_seed100.npz"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "diagnostics" / "race_public"))
    out = Path(ap.parse_args().out)
    if "OPENROUTER_API_KEY" in os.environ:
        print("REFUSED: unset OPENROUTER_API_KEY first")
        return 1
    if out.exists():
        print(f"REFUSED: {out} exists")
        return 1
    out.mkdir(parents=True)
    champs = [str(HERE / "runs" / r / "best.py") for r in FORMAL]
    r = subprocess.run([sys.executable, str(HERE / "race.py"), *champs], cwd=out,
                       capture_output=True, text=True)
    (out / "race_py_stdout.txt").write_text(r.stdout + (f"\n[stderr]\n{r.stderr}" if r.stderr else ""))
    if r.returncode != 0:
        print(r.stdout[-2000:], r.stderr[-2000:])
        print("FAILED: race.py exited non-zero")
        return 1
    race = {m.group(1).strip(): float(m.group(2))
            for m in re.finditer(r"^\s{2}(.+?)\s+([+-]\d\.\d{4})\s*$", r.stdout, re.M)}

    # entries race.py does not include, same evaluator, full precision
    _, val_clean, val = splits.load("validation")
    honest = baselines.vae_fns(VAE.load(HONEST))
    seed = compile_candidate(ellipses.SEED, ellipses.ENTRY_POINT, isolated=True)
    extra = {"vae k=6 honest (seed-100 training set)": (ellipses.evaluate(honest),
                                                        ellipses.evaluate(honest, images=val)),
             "seed program": (ellipses.evaluate(seed), ellipses.evaluate(seed, images=val)),
             "oracle: true clean render (floor, reference)":
                 (float(-np.mean((data.PUBLIC_CLEAN - data.PUBLIC) ** 2)),
                  float(-np.mean((val_clean - val) ** 2)))}

    # full-precision PUBLIC and validation for race.py's entries (recorded earlier)
    sv = json.loads((HERE / "diagnostics/student/validation.json").read_text())["scores"]
    sp = json.loads((HERE / "diagnostics/student/public.json").read_text())["scores"]
    ab = {row["run_id"]: row for row in
          json.loads((HERE / "analysis/ab_final/results.json").read_text())["rows"]}
    rows = [("student (yours)", sp["student V2 (frozen)"]["score"], sv["student V2 (frozen)"]["score"]),
            ("mean", sp["mean (fit on PUBLIC)"]["score"], sv["mean (fit on PUBLIC)"]["score"]),
            ("pca (k=6)", sp["pca k=6 (fit on PUBLIC)"]["score"], sv["pca k=6 (fit on PUBLIC)"]["score"]),
            ("vae (k=6) cached incumbent", sp["vae k=6 cached (trained on PUBLIC)"]["score"],
             sv["vae k=6 cached (trained on PUBLIC)"]["score"])]
    rows += [(k, *v) for k, v in extra.items()]
    rows += [(f"champion ({rid})" + ("  <- SELECTED" if rid == SELECTED else ""),
              ab[rid]["public_score"], ab[rid]["validation_score"]) for rid in FORMAL]

    # cross-check: race.py's 4-decimal print agrees with the full-precision record
    mism = []
    for label, pub, _ in rows:
        key = label.replace("  <- SELECTED", "").replace(" cached incumbent", "")
        if key in race and abs(race[key] - pub) > 5e-5:
            mism.append((key, race[key], pub))
    if len(race) != 4 + len(FORMAL) or mism:
        print(f"FAILED: race.py table does not match the recorded scores: {len(race)} rows, {mism}")
        return 1

    L = ["# Q3 race on PUBLIC (with fresh validation alongside)", "",
         "Shipped `race.py` (verbatim output: `race_py_stdout.txt`, plots: `race_*.png`) plus the "
         "honest VAE, the seed program and the oracle floor, all through `tasks/ellipses.py::evaluate`. "
         "Higher is better. Validation = seed 300, n 512. HELD_OUT not used.", "",
         "| entry | PUBLIC | validation |", "|---|---|---|"]
    for label, pub, v in sorted(rows, key=lambda t: -t[1]):
        L.append(f"| {label} | {pub:+.6f} | {v:+.6f} |")
    L += ["", f"race.py's printed table matched the recorded full-precision scores for all "
              f"{len(race)} of its entries (to its 4-decimal print).",
          "The cached VAE's PUBLIC score is in-sample (see diagnostics/INCUMBENT_VERDICT.md); "
          "mean and PCA are also fit on PUBLIC."]
    (out / "race_table.md").write_text("\n".join(L) + "\n")
    (out / "race_table.json").write_text(json.dumps(
        {"selected": SELECTED, "rows": [{"entry": a, "public": b, "validation": c} for a, b, c in rows]},
        indent=1) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
