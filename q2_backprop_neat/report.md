# Q2: Backprop-NEAT under a 30,000-step budget

Every number below cites the artifact it comes from. Paths are relative to `q2_backprop_neat/`, and run IDs are directories under `runs/`. **Held-out accuracy is the number that counts.** Every held-out number comes from the single frozen Gate C evaluation (`heldout_results.json`, `heldout_report.json`, commit `4ae2ed7`) of champions chosen on validation alone and frozen beforehand (`heldout_manifest.json`).

**Time spent:** approximately 6 hours.

## 1. What I built

**Refinement** (`refine.py`) runs inside the NEAT loop (`main.py`, `Evolution.evaluate`).

- **When it runs.** Each generation, every genome is scored unrefined on the fit set, which costs no gradient steps. The top `round(pop × fraction)` genomes by unrefined fit accuracy are then refined for `--steps` full-batch Adam updates. Each update is charged to `budget.py` as one step, and the projection keeps every parameter within the config's ±30 bounds.
- **Gradients.** These are written by hand as reverse-mode passes over `GenomeNetwork.eval_order`. The forward pass is bit-identical to `GenomeNetwork.forward`, and the gradients match central finite differences to < 1e-6 relative error for sigmoid, tanh, relu and mixed networks (`test_q2.py`, Issue 1).
- **Loss.** neat-python mutates the output node's activation too: sigmoid, tanh or relu. So the output is not a probability, and binary cross-entropy (BCE) on it would be wrong or flat. I use **BCE-with-logits on a decision-aligned logit**: u = z − t, where z is the output's pre-activation and t is the pre-activation at which that activation equals 0.5 (sigmoid 0, tanh atanh 0.5, relu 0.5). The sign of u reproduces the scaffold's `predict()` exactly. For a sigmoid output this is ordinary BCE.
- **Learning rate.** lr = 0.1, chosen by the pre-registered pilot rule (`runs/PILOTS.md`, pilot 1b).
- **Fitness and complexity penalty.** **fitness = fit-set accuracy of the parameters used − λ × (enabled connections).**
  - I count enabled connections because that's exactly what the ≤ 6 track measures, and because λ then has a direct meaning: accuracy given up per connection.
  - The grid λ ∈ {0, 0.001, 0.0028, 0.008, 0.023, 0.064} came from the pre-registered pilot 2b rule.
  - Penalty and raw accuracy are logged separately for every evaluation (`evaluations.jsonl.gz`).
- **Selection.**
  - Training data is split into fit (280 points) and validation (70 points; seeded, stratified 20%, `splits.py`). The frozen train/held-out split is not regenerated.
  - Every evaluation is frozen as an immutable snapshot of the genotype as inherited plus θ_used, so elitism, which reuses the same genome object, can't pair an old genotype with newer weights.
  - The hall of fame is the top 10 distinct snapshots by fitness, and the **champion is the hall snapshot with the best validation accuracy**.
- **Fail-loud paths.** Exceeding the budget, breaking the connection cap, breaking the inheritance invariant, non-finite parameters, spend ≠ planned, or an unsafe species partition each write `failure.json`, exit non-zero, and leave no champion.
- **Speciation.** neat-python's fixed compatibility threshold fragmented Lamarckian populations (section 8, item 2). Every formal run therefore uses an **adaptive threshold**: it is chosen before each partition is committed (band 4–12 species), and native species keys and histories are kept (`speciation.py`).

## 2. Results (held-out)

The headline network per dataset is the best-validation champion among the 10 a200x05 runs of the allocation study (both strategies, seeds 0–4; frozen in `heldout_manifest.json` → `selections`). The held-out interval is a Wilson 95% interval over the 150 held-out points.

| dataset | run | fit acc | val acc | **held-out acc [95%]** | nodes | conns | budget |
|---|---|---|---|---|---|---|---|
| xor | `a1_a200x05_lamarck_xor_s2` | 0.996 | 0.986 | **0.960** [0.915, 0.982] | 3 | 7 | 30,000/30,000 steps, 150 refinements |
| spiral | `a1_a200x05_lamarck_spiral_s1` | 0.929 | 0.929 | **0.913** [0.857, 0.949] | 4 | 10 | 30,000/30,000 steps, 150 refinements |
| spiral3 | `a1_a200x05_lamarck_spiral3_s0` | 0.861 | 0.857 | **0.853** [0.788, 0.901] | 4 | 7 | 30,000/30,000 steps, 150 refinements |

All three are single runs selected on validation. The arm-level spread for the same allocation is in section 3. Plain NEAT with the same split and selection scores 0.741 / 0.713 / 0.604 on held-out.

## 3. Allocation study

Four equal-cost allocations × {Lamarckian, Baldwinian} × 3 datasets × seeds 0–4, plus a plain-NEAT control (0 steps, 30 generations): 135 runs (`a1_*`, commit `2355642`).

Below: held-out mean ± sample sd over the 5 seeds, then the validation mean (`heldout_report.json` → T2).

| allocation (steps / fraction / generations) | strategy | xor held-out | spiral held-out | spiral3 held-out | val mean (xor / spiral / spiral3) |
|---|---|---|---|---|---|
| plain NEAT (0 / – / 30) | none | 0.741 ± 0.056 | 0.713 ± 0.039 | 0.604 ± 0.010 | 0.754 / 0.783 / 0.703 |
| a10x100 (10 / 100% / 30) | baldwin | 0.955 ± 0.014 | 0.759 ± 0.046 | 0.655 ± 0.051 | 0.966 / 0.780 / 0.686 |
| a10x100 | lamarck | 0.968 ± 0.011 | 0.853 ± 0.057 | 0.693 ± 0.027 | 0.986 / 0.851 / 0.763 |
| a50x100 (50 / 100% / 6) | baldwin | 0.885 ± 0.101 | 0.745 ± 0.025 | 0.639 ± 0.006 | 0.883 / 0.797 / 0.626 |
| a50x100 | lamarck | 0.959 ± 0.014 | 0.796 ± 0.023 | 0.709 ± 0.012 | 0.971 / 0.814 / 0.709 |
| a50x20 (50 / 20% / 30) | baldwin | 0.916 ± 0.104 | 0.788 ± 0.057 | 0.668 ± 0.011 | 0.914 / 0.789 / 0.649 |
| a50x20 | lamarck | 0.967 ± 0.005 | **0.903 ± 0.034** | **0.765 ± 0.054** | 0.983 / 0.909 / 0.760 |
| **a200x05 (200 / 5% / 30)** | baldwin | 0.865 ± 0.139 | 0.817 ± 0.078 | 0.680 ± 0.090 | 0.877 / 0.840 / 0.757 |
| **a200x05** | lamarck | 0.963 ± 0.022 | 0.837 ± 0.060 | 0.761 ± 0.061 | 0.974 / 0.863 / 0.766 |

**I settled on a200x05** because it won the rule fixed before the runs (`analyze_a1.py`): the highest mean champion validation accuracy pooled over all 30 cells, 0.8462 against a10x100 at 0.8386. That margin is small and doesn't show a200x05 is clearly better.

**a200x05 is not the held-out optimum.** On spiral, **a50x20 Lamarckian scored 0.903 ± 0.034 against a200x05 Lamarckian's 0.837 ± 0.060**, and a50x20 Lamarckian is also marginally ahead on spiral3. The pooled validation rule averaged over both strategies; a200x05's Baldwinian cells helped it on validation but are weak on held-out. I did not reselect after seeing held-out data. a200x05 was also used for the frontier, the ≤ 6 track and the mechanism experiment.

Descriptively, Lamarckian's held-out mean exceeds Baldwinian's in all 12 allocation × dataset cells. That is not a test, and these A1 seeds also generated the mechanism hypothesis.

## 4. Lamarckian or Baldwinian — evidence, mechanism, experiment

**Both are implemented and verified.** The invariant is checked inside the run on every evaluation, and a failure exits 6 with no champion:
- **Lamarckian:** after evaluation, the genome's parameters equal the refined θ_used exactly.
- **Baldwinian:** the genome's full hash and its parameters are unchanged.

`audit_run.py` rechecks this offline from the per-evaluation hashes. Across the 405 formal runs that's 504,000 Lamarckian and 504,000 Baldwinian evaluations, of which 83,250 of each were refined, with no violation.

Further checks in `test_q2.py`:
- A two-generation test with all mutation switched off checks that offspring inherit their parents' **refined** weights under Lamarckian inheritance and the **unrefined** ones under Baldwinian.
- Deliberately broken versions are caught in-run: a Baldwinian that writes back, and a Lamarckian that doesn't.
- `champion_io` stores a Baldwinian champion as the inherited genotype plus the refined θ that earned its fitness. The demo shows that the bare genotype is a different network.

**Mechanism hypothesis** (formed from the exploratory A1 runs): Lamarckian inheritance helps because refined parameters are written back to the genes they were refined for, so useful solutions accumulate across generations.
- **Alternative explanations:** nonspecific effects of write-back, such as larger weights, larger genome distances, a different species count, or a different adaptive threshold.
- **A1 evidence:** at a200x05, Lamarckian runs had 2–4× larger homologous-weight distances and adaptive thresholds of 3–7, against about 2.7 for Baldwinian runs (`runs/a1_a200x05_*/speciation.csv`, generations 15–29).

**Experiment (A2, pre-registered in `A2_PREREGISTRATION.md`, Amendment 1, commit `92da676`; runs `a2_adapt_*`, commit `866ceca`).**
- **Design:** 3 arms × 3 datasets × fresh seeds 200–209 = 90 runs, at a200x05, λ 0, with adaptive speciation.
- **Arms:**
  - **AL:** Lamarckian.
  - **AB:** Baldwinian.
  - **AS:** shuffled Lamarckian (`shuffle.py`). The genome is scored on its refined θ exactly as under AL, but what is written back is a random derangement of the refined values within the weight group and within the bias group. The parameter multiset is kept and the mapping to genes destroyed.
- **What each contrast measures:**
  - **AL − AB:** the effect of aligned write-back.
  - **AL − AS:** the extra effect of the correct mapping.
  - **AS − AB:** write-back with the mapping destroyed, including any damage the shuffle does.
- **Checks:** all 90 runs completed. Each spent exactly 30,000 steps. Generation 0 is identical across arms for all 30 pairs, and all 4,500 shuffled write-backs pass an independent recheck.
- **Statistics:** each confirmatory hypothesis directly tests H0: Δ ≤ 0.02, using a paired sign-flip test on (differences − 0.02) with Holm correction within each family. The 95% intervals are seed-stratified bootstraps.

**M1** is the inherited pre-refinement fit accuracy: the top-5 *new* (non-elite) offspring, averaged over generations 15–29 (training data).

| hypothesis | metric | contrast | Δ | 95% CI | Holm p | decision |
|---|---|---|---|---|---|---|
| H1 | M1 | AL − AB | +0.061 | [+0.050, +0.072] | < 0.001 | **supported** |
| H2 | M1 | AL − AS | +0.074 | [+0.064, +0.083] | < 0.001 | **supported** |
| H3 | held-out acc | AL − AS | +0.041 | [+0.014, +0.065] | 0.18 | **inconclusive** |
| H4 | held-out acc | AL − AB | +0.040 | [+0.015, +0.065] | 0.18 | **inconclusive** |

Sources: `runs/a2_analysis.json` and `heldout_report.json` → T3.

**Reading the results:**
- **H1 and H2 support aligned cross-generation accumulation.** Lamarckian offspring inherit pre-refinement performance that Baldwinian and shuffled offspring do not. All 30 pairs are positive in both contrasts. The effect is concentrated in xor and spiral; on spiral3, AL − AB is +0.020, right at the threshold.
- **H3 and H4 are inconclusive under the pre-registered tests of Δ > 0.02.** This holds although the held-out point estimates are about +0.04 and ordinary 95% intervals exclude zero. Neither is falsified (both upper bounds are above 0.02). **This experiment doesn't show that Lamarckian inheritance improves final held-out accuracy** by more than the pre-registered margin.
- **AS − AB.** On inherited pre-refinement performance, AS was **worse** than AB: −0.013 [−0.016, −0.010], negative in 29 of 30 pairs. So the shuffle is destructive, and AL − AS may overstate the benefit of alignment. On held-out accuracy, AS and AB are essentially equal: −0.0002 [−0.020, +0.023].
- **Frozen verdict: "adaptive alignment evidence with a destructive-control caveat".** This is driven by H1/H2 and by AS being materially worse than AB on M1, **not by confirmatory held-out support**: H3/H4 are inconclusive.
- **Speciation confounding remains.**

  | | AL − AB | AL − AS | AS − AB |
  |---|---|---|---|
  | homologous-weight distance | +0.38 | +0.25 | +0.13 |
  | total genome distance | +0.84 | +0.64 | +0.19 |
  | adaptive threshold | +2.5 | +0.9 | +1.6 |
  | species count | +0.39 | +0.65 | −0.26 |

  So AS does not reproduce AL's speciation profile; it sits between AB and AL. AL and AS differ in speciation dynamics as well as in the mapping, and **this experiment doesn't causally separate alignment from speciation effects.**
- **Manipulation check.** The shuffle moved 88% / 93% / 70% of refined-parameter positions (xor / spiral / spiral3). 20% of write-backs were trivial: networks too small to have any group of two or more parameters. The shuffle cost 0.09 / 0.13 / 0.08 fit accuracy on the written-back genome.

## 5. Complexity frontier

λ ∈ {0, 0.001, 0.0028, 0.008, 0.023, 0.064} at a200x05, seeds 0–4, both strategies. λ = 0 is the A1 a200x05 arm. 150 new runs (`a3_lam*`, commit `84ed696`).

Below: held-out mean ± sd, with the mean number of champion connections in brackets (`heldout_report.json` → T4).

| λ | xor baldwin | xor lamarck | spiral baldwin | spiral lamarck | spiral3 baldwin | spiral3 lamarck |
|---|---|---|---|---|---|---|
| 0 | 0.865 ± 0.139 (6.6) | 0.963 ± 0.022 (8.4) | 0.817 ± 0.078 (6.2) | 0.837 ± 0.060 (9.4) | 0.680 ± 0.090 (5.0) | 0.761 ± 0.061 (9.2) |
| 0.001 | 0.964 ± 0.020 (6.6) | 0.961 ± 0.009 (8.0) | 0.792 ± 0.067 (5.0) | 0.844 ± 0.071 (9.2) | 0.613 ± 0.039 (2.4) | 0.780 ± 0.052 (6.6) |
| 0.0028 | 0.980 ± 0.016 (8.2) | 0.963 ± 0.010 (7.2) | 0.788 ± 0.077 (5.2) | 0.824 ± 0.057 (8.4) | 0.609 ± 0.036 (1.6) | 0.749 ± 0.053 (7.2) |
| 0.008 | 0.861 ± 0.123 (4.4) | 0.959 ± 0.022 (6.6) | 0.739 ± 0.054 (3.4) | 0.840 ± 0.050 (6.8) | 0.591 ± 0.004 (1.0) | 0.751 ± 0.061 (5.4) |
| 0.023 | 0.813 ± 0.126 (3.6) | 0.873 ± 0.132 (4.2) | 0.724 ± 0.085 (2.4) | 0.765 ± 0.062 (3.6) | 0.608 ± 0.040 (1.6) | 0.631 ± 0.045 (1.6) |
| 0.064 | 0.663 ± 0.099 (1.8) | 0.657 ± 0.101 (1.6) | 0.667 ± 0.000 (1.0) | 0.669 ± 0.010 (1.0) | 0.588 ± 0.003 (1.0) | 0.625 ± 0.030 (1.0) |

**The shape of the frontier, and how it differs between strategies:**
- **Lamarckian:** roughly flat up to λ = 0.008, shrinking from about 8–9 to about 5–7 connections at a similar accuracy. Then it falls off a cliff at 0.023–0.064.
- **Baldwinian:** collapses much earlier. **On spiral3, any λ > 0 drives Baldwinian runs to 1–2 connections at 0.59–0.61.**
- **Degenerate end:** at λ = 0.064 every spiral champion has a single connection, a half-plane. The five Baldwinian seeds score exactly 0.667, with sd 0.000.
- **The penalty did not help overall.** The one place it beat λ = 0 is xor Baldwinian at λ = 0.001–0.0028 (0.964 and 0.980 against 0.865 ± 0.139). But that λ = 0 arm has very high seed variance, and the effect appears for no other dataset or strategy.

## 6. Small-network track (≤ 6 enabled connections)

**Two results.**
- **Capped arm.** `--max-conns 6` is enforced during reproduction, so no network with more than 6 connections is ever created or charged. Its strategy per dataset was chosen on validation.
- **Best single network.** The best-validation network with ≤ 6 connections among all capped and frontier champions.

Both were frozen at `84ed696` (`analyze_a3.py`), before any held-out data was read.

| dataset | ≤ 6 capped arm (held-out) | unconstrained λ = 0 arm, same strategy | diff | ≤ 6 best single network [95%] | unconstrained headline | diff |
|---|---|---|---|---|---|---|
| xor | baldwin 0.911 ± 0.093 | 0.865 ± 0.139 | +0.045 | `a3_lam0.008_a200x05_lamarck_xor_s3` (6 conns) **0.973** [0.933, 0.990] | 0.960 | +0.013 |
| spiral | lamarck 0.781 ± 0.016 | 0.837 ± 0.060 | −0.056 | `a3_lam0.0028_a200x05_baldwin_spiral_s3` (4 conns) **0.807** [0.736, 0.862] | 0.913 | −0.107 |
| spiral3 | baldwin 0.645 ± 0.078 | 0.680 ± 0.090 | −0.035 | `a3_cap6_a200x05_baldwin_spiral3_s2` (6 conns) **0.773** [0.700, 0.833] | 0.853 | −0.080 |

- **xor:** 6 connections are enough.
- **spiral and spiral3:** the ≤ 6 networks give up 0.08–0.11 on held-out.
- **Validation-to-held-out drops:** the selected single networks fell further than the headline networks did: spiral 0.871 → 0.807, spiral3 0.857 → 0.773, xor 1.000 → 0.973. For spiral this was flagged as a selection-optimism risk before Gate C: validation 0.871 against fit 0.775, on 70 validation points.

## 7. Decision boundaries

`figures/boundaries.png` (per-network plots: `figures/boundary_<dataset>_<headline|le6>.png`) shows the six frozen networks over the train split. Held-out points are not drawn. The figures are made by `plot_boundaries.py` through `champion_io.load_champion`.

- **xor, headline (7 conns): the right shape.** Two roughly axis-aligned cuts make the four quadrants.
- **xor, ≤ 6 (6 conns): the wrong shape, but it scores well (0.973).** It draws a diagonal band, and gets away with it only because the four blobs are compact and well separated. Points between the blobs would be misclassified.
- **spiral, headline (10 conns):** a few curved and polygonal regions that follow the outer arm and carve wedges for the inner turns. It doesn't represent a spiral, so it would not extrapolate to more turns.
- **spiral3, headline (7 conns):** an oscillating, M-shaped band that threads the training points. It is the clearest case of fitting points rather than structure. Its held-out 0.853 is close to its validation accuracy, but its shape gives no reason to trust it off the data.
- **spiral and spiral3, ≤ 6 (4 and 6 conns):**
  - spiral: a wedge from three half-planes;
  - spiral3: one curved band.

  Each captures one arm segment, which is why they lose 0.08–0.11.

## 8. What went wrong, and how I found it

1. **The pilot runner ran nothing and reported success.** The first pilot launch printed "command line cannot be assembled": macOS `xargs -I` caps a line at 255 bytes. No run started, but the failure count (lines in a failure file) was 0. I noticed because no run directories appeared.
   - The runner now verifies that every expected run left `selection.json` or `failure.json` plus its log, and checks xargs's exit status.
   - That check immediately caught two more runner bugs (commits `7489e41`, `53e8fd7`, `fa30d3b`): a self-call by a relative `$0` after `cd`, and every log being named after the whole argument string. All three failed attempts are kept as evidence.
2. **Static speciation blew up under Lamarckian write-back.** Two pilot-2 runs (`pilot2_lam0_a50x20_lamarck_spiral_s100` and `pilot2_lam0.001_…_s100`) crashed inside neat-python's reproduction: 51 species × 2 > 100. I replayed one as a diagnostic (not saved as a run). Write-back raised mean |w| from 0.9 to about 11 and the species count from 1 to 51 under the fixed threshold 3.0, while the Baldwinian twin stayed at 1–3 species.
   - I replaced the fixed threshold with an adaptive one, chosen *before* each partition is committed (`dd7d375`). The design was reviewed twice: merging whole species was rejected, and so were canonical species keys.
   - Tests: a dry run equals the native partition; a "never adjusts" setting is byte-identical to native speciation for 30 generations; a pilot-2 crash reproduces byte-for-byte under static mode.
   - The static pilots are preserved and labelled as diagnostic. lr was re-selected under the adaptive rule. This failure is also what suggested the A2 speciation confound.
3. **Two neat-python behaviours that would have silently corrupted results.** I found both by reading neat-python's source before writing code:
   - The output activation mutates, so BCE on the raw output would have given false or zero gradients (fixed by the decision-aligned logit, section 1).
   - Elites keep the same genome object and key. Under Lamarckian refinement, a hall of fame keyed by genome ID would pair an old genotype with newer weights. `test_q2.py` reproduces that bug with a by-ID store, and confirms that every immutable snapshot rebuilds its recorded fitness exactly.
4. **Shared class attributes leaked speciation parameters between populations.** The species-set parameters lived on the class, so a second population in the same process inherited the first one's band and seed. A test that built two populations caught it; parameters are now copied per instance. Separately, my own test helper for temporary patching lost a `staticmethod` wrapper on restore (fixed by restoring from `vars()`).
5. **A test loaded the real held-out arrays before Gate C** (`WHAT_WENT_WRONG.md`).
   - **What happened:** from `d8354d1`, `test_q2.py` loaded spiral's held-out arrays to check that no held-out point appears in the train split. It computed no prediction or metric, and held-out data influenced no training, hyperparameter, selection or reporting choice.
   - **How it was missed:** the guard "only `datasets.py` / `evaluate_heldout.py` name the held-out arrays" skipped test files, so my Gate C report wrongly said held-out had "not been loaded". The user caught that in review.
   - **What I did:**
     - moved the overlap assertion into `evaluate_heldout.py`, where it runs once, before any prediction;
     - extended the guard to every file;
     - recorded the access in the manifest's evidence, superseded with membership and selections unchanged (`4f51337`).
   - **A remaining limit:** the frozen `datasets.get_dataset` still generates the whole dataset on every call; `splits.py` discards the held-out part.
6. **Smaller issues:**
   - **False packaging warning.** Under `set -o pipefail`, `find … | grep -q .` reported "no fitness_history.csv" with about 600 present, because `grep` exits early and `find` dies of SIGPIPE (`200f65e`, regression test on 3,000 files).
   - **Checks tied to the moment they were written (twice).**
     - Two `test_a2.py` checks asserted the pre-run state, so they had been failing since the A2 runs were committed. I hadn't rerun the suite after the runs and caught it at Gate C preparation (`9c146c5`).
     - At Gate D the same mistake reappeared after the held-out evaluation. `gatec_manifest.py --check`, a `test_a2.py` isolation check and a `test_gatec.py` supersede test all assumed no held-out file existed. While fixing `--check` I briefly edited `gatec_manifest.py`, one of the frozen evaluation files whose hash is in the manifest. The audit's rebuild comparison showed the hash mismatch, and I reverted the edit before any commit.
     - The checks now compare the state before and after (the tests) or compare against the flags recorded at freeze time (`gate_d_audit.py`). The audit also asserts that no frozen code has changed since `4ae2ed7`.
   - **Tests that were wrong, not code.** Two of my own new tests were wrong while the code was right. One offspring-trace check didn't know that neat's add-node split copies a parent weight under a new key. One Wilson-interval expectation was mistyped (checked against a hand calculation).

## 9. Anything surprising

- **Under Lamarckian inheritance, re-refinement does almost nothing late in a run.** At a200x05, 60–75% of refinement slots go to carried-over elites, ranked first by their already-refined unrefined accuracy. In generations 15–29 their refinement gain is about 0, sometimes slightly negative (A1, exploratory; recomputable from `runs/a1_a200x05_*/evaluations.jsonl.gz`). Much of the a200x05 budget is spent re-polishing the same genomes.
- **The validation-to-held-out reversals are large relative to the differences between arms:**
  - a200x05 against a50x20 on spiral (section 3);
  - xor Baldwinian at λ = 0 against λ = 0.001–0.0028 (section 5);
  - the ≤ 6 single networks (section 6).

  With 70 validation points and 5 seeds, the selection rules were reasonable but noisy.

## Reproducing

Setup: Python 3.13.16 in the repository's `.venv` (`python3 -m venv .venv && pip install -r requirements.txt`; neat-python 2.0.0, numpy 2.5.4, matplotlib 3.11.2). Run everything from `q2_backprop_neat/` with `../.venv/bin/python` (written `python` below). Every run records its command, commit, dirty state and package versions in `run_meta.json`.

```bash
python test_q2.py && python test_a2.py && python test_gatec.py && python test_packaging.py   # 114 + 33 + 22 + 17 checks
bash pilots.sh lr && bash pilots.sh lam 0.1 # exploratory pilots 1b / 2b; python pilot_summary.py lr|lam
bash formal.sh a1 && python analyze_a1.py   # allocation study, 135 runs
bash formal.sh a3 && python analyze_a3.py   # frontier + <= 6 track, 180 runs
bash formal.sh a2 && python analyze_a2.py --check-results && python analyze_a2.py   # mechanism, 90 runs
python audit_run.py --prefix a1_            # likewise a3_, a2_ (every run 0 failures)
python gate_d_audit.py                      # every deliverable + invariant: audits, manifest rebuild, frozen code, tests, demo
python evaluate_heldout.py --verify-only    # every Gate C check; does not take the held-out split
python report_heldout.py                    # the frozen tables from heldout_results.json
python plot_boundaries.py                   # figures/
python review_demo.py                       # human-review demo (read-only; no held-out)
```

- **Seeds:** pilots 100–101; A1 and A3 0–4; A2 200–209. Runs with the same command are byte-identical apart from `run_meta.json`; `test_q2.py` reruns two committed A1 runs and compares them.
- **Held-out:** `evaluate_heldout.py` refuses to run again while `heldout_results.json` exists. That is deliberate: held-out was evaluated exactly once.
- **Runtime:** each run takes about 3–4 s; the full set of 405 formal runs takes about 5 minutes on 9 workers.
