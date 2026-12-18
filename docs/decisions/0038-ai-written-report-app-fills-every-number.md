# 38. A local model plans and writes a report around the answer; the app fills in every number

- **Status:** Accepted — numbers and model chosen by the owner on 2026-12-18
- **Date:** 2026-12-18
- **Phase:** found hand-testing P4 (no plan task)
- **Builds on:** [ADR 0007](0007-planner-model-and-decoding.md), [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md), [ADR 0026](0026-number-guard.md), [ADR 0037](0037-local-model-rewrites-unreadable-questions-user-confirms.md)

## Context

Hand-testing the web app, the owner found the answers poor: one templated sentence per question ("Total
rainfall in Wayanad, Kerala over 2024-07-01 to 2024-07-31 was 1289.14 mm."), no context, machine-style
dates. They asked for an AI that understands the question, gathers the relevant data and writes an
organised answer, not code-written sentences.

Two rules stood in the way of the obvious design (let a model write the answer):

- **ADR 0010:** no number reaching a user may pass through a language model.
- **ADR 0008:** free hosting, so no paid model API; the only model is a local one, which cannot run on the
  free host. ADR 0037 already chose "local model only" for the same reason.

The owner chose, when asked:

1. **The app fills in the numbers.** The model writes the words with placeholders; ADR 0010 stands as it is.
   (The alternative was to let the model write the numbers and reject any that did not match.)
2. **The current small local model** (`qwen3.5:2b-q4_K_M`), over a bigger local model or a paid API.

## Decision

A new graph step, `report`, runs after `compose` for an answered question when `EARTH_AGENT_REPORT_MODEL`
is set. `src/earth_agent/agent/report.py`:

1. **Plan (model).** The model sees the question, how it was read, and a fixed menu of extra analyses that
   make sense for it: for rainfall, total, average per day, wettest day, compared with normal and month by
   month; for temperature, average, hottest day, coldest night, compared with normal and month by month.
   None repeats the question's own computation. The reply's JSON schema enumerates exactly the names
   offered. At most 4 are used, and a choice shorter than 2 is topped up from a fixed default order: in
   every live run the model chose just one.
2. **Compute (code).** Each choice becomes an ordinary `QuerySpec` and goes through `compose()`, with the
   same verifier and number guard as every answer. "Compared with normal" tries the 2001–2020 reference
   normal, then the previous 10 years. Anything that cannot be computed is listed as "could not be
   computed", with the reason; it is never dropped silently.
3. **Write (model).** The model gets the question and a list of *slots* (`{{answer}}`,
   `{{wettest_day_date}}`, `{{vs_normal}}`), each with a description of what it stands for and no value,
   plus one worked example. A slot is an amount, a date, or a complete phrase the app writes, e.g.
   "232.9 mm (21.7%) above the 2013–2022 normal of 1,073.11 mm". The direction word ("above") is always
   the app's, decided from the computed values.
4. **Check and fill (code).** Each sentence is dropped if, outside its slots, it has a digit or a
   judgement word ("above", "wetter", "heavy", "slight", "increase", ...). It is also dropped if it names a
   slot not offered, names the same slot twice, or names no figure at all. The model never saw a value, so
   any judgement of one is a guess. Units the model repeats after a slot are removed, wrong ones included
   ("{{wettest_day}} inches"). The slots are then filled, and the filled text, with every row of the
   figures table, is run through the number guard (ADR 0026). Rejected → no report; the plain answer
   stands. A headline that fails, or that does not use `{{answer}}`, is replaced by the app's own.

The guard checks an *audit* form of the filled text: canonical numbers (`1073.11`) and ISO dates. The
reader sees a *display* form of the same values (`1,073.11`, `30 Jul 2024`), produced by a fixed
formatting function, never by the model.

The web app shows the report above the computed answer, which is unchanged. Under the report it shows a
table of the figures (the app's own, which the sentences can be checked against), anything that could not
be computed, and a note naming the model. The note says the model chose and worded the report and never
saw the values, and how many of its sentences were removed.

A report failure of any kind (model down, timeout, bad JSON, a bug) yields no report, never a lost answer.
Off unless configured, so never on Vercel. Tests force it off.

## Measured (2026-12-18, `qwen3.5:2b-q4_K_M`, i7-1355U laptop, no GPU)

| Question | Report step | Extras | Sentences dropped | Headline by |
|---|---|---|---|---|
| Wayanad rainfall, July 2024 | ~32 s | wettest day, vs normal | 0 | model |
| Churu hottest, May 2024 | ~29 s | coldest night, average | 2 | app |
| Uttarakhand, 2023 monsoon | ~30 s | wettest day, vs normal | 2 | app |
| Shimla average temperature, 2024 | 33.5 s | vs normal, hottest day | 4 | app |
| Assam, 2022 monsoon | 23.7 s | wettest day; vs normal *unavailable* (2012 window 116/122 days) | 3 | model |
| Kozhikode, 2024 monsoon | 28.5 s | wettest day, vs normal | 2 | app |
| Chennai daily, Oct 2024 | 26.3 s | wettest day, total | 1 | app |

Every number in every report was a computed figure; the guard rejected none. Whole answers took 24–34 s,
inside U1's 60 s. Found and fixed during these runs:

- A bare-number slot was misdescribed ("a deviation of {{difference}}"), so slots became phrases.
- Example wording was copied ("the season's total" for a month), so the example was made neutral.
- "a *slight* increase" slipped past the judgement list, so the list was widened.
- "127.6 mm *inches*" and "31 of 31 days *days*" appeared, so units, and words echoing the slot's own last
  word, are removed after a slot.

## Alternatives considered

- **The model writes the numbers; a checker rejects mismatches.** Rejected by the owner: it relaxes ADR
  0010, and a 2B model mistypes figures often enough that many reports would be thrown away.
- **Code-written context only (no model).** Proposed first; the owner asked for an AI-written answer.
- **A bigger local model (~8B).** Better writing, but an estimated 2–4 minutes per answer on this laptop,
  over U1's 60 s.
- **A paid API.** Best quality, works online; against ADR 0008 and the owner's choice.
- **Show the model the values.** Lets it write "a wet month", but its judgements could then be wrong in a
  way no check can catch. Without values, any judgement it makes is a guess, and is removed.

## Consequences

- An answer can now carry `answer.report`; older stored answers have none, and the app shows them as before.
- The report step adds ~25–35 s on this laptop. The step list shows it, labelled "Writing a report with
  the local AI model (the app fills in every number)".
- **What is not checked:** whether a sentence's wording fits the figure in it (the model could write
  "{{wettest_day}} fell over the whole month"). Slot descriptions keep it rare. The figures table beneath
  the report is the app's own, and the note says a small local model wrote the wording.
- The judgement-word list is a list, so it will need additions as new phrasings appear. A missed word
  leaves a judgement in a sentence, but never a number: digits are checked separately.
- With no model on the free host, the online preview shows the plain answer.
