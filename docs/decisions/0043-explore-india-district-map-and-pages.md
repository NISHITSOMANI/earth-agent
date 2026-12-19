# 43. Explore India: a district map and a page per district, every figure a composed answer

- **Status:** Accepted. The map was drawn **by the owner's explicit decision on 2026-12-19**, against the recommendation (see "The map, and the owner's decision")
- **Date:** 2026-12-19
- **Phase:** P4 follow-up. It re-opens P4-07, which was cut to a table and chart on 2026-12-18
- **Amends:** [ADR 0012](0012-boundary-licence-and-what-may-be-published.md), for the MAP publication mode only. GEOMETRY stays refused
- **Builds on:** [ADR 0010](0010-langgraph-orchestration-and-deferred-rag.md), [ADR 0025](0025-answer-composer.md), [ADR 0026](0026-number-guard.md), [ADR 0031](0031-api-job-model-and-the-one-door-into-the-agent.md), [ADR 0034](0034-quotas-rate-limits-and-the-free-tier-ceiling.md)

## Context

The owner wanted the project to stand out to a reader who has two minutes: a visual way into
the data, not only a question box. Two pages:

- **Explore India** (`/explore`): every district's rainfall or temperature for a month or a
  monsoon, against its own normal, on a map of India and in a table.
- **A district page** (`/districts/<state>/<district>`): one district's last twelve months
  against normal, every complete year, and questions about it that the product answers as
  written.

Both raise the question ADR 0010 exists to answer: where do the numbers come from? A map is 785
figures. The easy way to get them, a bulk query over the store, would be a second numeric path
that the refusal engine, the verifier and the number guard never see.

## Decision

### Every figure is a composed answer

`earth_agent.agent.explore` asks each district the question a person would ask: "how did this
period compare with its normal?" Each one goes through:

1. **`refuse.decide_spec`** (new). It is `decide` without the sentence parsing. The spec is
   validated, the clock checks run, and the region is resolved exactly as for a typed question.
2. **`compose`**, with its verifier and its mandatory number guard.

Figures are read back from each answer's `facts`, the record of what was computed. On the map:

- a district a question would refuse is shown as **refused, with the same reason, word for
  word** (69 districts today: boundaries that changed after our boundary file);
- a district whose answer the verifier withholds is shown as **"no figure"**.

Both are hatched, so neither can be read as a colour band. The district panel shows the
answer's sentence verbatim.

District pages work the same way:

- twelve anomaly answers per variable;
- one total or mean answer per complete year;
- suggested questions, each run through `decide` and dropped unless it is allowed.

Picking "the wettest year" chooses among answered figures; it computes nothing new.

The API reaches all of this through `earth_agent.agent.service`, as every other route does. The
layering test still passes unchanged.

### Speed, without a second numeric path

A month map asks 785 × 11 windows (the period plus ten normal years). Read one at a time, that
took 195 s. Two changes brought it to about 25 s, with no change to what is computed:

- **`PreloadedSource`**: reads each window once for a group of districts, then serves each
  district's reads from an index. Its rows are the store's rows unchanged. A read outside what
  was preloaded is an **error**, not an empty result, so a gap can never look like missing data
  or like zero.
- **File headers read once**: metadata, the newest day and the district weights.
  `compose(…, source=)` and `build_provenance(…, source)` pass the source through. Existing
  callers pass nothing and get the store, as before.

Timings:

| Map | Time |
|---|---|
| Rainfall, month | 25 s |
| Rainfall, monsoon | 42 s |
| Temperature, month | 26 s |
| Temperature, year | **556 s** |

So the map offers **months and monsoons, not years**. District pages show years, which are
cheap for one district.

### Normals

- **Temperature:** the store reaches 1980, so the 2001–2020 reference normal is used.
- **Rainfall:** the store starts in 2012 (the 1998–2011 backfill is not loaded), so the normal
  is the ten years before the period. The map says which, and the earliest rainfall map
  offered is 2022.

### Caching, because free hosting has a CPU budget

- **Database cache:** each built page is kept in a new `explore_cache` table. Its stamp is the
  explorer version, each store's newest day and the boundary vintage. A different stamp is a
  miss, so a nightly update can never leave last week's map showing as current.
- **Memory cache:** a small cache in front of the database, because a page read from Neon takes
  about three seconds.
- **Build limits:** pages need no sign-in. Building a new page is limited to:
  - 12 per client per hour;
  - 40 per day for everyone together (Vercel Hobby's 4 CPU-hours a month allow about 480 map
    builds in total).
- **Nightly warm-up:** `tools/warm_explorer.py` builds the newest month and monsoon map for
  every variable into the same shared database. That work happens on the owner's machine, not
  on the hosting budget.

### The map, and the owner's decision

ADR 0012 found that a map of India is the regulated act:

- DST Guidelines clause 8(xiii) and Criminal Law Amendment Act 1961 s.2(2) make Survey of India
  data the standard for depicting India's boundaries;
- our layer, LGD_Districts, has an unproven licence chain.

On 2026-12-18 the owner cut the map for that reason. On 2026-12-19, asked again with the risk
stated, **the owner chose to draw the map from LGD_Districts anyway.** This ADR records that
choice; it does not make the legal question go away.

What was done to keep the risk as small as the choice allows:

- **The layer shows India's full claimed extent.** ADR 0006 chose it over GADM, GAUL, CGAZ and
  OSM tiles for exactly that reason. The depiction concern in the Criminal Law Amendment Act is
  a map that questions India's territorial integrity, which this one does not. Whether the
  rendering is close enough to Survey of India's own is not established.
- **Every view carries a notice:** the source and vintage, "showing India's external boundaries
  as India claims them", "simplified for display", and "not an authenticated Survey of India
  map".
- **GEOMETRY stays refused.** The browser gets a drawing from `tools/build_map_shapes.py`:
  - every district simplified to about 1.7 km;
  - projected to screen units, written as relative SVG paths;
  - no latitude or longitude anywhere (a test checks this);
  - 319 KB, 113 KB gzipped, loaded only on the map page.

  No API or export offers the polygons.
- **The drawing carries each polygon's hash.** A test fails if it was drawn from a different
  boundary file than the committed index, which would put one district's figure on another's
  shape.
- **`PublicationMode.MAP` is now permitted in code**, with this ADR cited where the rule lives.
  The decision is in the code that enforces it, not only in a document.

The two actions ADR 0012 asked of the owner still stand, and are now more pressing:

1. download Survey of India's free `OVSF/1M/7` file by hand;
2. ask Survey of India in writing whether it may be redistributed and used.

**Before the site is made public**, the owner should consider having someone qualified look at
the map.

### Colours

The scales are diverging, two hues around a neutral grey, in five bands, never a continuous ramp:

- **Rainfall:** brown (dry) to blue (wet), in India Meteorological Department's own categories:
  large deficient, deficient, normal within 19%, excess, large excess.
- **Temperature:** blue (cooler) to red (warmer), with ±0.5 °C and ±1.5 °C bands.

Each side passed the data-viz validator as an ordered ramp, and the two poles of each scale
passed its colour-blindness and normal-vision separation checks. The light steps are below 3:1
against white, so every figure is also in the table, which is the keyboard and screen-reader
way into the map. "No figure" is a light hatch.

Temperature months on a district page are a stem from the normal to the value, not a bar: a
bar cut off at 15 °C would mislead.

## A bug this found

Asking all 785 districts at once showed that **North and South 24 Parganas could never be
answered**, even as typed questions. The number guard read the "24" in their names as an
untraceable number and withheld every answer.

The guard now treats the place's own name, as the region resolver supplied it
(`Answer.map_data["label"]`), as text already vouched for, like caveats. Only that exact text is
exempt: a "24" anywhere else in the sentence is still checked, and tests cover both cases.

## Consequences

- The product has a visual way in that a reader can understand in seconds. It still says
  nothing a typed question would not: same refusals, same verifier, same guard, no AI.
- A new map for a period nobody has opened takes 25–45 s. The page says so while it builds, and
  every later reader gets it instantly. A district page takes about 12 s the first time.
- Rainfall maps begin in 2022 until the 1998–2011 store is loaded. Loading it would also switch
  rainfall to the 2001–2020 reference normal.
- **The legal question about the map is open, by the owner's choice.** The preview is still
  protected. Making it public is a separate decision, and this ADR is the record that the risk
  was known.
