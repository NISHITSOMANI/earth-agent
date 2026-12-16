# 17. Region resolution: exact or ask, and a state is answered whole or not at all

- **Status:** Accepted
- **Date:** 2026-12-16
- **Phase:** P2-02
- **Builds on:** [ADR 0006](0006-boundary-source-and-district-key.md), [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md), [ADR 0011](0011-district-currency-and-the-four-refusals.md)

## Context

P1-04 built a district index whose `lookup()` returns *every* match, so that the five district
names shared across states stay visibly ambiguous. P2-02 adds what the index deliberately left
out: fuzzy matching, states, and a decision about what to do with each kind of uncertain name.

Two facts shaped it.

1. **The product's worst output is a confident number for the wrong place.** It carries
   perfect-looking provenance, nothing downstream can catch it, and the user has no reason to
   doubt it. A fuzzy matcher that is right 95% of the time produces exactly that output the other 5%.
2. **The derived store holds answerable districts only** (P1-06). Eleven of 36 states contain at
   least one district refused under ADR 0011 — abolished, redrawn, or created after the boundary
   file. Averaging such a state over the districts that remain describes part of it under its
   whole name.

## Decision

### Only spelling resolves; similarity only suggests

A name resolves when it matches exactly after `normalise_name` (case, diacritics, punctuation,
"&", the word "district") or through an alias table (renames, alternate spellings). Nothing else
resolves. Every other outcome is something the caller must act on:

| Status | When | What comes back |
|---|---|---|
| `resolved` | one answerable district, or a complete state | the district ids, a display label, boundary caveats, rename notes |
| `ambiguous` | a real name shared by several districts | a clarification question and its options; picking one round-trips to exactly that district |
| `not_found` | no exact match | up to five suggestions ranked by similarity (difflib ≥ 0.75), **never** resolved |
| `unanswerable` | a refused district (`boundary_changed`), an incomplete state (`state_incomplete`), a point (`sub_grid_scale`) | the reason, in the change table's own words |

A state written where a district was expected ("Kerala district"), or the reverse, is pointed at
the right kind rather than reported missing.

### States have their own name table, and a third table holds names that ask

`data/reference/state_names.yaml` maps the index's own spellings ("GOA",
"Dadra,nagar Haveli,daman & DIU") to display names and aliases ("Orissa", "J&K", "Andhra",
"Himachal"). The loader refuses a state the index holds but the table omits, an alias that
names two states, **and an alias that is also a district's name or alias** — adversarial review
found that "Dadra and Nagar Haveli" and "Daman and Diu", two former union territories merged
into the current one in 2020, were both listed as state aliases. Either resolved a bare
district-sized question to the whole three-district UT, pulling in Dadra and Nagar Haveli
(about 150 km from Daman and Diu) under the name of only one part. Both were removed.

`data/reference/ambiguous_names.yaml` holds the ambiguity the boundary file and the alias table
cannot see on their own: a **former name now used by a different district** ("Bijapur" —
Karnataka's Vijayapura until 2014, and Chhattisgarh's Bijapur today), a **common name for one
district that is another's official name** ("Lakhimpur" — the everyday name for Uttar Pradesh's
Lakhimpur Kheri, and Assam's own district), an **undivided district after a split** ("Burdwan",
"East Sikkim"), and a **shared abbreviation** ("AP"). Review found all of these resolving
silently through the plain alias table, each a confident wrong number for one of the two places
it could mean. A name in this table always asks, overriding any alias.

"Puducherry" is deliberately **not** a state alias, for the same reason as the merged UT: it is
also the name of one of the territory's own four districts, so the resolver reports it not
found and offers both the territory and the district as explicit options, rather than silently
picking one meaning.

### A state is answered whole or refused whole

A state resolves only if every one of its districts is answerable and has geometry. Otherwise it
is refused with `state_incomplete`, naming the districts that changed and offering the state's
answerable districts instead.

Its daily value, when answered, is the mean over the **union** of its district polygons. Because
districts do not overlap, that is exactly the weighted mean of the district values with weight
`W_d × wf_d` — the district's total zonal weight times the fraction of it that had data that day.
`W_d` is exported from the weight cache into `store/<product>/district_weights.parquet` on every
store build, so the live service needs neither the cache nor shapely.

## Alternatives considered

- **Auto-resolve a single high-similarity match** ("Suratt" → Surat). Rejected: it is a guess,
  and "the product never guesses" is the thing being sold. The cost is one extra turn for a typo.
- **Answer an incomplete state over the districts we hold, with a coverage caveat.** Rejected: a
  caveat does not make "Rajasthan received 412 mm" true when 21 of its 50 districts are missing
  from the sum.
- **Use unweighted district means for a state.** Rejected: it lets a small district count as much
  as a large one, and would disagree with the state's own area mean by an amount nobody measured.

### A non-Latin word is refused, not folded away

`normalise_name` treats any character outside `[a-z0-9]` as a separator, Devanagari and other
scripts included. Review found that writing one word of a qualified district name in another
script — "Kanpur देहात" for Kanpur Dehat — made that word vanish, leaving "Kanpur" to resolve
to the sibling district, Kanpur *Nagar*. The resolver now refuses a name holding any letter
`normalise_name` would silently drop, and asks for it in Latin script, before any lookup runs.

### A misspelt narrowing state never falls back to the whole state

A district query with a state that does not resolve ("Aurangabad, Maharashtraa") used to offer
the plain state suggestion. Picking it — the obvious response to "did you mean Maharashtra?" —
would silently turn a district question into a state question. The resolver now offers only
districts carrying the asked name, narrowed to the suggested state(s) where possible, so every
option it offers answers the same kind of question that was asked.

## Consequences

- **Eleven states are refused whole today:** Andhra Pradesh, Arunachal Pradesh, Delhi, Goa,
  Gujarat, Haryana, Ladakh, Madhya Pradesh, Nagaland, Puducherry and Rajasthan.
  **What would lift it:** a state's outer boundary did not move when its districts were
  reorganised, so the union of *all* the file's polygons for that state — refused ones included —
  is still the state. Storing internal-only rows for refused districts (never answered on their
  own, used only inside a state sum) would make every one of these states answerable. That needs
  a store rebuild and a decision about how to mark such rows, so it is recorded here, not done.
- **Two gold questions are now refusals.** G06 (Jaipur) and G07 (Jodhpur) are in Rajasthan's
  2024-12-29 reorganisation, so P1-13 marked both districts redrawn and the resolver refuses them.
  `benchmark/gold_v0.yaml` still lists them as answerable. Moving or re-targeting them is a
  benchmark decision; until it is made, the test suite pins both as known refusals, so a third
  gold region that stops resolving still fails loudly.
- **District currency is judged against today, not against the period asked about.** Jaipur's
  2021 boundary may well match the stored polygon better than its current one does. A
  time-aware currency rule would answer some of these historical questions; it needs dated
  boundary validity in the change table, which ADR 0011 does not record. `[unverified]` whether
  the stored polygon predates Dudu's creation in August 2023.
- A clarification is data (`Clarification(question, options)`), not prose generated later, so
  P3-09's LangGraph interrupt can show it and resume with the chosen option's `to_region()`.
