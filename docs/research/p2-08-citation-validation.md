# P2-08: citation validation against CMR

**Run:** 2026-12-16, `python tools/verify_citations.py`
**Result:** PASS — every citation field and DOI for all three registered products match CMR's
live UMM-JSON exactly.

## What was checked

For each product in the registry (`GPM_3IMERGDL`, `GPM_3IMERGDF`, `M2SDNXSLV`), this fetched
`https://cmr.earthdata.nasa.gov/search/concepts/{concept_id}.umm_json` — CMR's anonymous, public
collection-metadata endpoint, no Earthdata login needed — and compared every field of
`CollectionCitations[0]` and the collection's `DOI` against the matching field in
`earth_agent.registry.schema.Citation` as committed in the product's YAML: `creators` (CMR's
semicolon-delimited `Creator` string, split), `title`, `publisher`, `release_date`,
`release_place`, `series_name`, `version`, `editor`, and the DOI itself.

## Result, field by field

| Product | concept_id | creators | title | publisher | release_date | release_place | series_name | version | editor | DOI |
|---|---|---|---|---|---|---|---|---|---|---|
| GPM_3IMERGDL | C2723754859-GES_DISC | match | match | match | match | match | match | match | match | match |
| GPM_3IMERGDF | C2723754864-GES_DISC | match | match | match | match | match | match | match | match | match |
| M2SDNXSLV | C1276812843-GES_DISC | match | match | match | match | match | match | match | n/a (neither carries one) | match |

No field of any product disagreed. `M2SDNXSLV`'s `CollectionCitations[0]` carries no `Editor`
key at all in CMR, and the registry's entry likewise leaves `editor` unset — an absence agreeing
with an absence, not a field silently skipped.

## What this confirms, and what it does not

This confirms the registry's citation data is, today, an exact transcription of CMR's own
record — not a re-derivation, a guess, or a stale copy from when the registry was first built
(P1-01, 2026-12-14). It does not mean the citation data can never drift: CMR is free to
republish a collection's citation metadata (a corrected editor, a republished release date), and
nothing watches for that automatically. `tools/verify_citations.py` is a repeatable script, not
a one-time check, for exactly that reason — run it again after any registry citation edit, or
periodically, the same as `tools/check_revisions.py` already does for the data granules
themselves (ADR 0010's upgrade-detection job, P1-10).

## Raw CMR responses, for the record

<details>
<summary>GPM_3IMERGDL</summary>

```json
{
  "Creator": "Huffman, G.J.; Stocker, E.F.; Bolvin, D.T.; Nelkin, E.J.; Tan, J.",
  "Editor": "Andrey Savtchenko",
  "Title": "GPM IMERG Late Precipitation L3 1 day 0.1 degree x 0.1 degree V07",
  "SeriesName": "GPM_3IMERGDL",
  "ReleaseDate": "2024-06-07T00:00:00.000Z",
  "ReleasePlace": "Greenbelt, MD",
  "Publisher": "Goddard Earth Sciences Data and Information Services Center (GES DISC)",
  "Version": "07",
  "OnlineResource": {"Linkage": "https://www.doi.org/10.5067/GPM/IMERGDL/DAY/07"}
}
```
</details>

<details>
<summary>GPM_3IMERGDF</summary>

```json
{
  "Creator": "Huffman, G.J.; Stocker, E.F.; Bolvin, D.T.; Nelkin, E.J.; Tan, J.",
  "Editor": "Andrey Savtchenko",
  "Title": "GPM IMERG Final Precipitation L3 1 day 0.1 degree x 0.1 degree V07",
  "SeriesName": "GPM_3IMERGDF",
  "ReleaseDate": "2023-07-12T00:00:00.000Z",
  "ReleasePlace": "Greenbelt, MD",
  "Publisher": "Goddard Earth Sciences Data and Information Services Center (GES DISC)",
  "Version": "07",
  "OnlineResource": {"Linkage": "https://www.doi.org/10.5067/GPM/IMERGDF/DAY/07"}
}
```
</details>

<details>
<summary>M2SDNXSLV</summary>

```json
{
  "Creator": "Global Modeling and Assimilation Office (GMAO)",
  "Title": "MERRA-2 statD_2d_slv_Nx: 2d,Daily,Aggregated Statistics,Single-Level,Assimilation,Single-Level Diagnostics V5.12.4",
  "SeriesName": "M2SDNXSLV",
  "ReleaseDate": "2015-06-30T00:00:00.000Z",
  "ReleasePlace": "Greenbelt, MD, USA",
  "Publisher": "Goddard Earth Sciences Data and Information Services Center (GES DISC)",
  "Version": "5.12.4",
  "OnlineResource": {"Linkage": "https://www.doi.org/10.5067/9SC1VNTWGWV3"}
}
```
</details>
