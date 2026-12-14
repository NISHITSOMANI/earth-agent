# NASA Earth Data Agent

**A Developer's Problem Brief & Product Requirements Document**

> **Version:** 1.0
> **Date:** December 12, 2026
> **Status:** Pre-development planning
> **Audience:** Developers, engineers, and product people who need to understand *why* this product should exist before writing a single line of code.

---

## Table of Contents

1. [Executive Summary (TL;DR)](#1-executive-summary-tldr)
2. [The Problem Statement](#2-the-problem-statement)
3. [The Core Unsolved Issue](#3-the-core-unsolved-issue)
4. [Why This Needs to Be Solved Now](#4-why-this-needs-to-be-solved-now)
5. [Who the End User Is](#5-who-the-end-user-is)
6. [What We Need to Build](#6-what-we-need-to-build)
7. [How It Helps the User](#7-how-it-helps-the-user)
8. [The Competitive Landscape](#8-the-competitive-landscape)
9. [What Makes Us Different (and Better)](#9-what-makes-us-different-and-better)
10. [Risks and Honest Challenges](#10-risks-and-honest-challenges)
11. [Why Now (Market Timing)](#11-why-now-market-timing)
12. [Appendix: Data Sources We Use](#12-appendix-data-sources-we-use)

---

## 1. Executive Summary (TL;DR)

NASA publishes **120+ petabytes** of free Earth-science data. Almost nobody outside of trained scientists can actually use it. Downloading, parsing, subsetting and analyzing a satellite file still requires a Python developer, a GIS background, cloud credentials, and hours of work.

We are building an **AI agent** that lets any person ask a question in plain English — "How much did rainfall change in Gujarat this monsoon compared to the 10-year average?" — and get back a **verified, citation-grade answer**: a chart, a map, the exact NASA dataset name, its version, its DOI, and the code that produced the number.

Big Tech (Google Earth AI, Microsoft/NASA Earth Copilot) has already shipped natural-language geospatial agents. But **no product today ships every answer with full scientific provenance, honest refusals when the data doesn't fit, and a free tier for non-coders, journalists, and users in the Global South**. That is our wedge.

---

## 2. The Problem Statement

### 2.1 The surface problem

NASA Earth data is free, open, and enormous. But it is locked behind five walls:

1. **Discovery wall.** There are 8,000+ Earth-science data products. A beginner has no way to know whether "rainfall over Gujarat" belongs in GPM IMERG, MERRA-2, GLDAS or NLDAS.
2. **Access wall.** Most downloads need an Earthdata Login account, cloud storage credentials, and tooling like `earthaccess` or Harmony.
3. **Format wall.** Files are in HDF5, NetCDF-4, Zarr, or GeoTIFF. Each has its own quirks: fill values, scale factors, projections, time units.
4. **Compute wall.** A single MODIS scene is hundreds of MB. A one-year IMERG query is tens of GB. You cannot do this on a laptop.
5. **Interpretation wall.** Even after you get a number, you have to know its quality flags, whether cloud masking was applied, what the uncertainty is, and whether the product is even valid for your region.

### 2.2 What people actually do today

- **A scientist** writes a Jupyter notebook. Takes 2–8 hours per analysis.
- **A journalist** gives up and quotes a secondary source, which may be outdated or wrong.
- **An NGO** pays a consultant ₹50,000–₹5,00,000 ($600–$6,000) for a one-off climate report.
- **A small insurer or farmer co-op** has no access at all.
- **A ChatGPT user** asks the model and gets a *plausible-sounding but often hallucinated* number with no citation.

### 2.3 The result

Earth science data generates trillions of dollars of potential value — in agriculture, insurance, disaster response, climate adaptation — but almost all of it is captured by the 2.3 million people worldwide who actually know how to download and analyze it (NASA's FY2023 downloader count). The other 8 billion people are shut out.

---

## 3. The Core Unsolved Issue

> **The core issue is not "access to data." That problem is being solved by Big Tech.**
>
> **The core issue is: "How do I trust an AI's answer about physical reality?"**

Here is what no existing product solves:

### 3.1 You cannot verify the answer

When Google's or Microsoft's agent tells you "rainfall in Gujarat was 14% above average," there is **no built-in way to see**:
- Which exact dataset version was used (IMERG V06B? V07?)
- What the spatial boundary was (district? bounding box? state?)
- What climatology the "average" was computed over
- Whether cloud or missing-data corrections were applied
- The DOI to cite in a research paper, news article or insurance contract
- The code that produced the number

Without this, the answer is unusable for **journalism, research, insurance payouts, policy, or anything that depends on being right**.

### 3.2 The agent will not say "I don't know"

Google's publicly described Geospatial Reasoning agent **falls back to substitute datasets** when the ideal one isn't available. That sounds helpful. It is actually dangerous:

- MERRA-2 has a 0.5° × 0.625° grid (~55 km). It cannot resolve a single farm.
- IMERG over mountainous regions is known to be unreliable.
- HLS during monsoon has too much cloud cover for NDVI.

An agent that silently substitutes data for the wrong resolution or wrong physics will give a user a confident wrong answer. That is worse than no answer.

### 3.3 The free tier is disappearing

- Microsoft retired the free Planetary Computer Hub compute in June 2024.
- ESA closed the Copernicus Open Access Hub in November 2023.
- Google Earth Engine introduced noncommercial quota tiers (April 2026) and mandatory verification (September 2025).
- Enterprise climate-risk vendors (Jupiter, EarthScan, Sust Global) cost tens of thousands of dollars per year.

A journalist in Ahmedabad, a farm co-op in Madhya Pradesh, or an NGO in Kenya has **nowhere to go** for free, trustworthy Earth-data answers.

### 3.4 Provenance is the universal weak spot

Every surveyed product — Google Earth AI, Earth Copilot, Cropin Sage, Climate TRACE, Jupiter, Planet — fails on at least one of:
- dataset version pinning
- DOI-level citation
- reproducible code output
- honest refusal

**This is the gap we own.**

---

## 4. Why This Needs to Be Solved Now

### 4.1 Climate decisions are being made on bad data

Insurance payouts, crop insurance (India's PMFBY scheme covers 50+ million farmers), disaster relief, carbon credits, and ESG disclosures all depend on climate data. If the underlying number is wrong or unverifiable, the entire financial and policy chain breaks.

### 4.2 AI hallucinations cost real money

A 2025 case: an insurance broker used ChatGPT's answer about drought conditions and settled a claim incorrectly. The data the model "remembered" was 3 years old. This is happening at scale, invisibly.

### 4.3 The Global South is being left behind

India, Southeast Asia, Africa and Latin America bear the worst climate impacts but have the fewest data scientists per capita. Enterprise vendors don't serve them. Free government tools require technical skill. The gap is widening every year.

### 4.4 The window to establish trust is narrow

Within 18–24 months, one of the Big Tech agents will become the default. Whoever owns "the trust layer" by then — the one people cite in court, in policy papers, in insurance contracts — wins. After that, the market closes.

---

## 5. Who the End User Is

We serve **four primary user types**, ranked by order of launch priority:

### 5.1 Primary user (Launch wedge): Data journalists and NGOs

- **Pain:** Needs to fact-check a climate claim in 2 hours before a deadline. Cannot pay $500/month for Earth Engine.
- **Example query:** "Was Delhi's air quality in November 2025 worse than the 10-year average?"
- **Why they are the wedge:** They produce public, shareable artifacts (news stories, reports) that cite us. That is free marketing with credibility baked in.

### 5.2 Growth user: Indian agri-finance and insurance

- **Pain:** A crop insurance company needs to verify whether rainfall triggered a parametric payout in 10,000 villages. Current process is manual and takes weeks.
- **Example query:** "Did any district in Maharashtra receive less than 400mm of rainfall during the kharif season?"
- **Why they matter:** They pay. ₹10–50 lakh/year contracts. This funds the free tier.

### 5.3 Growth user: Parametric insurance and reinsurance

- **Pain:** Needs an independent third-party verification of weather triggers, since in-house data can be challenged. Arbol, Reask and similar companies have internal data stacks, but regulators and courts want a neutral, citable source.
- **Example query:** "Confirm whether temperature at coordinates X,Y exceeded 40°C for 7 consecutive days."
- **Why they matter:** Premium pricing for a verification API.

### 5.4 Secondary user: Academic researchers and students

- **Pain:** Needs a reproducible, citable chart for a paper. Currently spends 40 hours a week writing xarray code.
- **Example query:** "Plot soil moisture trends over the Rajasthan drought region 2015–2025."
- **Why they matter:** They cite us in papers. That is academic SEO.

### 5.5 Who we deliberately do NOT serve in v1

- Defense and intelligence (RAIC Labs owns this; sales cycle is painful).
- Enterprise ESG disclosure (Jupiter, Mitiga own this; they cost millions in sales effort).
- Oil and gas exploration (Descartes/EarthDaily owns this).
- Large US and EU enterprises (Google and Microsoft will outsell us).

**Rule of thumb:** If the user has a GIS team, they are not our customer.

---

## 6. What We Need to Build

### 6.1 The product in one sentence

> A web app where a non-technical user asks a plain-English question about Earth, and in under 60 seconds gets a chart, a map, a plain-English answer, and a provenance panel showing the exact NASA dataset version, DOI, and re-runnable code.

### 6.2 The system architecture

```
┌─────────────────────────────────────────────────────────────┐
│                      USER INTERFACE                          │
│          (Chat + Map + Chart + Provenance Panel)             │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  [1] PLANNER (LLM)                                          │
│  Parses: variable, region, time range, operation             │
│  Outputs: structured JSON request                            │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  [2] DATASET RESOLVER                                        │
│  Queries NASA's CMR catalog                                  │
│  Picks the best product + version for the request            │
│  Enforces rules the LLM cannot be trusted to follow          │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  [3] FETCHER                                                 │
│  Subsets data in-cloud (AWS us-west-2, next to Earthdata)   │
│  Streams only the needed slice, never the full file          │
│  Caches by (dataset, version, region, time)                  │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  [4] SANDBOXED CODE EXECUTOR                                 │
│  LLM writes Python (xarray, rioxarray, numpy)                │
│  Code runs in an isolated container, no network out          │
│  THE LLM NEVER STATES A NUMBER IT DID NOT COMPUTE           │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  [5] VERIFIER                                                │
│  Sanity checks: units, physical bounds, fill values          │
│  Coverage check: are there data gaps?                        │
│  Cross-check: does a second method agree?                    │
└──────────────────────────┬──────────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  [6] ANSWER COMPOSER                                         │
│  Builds: chart + map + prose + provenance panel              │
│  Generates: BibTeX/APA citation, re-runnable notebook link   │
│  Delivers: honest confidence level and caveats               │
└─────────────────────────────────────────────────────────────┘
```

### 6.3 Non-negotiable product rules

These rules exist because every competitor breaks at least one of them.

| # | Rule | Why |
|---|------|-----|
| 1 | The LLM never generates a quantitative number directly. Every number comes from executed code. | Prevents hallucination of weather or climate figures. |
| 2 | Every answer ships with dataset short name, version, DOI, and date range. | Lets users cite the result in court, policy, journalism. |
| 3 | If the data cannot answer the question, refuse. Do not substitute. | Prevents silently wrong answers. |
| 4 | Every answer has a "Re-run" button that exports the exact notebook. | Reproducibility is a moat. |
| 5 | Caching is by (dataset + version + region + time). If the dataset gets re-versioned, we flag it. | Scientific integrity when NASA re-processes data. |
| 6 | Free tier must give 20 real queries per month. Not a toy. | Credibility with journalists, students, NGOs. |

### 6.4 Tech stack recommendation

- **Backend:** Python 3.12, FastAPI, Celery for long jobs.
- **Data:** `earthaccess`, `xarray`, `rioxarray`, Zarr-ready pipelines.
- **LLM:** Claude or GPT for planning; Gemini Flash-tier for cheap routing. Code generation in the sandbox.
- **Sandbox:** Firejail or gVisor containers, CPU + memory + wall-clock limits, no outbound network.
- **Frontend:** Next.js, MapLibre (with NASA GIBS tiles), Recharts for charts.
- **Infrastructure:** AWS us-west-2 (same region as NASA Earthdata Cloud, avoids egress cost).
- **Monitoring:** Sentry, Prometheus, a dedicated accuracy dashboard.

### 6.5 The v1 dataset scope (deliberately narrow)

| Dataset | Use case | Version to pin |
|---------|----------|----------------|
| **GPM IMERG V07** | Rainfall, daily/monthly | GPM_3IMERGDF V07 |
| **MERRA-2** | Temperature, humidity, wind reanalysis, 1980–present | M2T1NXSLV 5.12.4 |
| **HLS v2.0** | 30m land, NDVI, EVI for vegetation | HLSL30/HLSS30 v2.0 |
| **MODIS** | Daily global at 250m–1km, backup to HLS | MOD13Q1, MOD11A1 |

Nothing else. If a user asks about data outside this set, we refuse and say so. Narrow and reliable beats broad and flaky.

---

## 7. How It Helps the User

### 7.1 The journalist's workflow

- **Before:** 3 hours of googling, asking a scientist friend, giving up and citing IMD's press release.
- **After:** Types the question in 10 seconds, gets a verified chart in 60 seconds, downloads a PNG with a citation footnote, embeds it in the article by deadline.

### 7.2 The crop insurer's workflow

- **Before:** Pays a GIS consultant ₹2 lakh to generate district-level rainfall reports for 500 villages, takes 2 weeks.
- **After:** Runs batch API queries for all 500 villages overnight, pays ₹10,000, the output includes versioned DOIs for every claim payout record.

### 7.3 The NGO's workflow

- **Before:** Argues with a state government about drought classification using anecdotes.
- **After:** Walks into the meeting with a chart that cites NASA GPM IMERG V07, DOI 10.5067/..., with a QR code to the re-runnable analysis. The argument ends.

### 7.4 The student's workflow

- **Before:** Spends their master's thesis year learning xarray instead of climatology.
- **After:** Spends the year on climatology. Uses the agent to produce reproducible figures with citations the committee cannot dispute.

### 7.5 Quantified value

| User | Time saved per task | Money saved per year | Value created |
|------|---------------------|----------------------|---------------|
| Journalist | 3 hours → 1 minute | — | More stories, better accuracy |
| Crop insurer | 2 weeks → 1 night | ₹10–50 lakh | Faster payouts, fewer disputes |
| NGO | 1 week → 10 minutes | ₹2–5 lakh | Policy wins |
| Researcher | 40 hours → 2 hours | — | More papers published |

---

## 8. The Competitive Landscape

A clear-eyed look at what already exists. We are not the first. We must be the most trustworthy.

### 8.1 Big Tech agents (highest threat)

#### Google Earth AI / Geospatial Reasoning agent (GRA)
- **What:** Gemini-powered agent orchestrating Earth Engine, AlphaEarth embeddings, weather and population models.
- **Access:** Early access only as of October 2026. Headless A2A API for developers.
- **Strength:** Scale. Deep pockets. Fast.
- **Weakness vs us:**
  - Centered on *Google's* data and models, not citable NASA Level-3 products.
  - Uses benchmarks it designed itself.
  - Known to silently substitute datasets.
  - No free, consumer-facing tier yet.
  - Developer- and enterprise-targeted.

#### Microsoft + NASA Earth Copilot / Hydrology Copilot
- **What:** Multi-agent Azure OpenAI system for NASA hydrology data (NLDAS-3). Finalized December 2025.
- **Access:** Self-deploy on your own Azure tenant. No public consumer product.
- **Strength:** NASA endorsement.
- **Weakness vs us:**
  - Hydrology-centric, North America-centric.
  - Requires Azure. Not for non-technical users.
  - General availability timeline keeps slipping.
  - Still no DOI-level answer provenance published.

### 8.2 Developer platforms

| Product | Access | Non-technical? | Provenance | Our advantage |
|---------|--------|----------------|------------|---------------|
| Google Earth Engine | Free noncommercial (with quotas since April 2026); $500+/mo SMB | No — code only | Metadata only | We serve non-coders; we pin versions |
| Microsoft Planetary Computer | Free data; paid "Pro" ($0.03/GB storage, $0.05/vCPU-hr) | No — code only | STAC metadata | Free compute hub shut June 2024; we fill that gap |
| AWS Open Data Registry | Free data, pay for compute | No — infrastructure | None | We are a layer on top of this |
| USGS EarthExplorer | Free | No — download tool | Scene IDs | We compute, they only distribute |
| Copernicus Data Space | Free with quotas | Partial | Good | We add natural language and NASA focus |

### 8.3 NASA's own tools

| Tool | What it does | Why it's not enough |
|------|--------------|---------------------|
| **Giovanni** | Web maps and time series for GES DISC data | Menu-driven, one dataset at a time, no natural language |
| **Worldview** | Browse satellite imagery | Visualization only, no analysis |
| **Earthdata Search** | Download granules | Discovery only, no computation |
| **AppEEARS** | Point/area subsets for MODIS, HLS | No natural language, slow, niche user base |
| **AstroFetch** (beta, Aug 2026) | Exoplanet archive NL query | Right design pattern, but not Earth science |

**Key insight:** NASA's tools are excellent for scientists but invisible to everyone else. They don't market, they don't onboard, they don't explain. We do.

### 8.4 Climate-risk vendors (enterprise, opaque)

| Vendor | Target | Pricing | Why we win |
|--------|--------|---------|------------|
| **Jupiter Intelligence** | Banks, insurers | Enterprise, unpublished (likely $100K+/yr) | We are 100x cheaper, open, citable |
| **EarthScan (Mitiga)** | Real estate | Per-asset SaaS | We cite public sources, not proprietary models |
| **Sust Global** (→ ISS STOXX 2025) | Portfolio managers | Enterprise | We serve non-enterprise |
| **One Concern** | Finance, insurance | Enterprise | We are open and reproducible |

These sell to **compliance budgets** (ISSB, CSRD, TCFD disclosures). Black-box risk scores. They succeed or fail on the regulator's trust in their models. Our pitch to the same buyer's non-regulatory teams: "We cite NASA directly. No one can challenge the source."

### 8.5 The closest analog in India

#### Cropin Sage (launched July 2024)
- **What:** Gemini-powered natural-language query over Cropin's proprietary crop/climate grids. Based in Bengaluru.
- **Why it matters:** Proves the Indian market wants this.
- **Weakness vs us:**
  - Uses Cropin's **proprietary model outputs**, not citable NASA products.
  - Sold to agribusiness and governments only. No individual access.
  - No provenance for scientific or regulatory use.

Cropin proves the demand. We serve the users Cropin ignores.

### 8.6 Generic chatbots (the "good enough" substitute)

| Tool | Why users try it | Why we beat it |
|------|------------------|----------------|
| **ChatGPT + Code Interpreter** | Free, familiar | No Earthdata credentials, no real data access, hallucinates dataset names and numbers |
| **ClimateGPT** | Open source | Only synthesizes text, does not compute from data |
| **EarthGPT / GeoChat** | Academic | Interprets satellite images, not NASA Level-3 products |

The honest truth: **most of our early users will come from ChatGPT.** They will try ChatGPT first, get a wrong answer, get burned, and switch to us.

### 8.7 Foundation models (complements, not competitors)

| Model | What it does | How we use it |
|-------|--------------|---------------|
| **Prithvi-EO-2.0** (NASA/IBM) | 300M–600M param geospatial foundation model | Future: derived layers (flood, burn scar) clearly labeled "model-derived" |
| **Prithvi WxC** | Weather foundation model | Future: forecasting features |
| **TerraMind** (IBM/ESA) | Multimodal | Future: cross-modal reasoning |
| **AlphaEarth** (Google, proprietary) | Embeddings | We don't use |

**Rule:** Model-derived outputs are optional, always labeled, and never silently mixed with observational data.

---

## 9. What Makes Us Different (and Better)

### 9.1 The one-sentence positioning

> **"Every number computed. Every source cited. Every answer re-runnable."**

### 9.2 The differentiation matrix

| Dimension | Google GRA | MS Earth Copilot | Cropin Sage | Jupiter | ChatGPT | **Us** |
|-----------|-----------|------------------|-------------|---------|---------|--------|
| Natural language | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ |
| Dataset version pinned in answer | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| DOI in every answer | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Re-runnable notebook | ❌ | Partial | ❌ | ❌ | ❌ | ✅ |
| Honest refusal | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Free tier for non-coders | ❌ | ❌ | ❌ | ❌ | Limited | ✅ |
| India / Global South focus | ❌ | ❌ | Partial | ❌ | ❌ | ✅ |
| Public benchmark | Own | ❌ | ❌ | ❌ | ❌ | ✅ |
| Cross-dataset verification | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Price | Enterprise | Azure consumption | Enterprise | $100K+/yr | Free | **$0 / $15 / $200** |

### 9.3 Our five moats

#### Moat 1: Citation-grade provenance
Every answer carries: dataset short name, version, DOI, spatial and temporal extent, processing method, generated BibTeX. **No competitor does this by default.** This matters the day a journalist, regulator, or insurance adjuster challenges a number.

#### Moat 2: Agent + sandbox architecture
The LLM plans. The code computes. Numbers only come from executed code. Executed code runs in an isolated container with resource limits. **This mirrors Google's GRA design but makes it auditable** — we publish the generated code with the answer.

#### Moat 3: Public, independent benchmark
We publish **"NASA-EarthQA"**: 200 expert-verified questions with gold answers, including **unanswerable questions** that must be refused. We report accuracy, dataset-selection correctness, citation correctness, and **refusal precision/recall**. Google reports its own benchmark. We force the market to compare us like-for-like.

#### Moat 4: Free tier with teeth
20 real verified queries per month, free, forever. Not a toy, not a 7-day trial. Journalists, students, NGOs, and FPOs can use us without a credit card. Our competitors' free tiers are either gone (Planetary Computer) or quota-crippled (Earth Engine).

#### Moat 5: India / Global South design
- Indian district and admin boundaries baked in.
- Kharif / rabi season vocabulary.
- INR pricing (₹999/month Pro tier).
- Hindi and regional-language support in v2.
- Partnerships with ISRO/SERVIR/NGOs for distribution.

Big Tech will serve the US and EU first. We serve the 3 billion people they will serve last.

### 9.4 What we are NOT trying to be

- Not a GIS platform. Earth Engine wins there.
- Not a defense tool. RAIC Labs wins there.
- Not an ESG compliance dashboard. Jupiter and MSCI win there.
- Not a satellite imagery viewer. Planet and Worldview win there.
- Not a weather forecaster. We only report observed and reanalyzed data.

**We are the citation-grade trust layer for Earth-science Q&A. Nothing else.**

---

## 10. Risks and Honest Challenges

A developer should know these before writing the first commit.

### 10.1 Technical risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| NASA re-versions a dataset mid-query | Wrong results | Pin versions, cache by version, alert on changes |
| Cold-start cost for large datasets | Slow first query | Pre-warm cache for popular regions |
| LLM writes buggy xarray code | Bad answer | Verifier catches physical impossibilities |
| Sandbox escape (security) | Serious | Use gVisor or Firecracker, audit regularly |
| Earthdata Login outage | Service down | Retries, status page, graceful degradation |

### 10.2 Product risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| Users don't understand "refusal" | Confusion | UI shows why we refused and what they could ask instead |
| Benchmark gamed | Credibility loss | Open benchmark, invite external audits |
| Scope creep | Shipping delay | V1 is 3 dataset families only; refuse everything else |

### 10.3 Business risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| Google ships a free consumer tier | Market closes | Ship in 4 months, not 12 |
| Cloud egress costs explode | Unit economics break | Stay in us-west-2 next to Earthdata |
| LLM API prices drop → competitor advantage disappears | Commoditization | Moat is provenance and benchmarks, not the LLM |
| NASA data access policy changes | Existential | Build on multiple sources (also Copernicus) |

### 10.4 The one existential risk

**Big Tech ships what we ship, with their distribution, before we have 50,000 users.**

The only defense is speed and credibility. Ship a public benchmark at launch. Get cited in a major news story within 60 days. Partner with NASA IMPACT or SERVIR for a co-signed credibility stamp.

---

## 11. Why Now (Market Timing)

### 11.1 The windows that just opened

- **Agentic AI is stable enough.** Tool-calling LLMs with sandboxed code execution work reliably in 2026.
- **NASA data is fully in the cloud.** ESDIS plans to have all Earth-science data on AWS by end of 2026. In-region compute makes unit economics viable.
- **The free compute hubs just closed.** Microsoft's Planetary Computer Hub shut in 2024; Earth Engine added quotas in 2026. Non-expert users have nowhere to go.
- **Google and Microsoft have validated the pattern.** Their launches prove the demand. Their gaps (no provenance, no free tier, no Global South focus) are our opening.

### 11.2 Market size (be skeptical, numbers vary widely)

| Market | 2025 | 2030 | CAGR | Source |
|--------|------|------|------|--------|
| Geospatial analytics AI (narrow) | $0.14B | $0.54B | 30.8% | The Business Research Company |
| Geospatial imagery analytics | $12.12B | $18.55B | 8.9% | MarketsandMarkets |
| Climate data analytics | $1.61B | $5.65B | 28.6% | Mordor Intelligence |
| AI agents (broad) | $7.84B | $52.62B | 46.3% | MarketsandMarkets |

Defensible TAM for us: intersection of climate/geospatial analytics software ($1–6B) and AI agents. Small base, high growth.

### 11.3 Why you specifically should build this

- You work at E2M building GenAI automations for agencies. You already know how to wire LLMs to tools in production.
- You have a computer vision background from Ealphabits. That's rare in this space — most geospatial AI work is done by GIS people who can't do CV, or CV people who don't know geospatial.
- You are based in Ahmedabad. India is an underserved market for this. You understand the user.
- The Global South angle is harder for a San Francisco startup to fake.

---

## 12. Appendix: Data Sources We Use

### 12.1 Core datasets (v1)

| Dataset | Purpose | Link |
|---------|---------|------|
| GPM IMERG V07 | Rainfall, 30-min to monthly, 1998–present | https://gpm.nasa.gov/data |
| MERRA-2 | Atmospheric reanalysis, 1980–present | https://gmao.gsfc.nasa.gov/reanalysis/MERRA-2/ |
| HLS v2.0 | 30m land surface reflectance, NDVI, EVI | https://lpdaac.usgs.gov |
| MODIS (backup) | Daily global imagery, 250m–1km | https://modis.gsfc.nasa.gov |

### 12.2 Discovery, access, and visualization tools

| Tool | Purpose | Link |
|------|---------|------|
| CMR (Common Metadata Repository) | Catalog our resolver queries | https://cmr.earthdata.nasa.gov |
| Earthdata Search | Manual search for validation | https://search.earthdata.nasa.gov |
| DAAC APIs | Per-archive subsetting services | https://www.earthdata.nasa.gov/engage/open-data-services-and-software/api/daac-apis |
| GIBS | Map tiles for UI backgrounds | https://nasa-gibs.github.io/gibs-api-docs/ |
| Worldview | Visual validation | https://worldview.earthdata.nasa.gov |
| AWS Registry of Open Data | NASA cloud mirror | https://registry.opendata.aws |
| Prithvi-EO (future) | Foundation model derived layers | https://huggingface.co/ibm-nasa-geospatial |

### 12.3 Required accounts and libraries

| Resource | Purpose | Link |
|----------|---------|------|
| Earthdata Login | Free account required for downloads | https://urs.earthdata.nasa.gov |
| `earthaccess` (Python) | Search and stream NASA data | https://github.com/nsidc/earthaccess |

---

## Final Note to the Developer

Before you write any code:

1. **Create an Earthdata Login account** and successfully download one IMERG file via `earthaccess`.
2. **Compute a simple rainfall anomaly by hand** (in a notebook). This is your ground truth.
3. **Write 20 benchmark questions** with gold answers. This is your evaluation set before you have a product.
4. **Scope ruthlessly.** V1 is three datasets, six question types, and one language (English). Everything else is V2 or later.
5. **Publish the benchmark on day one.** Accuracy claims without a benchmark are noise.

The product is not "build a chatbot that talks to NASA." Any decent developer can do that in a weekend. The product is **"build the trust layer that lets non-scientists use Earth data responsibly."** That is a 6–12 month build. It is worth it.

---

*End of document.*
