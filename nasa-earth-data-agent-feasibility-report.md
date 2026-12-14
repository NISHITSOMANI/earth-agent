# NASA Earth Data Agent — Feasibility Report

> **Date:** December 12, 2026
> **Inputs:** `nasa-earth-data-agent-prd.md` (PRD v1.0) and the *Competitive Landscape and Citation-Grade Positioning Strategy* research note
> **Purpose:** Decide whether the project should be built, in what scope, and under what conditions.
> **Basis:** Every figure here comes from the two input documents unless marked **[Assumption]**. Assumptions are my estimates and need validation before they go into a budget or investor material.

---

## 1. Verdict

**Conditionally feasible. Recommendation: GO, with a narrower v1 than the PRD describes.**

| Dimension | Rating | One-line reason |
|---|---|---|
| Technical | **High** (with scoping) | Every component is proven: earthaccess, xarray, sandboxed code execution, Earthdata Cloud in us-west-2. The hard parts are accuracy and latency, not capability. |
| Data availability | **High** | IMERG, MERRA-2, HLS and MODIS are open, versioned, DOI-registered and moving fully onto AWS. |
| Market / strategic | **Medium** | The gap (provenance, refusal, free tier, India) is real. But Google and Microsoft already hold the broader category, and "LLM + earthaccess" is easy to copy. |
| Financial | **Medium** | Per-query cost is low. The free tier is the main exposure, and no revenue exists until the Indian agri-finance or insurance segment is reached. |
| Schedule | **Medium–Low** | The PRD says "ship in 4 months" and also "6–12 month build". These conflict. Four months works for a thin slice only. |
| Legal / compliance | **Medium** | Data licensing is easy. Liability for wrong answers used in insurance or legal settings is the real issue. |
| Operational | **Medium** | Sandbox security, NASA service outages and benchmark upkeep need ongoing effort, and the plan appears to assume a very small team. |

**Core finding:** The idea is technically sound and the positioning ("trust layer, not chatbot") is the right one. The weakest parts of the PRD are scope and timeline. It promises more query types than its own four-dataset scope can answer honestly, and it expects a solo developer to deliver a product, a public benchmark, a sandbox and a go-to-market in about four months.

---

## 2. Understanding of the Requirements

### 2.1 What the product is
A web app where a non-technical user asks a plain-English Earth-science question. In under 60 seconds they get a chart, a map, a prose answer and a **provenance panel**. The panel shows dataset short name, version, DOI, date range, method, a BibTeX/APA citation and a re-runnable notebook.

### 2.2 Functional requirements (extracted)

| ID | Requirement | Source |
|---|---|---|
| F1 | Natural-language planner that turns a question into a structured request (variable, region, time, operation) | PRD §6.2 [1] |
| F2 | Dataset resolver using NASA CMR, picking product and version, enforcing rules the LLM cannot be trusted to follow | §6.2 [2] |
| F3 | In-cloud fetcher that subsets only the needed slice, with a cache keyed by (dataset, version, region, time) | §6.2 [3], rule 5 |
| F4 | Sandboxed code executor: LLM-written Python, isolated, no outbound network | §6.2 [4] |
| F5 | Verifier: units, physical bounds, fill values, coverage gaps, cross-check by a second method | §6.2 [5] |
| F6 | Answer composer: chart, map, prose, provenance, citation, notebook export, confidence and caveats | §6.2 [6] |
| F7 | Refusal when the data cannot answer, with an explanation and suggested alternative questions | Rule 3, §10.2 |
| F8 | "Re-run" button exporting the exact notebook | Rule 4 |
| F9 | Flag results when NASA re-versions a dataset | Rule 5 |
| F10 | Free tier of 20 queries/month; paid Pro, Team/API and Enterprise tiers | Rule 6, competitive note |
| F11 | Indian district and admin boundaries; kharif/rabi vocabulary | §9.3 Moat 5 |
| F12 | Public benchmark "NASA-EarthQA" with unanswerable questions | Moat 3 |
| F13 | Batch API (e.g. 500 villages overnight) | §7.2 |
| F14 | **Added by this report:** latest-data handling: run selection by date (Early/Late/Final), provisional labelling, ingestion of new data, re-verification when Final arrives (see §3.4) | Gap found in feasibility review |

### 2.3 Non-functional requirements

- **Latency:** under 60 seconds per answer.
- **Correctness:** the LLM never states a number it did not compute.
- **Reproducibility:** version-pinned, re-runnable.
- **Security:** sandbox with CPU, memory and wall-clock limits and no network egress.
- **Cost:** stay in AWS us-west-2 to avoid egress.
- **Observability:** Sentry, Prometheus and an accuracy dashboard.

### 2.4 Intended v1 scope (as written)
- **Datasets:** GPM IMERG V07 (`GPM_3IMERGDF`), MERRA-2 (`M2T1NXSLV` 5.12.4), HLS v2.0 (`HLSL30`/`HLSS30`), and MODIS (`MOD13Q1`, `MOD11A1`) as backup.
- **Question types:** point, district/polygon and time-series queries; anomaly against climatology.
- **Language:** English only.
- **Users:** journalists and NGOs first, then Indian agri-finance and crop insurance, then parametric insurers.

---

## 3. Technical Feasibility

### 3.1 Component-by-component assessment

| Component | Feasibility | Notes |
|---|---|---|
| Planner (LLM → JSON) | **Easy** | Standard structured output. Use a schema-constrained response and validate it. |
| Dataset resolver (CMR) | **Easy–Moderate** | CMR is a public API. With only 4 product families, **a hand-written product registry is more reliable than free-form LLM search**. Use CMR to confirm versions and DOIs, not to decide the product. |
| Fetcher | **Moderate** | See §3.2 on the latency risk. Direct S3 access to Earthdata Cloud only works from us-west-2, which matches the PRD's hosting choice. |
| Sandbox executor | **Moderate** | gVisor or Firecracker is mature. The unusual requirement is "no network out" while the data is local. Solve it by having the fetcher (trusted) mount the sliced data read-only into the sandbox. |
| Verifier | **Moderate–Hard** | Physical-bounds and fill-value checks are easy. The "cross-check with a second method" is hard and is the most valuable feature. It needs a rule set per variable. |
| Answer composer | **Easy–Moderate** | Charts and maps are standard (MapLibre, Recharts). The citation generator is a template over CMR metadata. |
| Re-run notebook export | **Moderate** | The code must be deterministic and self-contained. Capture the exact granule list and library versions. |
| Refusal engine | **Hard (core IP)** | Needs a maintained rule base per dataset: resolution limits, terrain, cloud cover and latency tiers. This is the product's real differentiator. |
| Benchmark | **Moderate** | Labour-intensive rather than technically hard. The gold answers must be computed independently, for example in Giovanni or AppEEARS. |

### 3.2 Biggest technical risk: the 60-second promise

The PRD's own example is "rainfall change in Gujarat this monsoon vs the **10-year average**". Computing this on demand means reading about 3,650 daily IMERG granules for a climatology, plus the current season. **That will not finish in 60 seconds** by streaming granules per query, even in-region **[Assumption]**.

**Mitigation (strongly recommended):** precompute and store analysis-ready aggregates.
- Convert IMERG daily and monthly to Zarr in your own S3 bucket, with per-district daily and monthly statistics for Indian districts.
- Precompute climatologies (e.g. 2001–2020 or 10-year) per variable.
- The agent then queries a small, versioned derived store, and the full-granule path is kept for novel regions or datasets.

The trade-off is that you now host derived data. Provenance must record the source granule version for every derived value, and the derived store must be rebuilt when NASA re-versions a product. This is manageable, and it is also what makes the cost model work.

### 3.3 Dataset-level findings that affect scope

These are places where the PRD's example queries and its own v1 dataset list do not fit together. Each is a feasibility issue, not a reason to stop.

| Issue | Detail | Implication |
|---|---|---|
| **MERRA-2 precipitation is in a different collection** | The PRD pins `M2T1NXSLV` (single-level diagnostics: temperature, humidity, wind). Precipitation (`PRECTOT`) sits in a flux collection, `M2T1NXFLX`, which the competitive note's v1 list mentions but the PRD's table omits. **[Verify against GES DISC]** | Add the flux collection to the registry if you want the IMERG vs MERRA-2 rainfall cross-check that the research note promotes. |
| **Example queries outside the dataset scope** | "Delhi air quality / 10-year average" needs PM2.5 or aerosol products. "Soil moisture in Rajasthan" needs SMAP or GLDAS. Neither is in v1. | Under the PRD's own rule 3, both must be **refused** in v1. Don't use them as demo queries. |
| **Point-level trigger queries** | "Temperature at coordinates X,Y exceeded 40°C for 7 days" is a parametric-insurance use case. MERRA-2 is ~0.5° × 0.625° (about 55 km). | The agent must either refuse or answer for the grid cell with a clear caveat. This conflicts with the PRD's pitch to parametric insurers. For that segment, MERRA-2 is not enough on its own. |
| **HLS in monsoon** | The PRD itself notes heavy cloud cover during monsoon. HLS revisit is every 2–3 days, and NDVI during kharif will often be gappy. | Expect frequent low-coverage results or refusals for the exact season Indian users care about most. MODIS (250 m–1 km, daily composites) will do the heavy lifting there. |
| **IMERG over terrain** | Known to be less reliable in mountains. | Needs a regional flag (e.g. Western Ghats, Himalaya) in the refusal rules. |
| **IMERG run type** | The research note lists Early, Late and Final latency tiers. | Answers should state which run was used. The Final run has a latency of months, so "this monsoon" may only be available as Late or Early. |

### 3.4 Handling "latest data" (data freshness)

**The gap:** The PRD pins `GPM_3IMERGDF` (the Final run), which only covers dates up to about 3.5 months ago. Questions like "how much rain fell this week?" would be refused or answered from stale data. Recent-data questions are likely among the most requested (floods, heatwaves, monsoon progress), so this has to be in v1.

**Approximate latencies [verify in CMR before building]:**

| Product | Approx. latency | Quality tier |
|---|---|---|
| IMERG Early (`3IMERGDE`) | ~4 hours | Provisional |
| IMERG Late (`3IMERGDL`) | ~14 hours | Provisional |
| IMERG Final (`3IMERGDF`) | ~3.5 months | Final, gauge-calibrated |
| MERRA-2 | ~3–4 weeks | Reanalysis, not real-time |
| HLS | ~2–3 days | Final, but with cloud gaps |
| MODIS standard | days to weeks (NRT within hours) | Standard vs near-real-time |

**Design:**

1. **Freshness profile per product** in the registry: latest available date, typical latency, quality tier. The resolver reads it, not the LLM.
2. **Run selection by date:** older than ~4 months → Final; within ~4 months → Late; within about a day → Early; future dates → refuse (the product does not forecast).
3. **Provisional badge** on any Early/Late answer, with the expected Final date. The citation uses the DOI of the collection actually used, since Early, Late and Final are separate collections.
4. **Re-verification on upgrade:** when Final data arrives, re-run stored provisional answers. If the value changed, mark the answer as revised and notify the user. This extends PRD rule 5 (re-versioning) to run upgrades.
5. **Cache key includes run type:** dataset + version + run type + region + time. A provisional entry must never be served as Final.
6. **Automated ingestion:** a scheduled job polls CMR and appends new days to the derived Zarr/district store. Climatology baselines stay fixed (e.g. 2001–2020) so anomalies stay comparable.
7. **Data cut-off in every answer:** e.g. "Data through 12 Dec 2026 (latest available for this product)".
8. **Verifier rule:** comparing a provisional recent period against a Final-based climatology adds a bias caveat and lowers the confidence level.

**Product implications:**
- Parametric or contractual use should be recommended on Final data only. The API returns run type and quality tier on every response.
- Effort: about 2–3 extra weeks in Phase 1–2 (registry fields, ingestion job, re-verification job, UI badge). Ongoing cost is small, but the ingestion job needs monitoring.

### 3.5 Technical conclusion
Everything the PRD asks for can be built with existing, open components. The main engineering effort goes into the **refusal rules, the verifier and the derived-data store**, not the chat interface.

---

## 4. Data Feasibility

| Factor | Assessment |
|---|---|
| Availability | All four dataset families are public and free with an Earthdata Login. |
| Cloud access | The research note says NASA ESDIS plans to have all Earth-science data on AWS by end of 2026 (a plan, not confirmed done). In-region access is the basis of the cost model. |
| Provenance metadata | CMR exposes short name, version and DOI, so automated citations are realistic. |
| Stability | NASA can re-version products. The PRD handles this with version-keyed caching and flagging, which is the right approach. |
| Single-provider dependency | The PRD lists "NASA data policy change" as existential. Mitigation: Copernicus as a fallback source, noted as v2. |
| Source infrastructure churn | The research note records GES DISC migration and maintenance outages (Aug and Nov 2026). Build retry logic and a status page from the start. |

**Rating: High.**

---

## 5. Market and Strategic Feasibility

### 5.1 What the evidence supports
- **Demand exists:** Cropin Sage (India), Google GRA, and Microsoft/NASA Earth Copilot all validate natural-language Earth data Q&A.
- **The gap is real but narrower than the PRD's "nobody does this" tone:** the research note says Google's agent "tracks source attribution" and Microsoft's "retrieves authoritative explanations". The claim to defend is *DOI-level, version-pinned, re-runnable, with refusal*, not "provenance" in general.
- **Free access is shrinking:** Planetary Computer Hub retired (Jun 2024), Copernicus Open Access Hub closed (Nov 2023), Earth Engine verification (Sep 2025) and quotas (Apr 2026).
- **Funding is flowing into the category** (Xoople, Lgnd, Stellaria, Sensat), which supports fundraising and also signals fast followers.

### 5.2 Weak points to be honest about

1. **The PRD's differentiation matrix is a claim, not a finding.** The ❌ marks for competitors on "DOI in every answer" and "honest refusal" rest on the research note's survey of public material. Google's agent is in limited early access, so the PRD can't verify its behaviour. Re-check before publishing the matrix.
2. **The moat is thin on plumbing.** The research note says a skilled developer can reproduce "LLM + earthaccess + xarray" in weeks. Defensibility depends on the benchmark, the refusal rules, the trust brand and distribution. These take time to build.
3. **An open-source competitor exists today.** OpenGeoAgent plus the NASA Earthdata QGIS plugin already offers natural-language Earthdata access, although it targets GIS-literate users.
4. **Big Tech can close the gap.** The PRD's own existential risk is "Big Tech ships it before 50,000 users". The mitigation (MCP/A2A endpoint so their agents call your verified tools) is sensible, and I would treat it as a first-class product path, not a hedge.
5. **Unsourced claims in the PRD.** The "2025 insurance broker and ChatGPT" anecdote (§4.2) has no source in either document. Remove it or cite it. The "18–24 month window" and "50,000 users" numbers are judgement calls, not data.
6. **Market-size numbers are weak support.** The research note itself warns that estimates vary 10×. Use the narrow figure only to show direction, not to size revenue.

### 5.3 Beachhead assessment

| Segment | Willingness to pay | Reach | Verdict |
|---|---|---|---|
| Journalists / NGOs | Low | Easy, viral, credible | **Right first segment** for credibility and citations. Not a revenue segment. |
| Indian agri-finance / crop insurers (PMFBY ecosystem) | High (₹10–50 lakh/yr in the PRD) | Slow, relationship-driven sales | **Real revenue source.** Starts within 6–12 months of launch. |
| Parametric insurers | High | Needs point-level accuracy that v1 data cannot give | **Defer.** Revisit when higher-resolution data is added. |
| Researchers / students | Low | Easy | Good for citations and benchmark credibility. |

**Rating: Medium.** The positioning is sound. The revenue path runs through the segment that is hardest to reach and most sensitive to accuracy.

---

## 6. Financial Feasibility

### 6.1 Unit economics

**Known inputs (from the research note):** Google reports about $0.20 per expert query with a Flash-tier model and about $0.69 with a Pro-tier model. The note says in-region compute on cloud-hosted NASA data adds "cents".

**[Assumption]** A comparable agent here costs $0.15–0.70 per complex query in model tokens, plus $0.02–0.10 in compute and storage. With a precomputed store, simple queries should sit at the low end.

| Scenario | Cost per query | Free user (20 queries/mo) | Pro user (assume 150 queries/mo) |
|---|---|---|---|
| Low | ~$0.20 | ~$4/mo | ~$30/mo |
| Mid | ~$0.40 | ~$8/mo | ~$60/mo |
| High | ~$0.80 | ~$16/mo | ~$120/mo |

**What this shows:**
- A fully used free tier costs **$4–16 per user per month** **[Assumption]**. Even at 1,000 active free users that is $4,000–16,000/month with no revenue against it. Most free users will not use all 20 queries, but the budget must assume some will.
- A Pro price of $15–25/month (₹999–1,499) **does not cover heavy use** at mid or high cost. Pro needs a monthly query cap or fair-use limit, or a cheaper path for repeated queries (cache hits are nearly free).
- The cache is the economic lever. Many queries will repeat (same district, same season), so a hit rate of even 30–50% materially lowers cost **[Assumption]**.

**Recommendation:** Cap free-tier cost with model routing (cheap model for planning and routing, stronger model only for code generation), a cache-first design, and a hard per-user spend ceiling.

### 6.2 Revenue model (from the PRD, unvalidated)

| Tier | Price | Viability |
|---|---|---|
| Free | 20 queries/mo | Marketing cost, not revenue |
| Pro | $15–25/mo (₹999–1,499) | Needs a query cap |
| Team / API | $200–500/mo | Plausible for newsrooms, NGOs and small insurers |
| Vertical / enterprise | $10–50K/yr | The only tier that can fund the company |

**Break-even sketch [Assumption]:** if fixed monthly costs (cloud baseline, monitoring, one-time legal and benchmark work amortised) are about $3,000–6,000, break-even needs roughly **3–6 enterprise-tier accounts** at $10–20K/yr, or a few hundred paying Pro users. The enterprise path is realistic but depends on closing the Indian insurance and agri-finance relationships.

### 6.3 Build cost
For a solo developer the main cost is time. Hard costs in the first six months are modest: cloud, LLM API usage and a domain **[Assumption: low thousands of USD]**. Hiring even one part-time domain expert (an atmospheric scientist or hydrologist) to build and review the benchmark would be money well spent, and it is the item I would least want to skip.

**Rating: Medium.**

---

## 7. Schedule Feasibility

### 7.1 The inconsistency
The PRD's risk table says "ship in 4 months, not 12". Its closing note says "6–12 month build". Both can't be the plan.

### 7.2 Realistic phasing (for one full-time developer) **[Assumption]**

| Phase | Duration | Output |
|---|---|---|
| 0. Ground truth | 2–3 weeks | Earthdata Login, one IMERG file via `earthaccess`, a hand-computed rainfall anomaly, 20 gold-answer questions (the PRD's own checklist) |
| 1. Core pipeline (CLI) | 8–10 weeks | Planner, registry-based resolver with freshness profiles, fetcher, sandbox, verifier for **IMERG (Early/Late/Final) + MERRA-2 only**, citation generator, notebook export, ingestion job (includes ~2–3 weeks for latest-data handling, §3.4) |
| 2. Web app + refusal engine | 6–8 weeks | UI with provenance panel, refusal UX, India district boundaries, auth, quota enforcement |
| 3. Benchmark + private beta | 4–6 weeks | 100–200 question benchmark with unanswerables, 20–50 beta users (journalists), accuracy dashboard |
| 4. Public launch | — | **About 5–6 months from start** |
| 5. v1.5: HLS + MODIS | 2–3 months | Vegetation queries and cloud-cover refusal rules |
| 6. Batch API, vertical pilot | 3+ months | First insurer or agri-lender pilot |

**Conclusion:** A **4-month launch is achievable only for an IMERG-first (rainfall) slice**, with MERRA-2 temperature as a second variable. The full four-dataset v1 realistically needs 8–10 months for one developer. The faster option is a small team (2–3 people).

---

## 8. Legal, Compliance and Ethical Feasibility

| Topic | Assessment |
|---|---|
| Data licensing | NASA Earth-science data is open. Citation is requested and the product already generates it. Low risk. |
| Liability for wrong answers | **Highest legal exposure.** The PRD positions answers as usable "in court, policy, journalism, insurance contracts". A wrong number used for a payout is a real claim risk. Use clear terms of service, a "not a certified determination" statement, confidence levels, and an audit trail for every answer. Take legal advice before selling to insurers. |
| "Citation-grade" claim | Treat it as a claim that must be earned and measured by the benchmark, not asserted in marketing. Overclaiming is itself a trust risk. |
| Earthdata Login terms | Using one shared service account for many users may conflict with NASA's terms. Confirm the rules for redistribution and for a service that accesses data on users' behalf. **[Verify]** |
| Data protection | Little personal data in v1 (email, queries). India's DPDP Act applies once Indian users sign up. |
| Sandbox security | Running LLM-generated code for the public is a security risk and needs gVisor or Firecracker, per-job isolation, resource limits and regular review. |
| Prompt-injection / abuse | User-supplied files and text can try to steer the planner. The "LLM plans, code computes, verifier checks" split helps, but it must be tested. |

**Rating: Medium.**

---

## 9. Operational Feasibility

- **Team:** The PRD's tech stack needs backend, data engineering, frontend, security and a domain scientist. One developer can cover the first three. Security review of the sandbox and scientific review of the refusal rules are the two roles most worth buying in.
- **Ongoing load:** NASA re-versioning, GES DISC migrations, Earthdata Login outages, model API changes and benchmark upkeep are continuous work.
- **Support:** Journalists and insurers will ask "why did you refuse?" and "why does this differ from Giovanni?". Expect support to need domain knowledge.
- **Founder fit:** The PRD states the developer has GenAI automation experience (E2M) and a computer-vision background. Both help, but **neither is geospatial or climate-science experience.** Partnering with a domain scientist or NASA-linked group (IMPACT, Openscapes, SERVIR) closes that gap and adds credibility.

---

## 10. Risk Register

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | Wrong answer reaches a high-stakes user | Medium | Severe | Verifier, confidence levels, refusals, benchmark, terms of service, audit log |
| R2 | 60-second target missed | **High** | Medium | Precomputed Zarr/district aggregates and climatologies; async mode for big jobs |
| R3 | Free-tier cost overrun | Medium | High | Cache-first, model routing, per-user spend ceiling, tier caps |
| R4 | Google/Microsoft ship comparable provenance | Medium | High | Move fast on the benchmark and brand; expose MCP/A2A so their agents call your tools |
| R5 | Scope creep from the PRD's wide example queries | **High** | Medium | Enforce the registry; refuse out-of-scope queries; fix demo queries to in-scope ones |
| R6 | Benchmark seen as self-serving | Medium | Medium | Publish it openly, let outside experts review, report failures too |
| R7 | NASA access or terms change | Low | Severe | Respect terms, keep Copernicus as a v2 fallback, don't redistribute raw data |
| R8 | Sandbox escape | Low | Severe | gVisor/Firecracker, no network, per-job containers, security review |
| R9 | Refusal rate too high, so users feel the product is useless | Medium | High | Track refusal rate; offer a nearest answerable alternative with every refusal |
| R10 | Revenue segment too slow to close | **High** | High | Start insurer and agri-lender conversations during the journalist beta, not after |
| R11 | Solo-builder burnout or bus factor | Medium | High | Narrow v1, add a domain partner, keep the stack simple |
| R12 | Cited facts in the research note age quickly | Medium | Low | The note itself says re-check Google and Microsoft access and pricing quarterly |
| R13 | Provisional (Early/Late) numbers published or used for payouts, then revised when Final arrives | Medium | High | Provisional badge, run type in every response and citation, automatic re-verification and revision notices (§3.4) |
| R14 | Stale or missing recent data because ingestion fails silently | Medium | Medium | Freshness monitoring, alert when latest-date lags expected latency, show cut-off date in every answer |

---

## 11. Corrections and Open Items in the Source Documents

Before the PRD is treated as final, these should be fixed or confirmed:

1. **Archive size:** the PRD says "120+ petabytes". The research note cites NASA's metrics page at about 225.7 PB (152.1 PB in the cloud). Use the sourced figure.
2. **"8,000+ products" and "8 billion shut out":** unsourced. Confirm or soften.
3. **"2.3 million people actually download":** the research note cites this as FY2023 downloaders. The same note says user counts across NASA reports use different definitions, so cite the definition.
4. **Dataset count:** the PRD says "3 dataset families" in some places and lists four rows (IMERG, MERRA-2, HLS, MODIS) in the v1 table.
5. **Benchmark size:** the PRD says 200 questions, the research note says "a few hundred", and the final checklist says 20 to start. State the staged plan (20 → 100 → 200+).
6. **MERRA-2 collections:** see §3.3. The pinned short name does not contain precipitation.
7. **Demo queries:** replace the air-quality and soil-moisture examples with ones v1 can actually answer (or label them as intended refusals).
8. **Competitor claims:** the ❌ entries in the differentiation matrix should be re-verified against current Google and Microsoft documentation, since the research note's sources include vendor-written and secondary coverage.
9. **Unsourced anecdote:** the "2025 insurance broker" case (§4.2).
10. **Pricing facts** (FieldView, Planet, Earth Engine tiers) are third-party and may be out of date, as the research note says.
11. **Timeline:** reconcile "4 months" and "6–12 months".

---

## 12. Recommended Scope: "v1-Lean"

To make the project feasible on a realistic timeline and budget:

**Build**
- **Latest-data handling:** IMERG Early/Late/Final selection, provisional badges, data cut-off date, scheduled ingestion and re-verification (§3.4).
- **Datasets:** IMERG V07 (Early, Late and Final; daily/monthly), MERRA-2 2 m temperature, and (if the flux collection is added) MERRA-2 precipitation for cross-checks.
- **Question types:** district or polygon totals, anomaly against a fixed climatology, time series, and a two-source comparison.
- **Geography:** India first (district level), plus a global bounding-box mode.
- **Outputs:** chart, map, prose, provenance panel, BibTeX/APA, notebook.
- **Refusals:** a rule table covering out-of-scope variables, sub-grid-scale requests, unsupported regions and latency tiers, with a suggested alternative each time.
- **Benchmark:** 100+ questions, at least 30% unanswerable, published at launch.

**Defer**
- HLS and MODIS NDVI (v1.5), point-level insurance triggers, batch API (after pilot), Hindi and regional languages, foundation-model layers, Copernicus.

**Distribution**
- Free tier for journalists and NGOs from day one.
- An MCP endpoint so other agents can call the verified tools.
- Partner conversation with NASA IMPACT, Openscapes or SERVIR during the beta.

---

## 13. Go / No-Go Criteria

Proceed to a full build only if these are true after Phase 0–1 (about 2–3 months):

| Gate | Target |
|---|---|
| Hand-computed ground truth matches the agent's pipeline | ≤ 2% numeric error on 20 gold questions |
| Median latency for common queries (using the precomputed store) | < 60 s |
| Refusal quality on an unanswerable test set | ≥ 90% correct refusals; false-refusal rate < 15% **[Assumption: thresholds to be agreed]** |
| Cost per answered query | < $0.50 with cache enabled **[Assumption]** |
| Demand signal | At least 20 journalists/NGO users willing to test, and 2–3 insurer or agri-lender conversations open |

If accuracy and cost gates pass but demand is weak, pivot to the **MCP/API trust-layer** model (selling verified tools to other agents) rather than a consumer app. If accuracy fails, stop: the whole value proposition is trust.

---

## 14. Summary

| Question | Answer |
|---|---|
| Can it be built? | **Yes.** Every component exists and the data is open and cloud-hosted. |
| Should it be built as written? | **No.** Narrow v1 to rainfall and temperature, add a precomputed data layer, and fix the PRD's scope and date inconsistencies. |
| Is there a market gap? | **Yes, narrower than claimed.** The defensible position is "version-pinned, DOI-cited, re-runnable, refuses when unsure", not generic provenance. |
| What is the biggest risk? | A confident wrong answer in a high-stakes setting, followed by Big Tech closing the gap. Both are addressed by the benchmark, verifier and refusal engine. |
| What is the most likely failure mode? | Overscoping, the 60-second target, and slow revenue from the insurance segment. |
| Overall | **Conditional GO** on the v1-Lean scope, with the gates in §13. |
