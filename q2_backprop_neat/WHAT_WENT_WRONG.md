# Q2: what went wrong (running log for report.md §8)

Entries are added when the problem is found and kept as they were written. The earlier problems (runner bugs, the pilot 2 static-speciation crash, shared class attributes, the packaging warning, and others) are recorded in the commit history and in `runs/PILOTS.md`. They will be written up in `report.md`.

## A test loaded the real held-out arrays before Gate C (found at Gate C preparation, 2026-11-01)

**What happened.**
- From `d8354d1` onwards, every run of `test_q2.py` called `datasets.get_dataset("spiral")` and kept the real held-out input and label arrays. The test used them for two things:
  - to assert that no held-out point appears in the train split;
  - to print the held-out size.
- It computed no champion prediction and no performance metric.
- Training, hyperparameters, champion selection and reporting choices never used held-out data.

**How it was missed.**
- The test's own guard ("only `datasets.py` / `evaluate_heldout.py` name the held-out arrays") skipped the test files, `test_q2.py` included. So the guard could not see the one place that broke its rule.
- The Gate C report then said held-out data "has not been loaded". That was not literally true.

**How it was found.** The user's review of the Gate C report.

**What was done.**
- The overlap assertion was removed from `test_q2.py`. The split recipe is now checked through `datasets.py`'s own constants.
- The same assertion now runs once inside `evaluate_heldout.py`. It runs after every pre-evaluation check and before any prediction, together with a check that the held-out size equals the manifest's. A failure writes `heldout_failure.json`, and no prediction is made.
- The guard now scans every `.py` file, tests included.
- The access is recorded in `heldout_manifest.json` under `heldout_access_evidence.disclosure`. The manifest's evidence was superseded, with membership, selections, rules and data unchanged and the old manifest's sha256 recorded.
- Wording that claimed held-out data was never loaded or untouched was corrected.

**What remains true and is disclosed.** `datasets.get_dataset` is the frozen scaffold, unchanged since `d49f304`. Every call generates the whole dataset and returns all four arrays. `splits.py` keeps the train arrays and discards the held-out arrays without inspecting them. Avoiding that would mean editing `datasets.py`, which the assignment forbids.
