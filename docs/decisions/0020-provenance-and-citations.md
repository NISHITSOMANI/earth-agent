# 20. Provenance and citation builder: CMR-validated, store-consistent, store-cut-off

- **Status:** Accepted
- **Date:** 2026-12-16
- **Phase:** P2-08
- **Builds on:** [ADR 0005](0005-imerg-late-run-as-backbone.md), [ADR 0018](0018-analysis-and-anomaly-engine.md)
- **Evidence:** `docs/research/p2-08-citation-validation.md`, `tools/verify_citations.py`

## Context

U2 of the implementation plan requires every answer to carry "dataset short name, version, DOI,
run type (provisional/final), date range, data cut-off date, method, a chart, a map, a BibTeX/APA
citation." The chart and map are later phases'; this task builds the rest, and three questions
had to be settled first.

**Where do citation facts come from, and has anyone checked they are right?** The registry's
`Citation` model (P1-01) claims its fields are taken from CMR's `CollectionCitations`, but nothing
had actually fetched CMR and compared them, for any of the three products, before now.

**What does "data cut-off date" mean for an answer about 2015, asked today?** The query's own end
date is already shown as part of the period. A cut-off date that just repeated it would say
nothing new.

**What happens when the store and the registry disagree?** The derived store embeds its own
provenance block per Parquet file (P1-06); the registry is edited independently. Nothing had
checked the two stay in step.

## Decision

### The registry's citation data is checked against CMR, live, and the result is committed

`tools/verify_citations.py` fetches each product's UMM-JSON from CMR's public, anonymous
`concepts/{concept_id}.umm_json` endpoint — no Earthdata login, since this is collection metadata,
not data — and compares every `CollectionCitations[0]` field and the DOI against the registry's
committed YAML. Run on 2026-12-16: **all three products match CMR exactly, field for field**,
creators included (CMR's abbreviated, semicolon-delimited form — `"Tan, J."`, not `"Jackson
Tan"`). The result is committed to `docs/research/p2-08-citation-validation.md` with the raw CMR
responses, the same pattern `docs/research/p1-11-validation-report.md` set for data spot checks.
The script is kept, not thrown away after one run: CMR can republish a collection's citation
metadata, and nothing else would notice if it did.

### The data cut-off date is the store's own latest day, read from the Source the answer used

Not the query's end date, and not computed separately: `ProvenanceCard.data_cutoff` comes from
`Source.latest_day()` — the same abstraction `engine.source` already gives the engine for reading
stored values — called on the exact `Source` the answer was computed from. A reader asking "how
current is this *product*", not "what period did I ask about", gets an answer that can never name
a day the store does not actually hold, because it is read from the store, not reconstructed.
When the store holds nothing for the variable, `data_cutoff` is `None` and `data_cutoff_source`
says so in words — never silently blank, matching every other "could not determine this" case in
the codebase (ADR 0006's refusal taxonomy, the freshness module's "never raised to mean fine").

### The store and the registry must agree on the facts they share, checked, not assumed

`build_provenance` compares `AnalysisResult.store_metadata`'s `short_name`, `doi` and
`collection_version` against the registry's current entry for the same product before citing
anything, and raises `ProvenanceError` naming the mismatch if they disagree. A store built from an
earlier registry version — before a DOI correction, say — would otherwise cite the *old* DOI with
nothing to catch it, exactly the "two copies of one fact" failure ADR 0018 named for the
climatology-baseline constant and fixed the same way there: one of the two values is authoritative
(the registry, since it is what a rebuild would use), and a mismatch is refused, not silently
resolved in either direction.

### Full bibliographic detail comes from the registry; per-build facts come from the store

Short name, DOI and collection version are checked against both, because the store embeds them
too. Creators, title, publisher, release date and editor exist only in the registry's `Citation`
— the store has no reason to duplicate them — so those come from there alone, read fresh for
every card rather than cached anywhere, so a registry correction is visible on the next answer
with no cache to invalidate.

### The provenance panel discloses every registered limitation; the verifier's caveats do not

`ProvenanceCard.limitation_codes` is every limitation the registry declares for the product and
variable, unconditionally — including `imerg.late.version_token_change`, which
`engine.verify._limitation_codes` (ADR 0019) gates to only fire when an answer actually crosses
the token boundary. The two modules are answering different questions: the provenance panel
documents what is true of the *product*, always; the verifier decides what is true of *this
number*, which is why the same limitation code can appear on one and not the other for the same
answer, correctly.

### Citations follow GES DISC's own convention, not a generic APA template

"Edited by {editor}" sits between the title/version and the publisher, matching how GES DISC's own
dataset pages present an edited collection, rather than strict APA 7's placement for an edited
work (which has no real analogue for a dataset with named creators *and* a separate curator).
Creator names are reproduced exactly as CMR gives them — abbreviated, semicolon-joined in the
registry's own tuple form — never expanded or reformatted, for the same reason ADR 0007 gave for
trusting CMR's spelling of DOIs and short names over a tidier invented one: CMR is the
authoritative record, and a nicer-looking reconciliation would be wrong in a different way.

## Alternatives considered

- **Trust the registry's citation fields without checking CMR.** Rejected: "citation-grade" is the
  product's whole claim, and nobody had actually verified the thing citations exist to be correct.
- **Use the query's end date as the cut-off.** Rejected: answers nothing a reader cannot already
  see in the period field, and is wrong for exactly the questions where it matters most — an
  answer about 2015 asked today should say the store reaches into 2026, not stop at 2015-12-31.
- **Let a store/registry mismatch pass silently, citing whichever value happens to be read.**
  Rejected: a citation is the one place in the product where silent approximation is least
  defensible — it is, by definition, the part someone else will copy into their own work.

## Found by adversarial review, fixed before commit

Three lenses, each independently verified, found four real defects.

- **The CMR validation script could report overall success while never checking a product.**
  `concept_id` is schema-optional, and a product without one was silently `continue`d past without
  incrementing the failure count — the final message still read "Every registered product's
  citation matches CMR," which was not true of that product at all. Fixed by counting skipped
  products separately and returning failure (with their names printed) whenever any are skipped,
  not only when a comparison actually fails.
- **`bibtex_citation` did not escape BibTeX/LaTeX special characters, and the real, CMR-verified
  `M2SDNXSLV` title already contains four of them.** `"MERRA-2 statD_2d_slv_Nx: ..."` has
  unescaped underscores, which break LaTeX compilation ("Missing $ inserted") — not a hypothetical
  input, the title this module already ships for a product the live CMR check confirms is correct.
  Fixed with a character-mapping escaper applied to every text field except `doi` and `url`, which
  are identifiers, not prose, and would be corrupted rather than protected by escaping.
- **`citation_key` stripped version punctuation outright instead of collapsing it to a separator,
  so distinct versions could collide to the same key.** `"5.1.24"`, `"5.12.4"` and `"51.2.4"` all
  stripped to `"5124"`. No collision exists among the three shipped products today, but the
  function offered no such guarantee. Fixed by replacing each run of non-alphanumeric characters
  with one hyphen instead of deleting it, which is injective over any version string actually in
  use (dotted, dashed or spaced).
- **`build_provenance` trusted an explicitly-passed `Source` without checking it matched the
  answer's own product and variable.** A caller passing the wrong `Source` would get a cut-off
  date silently read from the wrong product's store. Fixed with the same mismatch check
  `engine.analysis.analyse` already applies when a `Source` is supplied explicitly, raising
  `ProvenanceError` rather than reading from it.

A fifth finding was a weak test, not a code defect: the one test named for the baseline-token
merge built a plain total and never exercised an anomaly at all, so the merge it claimed to test
was never run. Replaced with a test that actually builds an anomaly with distinct period and
baseline tokens and asserts the card merges both.

## Consequences

- `tools/verify_citations.py` needs network access and is not run by pytest; like
  `tools/giovanni_crosscheck.py` and `tools/credential_free_crosscheck.py`, it is a script to run
  by hand (or on a schedule) with its result committed, not a CI gate.
- A `ProvenanceCard` can be built for any `AnalysisResult`, independent of the verifier: the two
  modules compose (an answer card wants both a `VerifyReport` and a `ProvenanceCard`) but neither
  depends on the other.
- The BibTeX key (`citation_key`) is short-name-and-version, lower-cased, with punctuation
  collapsed to hyphens rather than deleted — stable across rebuilds of the same product version,
  distinct for `GPM_3IMERGDL` vs `GPM_3IMERGDF` (same creators, never the same version), and
  injective over version strings in general, not just the three currently registered.
