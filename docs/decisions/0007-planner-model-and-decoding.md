# 7. Planner model: qwen3.5:2b under Apache 2.0, with native schema decoding

- **Status:** Accepted
- **Date:** 2026-12-14
- **Phase:** P0-07
- **Evidence:** [Phase 0 research findings §5](../research/phase0-findings.md)

## Context

A bake-off on this machine initially recommended `qwen2.5:3b-instruct`, which was already installed and
scored 12/12 on a sample question set. Adversarial checking dismantled that recommendation on two
independent grounds.

**Licence.** `/api/show` returns **"Qwen RESEARCH LICENSE AGREEMENT"** for `qwen2.5:3b-instruct`.
Qwen2.5-3B is one of the sizes Alibaba withheld from Apache 2.0, and a research licence restricts
commercial use. `qwen3.5:2b-q4_K_M`, already on the same machine, is **Apache License 2.0**.

**The benchmark was invalid.** It graded six fields, not seven — `baseline` was omitted from the grading
list, so "12/12 on all 7 fields" was really 12 × 6. `baseline` is exactly what the ten-year-average
feature depends on, and the recommended model gets it wrong (returns `2021-2022` where its own prompt
requires `2012-2021`). The test set was also n=12, self-authored, with few-shot examples drawn from the
same distribution as the test items — training on the test set. At n=12, 12/12 has a 95% lower bound near
74% and cannot distinguish a 100% model from an 80% one.

The latency case collapsed too: re-run under slightly better memory conditions, every figure moved by
3.6–4× (mean 8.0 s not 28.9 s; cold start 3.99 s not 33.86 s). The claimed 45% penalty for constrained
decoding does not exist — constrained measured *faster* than unconstrained.

## Decision

1. **Use `qwen3.5:2b-q4_K_M`** (Apache 2.0). Licence-clean, already installed, no download needed.
2. **Constrain with Ollama's native `format` parameter**, passing the JSON Schema directly. Ollama's
   runner is llama.cpp, so `format` *is* GBNF. Add no grammar library: Outlines, LM Format Enforcer and
   XGrammar are logit processors Ollama cannot expose, and they would force us off Ollama for no benefit
   on a flat schema.
3. **Four non-negotiable runtime settings**, each measured:
   - `"think": false` — thinking mode turned one query into 468.7 s with empty output.
   - `keep_alive: -1` plus a startup warm-up.
   - A hard `num_predict` cap and a wall-clock timeout — the real guard against a runaway generation
     blowing the latency budget.
   - Compact, non-pretty JSON output.
4. **A post-hoc validator is mandatory.** Schema enforcement guarantees *shape* and says nothing about
   *meaning*. The validator checks `start_date <= end_date`, that `baseline` parses and ends the year
   before the query year, and that the region resolves against the real district gazetteer.
5. **Rules-first, model-fallback stands** — but for reliability and the ability to run with no model at
   all, not for the 4× speed claim, which did not survive. The rule parser must emit `baseline`; as
   prototyped it does not, so an "accept when every field is filled" gate could never accept an anomaly
   query.
6. **A richer system prompt is the main accuracy lever.** Prompt caching makes a long fixed prompt nearly
   free after the first call, so "keep the prompt short" is the wrong instinct here.

## Alternatives considered

- **`qwen2.5:3b-instruct`** — rejected on licence, and its accuracy advantage was an artifact.
- **7B dense models** — ruled out by RAM: ~5.0–5.4 GB resident against ~2.6 GB observed free.
- **`granite4:7b-a1b-h`** (4.2 GB, ~1B active, Apache 2.0) — the most interesting untested option, since
  an MoE activating ~1B parameters could give 7B-class accuracy at 1B-class speed. Worth benchmarking on
  AC power. Not adopted now because it is unverified on this hardware.

## Measured on the held-out set (2026-12-14)

`qwen3.5:2b-q4_K_M`, 22 of 24 questions (the run was stopped early), on AC power with 1.83 GB free RAM,
grading **all seven fields**:

| | |
|---|---|
| **Exact match (7/7 fields)** | **11/22 — 50%** |
| Latency | min 16.1 s, **median 28.5 s**, max 50.8 s |
| Total model time | 658 s for 22 questions |

Field-level failures:

| Field | Failures |
|---|---|
| `operation` | **5** |
| `baseline` | **4** |
| `start_date` | 3 |
| `end_date` | 3 |
| `region_type`, `region`, `variable` | 1 each |

**`operation` and `baseline` account for 9 of the 18 field errors** — exactly the two fields the earlier
bake-off's harness failed to grade properly. The failures cluster on anomaly phrasings ("compare with
normal", "the normal of the previous 20 years", "hotter than usual") and on distinguishing a time series
from an aggregate ("through September", "minimum temperatures through December").

**This does not meet the ≥80% gate in G0, and it is not close.** Two conclusions follow:

1. **The model cannot be the primary planner.** At 50% all-field accuracy, half of all answers would carry
   a wrong period, operation or baseline — and a wrong baseline silently distorts every anomaly, which is
   the product's headline feature.
2. **A median of 28.5 s makes the latency budget untenable** even if accuracy improved. That is roughly
   half the 60-second end-to-end budget consumed before any NASA data is touched. Measured under memory
   pressure (1.83 GB free against a 1.9 GB model), so it is pessimistic — but not by the factor that
   would be needed.

This confirms, from measurement rather than inference, the decision already taken in
[ADR 0008](0008-hosting-and-commercial-posture.md): **the deterministic parser is the production
planner**, and the model is at best a fallback for phrasings the rules miss. P3-03 is correctly scoped
as the production path rather than an optimisation.

A caveat worth stating plainly: the two most-failed fields are also the two most *rule-shaped*.
"The N-year average ends the year before the query" is a mechanical rule a parser gets right every time
and a 2B model gets wrong four times in 22. That is an argument for the rules, not against the schema.

## Consequences

- **Unverified:** every measurement was taken on battery under memory pressure. P0-07 is not closed until
  both models are re-benchmarked on AC power, with a harness that grades all seven fields against a
  held-out question set written by someone other than the harness author.
- The model is a development and demo tool. It cannot run in production on free hosting — see
  [ADR 0008](0008-hosting-and-commercial-posture.md).
- `qwen3.5:2b` carries a `vision` capability that is dead weight for a text-only JSON task. Its cost in
  load time and resident memory has not been isolated.
- Set `OLLAMA_NUM_PARALLEL` and `OLLAMA_MAX_LOADED_MODELS` deliberately: two models were observed
  resident simultaneously on a machine with ~2.6 GB free.
