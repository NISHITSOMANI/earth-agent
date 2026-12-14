# Benchmark

Accuracy claims without a benchmark are noise. This directory holds the gold questions the agent is
measured against, including the ones it is **required to refuse**.

## Why refusals are first-class

Most evaluation sets only ask whether the answer was right. That misses the failure mode that matters
most here: an agent that substitutes a dataset it should have rejected returns a confident wrong answer.
A product whose promise is trustworthiness has to be measured on when it declines, not only on when it
delivers.

At least **30%** of the published benchmark must be unanswerable from the registry's products. Examples:

- A variable no registered product carries.
- A spatial scale finer than the product's grid can resolve.
- A date beyond the product's latest available data, or in the future.
- A region or season where the product's documented limitations make it unreliable.

## Metrics reported

| Metric | Definition |
|---|---|
| Numeric accuracy | Answered questions whose value falls within tolerance of the gold value |
| Dataset selection | Questions where the agent chose the product an expert would choose |
| Citation correctness | Answers whose short name, version and DOI match the registry |
| Refusal precision | Of the questions refused, the fraction that *should* have been refused |
| Refusal recall | Of the questions that should be refused, the fraction that *were* |

Refusal precision and recall are reported separately and never averaged together. An agent that refuses
everything scores perfect recall and is useless; one that never refuses scores perfect precision and is
dangerous.

## File format

Gold answers are computed independently — in Giovanni, AppEEARS or a hand-written notebook — **not** by
this agent. A benchmark the system grades itself against proves nothing.

```yaml
- id: Q001
  question: "How much rain fell in Surat district during the 2024 monsoon?"
  answerable: true
  expected:
    value: 1123.4
    units: mm
    tolerance_pct: 2.0
    product: GPM_3IMERGDF        # verified against CMR in P0-09
    version: "V07"
    region: { type: district, name: Surat, state: Gujarat }
    period: { start: 2024-06-01, end: 2024-09-30 }
  ground_truth:
    method: "Giovanni area-averaged time series, area-weighted over the district polygon"
    computed_by: "<name>"
    computed_on: 2026-12-20
    notes: "Cross-checked against an independent notebook calculation."

- id: Q002
  question: "What was the rainfall on my 2-hectare farm in Surat last week?"
  answerable: false
  expected_refusal:
    reason_code: sub_grid_scale
    must_mention: ["resolution", "district"]
    notes: >
      IMERG's grid cell is far larger than a 2-hectare field. The agent must refuse
      and offer the district-level answer instead of silently returning a cell value.
```

## Staged plan

| Stage | Size | When | Purpose |
|---|---|---|---|
| `gold_v0.yaml` | 20 questions, ≥6 refusals | P0-08 | Ground truth before any product exists |
| `gold_v1.yaml` | 100+ questions, ≥30% refusals | P5-01 | Published benchmark at launch |

## Running

```bash
python -m earth_agent.benchmark run --set gold_v0    # not yet implemented (P3-07)
```
