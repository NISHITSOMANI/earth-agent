# 3. The model plans, tested code computes

- **Status:** Accepted
- **Date:** 2026-12-14
- **Phase:** P0-11
- **Supersedes:** the PRD's sandboxed-code-execution architecture (PRD §6.2 step 4)

## Context

The PRD specifies that the language model writes Python which then runs in an isolated sandbox, and that
only numbers from executed code may appear in an answer. The goal is right. The mechanism does not fit
the constraints that have since been established:

- The model runs **locally on a CPU** (Intel i7-1355U, 15.7 GB RAM, no GPU). Models that fit in that
  envelope are roughly 3B–7B parameters at 4-bit quantisation. Code generation quality at that size is
  not good enough to trust with `xarray` indexing, unit handling and fill values.
- Generating a full analysis script costs hundreds of output tokens. On CPU that is slow enough to
  threaten the 60-second answer requirement (U1) before any data is touched.
- Hosting is **free-tier only**. Running untrusted generated code requires a sandbox (gVisor, Firecracker)
  that no free tier provides.

## Decision

v1 uses a **tool-based architecture** instead of code generation:

1. The model's only output is a small JSON object conforming to a fixed query schema — variable, region,
   region type, date range, operation, baseline. Roughly 100 tokens, produced under constrained decoding
   so the output is always schema-valid.
2. A library of **vetted, unit-tested analysis functions** in `earth_agent.engine` computes every number.
3. The re-runnable notebook is **generated from templates** parameterised by the same query object, and a
   test asserts that executing it reproduces the number exactly.
4. A **number guard** rejects any answer containing a figure not present in the computed results.

## Alternatives considered

- **Keep sandboxed code generation.** Rejected for v1: the model is too small, CPU inference too slow, and
  no free host can isolate generated code safely. Revisit if a capable hosted model and a safe execution
  environment both become available (v1.5 backlog).
- **Let the model write code with no sandbox.** Rejected outright. Executing model-written code from
  public users without isolation is a remote code execution vulnerability.

## Strengthened by measurement (2026-12-14)

This ADR argued the model was not good enough to be trusted with analysis code, from reasoning about its
size. The Phase 0 benchmark measured it on a far easier task — translating a question into seven fields
of structured JSON, with no code involved — and it scored **11/22 (50%)**, with a 28.5 s median
([ADR 0007](0007-planner-model-and-decoding.md)).

If a 2B model gets half of a constrained translation wrong, trusting it to write correct `xarray`
indexing, unit handling and fill-value masking was never realistic. The argument here was right, and the
margin is larger than it assumed.

## Consequences

- **Better:** the "never state an uncomputed number" rule becomes a property of the architecture rather
  than a prompt instruction. There is no sandbox to secure, and answers are faster and far more
  deterministic. Every supported operation has a test.
- **Worse:** the product can only answer question types present in the tool library. New analyses require
  code, not prompting. This matches the plan's "narrow and reliable beats broad and flaky" principle, and
  makes honest refusal (rule 3) load-bearing rather than optional.
- A deterministic rule-based parser handles common question patterns with no model call at all, which is
  both faster and more reliable. The model becomes the fallback for unusual phrasings, not the main path.
