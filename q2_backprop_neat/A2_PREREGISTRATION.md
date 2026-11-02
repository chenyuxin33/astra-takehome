# Q2 Gate A2: mechanism experiment, pre-registration (Amendment 1)

**Status.** Amendment 1 was written and committed **before any A2 run**. It supersedes the version committed in `3009eea`; that text stays in history as `git show 3009eea:q2_backprop_neat/A2_PREREGISTRATION.md`. `analyze_a2.py` implements this document exactly. Any analysis that is not listed here is reported as **exploratory**. Held-out data is used only at Gate C (H3 and H4).

## What Amendment 1 supersedes (from 3009eea)

- **Static arms removed.** SL, SB and SS are gone, and with them the static crash experiment: P4b, every static crash-rate hypothesis, the survivor-conditioned static analyses, and the static branch of the interpretation rule. A2 is now **90 adaptive runs** (3 arms × 3 datasets × 10 seeds), not 180.
- **Confirmatory families redefined.**
  - The mechanism family is H1 and H2 on M1, available after A2.
  - The final-performance family is H3 and H4 on **held-out** accuracy, decided only at Gate C.
  - Validation accuracy (the former M5) is now an interim descriptive metric. It cannot support or falsify H3 or H4.
- **Tests change.** Every confirmatory hypothesis directly tests H0: Δ ≤ δ. The old rule (test Δ against 0, then compare the point estimate with δ) is withdrawn.
- **AS − AB added** as a planned secondary diagnostic. It comes with a destructive-shuffle caveat and a new interpretation table.
- **Failure policy changed.** A failed or missing cell makes the contrasts it affects inconclusive. The "failed run = dataset minimum" sensitivity analysis is withdrawn, so nothing is imputed.
- **Wording corrected.** The same validation-selection procedure is applied to every arm, but the size of the selection optimism need not be equal across arms.
- **Code superseded from `3009eea`:**
  - the static and 180-run parts of `formal.sh a2` and `analyze_a2.py`;
  - the A2 use of `audit_run.py --expect-static-crash`. The option stays in `audit_run.py`, but A2 no longer uses it.

**Unchanged:**
- the shuffled-inheritance implementation (`shuffle.py`, `main.py` at `b0dca18`);
- seeds 200–209, a200x05, lr 0.1, λ = 0, the 30,000-step budget, the adaptive speciation rule;
- M1's definition and window;
- the bootstrap and sign-flip machinery and its seeds;
- the narrowed generation-0 equality check.

## Question

**Hypothesis:** Lamarckian inheritance helps because refined parameters are written back to the genes they were refined for, which lets useful solutions accumulate across generations.

The experiment must separate this from nonspecific effects of write-back: altered weight scale, genome distance, species count, or the adaptive threshold's behaviour.

The A1 observations (seeds 0–4) formed this hypothesis and are exploratory only. At generations 15–29 they were:

| | xor | spiral | spiral3 |
|---|---|---|---|
| adaptive threshold, Lamarck | 7.3 | 5.4 | 3.1 |
| adaptive threshold, Baldwin | 2.5 | 2.7 | 2.8 |
| homologous-weight distance component, Lamarck | 0.68 | 0.89 | 0.31 |
| homologous-weight distance component, Baldwin | 0.30 | 0.21 | 0.19 |
| top-5 new-offspring unrefined fit accuracy, Lamarck | 0.82 | 0.80 | 0.68 |
| top-5 new-offspring unrefined fit accuracy, Baldwin | 0.71 | 0.69 | 0.67 |

Both this metric and the mean over all new offspring were inspected before M1 was fixed.

## Design: 3 arms × 3 datasets × 10 seeds = 90 runs

Every arm uses adaptive speciation (band 4–12, ×/÷1.2, T in [0.5, 100]), a200x05 (200 steps × 5 genomes × 30 generations = exactly 30,000 steps), lr 0.1, λ = 0 and no cap. Datasets are xor, spiral and spiral3. Seeds are **200–209**, never used before (existing runs used 0–4 and 100–101).

Commands come from `bash formal.sh a2`. The run ID is `a2_adapt_{lamarck|baldwin|shuffled}_{dataset}_s{seed}`.

| arm | inherit | fitness evaluated on | written into the genome |
|---|---|---|---|
| AL | lamarck | θ_used | θ_used |
| AB | baldwin | θ_used | nothing |
| AS | shuffled | θ_used, unshuffled | refined genomes: a within-group derangement of θ_used; unrefined genomes: nothing |

**The three paired contrasts:**
- **AL − AB:** the total effect of aligned write-back, relative to no write-back.
- **AL − AS:** the incremental effect of keeping the correct parameter-to-gene mapping.
- **AS − AB:** the effect of write-back once that mapping is destroyed, including any nonspecific or destructive effect of the shuffle.

AS − AB is needed to read AL − AS. If AS is worse than AB, the shuffle is destructive, and AL − AS may overstate the benefit of alignment.

**Pairing.** The experimental unit is the **run**. Runs are paired by (dataset, seed). Generations and genomes are never treated as replicates.

All three arms of a (dataset, seed) must share the generation-0 population and the pre-inheritance generation-0 evaluation fields:
- generation, genome ID, refined, steps;
- genotype hash before evaluation, θ_pre, θ_used;
- connections, nodes, output activation;
- fit accuracy and loss before and after refinement;
- penalty and fitness.

Post-inheritance fields and fields that exist only for the shuffled arm are not compared. A mismatch is an infrastructure failure: the analysis stops.

## Shuffled write-back (`shuffle.py`, unchanged)

For a refined genome:
- **Groups:** W is the enabled-connection weights in θ. B is the biases of the `eval_order` nodes, hidden and output pooled.
- **The shuffle:** a uniform derangement in each group, by rejection sampling. A group of size 0 or 1 is left as it is and logged as trivial.
- **Generator:** `SeedSequence([0x53485546, run_seed, generation, genome_id])`. Neat's `random` and numpy's global state are never touched.
- **Untouched:** response and time constant are not in θ (fixed at 1.0, unused by the forward pass), so nothing is done to them.
- **Logged:** the permutations, `positions_moved`, `values_changed`, θ_used values, `theta_inherited` and `fit_acc_inherited`.

## Metrics (window W = generations 15–29)

- **M1 — inherited pre-refinement performance.** Per generation, take the mean of the 5 highest unrefined fit accuracies among *new* genomes (IDs not evaluated in the previous generation, so elites are excluded). Average it over W.
- **Held-out accuracy (Gate C only).** Each run's champion is chosen on validation only (`selection.json`, frozen before Gate C). It is evaluated **once** on the provided held-out split.
- **Diagnostics,** each a per-run mean over the `speciation.csv` rows in W:
  - `conn_weight_mean`: the pair-mean homologous-weight component;
  - `dist_mean`: the pair-mean total genome distance; the analysis asserts it equals the sum of the component means;
  - committed adaptive threshold;
  - committed species count.

  Also per run:
  - champion connection count;
  - AS only: shuffle manipulation strength (the share of refined-parameter positions moved);
  - AS only: fit accuracy before minus after the shuffled write-back (θ_used vs `fit_acc_inherited`).
- **Validation accuracy (interim, descriptive).** The same validation-selection procedure is applied to every arm, but the size of the selection optimism need not be equal across arms.

## Statistics

- **Contrast A − B:**
  - per dataset, the mean of the paired differences;
  - **Δ** = the mean of the three dataset means.
- **95% CI:** stratified percentile bootstrap (seeds resampled within each dataset), 10,000 draws.
- **Confirmatory test of "Δ > δ"**: a direct test of **H0: Δ ≤ δ**, by a one-sided paired sign-flip test of (differences − δ), 100,000 draws.
- **Generator:** `SeedSequence([20261102, crc32(name)])`.
- **Holm correction** within each family.
- **Decision:**
  - **Supported:** the Holm-adjusted p < 0.05, i.e. H0: Δ ≤ δ is rejected.
  - **Falsified:** the 95% CI upper bound is below δ.
  - **Inconclusive:** otherwise. A point estimate above δ without enough evidence is **not** supported.

### Mechanism family (after A2; Holm over H1 and H2)

| | hypothesis | metric | contrast | H0 | meaning if supported |
|---|---|---|---|---|---|
| H1 | Δ > 0.02 | M1 | AL − AB | Δ ≤ 0.02 | aligned write-back improves inherited pre-refinement performance |
| H2 | Δ > 0.02 | M1 | AL − AS | Δ ≤ 0.02 | the accumulated benefit depends on keeping the correct mapping |

### Final-performance family (Gate C only; Holm over H3 and H4)

| | hypothesis | metric | contrast | H0 |
|---|---|---|---|---|
| H3 | Δ > 0.02 | held-out accuracy | AL − AS | Δ ≤ 0.02 |
| H4 | Δ > 0.02 | held-out accuracy | AL − AB | Δ ≤ 0.02 |

Before Gate C, H3, H4 and every verdict that depends on final performance are reported as **`pending_heldout`**. After held-out results are read, no model, arm, hyperparameter or analysis choice may change.

### Planned secondary analyses (not confirmatory)

- **AS − AB** on M1, and on held-out accuracy at Gate C: a paired estimate and 95% CI.
  - **Destructive caveat:** raised when its point estimate is below 0.
  - **"Materially worse":** the point estimate is ≤ −0.02, or the CI upper bound is below 0.
- **P3a and P4a** are retained as secondary tests because they quantify the nonspecific write-back channel. They use the same direct δ-null tests, Holm over the two, and do not enter the verdict.
  - P3a: AL − AB on homologous-weight distance, δ 0.05.
  - P4a: AL − AB on the adaptive threshold, δ 0.25.
- **Diagnostic estimates** (estimate and CI, no test) for AL − AB, AL − AS and AS − AB on every diagnostic and on interim validation accuracy. They quantify residual speciation confounding and destructive-shuffle confounding. The run stays the unit throughout.

### Interpretation table (applied in this order)

| outcome | condition |
|---|---|
| pending final performance | before Gate C: H1/H2 are reported, H3/H4 = `pending_heldout` |
| A1 advantage not replicated | H4 falsified |
| strongest support for aligned accumulation | H1, H2, H3 and H4 supported, and AS is not materially worse than AB (on M1 or held-out) |
| adaptive alignment evidence with a destructive-control caveat | H1 and H2 supported (H3/H4 may be), but AS is materially worse than AB; AL − AS may partly reflect damage done by the shuffle |
| write-back helps but the mapping is not demonstrated | AL exceeds AB (H1 or H4 supported), but AL does not exceed AS (neither H2 nor H3 supported) |
| inconclusive | all other cases |

Every report also states:
- **Speciation alternatives are not excluded.** Even under adaptive speciation, shuffled inheritance may change genome distances and downstream selection. The measured diagnostics are reported, not assumed away.
- **When AS is below AB:** the shuffle is destructive, and AL − AS may overstate the benefit of alignment.

## Failures and missing runs

- **Inconclusive contrasts.** Any missing run, or any failed run (whatever its exit code), makes every confirmatory contrast involving its arm **inconclusive**.
- **No imputation.** Nothing is replaced by the lowest observed score or any other made-up value.
- **Complete-pair estimates** may be reported descriptively, with the number of pairs shown.
- **No silent reruns.** A failed cell keeps its failure record. Any rerun needs explicit approval, and is allowed only for a documented infrastructure failure, as CLAUDE.md requires.
- **Never declared successful while incomplete.**
  - `formal.sh a2` exits non-zero if any run failed or left no result.
  - `analyze_a2.py --check-results` exits 0 only when all 90 runs completed and generation 0 agrees.
  - `analyze_a2.py` reports any failed or missing cell under this policy, writes `a2_status: incomplete` and exits non-zero.

## Gate C

All 90 A2 champions (validation-selected, frozen) enter the held-out manifest **as the final-performance family**. Each is evaluated once, and H3, H4 and AS − AB on held-out are decided by `analyze_a2.final_family`. The headline Q2 result and the ≤ 6-connection result stay as frozen at `84ed696`; no A2 run competes for them.

## Commands

```bash
python analyze_a2.py --check-commands     # before running
bash formal.sh a2                         # only after explicit approval
python analyze_a2.py --check-results
python audit_run.py --prefix a2_
python analyze_a2.py                      # writes runs/a2_analysis.json
```
