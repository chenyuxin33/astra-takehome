# Q3 finding: the loop loses model output at the parsing step, and the logs only count what survives

## Is the incumbent's number rational?

No, not as a score for new images. The VAE's −0.0051 is in-sample: it
reproduces 59% of each PUBLIC image's own noise. It scores −0.0346 on
HELD_OUT, worse than PCA. Full argument: `report.md` §3 and
`diagnostics/INCUMBENT_VERDICT.md`.

## The observation

The loop turns each provider response into a candidate in one step:
`evo/loop.py::extract_code`. It takes the **first** fenced code block, or
nothing if no closing fence comes back. Anything it rejects disappears. The
response text is not logged, and the run log counts only valid candidates.
That hides two failure modes I would not otherwise have seen.

1. **Sonnet 5 at the shipped `MAX_TOKENS = 2048` produced nothing usable.**
   - The one-call smoke `smoke_sonnet5_g1c1` was billed 2,048 output tokens
     (≈ $0.0232 estimated). Only **523 characters** of visible text came
     back, cut off mid-code at `for j in range` with no closing fence.
   - So `extract_code` returned None and the generation was "valid 0/1".
     The loop's own output shows only that.
2. **Haiku sometimes puts a one-line snippet in the first block.**
   - In 2 of 720 formal responses, both in `B_haiku_c8_r3` (sequences 29
     and 48), the first block was `p = (1.0 - rho) * …` and the full program
     was in the second block.
   - The extracted snippet fails at module level with `NameError: rho`, so
     a valid program was silently dropped.

## The evidence

- **Raw responses.** `safe_run.py` logs every raw response in
  `call_usage.jsonl`, which the shipped loop does not keep.
- **Classification.** `rejected_candidates.py` →
  `diagnostics/rejected_candidates_final/`. It classifies all 4 rejected
  responses out of 720:
  - two Haiku bugs comparing a complex number with `>` or `<`;
  - the two first-block extractions.
- **Re-scoring the lost programs.** The full programs in the later blocks
  would have scored −0.0378 and −0.0236 on PUBLIC. I executed them only after
  a clean static scan.
- **Reproduced.** `review_demo.py` replays sequence 29 from the saved log.

## What I tried, to break it

- **Did the extraction failures matter?** No. Neither lost program would
  have beaten its run's champion (−0.0130), so **no champion, and no A/B
  number, changed**. The failure is real but small here: 2 of 720 responses
  (0.3%).
- **Is it widespread for Haiku?** Not in this data. It appears in one run of
  ten and never in arm A. The data cannot say whether eight candidates per
  generation makes it more likely.
- **Is it tokenisation, not truncation?** For Sonnet, 523 characters would be
  roughly 150–200 tokens, far from 2,048, so tokenisation alone cannot
  explain the billed count.
- **Is it hidden reasoning?** That is the obvious explanation: reasoning
  tokens count against `max_tokens`. **It is unverified.** The shipped client
  discards any reasoning field, and I have exactly one sample. A provider-side
  cut-off or a different budget accounting would look the same in these
  logs.

## What I think is going on

The loop's interface assumes one complete program per response, inside the
output budget. When a model breaks that assumption, its work is silently lost
and still paid for. A model that thinks before answering spends its budget
before writing code. A model that shows a fragment first is parsed wrong.
Either way the loop reports a *search* result ("no valid candidate"), when
the problem is a *parsing* one.

To tell the Sonnet explanations apart, log the response's reasoning field and
finish reason. Then rerun one call with `EVO_REASONING` set, and one with a
larger `MAX_TOKENS`. If hidden reasoning is the cause, the visible text grows
with the budget. I did not make these probes; each would need approval.

## What I would do next

Make the loop log every raw response and its finish reason. Extract the last
block that defines both `encode` and `decode`, instead of the first block.
Then measure how many candidates each model loses under the old rule against
the new one.

---

| | |
|---|---|
| runs performed | 10 formal (5 per arm), 2 paid smokes, 2 no-key smokes ($0), 1 mock |
| total tokens | 2,936,665 formal + 5,730 smoke (provider-reported) |
| approximate spend | $6.0083 local estimate; provider-settled cost unknown |
| model used | `anthropic/claude-haiku-4.5`; one `anthropic/claude-sonnet-5` smoke call |
