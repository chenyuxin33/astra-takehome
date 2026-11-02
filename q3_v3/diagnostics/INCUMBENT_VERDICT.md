# Is the incumbent VAE's −0.0051 rational? (free-phase diagnostic, provisional)

Sources: `diagnostics/incumbent/` (first run) and `diagnostics/incumbent_r2/`
(same script plus a tolerance check on retraining; the model tables of the two
runs are byte-identical). Script: `incumbent_diagnostic.py`. Seeds: `splits.py`.
HELD_OUT was not used.

## Claim

The −0.0051 is a correct number for what it measures: **reconstruction of the
128 images the VAE was trained on**. It is not a plausible score for a
six-number model on *new* images from this generator. About 0.59 of each
PUBLIC image's own noise is reproduced. That is memorisation, not shape
encoding.

## Evidence for

| measurement | score (−MSE vs noisy) | MSE vs clean | κ (noise reproduced) |
|---|---|---|---|
| oracle: true clean image, PUBLIC | −0.00983 | 0 | 0 |
| cached VAE, PUBLIC (in-sample) | **−0.00505** | 0.00679 | **+0.588** |
| cached VAE, PUBLIC ellipses + new noise (5 draws) | −0.0272 (−0.0278 … −0.0268) | 0.0176 | +0.021 |
| cached VAE, fresh images (seed 400) | −0.0346 | 0.0252 | +0.026 |
| cached VAE, fresh images (seed 300, validation) | −0.0349 | 0.0253 | +0.025 |
| honest VAE: same config, trained on 2048 fresh images (seed 100) → PUBLIC | −0.0145 | 0.0051 | +0.023 |
| honest VAE → validation (seed 300) | −0.0143 | 0.0046 | +0.018 |
| replica: same config trained on a different 128 images (seed 101), in-sample | −0.0051 | 0.0069 | +0.590 |
| replica → PUBLIC | −0.0361 | 0.0267 | +0.020 |
| same protocol, latent k = 2, PUBLIC in-sample | −0.0105 | 0.0073 | +0.338 |

- **Below the floor.** The cached score beats the oracle, which knows each
  PUBLIC image's true parameters, by 0.0048. The only way to do that is to
  reproduce the image's own noise. κ = 0.588 measures that directly.
- **Falls apart with new noise.** On the same clean ellipses with new noise,
  κ drops to 0.02 and the score to −0.027. Even the error against the clean
  images gets 2.6× worse (0.0068 → 0.0176). The model also learned PUBLIC's
  specific shapes, not just its noise.
- **Comes from the protocol, not from PUBLIC.** The same training recipe on a
  disjoint 128-image set reproduces the effect almost exactly (−0.0051,
  κ = 0.59), then scores −0.036 out of sample.
- **Fits the parameter count.** 34,316 parameters against 32,768 target values.
  With only **two** latent numbers the same recipe reaches −0.0105 in-sample,
  which is the Bonus tier. An honest two-parameter description of
  six-parameter images cannot do that.
- **The rational learned number** for this architecture is about **−0.0143 to
  −0.0145** (honest VAE, κ ≈ 0.02, close to the ≈ 6/256 = 0.023 that any
  per-image six-parameter fit absorbs). That is 0.0045 above the floor.

## Evidence against, and caveats

- **The number is not a bug.** The shipped evaluator and an independent
  vectorised recomputation agree (−0.005051 both). Retraining from seed 0 is
  deterministic here and matches the cache to 7e-15 (not bit-for-bit, so
  probably platform floating-point drift; the README's "identical weights"
  holds to tolerance, not bitwise), with the same score.
- **Six real numbers have unbounded capacity.** Nothing in the task stops a
  decoder from storing per-image detail. "Below the floor" is impossible for
  a model that generalises, but not for a fixed, known image set. So the
  verdict is about generalisation, not arithmetic.
- **The honest VAE is a single configuration, with no tuning and one seed.**
  A better-trained VAE could get closer to the floor. That would not change
  the memorisation conclusion, which rests on κ and on the out-of-sample
  collapse.

## What follows (proposal)

- **On PUBLIC, every model fitted to PUBLIC is scored in-sample:** the VAE, PCA
  and the mean image. Loop champions are selected on PUBLIC too. I will report
  fresh-validation (seed 300) scores alongside PUBLIC for every entry in the
  race.
- **−0.0051 is not a target a generalising model should chase.** The floor
  on PUBLIC is −0.00983, and Bonus (−0.0105) means MSE against the clean
  images of about 0.0007 or less.
