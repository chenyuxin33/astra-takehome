# Q3: Race the optimizer loop

Every number here comes from a committed artifact named next to it.
Development history and gate decisions: `PROGRESS.md`, `GATE_A_DRAFT.md`,
`GATE_C_PLAN.md`, git log.

**Time spent:** _to be filled in by the author._

## 1. Results at a glance

**Scoring.** Every score is negative per-pixel MSE against the *noisy*
images, from `tasks/ellipses.py::evaluate`. Higher is better.

**The three sets.**
- **PUBLIC** (seed 1, n = 128) is the graded set and the loop's fitness.
- **Validation** (seed 300, n = 512) is fresh images from the same generator.
  It is used for development and for selecting the champion.
- **HELD_OUT** (seed 999, n = 256) was evaluated exactly once, at Gate C.

**Interval.** The HELD_OUT interval is a 95% interval over the 256 images for
one fixed program (§6.3).

| entry | PUBLIC | validation | HELD_OUT [95% image interval] |
|---|---|---|---|
| **student** (`student.py`) | **−0.009607** | −0.009805 | **−0.009691** [−0.009790, −0.009592] |
| clean-oracle noise reference (true clean image) | −0.009833 | −0.010049 | −0.009933 |
| **loop champion `A_haiku_c4_r3`** (selected) | −0.012362 | −0.012220 | −0.011648 [−0.012034, −0.011261] |
| loop champion `B_haiku_c8_r3` (runner-up) | −0.013005 | −0.013074 | −0.012528 [−0.012944, −0.012111] |
| VAE k=6 trained on fresh images ("honest VAE") | −0.014475 | −0.014322 | −0.014221 [−0.014545, −0.013896] |
| PCA k=6 (fit on PUBLIC) | −0.017312 | −0.019519 | −0.019535 [−0.020240, −0.018829] |
| seed program | −0.027190 | −0.027523 | −0.027453 [−0.029478, −0.025428] |
| cached VAE k=6, the incumbent (trained on PUBLIC) | **−0.005051** | −0.034895 | −0.034619 [−0.036016, −0.033222] |
| mean | −0.045404 | −0.044252 | −0.044415 [−0.046601, −0.042230] |

**Sources.** `diagnostics/race_public/race_table.md` holds the shipped
`race.py` output (verbatim), its plots, and all 10 loop champions.
`heldout/heldout_report.md` holds the one-shot evaluation.

**Graded tiers on PUBLIC.** The student beats the mean (T1) and PCA (T2),
clears T3 (≥ −0.0140), and clears the Bonus threshold (≥ −0.0105).

**The clean-oracle noise reference is not a floor.** It is the score of the
true clean image, and on each set it equals the realised noise variance. A
model that fits six numbers to each noisy image also absorbs a little of
that image's noise. That is why the student scores above it on every set
(§2).

## 2. My model (`student.py`)

**Method: inverse graphics.** The six latent numbers *are* the generator's
parameters (cx, cy, a, b, θ, A). `decode` is the shipped renderer
`data.render`.

**How `encode` works.**
1. Thresholded image moments give an initial estimate: the centroid, the
   axes and θ from a 2×2 second-moment eigendecomposition, and the
   brightness from the interior.
2. A bounded Levenberg–Marquardt fit of `render(p)` to the image follows. It
   uses a finite-difference Jacobian and at most 40 iterations, and it
   starts from four θ offsets (0, π/2, ±π/4). The lowest-error fit wins.
   This is maximum likelihood under the generator's Gaussian noise.
3. Explicit bounds, b ≤ a, and θ ∈ [0, π).

**What the student does not use.** No PUBLIC lookup, no training data, no
per-image state. The student imports only `numpy`, `math` and `data.render`.
`test_student.py` (16/16) proves it runs unchanged against a stand-in `data`
module that exposes only `render`.

**Where its error comes from** (validation, `diagnostics/student/summary.md`).
The score decomposes as

  −(noise 0.010049 + model error vs clean 0.000251 − fitted noise 0.000495).

- **Almost all of it is irreducible pixel noise.** The model's own error
  against the clean image is 0.00025 per pixel. It is flat across axis size,
  elongation, brightness and distance to the edge. Typical parameter errors
  are 0.03–0.05 px.
- **The worst images are near-circles,** where θ is barely identifiable and
  costs little.
- **The fit absorbs about 2.5% of each image's noise,** roughly 6/256: six
  free parameters per image.
- **Development.** V0 (moments only) scored −0.0118 on validation and V1 (one
  LM start) −0.009814. V2 (four starts) scored −0.009805 and is the frozen
  model. V2 was added because V1's worst dev images collapsed onto a = b. The
  amendment was recorded before V2 was scored (`STUDENT_PROTOCOL.md`).
- **Runtime:** about 2 s for 512 images.

## 3. Verdict on the incumbent VAE: is −0.0051 rational?

**It is a correct number for the wrong question.** It is in-sample
reconstruction of the 128 images the VAE was trained on. It is not a
plausible score for a six-number model on new images. The evidence is in
`diagnostics/INCUMBENT_VERDICT.md` and `diagnostics/incumbent*/`.

- **It beats the clean-oracle noise reference by 0.0048,** by reproducing
  each PUBLIC image's *own noise*. The fraction of noise reproduced is
  κ = 0.588.
- **New noise on the same ellipses** gives −0.0272 (5 draws, −0.0278 to
  −0.0268). New images give −0.0346 and −0.0349, worse than PCA. The one-shot
  HELD_OUT evaluation agrees: −0.0346.
- **Replaying the same recipe on a different 128 images** gives −0.0051
  in-sample (κ = 0.590) and −0.036 out of sample. So the number comes from
  the protocol (34,316 parameters fitted to 32,768 target values), not from
  anything special about PUBLIC.
- **With only 2 latent numbers,** the same recipe reaches −0.0105 in-sample.
- **The same architecture trained on 2,048 fresh images** (the honest VAE)
  scores −0.0143 on validation and −0.0142 on HELD_OUT.
- **What argues against.** The arithmetic is correct: an independent
  recomputation agrees, and a retrain matches to 7e-15. Six real numbers can
  carry per-image detail. So "below the noise reference" is impossible only
  for a model that generalises.
- **Consequence.** Every model fitted on PUBLIC (the VAE, PCA, the mean) and
  every loop champion (selected on PUBLIC) is scored in-sample on PUBLIC. I
  report validation and HELD_OUT next to PUBLIC, and select only on
  validation.
- **You can see it.** In `review_demo.py`'s `recon_pairs.png`, the cached
  VAE's reconstructions contain the noise pattern of their inputs.

## 4. Runs, and how the money was spent

**The safety tooling, built and tested on the mock client first.**
- **`safe_run.py`** wraps the *unchanged* shipped `evo.loop.main()`. It:
  - refuses a run ID that already exists;
  - records a manifest and a result;
  - logs every provider call durably;
  - makes a run that hits the token cap, or ends without a champion, exit
    non-zero;
  - removes the API key from the environment before any model-written code
    runs;
  - enforces a $9.00 guard: estimated spend plus the next run's worst case.
- **`audit_run.py`** audits every run.
- **`spend_audit.py`** prices each logged call at its own model's rate.

**All runs.** Every run is preserved under `runs/`. The $ figures are local
estimates at the `spend.py` rates; the settled cost is unknown (§8).

| group | runs | calls | est. $ | outcome |
|---|---|---|---|---|
| mock preflight | `mock_preflight_01` | 48 (simulated) | 0 | audit PASS; mock scores mean nothing |
| Haiku smoke, failed | `smoke_haiku_g1c1`, `_r2` | 0 | 0 | the key was not in the shell; failed before any call |
| Haiku smoke | `smoke_haiku_g1c1_r3` | 1 | 0.0067 | valid candidate (−0.0448, worse than the seed) |
| Sonnet 5 smoke | `smoke_sonnet5_g1c1` | 1 | 0.0232 | 2,048 billed output tokens, 523 visible chars, cut off mid-code, so no valid candidate (`finding.md`) |
| arm A: Haiku, 4 candidates (shipped default) | `A_haiku_c4_r1…r5` | 240 | 2.0227 | 5/5 completed, audit PASS |
| arm B: Haiku, 8 candidates | `B_haiku_c8_r1…r5` | 480 | 3.9558 | 5/5 completed, audit PASS |
| **total** | | 722 real | **6.0083** | $3.9917 of the $10 credit left |

**Spend tables.** Both are saved under `diagnostics/spend_final/`.
- **My ledger:** `spend_audit.py` prices each call by its model and the mock
  run at $0. It gives $6.0083.
- **The shipped `spend.py`** says **$6.09**, because:
  - it bills the mock run's simulated tokens at Haiku rates, +$0.10;
  - it prices the Sonnet smoke at Haiku rates, −$0.0116.

  `review_demo.py` reproduces both totals from the logs.
- **The logs agree.** For every run, the terminal output, the shipped
  `token_log.jsonl` and my `call_usage.jsonl` agree call for call. No call
  was billed but left unlogged.

**How I divided the money, and what it bought.**
- **The plan, fixed before the first paid call** (`GATE_A_DRAFT.md`):
  - smokes, at most about $0.10;
  - the formal A/B comparison, about $6;
  - optional probes for the finding, at most $0.75–1.00;
  - a reserve of at least $2.90 that was never planned for spending.
- **Gates.** Each paid step was approved separately. The formal runs went in
  interleaved pairs (A1 B1, …, A5 B5), each pair approved, with a review in
  between.
- **What it bought:**
  - a 5-versus-5 variance measurement;
  - the loop champion;
  - the Sonnet truncation evidence.
- **What it cost against plan.** The formal runs cost $5.98, against $6.32
  estimated. I made no probes, so the reserve is intact.
- **The leftover $3.99 is deliberate, not thrift.** More paid runs would not
  change any conclusion here without a new pre-registration. I also chose
  not to spend the probe allowance on the finding (§9).

**Changing models.** Arm B was planned as Sonnet 5. Its one-call smoke used
all 2,048 output tokens and returned no usable code. At the shipped
`MAX_TOKENS` a Sonnet arm would mostly measure truncation. It would also
cost about $1.34 a run, so A + B would come to about $8.8 and break the
reserve. Fixing it would have meant editing the shipped client: a second
variable, and a Gate B change. I switched arm B to `--candidates 8`. The
switch cost $0.0232, about 6% of one Haiku run.

## 5. Run-to-run variance, and one setting

**Design** (`GATE_A_DRAFT.md`):
- **Arm A** is the shipped default: Haiku 4.5, 12 generations × 4
  candidates.
- **Arm B** is identical except `--candidates 8`.
- 5 runs per arm, interleaved.
- `analyze_ab.py` checks every manifest by script: the two arms differ only
  in candidate count.
- **Primary metric:** each run's final champion score on PUBLIC, re-scored by
  the audit.
- **The statistics were fixed before any formal run** (`2261ec1`).
  Amendment 1 (`4782286`) followed after pair 1: a failed or capped run
  counts as a failure of its arm. No run failed.

| PUBLIC champion score | median | mean | min | max | IQR |
|---|---|---|---|---|---|
| A (4 candidates) | −0.018213 | −0.017087 | −0.019444 | −0.012362 | 0.002220 |
| B (8 candidates) | −0.014905 | −0.015350 | −0.019945 | −0.013005 | 0.001897 |

The per-run values are in `analysis/ab_final/summary.md`. A: −0.018818,
−0.016598, −0.012362, −0.019444, −0.018213. B: −0.014905, −0.015395,
−0.013005, −0.013498, −0.019945.

**Does the difference survive the spread? No, at n = 5.**
- **The effect:** B − A is +0.0033 at the median and +0.0017 on the mean.
- **The test:** an exact permutation test over all 252 relabellings gives
  p = 86/252 = 0.34. The bootstrap 95% interval for the median difference is
  [−0.0030, +0.0058], which includes zero.
- **The arms overlap.** The single best run is in A (A3), and the worst is in
  B (B5).
- **Fresh validation tells the same story:** +0.0035, p = 0.40.
- **What it means.** The result is "not distinguishable at n = 5", not "no
  effect". With 5 runs per arm only large separations are detectable.
- **Cost.** B used about 1.96× A's tokens per run ($0.79 against $0.40).
- **Checked independently.** I recomputed the statistics straight from the
  audit files, with `statistics` and exact fractions, and they match.

**What the spread itself shows.** The shipped default's final champion
ranged from −0.0124 to −0.0194 on PUBLIC across 5 identical runs. That
spread (0.0071) is larger than any difference between the arms. Doubling
the candidates made the outcome somewhat less variable: IQR 0.0019 against
0.0022, and four of B's five runs landed between −0.0154 and −0.0130. It
did not reliably make it better.

## 6. Gate C: the one-shot held-out evaluation

### 6.1 Procedure

- **Selection rule** (`GATE_C_PLAN.md`): the best fresh-validation score
  among the 10 formal runs. That picked `A_haiku_c4_r3` (validation
  −0.012220).
- **Disclosure:** the rule was fixed after the validation scores were
  visible. No HELD_OUT information existed then.
- **The manifest** (`heldout_manifest.json`, `9460ad7`) hashes all 16
  entries and the evaluation code.
- **The run.** `evaluate_heldout.py` ran once (`326e3ac`). The evaluator and
  an independent per-image recomputation agree to within 2.2e-16. A second
  run is refused.

### 6.2 Results

- **The table in §1.**
- **The selected champion is the best of the 10 loop champions on
  HELD_OUT.** The HELD_OUT ranking of the 10 champions is identical to their
  validation ranking (Spearman 1.0).
- **The student** is best overall and scores above the clean-oracle noise
  reference on all three sets (−0.009691 against −0.009933 on HELD_OUT).

**Arm A vs arm B on HELD_OUT: descriptive only.**
- Medians: A −0.018606, B −0.014989.
- B − A: +0.003618 at the median, +0.001739 on the mean.

This matches PUBLIC and validation. It is a transfer check, not a second
test, and the Gate A verdict stays final on PUBLIC.

### 6.3 Two different uncertainties

- **The HELD_OUT intervals are over images, for one fixed program.** The
  selected champion's half-width is about ±0.0004. It says how precisely 256
  images pin down *that program's* score.
- **The A/B question is about runs of a stochastic loop.** On HELD_OUT, the
  champions of one arm differ by up to 0.0081 (A, −0.0198 to −0.0116). That
  is about 20 times the image-level half-width.
- **So narrow image intervals do not make the loop's result reproducible.**
  The run-to-run spread in §5 is the uncertainty that matters for comparing
  loop settings.

## 7. What went wrong, and how I found it

1. **Problems in the shipped scaffold, found by reading the code before any
   paid call.** The shipped files are unchanged; each is worked around
   outside them.
   - **`spend.py` bills mock runs at Haiku rates.** The README says mock
     runs "log nothing". A test reproduces this (`test_q3.py`), and
     `spend_audit.py` corrects it.
   - **Usage from a failed call can go unlogged.** If a provider call fails
     partway through a generation, the earlier successful calls are billed
     but never reach `token_log.jsonl`. A fake provider that fails the third
     request proved it. `call_usage.jsonl` now records each call at the
     moment it returns.
   - **A run that hits the token cap looks successful.** It exits 0 with no
     `best.py`. The wrapper now exits 5.
   - **Run IDs could be reused.** A reused run ID would append to an existing
     run. The wrapper now refuses it.
2. **The API key was visible to model-written code.** You raised this before
   the first paid call. The wrapper now removes it from the environment after
   the client is built, and a probe candidate that searches four ways shows
   the key is gone. Testing the residual risk instead of assuming it showed
   that macOS `ps -E` still exposes the original environment. That is
   recorded as a remaining limitation, not fixed.
3. **The student's first optimizer stopped after one step.** The convergence
   test compared the cost with itself. I caught it on re-reading the code,
   before any run.
4. **The single-start fit collapsed to circles.** Inspecting V1's worst dev
   images showed fits stuck at a = b, where θ has no gradient. Multi-start V2
   was pre-recorded as an amendment before it was scored.
5. **Retraining the incumbent did not reproduce its weights bit for bit.** My
   own diagnostic surfaced this. I kept the first output and quantified the
   difference in a second run (7e-15, identical score). The README's
   "identical weights" holds to tolerance, not bit for bit. I recorded that
   in the verdict file and left the shipped README unchanged.
6. **Two paid smokes were wasted on a missing key.** My tool shell had no
   key, and neither did your first terminal attempt. Both failed before any
   call and are preserved. From then on, you ran every paid command.
7. **Sonnet 5 truncated at the shipped token limit.** That ended the
   planned Sonnet arm (§4, `finding.md`).
8. **Test bugs that the tests themselves exposed.**
   - A key-probe fixture contained the dummy key, which looked like a leak.
   - A probe candidate tied with the seed program, so the seed stayed
     champion and the audit had nothing to flag.
   - A selection-tamper test set the flag on the entry that already had it.
   - Two Gate C checks assumed held-out output could never exist.

   Each was fixed in the test, after confirming the code under test was
   right.
9. **The identity check rejected my own fixtures.** They had been built from
   an uncommitted tree. The check was correct, and formal runs must start
   from a clean commit.
10. **Pre-registration corrections from you:**
    - My first proposal for a run that hits the cap excluded it from the
      primary analysis. You replaced that with Amendment 1 (failure is an
      outcome; survivor-only statistics are labelled as such) before pair 2.
    - My spend-guard lines used "≤", which was easy to misread. They now
      state the sum in words.
11. **Bugs in the Gate C evaluator, caught on re-read.** They included a
    git path that would have pointed at the wrong place, an uncaught
    exception, and the recomputation raising instead of scoring −inf. All
    were fixed before the evaluator ran.
12. **The loop dropped valid programs.** While diagnosing B3's three
    rejected candidates I found the first-code-block extraction failure
    (`finding.md`).

## 8. Caveats

- **Spend is an estimate.** The key was provisioned by ASTRA, with no
  dashboard I could see, so settled cost is unknown. The `spend.py` rates
  themselves are unverified.
- **The selection rule was fixed after validation was visible.** No held-out
  information existed then. PUBLIC and validation agree on the pick.
- **n = 5 per arm detects only large effects.** No seed control exists for
  the provider.
- **The checks are not a sandbox.** The candidate rule checks are a static
  lint plus dynamic tests. Model-written code runs in-process, as it does in
  the shipped loop.
- **The sets are synthetic.** PUBLIC, validation and HELD_OUT all come from
  the same renderer, so nothing here measures robustness to other image
  families.

## 9. Reproducing (from `q3_v3/`, with `../.venv/bin/python`, and the key unset unless stated)

| purpose | command |
|---|---|
| tests | `test_q3.py` (73), `test_student.py` (16), `test_ab.py` (75), `test_gatec.py` (30) |
| review demo | `env -u OPENROUTER_API_KEY ../.venv/bin/python review_demo.py`; committed run in `review/` |
| incumbent diagnostic | `incumbent_diagnostic.py --out <new dir>` |
| student evaluation | `student_eval.py --out <new dir>` |
| PUBLIC race | `race_public.py --out <new dir>` |
| A/B analysis | `analyze_ab.py --out <new dir>` |
| rejected candidates | `rejected_candidates.py --out <new dir>` |
| spend | `spend_audit.py`; `spend.py` |
| paid runs (key set; already done; never rerun) | `bash formal_ab.sh k k` |
| held-out (already done; refuses to rerun) | `evaluate_heldout.py` |
| Gate D audit | `gate_d_audit.py` |
