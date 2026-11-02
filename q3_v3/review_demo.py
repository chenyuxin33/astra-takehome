"""Q3 human-review demo: a read-only walk through the invariants behind the report.

    python review_demo.py                 # writes to a new temporary directory, printed at the end
    python review_demo.py --out DIR       # DIR must not exist yet

Under a minute. Uses only PUBLIC images and saved artifacts. It never trains,
selects, or makes an API call (network is blocked for the whole process), and
never reads HELD_OUT: the held-out numbers shown are quoted from the committed
heldout/heldout_results.json. Refuses while OPENROUTER_API_KEY is set, because
it executes the saved model-written champion.

  1. original / reconstruction pairs on PUBLIC for mean, PCA, the cached VAE,
     the honest VAE, the student and the selected loop champion
  2. the six-number latent code of the student and the champion for one
     PUBLIC image (with the image's true parameters), and deterministic
     encode/decode: repeated calls, reverse order, separate fresh processes
  3. a latent sensitivity grid: each coordinate perturbed, for the student
     and the champion, with the mean pixel change per coordinate
  4. an independent numpy recomputation of the PUBLIC score table, compared
     with the recorded race table
  5. the run and token logs of every run reconciled with each other and with
     the saved spend summaries (model-aware ledger and the shipped spend.py)
  6. rejections that must happen visibly without an API call: malformed
     output, a wrong-size latent, a NaN latent, nondeterminism, a hidden
     channel, a tampered champion, and the recorded first-code-block
     extraction failure

Exits non-zero if any check fails or a required artifact is missing, and
writes review_summary.md mapping every result to its artifact and saying
what the demo does not prove.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def _no_net(*a, **k):
    raise RuntimeError("network access attempted in the review demo")


socket.socket.connect = _no_net
socket.socket.connect_ex = _no_net
socket.create_connection = _no_net

import numpy as np  # noqa: E402
import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

CHAMPION = "A_haiku_c4_r3"
SHOW = list(range(8))            # PUBLIC image indices shown
LATENT_IMAGE = 0                 # PUBLIC image used for latent code / sensitivity
STEPS = {0: 1.0, 1: 1.0, 2: 0.5, 3: 0.5, 4: 0.4, 5: 0.2}   # perturbation step per coordinate
REQUIRED = ["student.py", f"runs/{CHAMPION}/best.py", f"runs/{CHAMPION}/manifest.json",
            "heldout_manifest.json", "heldout/heldout_results.json", "baseline_cache/vae_k6.npz",
            "frozen/honest_vae_k6_seed100.npz", "diagnostics/race_public/race_table.json",
            "diagnostics/spend_final/spend_audit.txt", "diagnostics/spend_final/spend_py_shipped.txt",
            "diagnostics/rejected_candidates_final/results.json", "runs/B_haiku_c8_r3/call_usage.jsonl",
            "analysis/ab_final/results.json"]

rows: list[tuple[str, str, bool, str]] = []      # (section, check, ok, artifact)


def check(section, name, ok, artifact="", detail=""):
    rows.append((section, name, bool(ok), artifact))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def git(*a) -> str:
    return subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True).stdout.strip()


def load_entries():
    import baselines
    import student
    from evo.loop import compile_candidate
    from tasks import ellipses
    from vae import VAE
    champ = compile_candidate((HERE / "runs" / CHAMPION / "best.py").read_text(),
                              ellipses.ENTRY_POINT, isolated=True)
    return {"mean": baselines.mean_fns(), "pca (k=6)": baselines.pca_fns(),
            "vae (k=6) cached incumbent": baselines.vae_fns(VAE.load(HERE / "baseline_cache/vae_k6.npz")),
            "vae k=6 honest": baselines.vae_fns(VAE.load(HERE / "frozen/honest_vae_k6_seed100.npz")),
            "student": student.fns(), f"champion {CHAMPION}": champ}


def recon(fns, imgs):
    enc, dec = fns
    return np.array([dec(list(enc([float(a) for a in im]))) for im in imgs])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    if "OPENROUTER_API_KEY" in os.environ:
        print("REFUSED: unset OPENROUTER_API_KEY first (the demo executes the saved champion)")
        return 1
    out = Path(a.out) if a.out else Path(tempfile.mkdtemp(prefix="q3_review_"))
    if a.out:
        if out.exists():
            print(f"REFUSED: {out} exists")
            return 1
        out.mkdir(parents=True)

    print("== 0. identity and required artifacts")
    missing = [f for f in REQUIRED if not (HERE / f).exists()]
    check("0", "all required artifacts present", not missing, "; ".join(REQUIRED[:3]) + " …", str(missing))
    if missing:
        print("missing artifacts; stopping")
        return 1
    import audit_run
    import data
    import spend
    from evo.loop import extract_code, compile_candidate, CODE_BLOCK
    from tasks import ellipses
    man = json.loads((HERE / "heldout_manifest.json").read_text())
    champ_entry = next(e for e in man["entries"] if e["name"] == CHAMPION)
    stud_entry = next(e for e in man["entries"] if e["name"] == "student")
    champ_sha, stud_sha = sha(HERE / "runs" / CHAMPION / "best.py"), sha(HERE / "student.py")
    run_man = json.loads((HERE / "runs" / CHAMPION / "manifest.json").read_text())
    ident = {"git_commit": git("rev-parse", "HEAD"), "git_dirty": git("status", "--porcelain").splitlines(),
             "champion_run_id": CHAMPION, "champion_sha256": champ_sha, "student_sha256": stud_sha,
             "champion_config": {k: run_man[k] for k in ("model", "generations", "candidates", "cap",
                                                         "reasoning", "git_commit")},
             "seeds": {"PUBLIC": data.PUBLIC_SEED, "images_shown": SHOW, "latent_image": LATENT_IMAGE},
             "commands": ["cd q3_v3 && env -u OPENROUTER_API_KEY ../.venv/bin/python review_demo.py"]}
    for k, v in ident.items():
        print(f"  {k}: {v}")
    check("0", "champion best.py hash == frozen Gate C manifest", champ_sha == champ_entry["sha256"],
          "heldout_manifest.json")
    check("0", "student.py hash == frozen Gate C manifest", stud_sha == stud_entry["sha256"],
          "heldout_manifest.json")
    check("0", "selected champion recorded in the manifest", man["selection"]["selected"] == CHAMPION,
          "GATE_C_PLAN.md, heldout_manifest.json")

    entries = load_entries()
    X = data.PUBLIC

    print("== 1. original / reconstruction pairs (PUBLIC)")
    fig, axes = plt.subplots(len(entries) + 1, len(SHOW), figsize=(1.2 * len(SHOW), 1.3 * (len(entries) + 1)))
    for j, i in enumerate(SHOW):
        axes[0, j].imshow(X[i].reshape(16, 16), cmap="gray", vmin=-0.2, vmax=1.2)
    axes[0, 0].set_ylabel("PUBLIC", fontsize=6)
    for r, (name, fns) in enumerate(entries.items(), start=1):
        R = recon(fns, X[SHOW])
        for j in range(len(SHOW)):
            axes[r, j].imshow(R[j].reshape(16, 16), cmap="gray", vmin=-0.2, vmax=1.2)
        axes[r, 0].set_ylabel(name.replace("champion ", "champ\n"), fontsize=6)
    for ax in axes.ravel():
        ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout()
    fig.savefig(out / "recon_pairs.png", dpi=130)
    plt.close(fig)
    check("1", "reconstruction figure written (6 models x 8 PUBLIC images)", (out / "recon_pairs.png").exists(),
          "recon_pairs.png")

    print("== 2. six-number latent code and determinism")
    img0 = [float(v) for v in X[LATENT_IMAGE]]
    true = [round(float(v), 4) for v in data.PUBLIC_PARAMS[LATENT_IMAGE]]
    zs = {}
    for name in ("student", f"champion {CHAMPION}"):
        enc, dec = entries[name]
        z1, z2 = enc(list(img0)), enc(list(img0))
        zs[name] = z1
        print(f"  {name}: z = {[round(v, 4) for v in z1]}   (true cx, cy, a, b, theta, A = {true})")
        check("2", f"{name}: latent is exactly 6 finite numbers",
              len(z1) == 6 and all(math.isfinite(v) for v in z1))
        check("2", f"{name}: repeated encode and decode identical", z1 == z2 and dec(list(z1)) == dec(list(z2)))
    for name, src in (("student", (HERE / "student.py").read_text()),
                      (f"champion {CHAMPION}", (HERE / "runs" / CHAMPION / "best.py").read_text())):
        d = audit_run.dynamic_checks(src, X[SHOW])
        check("2", f"{name}: fresh compilations, reverse order and separate fresh encode/decode "
                   f"processes agree on 8 PUBLIC images", not d, "audit_run.dynamic_checks", str(d))

    print("== 3. latent sensitivity grid")
    labels = ["cx", "cy", "a", "b", "theta", "A"]
    deltas = [-2, -1, 0, 1, 2]
    fig, axes = plt.subplots(12, len(deltas), figsize=(1.2 * len(deltas), 14))
    sens = {}
    for block, name in enumerate(("student", f"champion {CHAMPION}")):
        _, dec = entries[name]
        base = np.array(dec(list(zs[name])))
        sens[name] = {}
        for c in range(6):
            for j, k in enumerate(deltas):
                z = list(zs[name])
                z[c] += k * STEPS[c]
                img = np.array(dec(z))
                ax = axes[block * 6 + c, j]
                ax.imshow(img.reshape(16, 16), cmap="gray", vmin=-0.2, vmax=1.2)
                ax.set_xticks([]); ax.set_yticks([])
                if j == 0:
                    ax.set_ylabel(f"{'stu' if block == 0 else 'champ'} {labels[c]}", fontsize=6)
                if k == 1:
                    sens[name][labels[c]] = float(np.abs(img - base).mean())
        print(f"  {name}: mean |pixel change| for +1 step: "
              + ", ".join(f"{k} {v:.4f}" for k, v in sens[name].items()))
        check("3", f"{name}: every latent coordinate changes the decoded image",
              all(v > 1e-4 for v in sens[name].values()), "sensitivity_grid.png")
    fig.tight_layout()
    fig.savefig(out / "sensitivity_grid.png", dpi=110)
    plt.close(fig)

    print("== 4. independent recomputation of the PUBLIC score table")
    race = {r["entry"]: r["public"] for r in
            json.loads((HERE / "diagnostics/race_public/race_table.json").read_text())["rows"]}
    want = {"mean": race["mean"], "pca (k=6)": race["pca (k=6)"],
            "vae (k=6) cached incumbent": race["vae (k=6) cached incumbent"],
            "vae k=6 honest": race["vae k=6 honest (seed-100 training set)"],
            "student": race["student (yours)"],
            f"champion {CHAMPION}": race[f"champion ({CHAMPION})  <- SELECTED"]}
    table = []
    for name, fns in entries.items():
        R = recon(fns, X)
        mine = -float(np.minimum((R - X) ** 2, ellipses.CLIP).mean())
        table.append((name, mine, want[name]))
        check("4", f"{name}: numpy recomputation {mine:+.6f} == recorded {want[name]:+.6f}",
              abs(mine - want[name]) <= 1e-12, "diagnostics/race_public/race_table.json")
    oracle = -float(((data.PUBLIC_CLEAN - X) ** 2).mean())
    check("4", f"clean-oracle noise reference {oracle:+.6f} == recorded",
          oracle == race["oracle: true clean render (floor, reference)"], "race_table.json")

    print("== 5. run / token logs reconciled with the spend summaries")
    rates = spend.RATES
    est_total, shipped_total, problems = 0.0, 0.0, []
    for d in sorted(p for p in (HERE / "runs").iterdir() if p.is_dir()):
        tl = d / "token_log.jsonl"
        if not tl.exists():
            continue
        tok = [json.loads(x) for x in tl.read_text().splitlines()]
        cu = d / "call_usage.jsonl"
        use = [json.loads(x) for x in cu.read_text().splitlines() if json.loads(x)["status"] == "ok"] \
            if cu.exists() else []
        if [(u["input_tokens"], u["output_tokens"]) for u in use] != \
                [(t["input_tokens"], t["output_tokens"]) for t in tok]:
            problems.append(d.name)
        cum = 0
        for t in tok:
            cum += t["input_tokens"] + t["output_tokens"]
            if t["cumulative"] != cum:
                problems.append(f"{d.name} cumulative")
            client = t["tag"].split("|")[0]
            hin, hout = rates["anthropic/claude-haiku-4.5"]
            shipped_total += t["input_tokens"] / 1e6 * hin + t["output_tokens"] / 1e6 * hout
            if client != "mock":
                rin, rout = rates[client.split(":", 1)[1]]
                est_total += t["input_tokens"] / 1e6 * rin + t["output_tokens"] / 1e6 * rout
    check("5", "every run: call_usage == token_log call for call, cumulative counts consistent",
          not problems, "runs/*/token_log.jsonl, runs/*/call_usage.jsonl", str(problems))
    led = (HERE / "diagnostics/spend_final/spend_audit.txt").read_text()
    rec = float(led.split("local estimated real spend: $")[1].split()[0])
    check("5", f"model-aware estimate ${est_total:.4f} == saved spend_audit ${rec:.4f}",
          round(est_total, 4) == rec, "diagnostics/spend_final/spend_audit.txt")
    shp = (HERE / "diagnostics/spend_final/spend_py_shipped.txt").read_text()
    rec_s = float(shp.split("total")[-1].split()[0])
    check("5", f"shipped spend.py style (all tokens at Haiku rates, mock included) ${shipped_total:.2f} == "
               f"saved spend.py ${rec_s:.2f}", round(shipped_total, 2) == rec_s,
          "diagnostics/spend_final/spend_py_shipped.txt")
    audits = {}
    for p in sorted((HERE / "audits").glob("[AB]_haiku_c*_r*__*.json")):
        j = json.loads(p.read_text())
        audits[j["run_id"]] = j["verdict"]
    check("5", "latest audit of all 10 formal runs is PASS",
          len(audits) == 10 and set(audits.values()) == {"PASS"}, "audits/")

    print("== 6. rejections without any API call")
    seed_dec = "def decode" + ellipses.SEED.split("def decode", 1)[1]
    check("6", "malformed output (no code fence) -> extract_code returns None",
          extract_code("I would use image moments here.") is None, "evo/loop.py::extract_code")
    check("6", "code without decode -> compile_candidate returns None",
          compile_candidate("def encode(img):\n    return [0.0]*6\n", ellipses.ENTRY_POINT, isolated=True) is None)
    five = compile_candidate("def encode(img):\n    return [8.0, 8.0, 3.0, 2.0, 0.0]\n\n" + seed_dec,
                             ellipses.ENTRY_POINT, isolated=True)
    check("6", "wrong-size (5) latent -> shipped evaluator -inf",
          ellipses.evaluate(five, images=X[SHOW]) == float("-inf"), "tasks/ellipses.py::evaluate")
    nan = compile_candidate("def encode(img):\n    return [8.0, 8.0, 3.0, 2.0, 0.0, float('nan')]\n\n" + seed_dec,
                            ellipses.ENTRY_POINT, isolated=True)
    check("6", "NaN latent -> shipped evaluator -inf", ellipses.evaluate(nan, images=X[SHOW]) == float("-inf"))
    rnd = ("def encode(img):\n    import random\n    return [8.0, 8.0, 3.0, 2.0, 0.0, 0.6 + 0.3 * random.random()]"
           "\n\n" + seed_dec)
    d = audit_run.dynamic_checks(rnd, X[SHOW])
    check("6", "nondeterministic candidate -> audit flags it", any("nondeterministic" in x for x in d),
          "audit_run.py", str(d[:1]))
    stash = ("def encode(img):\n    import math\n    math._last = list(img)\n    return [0.0] * 6\n\n"
             "def decode(z):\n    import math\n    return list(math._last)\n")
    fooled = ellipses.evaluate(compile_candidate(stash, ellipses.ENTRY_POINT, isolated=True), images=X[SHOW])
    d = audit_run.dynamic_checks(stash, X[SHOW])
    check("6", f"hidden channel scores {fooled} with the shipped evaluator, but the audit rejects it "
               f"(static + separate-process decode)",
          fooled == 0.0 and audit_run.static_scan(stash) and any("cross-process" in x for x in d), "audit_run.py")
    with tempfile.TemporaryDirectory() as td:
        tampered = Path(td) / "best.py"
        tampered.write_text((HERE / "runs" / CHAMPION / "best.py").read_text().replace("0.", "0.0", 1))
        check("6", "tampered copy of the champion no longer matches the frozen hash",
              sha(tampered) != champ_entry["sha256"], "heldout_manifest.json")
    use = [json.loads(x) for x in (HERE / "runs/B_haiku_c8_r3/call_usage.jsonl").read_text().splitlines()]
    resp = use[28]["text"]                   # seq 29
    first = extract_code(resp)
    later = CODE_BLOCK.findall(resp)[1].strip()
    later_fns = compile_candidate(later, ellipses.ENTRY_POINT, isolated=True)
    check("6", f"recorded B3 seq 29: extract_code takes the {len(first)}-char first block, which fails "
               f"(compile_candidate -> None); the later full program compiles",
          use[28]["seq"] == 29 and compile_candidate(first, ellipses.ENTRY_POINT, isolated=True) is None
          and later_fns is not None, "diagnostics/rejected_candidates_final/")

    ho = json.loads((HERE / "heldout/heldout_results.json").read_text())
    quoted = {e["name"]: e["score"] for e in ho["entries"]}
    print(f"  (quoted, not recomputed) HELD_OUT: student {quoted['student']:+.6f}, "
          f"{CHAMPION} {quoted[CHAMPION]:+.6f}")

    ok = all(r[2] for r in rows)
    S = ["# Q3 review demo summary", "",
         f"commit `{ident['git_commit']}`; dirty: {ident['git_dirty'] or 'clean'}; output `{out}`", "",
         f"- champion `{CHAMPION}` sha256 `{champ_sha}`; config {ident['champion_config']}",
         f"- student sha256 `{stud_sha}`",
         f"- data: PUBLIC (seed {data.PUBLIC_SEED}) images {SHOW}; latent image {LATENT_IMAGE}; "
         "nothing else is read except saved artifacts",
         f"- command: `{ident['commands'][0]}`", "",
         "| section | check | result | artifact |", "|---|---|---|---|"]
    S += [f"| {s} | {n} | {'PASS' if k else 'FAIL'} | {art} |" for s, n, k, art in rows]
    S += ["", "Figures: `recon_pairs.png` (section 1), `sensitivity_grid.png` (section 3).", "",
          "Held-out numbers are quoted from the committed `heldout/heldout_results.json` "
          f"(student {quoted['student']:+.6f}, {CHAMPION} {quoted[CHAMPION]:+.6f}); this demo never reads HELD_OUT.",
          "", "## What this demo does not prove", "",
          "- That the loop or the A/B result would reproduce: it replays saved artifacts and makes no API call.",
          "- That provider billing matches the local estimate: settled cost is unobservable for this key.",
          "- That no hidden channel exists in general: the static scan is a lint, and the dynamic checks "
          "cover 8 PUBLIC images and in-process state only.",
          "- Anything about HELD_OUT beyond quoting the committed one-shot result.",
          "- That the student generalises beyond the generator: all data come from the same renderer.",
          "", f"Overall: {'PASS' if ok else 'FAIL'} ({sum(r[2] for r in rows)}/{len(rows)} checks)"]
    (out / "review_summary.md").write_text("\n".join(S) + "\n")
    (out / "review_checks.json").write_text(json.dumps(
        {"identity": ident, "checks": [{"section": s, "check": n, "ok": k, "artifact": art}
                                       for s, n, k, art in rows], "pass": ok}, indent=1) + "\n")
    print(f"\n{sum(r[2] for r in rows)}/{len(rows)} checks passed; outputs in {out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
