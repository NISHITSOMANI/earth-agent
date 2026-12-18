# 37. A local model rewords questions the rules cannot read, and the user confirms

- **Status:** Accepted — provider and confirmation chosen by the owner on 2026-12-18
- **Date:** 2026-12-18
- **Phase:** found hand-testing P4 (no plan task; revisits the cut P3-01/P3-02 in a narrower form)
- **Builds on:** [ADR 0003](0003-llm-plans-code-computes.md), [ADR 0007](0007-planner-model-and-decoding.md), [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md), [ADR 0023](0023-deterministic-parser.md), [ADR 0029](0029-langgraph-orchestration.md)

## Context

The first hand test of the web app asked "what was average railfall in assam". The rule parser (ADR 0023)
matches words from fixed lists, so a typo, a misspelt place or a phrasing nobody wrote a rule for is
refused. ADR 0023's amendment of the same day fixed the reply and added plain inflections, but a list can
never cover what people type. The owner asked for "proper AI" to handle what the lists do not.

What the project already knew:

- **A model cannot be the planner.** ADR 0007 measured `qwen3.5:2b` at 50 % all-field accuracy, failing
  mostly on dates, operation and baseline: the arithmetic.
- **No number reaching a user may pass through a model** (ADR 0010).
- **No local model runs on the free host** (ADR 0008), which named a hosted LLM API as the fallback "if
  the rule parser's coverage proves too narrow": a paid or data-sharing dependency, and the owner's
  decision.

## Decision

The owner chose **the local model only**, and **always confirm**.

1. **Rules first, unchanged.** A question the parser reads never reaches the model.
2. **Only wording failures are sent**: `variable_not_found`, `region_not_found`, `date_not_found`,
   `query_invalid`. A question that was read and refused (air quality, a farm, a future date) is a real
   refusal, and rewording it would be a way round one.
3. **The model's only job is the same question in plain words** (`earth_agent.agent.rewrite`). Its output
   is one string, never a query: the rewrite goes back through the same `decide`, so the parser still does
   every piece of date arithmetic, operation choice and place resolution.
4. **The model may not supply a number.** A rewrite containing any digit sequence the question did not
   contain is discarded, checked in the graph as well as in the client. A year, date or window can only
   come from the user. That is how ADR 0010 holds even though the rewrite is shown to the user.
5. **The user confirms before anything is computed.** The graph pauses on "Did you mean: …?" (the same
   interrupt as the place clarification, `kind: "rewrite"`). Yes reads the rewrite; no ends on the
   original refusal. The answer then says "Answered as (you confirmed): …". This keeps ADR 0017's "never
   guess": the person who asked makes the choice, not the model.
6. **A rewrite that would be refused anyway is not put to the user.** Nothing is computed, so there is
   nothing to confirm; its refusal is returned, prefixed `Read as "…":`, because it is usually more
   useful than the original. An example is "average rainfall in Assam" with no period.
7. **The model call and the pause are separate nodes** (`rewrite`, `confirm`). A resumed node re-runs from
   its start, and re-calling the model there could show a different rewrite from the one confirmed.
8. **Off unless configured.** `EARTH_AGENT_REWRITE_MODEL` (an Ollama tag) turns it on. Unset, which is the
   default and the only possibility on Vercel, the graph is the two-node graph it always was. Tests force
   it off and use fake rewriters; no test calls a model.

Runtime settings are ADR 0007's: `think` off, `keep_alive=-1`, a `num_predict` cap, a timeout, the JSON
schema as `format`, and temperature 0 so the same question gets the same rewrite.

## Measured (2026-12-18, `qwen3.5:2b-q4_K_M`, this laptop)

| Question | Rewrite | Then |
|---|---|---|
| what was average railfall in assam | What was the average rainfall in Assam? | refused: no period |
| how much did it rain in banglore in 2023 monsoon | How much rainfall was there in Bangalore during the 2023 monsoon? | answerable |
| temprature in mumbai may 2024 | What was the temperature in Mumbai in May 2024? | answerable |
| was 2023 monsoon in latur weter than the 10 year avarage | Was the 2023 monsoon rainfall in Latur wetter than the 10-year average? | answerable |
| how wet was guntur in sept 2023 | How wet was Guntur in September 2023? | still unreadable ("wet") |
| tell me about delhi | (unchanged, so not offered) | original refusal |

About 6 s per rewrite once loaded, and 11 s for the first, which loads the model. A rewrite adds that to
the failure path only.

## Alternatives considered

- **A hosted API (Groq, Gemini, Claude).** It would work on the deployed preview too. It was not chosen:
  free tiers send every unreadable question to an outside company (Gemini's free tier may use prompts for
  training), and a paid one changes ADR 0008's posture. The rewriter is a plain function, so adding one is
  a new client in `rewrite.py` and a setting, not a redesign.
- **The model as the planner (the cut P3-01/P3-02).** Rejected again for ADR 0007's reason: its failures
  are the arithmetic.
- **Answering the rewrite without confirmation.** Rejected by the owner, since a misreading would become a
  confident wrong answer.

## Consequences

- **The deployed preview has no rewrite step.** Only a local run with Ollama does. A public deploy that
  wants it needs the hosted-API decision above.
- A misspelt place is now offered back for confirmation, where before it was only refused. The
  gazetteer's aliases still decide whether the rewrite resolves.
- The model can still miss. "How wet" stayed unreadable; such misses are cases for the parser's lists,
  which remain the thing that has to be right.
- One more step shows in the web app ("Rewording an unclear question with the local AI model"). It reads
  "Not needed" for every question the rules read.
