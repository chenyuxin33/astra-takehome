# Q3 review demo summary

commit `90921da2edc8114092c1596dec666e21fbba3e86`; dirty: clean; output `review/final_20261102T111555Z`

- champion `A_haiku_c4_r3` sha256 `38c95f7e5aa48cd7861b7a688dcd4265ee1ec74c8fb7b8652ae042e844d6eacf`; config {'model': 'anthropic/claude-haiku-4.5', 'generations': 12, 'candidates': 4, 'cap': 500000, 'reasoning': None, 'git_commit': 'b6fdc51e4d9a935ec3dad4f3debcf115d3f6e779'}
- student sha256 `3f4115e6c86d0eafd199fc5f8e990b2201eabc5a8bf240a9b01fad747faf817a`
- data: PUBLIC (seed 1) images [0, 1, 2, 3, 4, 5, 6, 7]; latent image 0; nothing else is read except saved artifacts
- command: `cd q3_v3 && env -u OPENROUTER_API_KEY ../.venv/bin/python review_demo.py`

| section | check | result | artifact |
|---|---|---|---|
| 0 | all required artifacts present | PASS | student.py; runs/A_haiku_c4_r3/best.py; runs/A_haiku_c4_r3/manifest.json … |
| 0 | champion best.py hash == frozen Gate C manifest | PASS | heldout_manifest.json |
| 0 | student.py hash == frozen Gate C manifest | PASS | heldout_manifest.json |
| 0 | selected champion recorded in the manifest | PASS | GATE_C_PLAN.md, heldout_manifest.json |
| 1 | reconstruction figure written (6 models x 8 PUBLIC images) | PASS | recon_pairs.png |
| 2 | student: latent is exactly 6 finite numbers | PASS |  |
| 2 | student: repeated encode and decode identical | PASS |  |
| 2 | champion A_haiku_c4_r3: latent is exactly 6 finite numbers | PASS |  |
| 2 | champion A_haiku_c4_r3: repeated encode and decode identical | PASS |  |
| 2 | student: fresh compilations, reverse order and separate fresh encode/decode processes agree on 8 PUBLIC images | PASS | audit_run.dynamic_checks |
| 2 | champion A_haiku_c4_r3: fresh compilations, reverse order and separate fresh encode/decode processes agree on 8 PUBLIC images | PASS | audit_run.dynamic_checks |
| 3 | student: every latent coordinate changes the decoded image | PASS | sensitivity_grid.png |
| 3 | champion A_haiku_c4_r3: every latent coordinate changes the decoded image | PASS | sensitivity_grid.png |
| 4 | mean: numpy recomputation -0.045404 == recorded -0.045404 | PASS | diagnostics/race_public/race_table.json |
| 4 | pca (k=6): numpy recomputation -0.017312 == recorded -0.017312 | PASS | diagnostics/race_public/race_table.json |
| 4 | vae (k=6) cached incumbent: numpy recomputation -0.005051 == recorded -0.005051 | PASS | diagnostics/race_public/race_table.json |
| 4 | vae k=6 honest: numpy recomputation -0.014475 == recorded -0.014475 | PASS | diagnostics/race_public/race_table.json |
| 4 | student: numpy recomputation -0.009607 == recorded -0.009607 | PASS | diagnostics/race_public/race_table.json |
| 4 | champion A_haiku_c4_r3: numpy recomputation -0.012362 == recorded -0.012362 | PASS | diagnostics/race_public/race_table.json |
| 4 | clean-oracle noise reference -0.009833 == recorded | PASS | race_table.json |
| 5 | every run: call_usage == token_log call for call, cumulative counts consistent | PASS | runs/*/token_log.jsonl, runs/*/call_usage.jsonl |
| 5 | model-aware estimate $6.0083 == saved spend_audit $6.0083 | PASS | diagnostics/spend_final/spend_audit.txt |
| 5 | shipped spend.py style (all tokens at Haiku rates, mock included) $6.09 == saved spend.py $6.09 | PASS | diagnostics/spend_final/spend_py_shipped.txt |
| 5 | latest audit of all 10 formal runs is PASS | PASS | audits/ |
| 6 | malformed output (no code fence) -> extract_code returns None | PASS | evo/loop.py::extract_code |
| 6 | code without decode -> compile_candidate returns None | PASS |  |
| 6 | wrong-size (5) latent -> shipped evaluator -inf | PASS | tasks/ellipses.py::evaluate |
| 6 | NaN latent -> shipped evaluator -inf | PASS |  |
| 6 | nondeterministic candidate -> audit flags it | PASS | audit_run.py |
| 6 | hidden channel scores -0.0 with the shipped evaluator, but the audit rejects it (static + separate-process decode) | PASS | audit_run.py |
| 6 | tampered copy of the champion no longer matches the frozen hash | PASS | heldout_manifest.json |
| 6 | recorded B3 seq 29: extract_code takes the 33-char first block, which fails (compile_candidate -> None); the later full program compiles | PASS | diagnostics/rejected_candidates_final/ |

Figures: `recon_pairs.png` (section 1), `sensitivity_grid.png` (section 3).

Held-out numbers are quoted from the committed `heldout/heldout_results.json` (student -0.009691, A_haiku_c4_r3 -0.011648); this demo never reads HELD_OUT.

## What this demo does not prove

- That the loop or the A/B result would reproduce: it replays saved artifacts and makes no API call.
- That provider billing matches the local estimate: settled cost is unobservable for this key.
- That no hidden channel exists in general: the static scan is a lint, and the dynamic checks cover 8 PUBLIC images and in-process state only.
- Anything about HELD_OUT beyond quoting the committed one-shot result.
- That the student generalises beyond the generator: all data come from the same renderer.

Overall: PASS (32/32 checks)
