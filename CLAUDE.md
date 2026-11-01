# ASTRA Take-Home: Agent Working Agreement

This repository is an experimental submission, not just a coding task. Correctness,
reproducibility, budget compliance, and an honest record of failures matter more than
finishing quickly. Follow this agreement in every session without waiting for the user
to repeat it.

## 1. Start-of-session protocol

Before changing code or starting a run:

1. Read `README.md`, `QUESTIONS.md`, this file, and the relevant question's report.
2. Inspect `git status`, recent commits, existing run directories, and current logs.
3. Preserve all existing and untracked runs. Never overwrite, rename, delete, or
   retroactively edit a run or its logs.
4. State what is already completed, what is only planned, and what remains unverified.
   Never describe a background job, planned command, or partial result as completed.
5. Identify the exact hypothesis or failure mode the next action tests.

## 2. Evidence standard

Treat every important claim as a hypothesis until it has direct evidence. For each
claim, record:

- the claim;
- the artifact or command that supports it;
- an independent or adversarial check that could disprove it;
- remaining uncertainty.

Do not use "looks correct", "should work", a plot alone, or a successful exit code as
proof. Prefer machine-checkable comparisons, per-episode/per-seed outputs, assertions,
and non-zero exits on failed invariants.

When reporting an experimental result, always distinguish:

- shaped fitness from raw task score;
- training from validation from held-out performance;
- a single seed from a distribution over seeds;
- a provisional result from a final result;
- observed evidence from a proposed mechanism.

## 3. Mandatory checkpoints

Continue autonomously through small diagnostics and smoke tests, but stop and ask the
user for approval at these gates:

### Gate A: before a formal/full-budget experiment

Provide a compact preflight report containing:

- hypothesis and comparison arms;
- exact commands, seeds, budget, expected duration, and expected API cost;
- commit hash and dirty/untracked state;
- primary metric and selection rule fixed in advance;
- training, validation, and held-out seed ranges;
- smoke/regression tests already passed;
- known risks and the files the run will create.

Do not start the formal run until approved. Approval applies only to the described
experiment; material changes require a new checkpoint.

### Gate B: after changing evaluation, selection, budget handling, or metrics

Before more formal runs, provide:

- a minimal diff or commit containing only the fix;
- a regression test that reproduces the old failure;
- the same test passing after the fix;
- proof that no forbidden budget file or historical log changed;
- all fallback/error paths and whether they fail loudly.

Do not validate experimental infrastructure solely with the code path being tested.
Use a small independent recomputation where practical.

### Gate C: immediately before final held-out evaluation

Freeze and report:

- selected champion and why it was selected;
- run ID, config, seed, exact command, and commit hash;
- validation result used for selection;
- exact held-out seeds and proof they were not used earlier;
- the command that will run the one final held-out evaluation.

Wait for approval. After seeing held-out results, do not change champion, tune the
method, or rerun for a better number. A rerun is allowed only for a documented
infrastructure failure that did not reveal usable outcome information.

### Gate D: before tagging, packaging, or declaring a question complete

Run the question audit and list every required deliverable with its artifact path.
Provide the human-review demo described below. Report missing or provisional items
plainly. Wait for approval before adding final tags or packaging the submission.

## 4. Experimental discipline

- Keep training, validation, and held-out seeds disjoint. Save the actual seeds, not
  only their intended ranges.
- Use validation for model selection. Touch held-out data only after the method and
  champion are frozen.
- Keep controls identical except for the variable named in the comparison. Verify
  identity programmatically rather than by visual inspection.
- Use multiple seeds when drawing conclusions about a stochastic method. Report
  individual results and spread, not only the best run or average.
- Save the exact command, config, dependency versions, git commit, seed, budget
  summary, and relevant environment information for every formal run.
- Log raw task metrics even when optimizing shaped fitness. Never present shaped
  fitness as task performance.
- Inspect behavior as well as scalar score. Explicitly look for reward hacking,
  stalling, leakage, memorization, invalid state carry-over, and timeout exploits.
- Calibrate new shaping terms against simple baselines or hand-written policies before
  spending a formal budget.
- If a result is surprising, first test the measurement and selection pipeline before
  inventing a mechanism.

## 5. Budget and failure rules

- Never edit the budget enforcement files or historical budget logs named in the
  assignment.
- Account for evaluation, champion selection, retries, and worker imbalance—not only
  training—in budget planning.
- Check both global and per-worker limits where the scaffold enforces both.
- Never silently fall back to a weaker selection rule, metric, model, seed set, or
  execution mode. Write an explicit failure artifact and exit non-zero.
- Broad exception handlers must re-raise after recording diagnostic context unless the
  recovery behavior was explicitly approved and is part of the experiment design.
- Preserve failed and unproductive runs; they are evidence and belong in the report.
- Before any paid Q3 call, report current spend, estimated incremental cost, and the
  purpose of the run, then wait for approval.

## 6. Code and run verification

For changes to episode execution, evaluation, or champion selection, test at least:

1. same policy + same seed gives identical per-episode output;
2. different seed ranges do not overlap;
3. replay, training, and evaluation use the same action mapping and config;
4. an independent sequential evaluation agrees with the main evaluator on a small
   fixed seed set;
5. raw rewards are accumulated correctly and are not replaced by shaping terms;
6. reset clears every relevant environment and opponent state;
7. budget accounting includes all phases and remains within every enforced cap;
8. the saved champion is exactly the candidate chosen by the recorded selection
   results;
9. expected artifacts exist and contain data before a run is called successful;
10. failed selection/evaluation produces a visible error and cannot emit a seemingly
    valid final champion.

Prefer a reusable audit script that exits non-zero when an invariant fails. Its output
must include the run ID, commit, checks performed, and exact failure reason.

## 7. Git and artifact policy

- Make small commits organized by one logical purpose. Do not combine an
  infrastructure fix, formal results, and report rewrite in one opaque commit.
- Before each commit, show the changed files, tests run, unresolved assumptions, and
  whether run artifacts are included.
- Do not rewrite history, squash away the investigation, or alter earlier run data.
- Tag the actual historical commit requested by the assignment, but only after
  verifying that it really corresponds to the claimed milestone.
- Reports must cite run IDs and artifact paths so every number can be traced back to
  logs and code.

## 8. Q1-specific acceptance checks

For every final Q1 run, verify and report:

- `selection.json` exists and has an explicit successful status;
- `hall_of_fame.csv` exists and contains the expected distinct candidates;
- no warning or code path fell back to highest training fitness;
- total environment steps are at most 100,000,000;
- every worker stays within its enforced per-process cap;
- selection and re-evaluation steps are charged to the budget;
- the champion file matches the recorded fresh-seed selection winner;
- validation results are raw scores on fresh seeds;
- population curves contain both raw and shaped metrics;
- replay behavior agrees with quantitative behavior statistics;
- the final reported number is mean raw score with a 95% interval over exactly 100
  fresh held-out-seed episodes.

For the current champion-selection budget bug specifically, preserve `fullJ` and
`fullK` unchanged as evidence. Before launching replacement full-budget runs, stop at
Gate B with the minimal fix, a low-budget regression test, headroom derivation, proof
that all fallback paths fail loudly, and an audit of global and per-worker budgets.

## 9. Human-review demos

Each question must include a small, read-only review demo for the user. The demo is a
verification aid, not a second implementation of the project. It must:

- run from one documented command in at most a few minutes on a laptop;
- use fixed diagnostic/validation seeds and never touch final held-out data;
- never train, mutate, overwrite, or select a new champion;
- write outputs to a new review directory or a temporary directory;
- show both a successful path and at least one intentional failure/invariant check;
- print the run ID, champion hash, config, git commit, seeds, and commands used;
- produce a short `review_summary.md` that maps each visible result to the underlying
  artifact and states what the demo does *not* prove;
- exit non-zero if a required artifact or invariant is missing;
- be runnable by the user without editing source code.

Before presenting a demo, run it once and provide the exact command, approximate
runtime, expected output, and cleanup instructions. Do not claim that a demo proves
the whole system correct; identify the limited invariants it checks.

### Q1 human-review demo

Provide one command, preferably through `q1_slimevolley/review_demo.py`, that:

1. prints the network-output-to-action truth table and demonstrates left/right/jump
   movement for fixed actions;
2. runs the same policy and seed twice and shows identical reward, length, and
   behavior statistics;
3. evaluates the saved champion sequentially and through the production evaluator on
   the same 5-10 diagnostic seeds, then asserts per-seed equality;
4. verifies training/validation/held-out seed disjointness without evaluating held-out;
5. audits `selection.json`, `hall_of_fame.csv`, champion identity, global budget, and
   per-worker budget, and fails if selection used a fallback;
6. generates a short champion GIF or frame sheet plus a behavior table containing raw
   score, episode length, returns, touches, and longest possession;
7. compares the champion with random and the hand-written heuristic on the same small
   diagnostic seed set, clearly labelling this as a sanity check rather than a final
   performance estimate;
8. demonstrates the fixed selection failure mode with a cheap regression test: the
   old condition is reproduced or simulated, and the current code fails loudly rather
   than emitting a plausible champion.

The Q1 demo must use raw reward for comparisons and display shaped components only in
separate columns.

### Q2 human-review demo

Provide one command that:

1. shows loss/accuracy before and after a few charged gradient steps on a fixed genome;
2. prints parameter hashes before refinement, after refinement, and after inheritance;
3. visibly distinguishes Lamarckian write-back from Baldwinian non-write-back;
4. verifies the charged step count against the requested gradient steps;
5. renders one decision boundary and reports enabled connection count and complexity
   penalty components;
6. includes an intentional over-budget or inheritance-invariant test that fails
   visibly and cheaply.

### Q3 human-review demo

Provide one command that uses only local/public data and no paid API calls, and:

1. shows original/reconstruction image pairs for mean, PCA, VAE, the student model,
   and a saved loop champion;
2. prints the six-number latent code and verifies deterministic encode/decode output;
3. perturbs each latent coordinate and produces a visual sensitivity grid;
4. independently recomputes a small public-set score table;
5. audits run/token logs and reconciles them with the spend summary;
6. shows that malformed output, a latent code of the wrong size, or nondeterministic
   behavior is rejected visibly without making an API call.

## 10. Checkpoint response format

At a mandatory gate, end with this concise structure:

```text
CHECKPOINT: <A|B|C|D> — <name>
Completed: <facts only>
Evidence: <commands and artifact paths>
Failed/uncertain: <open issues>
Proposed next action: <exact command and expected cost/budget>
Approval needed: <one precise question>
```

The goal is not to claim certainty. The goal is to make errors detectable, keep their
effects contained, and leave an auditable record of how conclusions were reached.
