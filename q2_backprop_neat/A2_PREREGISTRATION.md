# Q2 Gate A2: mechanism experiment, pre-registration

This document was written and committed **before any A2 run**. `analyze_a2.py` implements it exactly, including every metric, window, threshold, test and random seed. Any analysis that is not listed here is reported as **exploratory**. The analysis uses validation and fit data only. Held-out data is not read.

## Question

A1 showed a Lamarckian advantage over Baldwinian inheritance at a200x05, but only as exploratory evidence (seeds 0–4).

**Hypothesis (H_align):** writing refined parameters back into the genes they were refined for lets useful solutions accumulate across generations.

**Alternatives:**
- write-back changes how weight distances are distributed, whatever the alignment;
- the adaptive threshold responds to those distances;
- selection and topology effects;
- species fragment under the static threshold.

The A1 observations formed the hypothesis and are not counted as evidence for it. They were, at generations 15–29, mean over 5 seeds:
- **Adaptive threshold:** Lamarckian 7.3 / 5.4 / 3.1, Baldwinian 2.5 / 2.7 / 2.8 (xor / spiral / spiral3).
- **Homologous-weight distance component:** Lamarckian 0.68 / 0.89 / 0.31, Baldwinian 0.30 / 0.21 / 0.19.
- **Top-5 new-offspring unrefined fit accuracy:** Lamarckian 0.82 / 0.80 / 0.68, Baldwinian 0.71 / 0.69 / 0.67.

Both this metric and the mean over all new offspring were inspected on A1 before M1 was fixed.

## Design: 6 arms × 3 datasets × 10 seeds = 180 runs

Every arm shares this setup:
- a200x05: 200 steps × 5 genomes × 30 generations = exactly 30,000 steps;
- lr 0.1, λ = 0, no connection cap;
- datasets xor, spiral, spiral3;
- **seeds 200–209**, never used before (existing runs used 0–4 and 100–101).

Commands come from `bash formal.sh a2`. The run ID is `a2_{adapt|static}_{lamarck|baldwin|shuffled}_{dataset}_s{seed}`.

| arm | inherit | speciation | fitness evaluated on | written into the genome |
|---|---|---|---|---|
| AL / SL | lamarck | adaptive / static (T = 3.0) | θ_used | θ_used |
| AB / SB | baldwin | adaptive / static | θ_used | nothing |
| AS / SS | shuffled | adaptive / static | θ_used, unshuffled | refined genomes: a within-group derangement of θ_used; unrefined genomes: nothing |

**Comparisons each pair supports:**
- **AL − AB:** the total write-back effect.
- **AL − AS:** alignment. The selection signal, the refined-value multiset, the number of refined genomes and the budget are held fixed. Shuffling does change homologous-weight distances and therefore speciation, so **AS does not preserve Lamarckian speciation effects**. That confound is measured (P3b, P4a) and attacked through a second channel: the static arms.
- **Static arms:** the same contrasts with no threshold response, plus the crash outcome.

**The experimental unit is the run.** Runs are paired by (dataset, seed). Generations and genomes are never treated as replicates. All six arms of a (dataset, seed) share the generation-0 population and generation-0 evaluation, and the analysis asserts this.

## Shuffled write-back (`shuffle.py`)

For a refined genome:
- **Groups:** W is the enabled-connection weights in θ. B is the biases of the `eval_order` nodes, hidden and output pooled; they share one gene attribute, the same ±30 bounds and the same additive role.
- **The shuffle:** a uniform derangement in each group, by rejection sampling. A group of size 0 or 1 is left as it is and logged as trivial.
- **Generator:** `SeedSequence([0x53485546, run_seed, generation, genome_id])`. Neat's `random` and numpy's global state are never touched.
- **Untouched:** response and time constant are not in θ (fixed at 1.0 by the config, unused by the forward pass), so nothing is done to them. Disabled connections and unreachable nodes are untouched too.
- **Logged:** the permutations, `positions_moved`, `values_changed`, θ_used values, `theta_inherited` and `fit_acc_inherited`.

## Run metrics (window W = generations 15–29)

- **M1 — inherited pre-refinement performance.** Per generation, take the mean of the 5 highest unrefined fit accuracies among *new* genomes (IDs not evaluated in the previous generation, so elites are excluded). Average it over W. This uses the fit set and unrefined parameters.
- **M3 — distances.** Over the `speciation.csv` rows in W: the mean of `conn_weight_mean` (pair-mean homologous-weight component) and of `dist_mean` (pair-mean total). These are means only, and additive; the analysis asserts that the total equals the sum of component means. Medians are never mixed with means.
- **M4 — threshold and crashes.**
  - Adaptive: the mean committed threshold over W.
  - Static: whether the run crashed, the crash generation and the maximum species count.
- **M5 — champion validation accuracy.** This is selection-optimistic, equally in every arm.

## Statistics

- **Contrast A − B:**
  - per dataset, the mean of the paired differences over complete pairs;
  - **Δ** = the mean of the three dataset means.
- **95% CI:** stratified percentile bootstrap (seeds resampled within each dataset), 10,000 draws.
- **p:** one-sided paired sign-flip test of Δ, 100,000 draws.
- **Generator:** `SeedSequence([20261102, crc32(name)])`.
- **Holm correction** within each family.
- **Decision:**
  - **Supported:** Holm p < 0.05 and Δ ≥ δ.
  - **Falsified:** the CI upper bound is below δ.
  - **Inconclusive:** otherwise.
- **Per dataset:** Δ_d, sign counts and per-dataset CIs are always reported. "Heterogeneous" is flagged when a dataset's CI excludes 0 on the side opposite to Δ.

### Family 1 (confirmatory, adaptive regime)

| | prediction | metric | contrast | δ |
|---|---|---|---|---|
| H1 | refined parameters accumulate through inheritance | M1 | AL − AB > 0 | 0.02 |
| H2 | that accumulation needs the correct parameter-to-gene mapping | M1 | AL − AS > 0 | 0.02 |
| H3 | alignment improves the outcome | M5 | AL − AS > 0 | 0.02 |
| H4 | the A1 Lamarckian advantage replicates | M5 | AL − AB > 0 | 0.02 |

### Family 2 (mechanism and confounds)

| | prediction | metric / test | contrast | δ |
|---|---|---|---|---|
| P3a | write-back inflates homologous weight distances | M3 `conn_weight_mean`, adaptive | AL − AB > 0 | 0.05 |
| P4a | the adaptive threshold responds to write-back | M4 threshold | AL − AB > 0 | 0.25 |
| P4b_1 | static fragmentation: write-back raises the crash rate | exact one-sided McNemar on discordant (dataset, seed) pairs | SL vs SB | – |
| P4b_2 | shuffling raises it further | as above | SS vs SL | – |

- **P4b outcomes:**
  - **Supported:** Holm p < 0.05.
  - **Falsified:** the opposite one-sided p < 0.05.
  - **Not testable:** there are no discordant pairs.
  - **Inconclusive:** otherwise.
- **Two-sided estimates, no test:** AS − AL on M3 (both components, both regimes) and on the threshold. These measure the confound left in the alignment test.
- **Static regime, secondary:** SL − SB and SL − SS on M1 and M5, over **complete pairs only**, labelled **survivor-conditioned**, with n per dataset.

### Manipulation checks

- **Weak manipulation:** the mean fraction of refined-parameter positions moved in AS is below 0.5.
- **Functionally weak on a dataset:** the mean drop acc(θ_used) − `fit_acc_inherited` on that dataset is below 0.02. This may happen on xor if it is roughly symmetric under x↔y.

### Interpretation rule

- **Alignment supported in both regimes:** H2 and H3 supported, and the static complete-pair estimate SL − SS on M5 is above 0, with at least 5 complete pairs in every dataset.
- **Alignment supported in the adaptive regime only (threshold-response alternative not excluded):** H2 and H3 supported, but the static condition fails.
- **Alignment hypothesis rejected:** H3 falsified and H4 supported. The benefit doesn't depend on where the refined values are written.
- **A1 advantage not replicated:** H4 falsified. The mechanism results are then descriptive only.
- **Inconclusive:** any other combination.

**Caveat, even when alignment is supported:** AS may be hurt by its altered speciation rather than by misalignment as such. The static channel reduces this risk but cannot remove it.

**Descriptive only, never tested:**
- per-generation trajectories;
- refinement gain;
- share of refinement slots that go to carried-over elites;
- champion connection count.

## Failures, crashes and missing pairs

- **Static spawn-conflict crashes** (`RuntimeError: Configuration conflict: population size …`, exit 1) are outcomes. They are **never rerun or replaced**. Completion rate is reported per arm and dataset.
- **Adaptive exit 9** (species band unreachable) is also an outcome. The primary analysis uses complete pairs. A sensitivity analysis gives the failed run the lowest M5 observed on its dataset.
- **Any other failure** in either regime, or a missing run, stops the analysis (`analyze_a2.py --check-results` exits non-zero). It is then investigated as an infrastructure failure under CLAUDE.md.
- **Checks after the runs:** `audit_run.py --expect-static-crash --prefix a2_` checks every completed run and every crash record.

## Gate C

**Proposed:** all completed A2 champions enter the frozen held-out manifest as a separate group, "mechanism (descriptive)". Held-out results for A2 are a transfer check only. The mechanism conclusions above are drawn from validation.

No A2 run competes for the headline Q2 result or for the ≤ 6-connection result. Those selections are frozen at 84ed696. Crashed runs have no champion and are listed as absent.

## Commands

```bash
python analyze_a2.py --check-commands     # before running
bash formal.sh a2                         # only after explicit approval
python analyze_a2.py --check-results
python audit_run.py --expect-static-crash --prefix a2_
python analyze_a2.py                      # writes runs/a2_analysis.json
```
