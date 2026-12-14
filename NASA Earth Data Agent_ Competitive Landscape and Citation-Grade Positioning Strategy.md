# Competitive Landscape: "NASA Earth Data Agent" (Plain-English, Provenance-Grade Answers from GPM IMERG, HLS/MODIS, MERRA-2)

The opening for a NASA Earth Data Agent is real but shrinking: Google (Earth AI Geospatial Reasoning agent, October 2026) and Microsoft/NASA (Earth Copilot and Hydrology Copilot, production-grade in December 2025) now offer plain-English geospatial Q&A, but neither is built around **citation-grade provenance (dataset short name + version + DOI + reproducible code) for NASA's specific atmospheric and precipitation products**. Neither has a free, Global-South-first tier for non-coders, and neither is designed to say "this data can't answer that." A new entrant should own the "verifiable answer" layer — the trust and reproducibility rails — not the data or the model.

## TL;DR

- **Big Tech has already shipped natural-language Earth data agents.** Google's Geospatial Reasoning agent scored 0.82 vs 0.50 for plain Gemini 2.5 Pro on Google's own Q&A benchmark, and costs about $0.20 of model tokens per expert query. Microsoft/NASA Earth Copilot is moving from prototype to production, and Hydrology Copilot is built on NLDAS-3. A generic "chat with satellite data" product is no longer a differentiated idea.
- **The defensible gap is provenance plus honesty plus access.** No surveyed product puts dataset version, DOI, executed code and uncertainty on every answer. None publishes refusal and accuracy benchmarks on NASA products. None offers a free or cheap tier aimed at journalists, NGOs and Indian/Global-South SMEs. Earth Engine itself has added commercial fees (from $500/month for SMB) and, since April 27, 2026, monthly quotas even for noncommercial users.
- **Recommended position:** a "scientific citation-grade" agent. The LLM plans and writes code, sandboxed code computes every number, and every answer ships with dataset/version/DOI, a map, a chart and a re-runnable notebook. Launch with a public benchmark and one vertical wedge (agriculture/monsoon risk in India, or data journalism). Market tailwinds are strong but the forecasts are noisy: AI agents are projected at $52.62B by 2030 (46.3% CAGR, MarketsandMarkets), and climate-risk analytics growth is put at about 17–29% CAGR depending on the analyst.

## Key Findings

1. **Natural-language Earth data access is now a Big Tech feature, not a startup category.** Google Earth AI's Geospatial Reasoning agent (GRA) widened early access on October 14, 2026 through "Ask Google Earth" and a headless agent-to-agent (A2A) API.\[1\] Microsoft and NASA finalized a production-grade, multi-agent Earth Copilot for hydrology (NLDAS-3) in December 2025.\[2\]\[3\]\[4\]
2. **Provenance is the weak spot everywhere.** Google's GRA "tracks source attribution" and Microsoft's copilot "retrieves authoritative explanations."\[3\]\[5\] But neither markets DOI-level, version-pinned, re-runnable outputs. NASA's own new tools (AstroFetch for exoplanets) show the right pattern — expose the generated query so users can check it — and explicitly label results as drafts.\[6\]
3. **The free-access ground is shifting under users.** Microsoft retired the free Planetary Computer Hub (compute) on June 6, 2024.\[7\] ESA closed the Copernicus Open Access Hub on November 2, 2023.\[8\] Earth Engine added verification (September 2025) and quota tiers (April 2026) for noncommercial use.\[9\]\[10\] Each change strands non-expert users and pushes them toward either code or paid plans.
4. **The climate-risk analytics vendors are consolidating, and they serve enterprises.** Sust Global went to ISS STOXX (August 2025). Cervest/EarthScan assets went to Mitiga Solutions (2023). Descartes Labs went to EarthDaily Analytics (October 2024).\[11\]\[12\] Jupiter Intelligence is partnering with consultancies (Arcadis, November 2025).\[13\]\[14\]\[15\] These are opaque, enterprise-priced products for TCFD/ISSB disclosure, not open, verifiable answers.
5. **Vertical "chat with ag/climate data" already exists in India.** Cropin Sage (Bengaluru, July 2024) uses Gemini Flash 1.5 to translate natural-language questions into SQL over Cropin's own crop and climate grids.\[16\] At launch it covered 13 key crops, including wheat, rice, potato and maize, which Cropin says account for almost 80% of world food demand; it is sold to agribusinesses and governments. It proves demand in the Indian market but uses proprietary model outputs, not citable NASA products.
6. **Funding in 2026 is going to "geospatial AI" infrastructure and agents.** Xoople raised a $130M Series B (April 2026),\[17\] Lgnd AI is raising a $20M Series A (Axios Pro, October 7, 2026), Stellaria raised a $6.8M seed (August 2026)\[18\] and Sensat raised £3M (June 2026).\[19\] Investors are pricing in the category, which helps fundraising but also means fast followers.

## Details

### 1. Big Tech platforms and agents

**Google Earth Engine + Earth Engine Data Catalog** (earthengine.google.com)
- **What it does:** a multi-petabyte catalog of analysis-ready satellite and climate data with planetary-scale compute, accessed through JavaScript, Python and REST APIs. Third-party comparisons put the catalog at 90+ PB and 1,000+ curated datasets.\[20\]\[21\] It includes GPM IMERG, MODIS, HLS-type Landsat/Sentinel and MERRA-2 collections.
- **Target user:** data scientists, academics, NGOs with GIS staff, and enterprises.
- **Pricing:**
  - Noncommercial use is free. Since April 27, 2026 every noncommercial project has a monthly compute quota (EECU-hours) under three tiers: Community, Contributor and Partner. Projects that exhaust the quota enter a restricted mode rather than being billed. A verification questionnaire has been mandatory since September 26, 2025.\[9\]\[22\]\[23\]
  - Commercial use: online EECU-hours cost $0.40/hr for the first 10,000 hours, then $0.28, then $0.16 at volume. Google Cloud's Earth Engine pricing page lists an Individual & SMB Basic plan at $500/month with 100 batch EECU-hours included, while a usage-only "Limited" plan sits below that.
- **Natural language:** none in Earth Engine itself; it requires code. Natural language now arrives through Google Earth AI (below).
- **Provenance:** strong catalog metadata (asset IDs and provider citations). Versioning depends on asset IDs, and user code must pin them. No automatic DOI-in-answer.
- **Strengths:** scale, catalog breadth, speed, and the ecosystem of tutorials and apps.
- **Weaknesses:**
  - A coding barrier.
  - Commercial pricing locks out small businesses.
  - Policy churn — quotas, and some datasets licensed for noncommercial use only.\[22\]\[24\]
  - Lock-in.

**Google Earth AI / Geospatial Reasoning agent (GRA)** (research.google, arXiv 2610.15750)
- **What it does:** a Gemini-powered agent that orchestrates a range of Google tools and data:\[25\]
  - Remote Sensing Foundation models, the Population Dynamics Foundation Model, AlphaEarth Foundations embeddings, WeatherNext and flood forecasting;\[25\]
  - Google Maps data, Earth Engine and Data Commons.\[25\]
  It plans multi-step workflows up front and runs them in a workspace outside the context window. Users can upload CSV/GeoJSON and join their own data to Google's models.\[26\]
- **Access (October 14, 2026):** limited, experimental early access through an "Ask Google Earth" deep-analysis update and a headless A2A API for developers.\[1\]\[27\]
- **Performance claims (Google's own):**
  - In the 2025 blog, GRA scored 0.82 overall Q&A accuracy vs 0.50 for a baseline Gemini 2.5 Pro agent and 0.39 for Gemini 2.5 Flash.\[28\]
  - In the 2026 technical report, the full agent costs about $0.199 per GeoExpertQueries query with Gemini 3.8 Flash vs $0.688 with Gemini 3.1 Pro, and Flash scores higher (62.7 vs 47.6).\[1\]
- **Provenance:** "tracks source attribution" and picks fallback datasets when local coverage is thin.\[5\]\[29\] That fallback behaviour is useful but is the opposite of strict, version-pinned reproducibility.
- **Threat level: highest.** It is a direct functional overlap. Its weaknesses for our target users: early access only; centred on Google data and models (AlphaEarth embeddings, population models) rather than citable NASA Level-3 products; benchmarks it designed itself; and no published refusal behaviour.

**Microsoft Planetary Computer / Planetary Computer Pro** (planetarycomputer.microsoft.com)
- **What it does:** a free public STAC catalog and API with 50+ PB across 120+ datasets, per third-party comparison.\[21\]
- **Hub retirement:** the free JupyterHub compute ("Hub") was retired on June 6, 2024 to meet Microsoft security requirements, and Hub data was deleted on September 4, 2024.\[7\]\[30\]
- **Planetary Computer Pro (GeoCatalog):** a paid, bring-your-own-data Azure service. Pricing: $0.05 per vCPU-hour for ingest, $0.007 per 10K operations, $0.03/GB-month storage and $0.05/GB bandwidth.\[31\]\[32\]
- **Target user:** developers and enterprises on Azure.
- **Natural language:** not native; it comes through Earth Copilot (below).
- **Provenance:** STAC metadata gives good dataset-level lineage, but there is no answer-level citation.

**NASA Earth Copilot / Hydrology Copilot (Microsoft + NASA IMPACT)**
- **History:**
  - Announced as a prototype in November 2024, aimed at making more than 100 PB of NASA data searchable through Azure OpenAI and integrated with NASA's VEDA dashboard.\[33\]\[34\]\[35\]
  - "Earth Copilot 2.0" (November 2025 coverage) moved to a production-ready, agent-framework architecture.\[33\]
  - In December 2025 NASA and Microsoft finalized a multi-agent version for hydrology built on NLDAS-3.\[2\]\[36\] Microsoft describes its flow as: interpret the question, identify the variables, retrieve authoritative explanations, run geospatial queries, then present maps, charts and narrative.\[3\]
- **Stack:** Azure OpenAI, Foundry agents, Synapse for structured data, and AI Search for grounding.\[35\]
- **Target user:** scientists first, with "communities, agencies, and companies" as the stated goal. NASA-funded teams can request Azure subscriptions through SMCE.\[4\]\[35\]
- **Pricing:** no public consumer product. Code and guidance to "recreate it in your own Azure tenant" are published.\[35\]
- **Strengths:** NASA's endorsement, and it uses the same "map + chart + narrative" output we plan.
- **Weaknesses:** currently hydrology/NLDAS-centric (North America); an Azure-tenant deployment model; and the public, general-availability timeline has slipped repeatedly (early 2025 was expected).\[34\]
- **Note:** much coverage is Microsoft's own customer-story material — vendor-sourced.\[35\]

**AWS Earth on AWS / Registry of Open Data** (registry.opendata.aws)
- **What it does:** free-to-access open data on S3. The Registry passed 1,000 datasets in 2026 (1,143 by a later 2026 post) and more than 400 PB.\[37\]\[38\]
- **NASA's presence:** on May 4, 2026, NASA ESDIS exposed more than 6,000 Earth science collections, grouped into about 300 entries. ESDIS is migrating more than 170 PB to AWS and plans to have all Earth science data on AWS by the end of 2026 (a plan, not yet confirmed done).\[39\]\[40\]\[41\]
- **Natural language / provenance:** none; it is infrastructure. The Amazon Sustainability Data Initiative (ASDI) offers cloud-credit grants.\[42\]
- **Relevance:** this is our likely **data plane**, not a competitor. In-region access to NASA Earthdata Cloud (us-west-2) avoids egress and is key to unit economics.

### 2. NASA and agency tools (free, mostly expert-oriented)

| Tool | What it does | User | NL/LLM? | Provenance | Notes |
|---|---|---|---|---|---|
| Giovanni (GES DISC) | Web maps, time series and area averages for gridded data including IMERG and MERRA-2 | Scientists, students | No (menus) | Good: names dataset and version; lineage file | Still operating in late 2026 (maintenance outages logged Aug 12 and Nov 4, 2026). GES DISC is "migrating to Earthdata"; HTTPS access to on-premises servers ends no earlier than Sep 30, 2026\[43\]\[44\] |
| Worldview / GIBS | Browse near-real-time imagery tiles | Public, media | No | Layer names only | GIBS/Worldview drew about 20M unique IPs in FY2024\[45\] |
| Earthdata Search | Discover and download granules through CMR | Technical users | Keyword search; agentic search is in research | Strong (CMR metadata, DOIs) | Data discovery only, no answers |
| AppEEARS (LP DAAC) | Point/area subsets and time series of MODIS, HLS and others | Ecologists, ag analysts | No | Good (product and version in outputs) | Closest no-code analog for vegetation queries |
| Panoply (GISS) | Desktop netCDF/HDF plotting | Scientists | No | File-level | Requires downloaded files |
| USGS EarthExplorer | Landsat and other scene search/download | GIS users | No | Scene IDs | Download-centric |
| Copernicus Data Space Ecosystem | Free Sentinel archive, STAC/OData/S3, Sentinel Hub and openEO APIs, hosted Jupyter, browser | EU and global technical users | No | Good, with a "traceability API" | Replaced the Open Access Hub, which shut Nov 2, 2023 after serving about 750,000 users and 590 PB. More than 30,000 active users 7 months after launch\[8\]\[46\] |

**Scale context:** NASA's FY2024 Science Data Repository Metrics report (published March 2026) counts about 28.4M unique IPs for Earth Science. That is 8.4M on Earthdata plus 20M on GIBS/Worldview.\[45\] The Earthdata metrics page lists a total archive of about 225.7 PB (152.1 PB in the cloud) and 14.1M distinct users by Google Analytics.\[47\] NASA's AWS blog says Earth Science serves "more than 8M users a year."\[39\] These "user" counts use different definitions; FY2023 counted about 2.3M actual downloaders receiving 112 PB.\[48\] **Implication:** millions of people touch NASA Earth data, but only low single-digit millions actually download and analyze it. Our target market is the gap between those two numbers.

**NASA's own AI assistants:**
- Earth Copilot and Hydrology Copilot (above).
- **AstroFetch** (beta, August 2026; NExScI/IPAC) for the Exoplanet Archive. It turns natural language into ADQL, shows the query it ran, can plot and run Python, and warns that results are drafts.\[6\] It is not Earth science, but it is the closest design precedent for "show your work."
- A 2026 arXiv paper (2607.02387) describes a publicly deployed **agentic dataset-search** service across NASA geoscience holdings (Worldview, Giovanni, Science Discovery Engine, Harmony), built on NASA-IMPACT embeddings.\[49\]\[50\] It handles discovery, not computed answers.

### 3. Open-source building blocks (enablers, not rivals)

- **earthaccess** (NASA/NSIDC/Openscapes): Python search, download and streaming over CMR with Earthdata Login. It can virtualize granules into xarray datasets, and its current minimum is Python 3.12.\[51\]\[52\] It handles roughly 80% of the "fetch the right granules" problem for our sandbox.
- **xarray, Pangeo, STAC browsers, openEO:** the standard analysis stack. All require code. Pangeo's community JupyterHubs serve research users.
- **OpenGeoAgent + NASA Earthdata QGIS plugin** (Qiusheng Wu, 2026): natural-language and voice prompts in QGIS through an OpenAI Codex provider. It can search HLS and run PyQGIS.\[53\] It is a significant open-source signal: free agent wrappers over Earthdata already exist for GIS-literate users.
- **Implication:** an "LLM + earthaccess + xarray" agent is reproducible by a skilled developer in weeks. Our moat cannot be the plumbing. It has to be the verification layer, the benchmarks, the UX for non-coders, and distribution.

### 4. Chatbot/LLM approaches

- **ChatGPT (code interpreter/agents) + NASA data:** it can write earthaccess code, but the sandbox usually has no Earthdata credentials or network access to the data. It also hallucinates dataset names and versions, and gives no provenance guarantee. This is the "good enough" substitute we must clearly beat on correctness and citations.
- **ClimateGPT** (Erasmus.AI / ECI, with AppTek and EQTY Lab): open LLM family (7B–70B, built on Llama 2) for climate *text* synthesis. Free for researchers, with more than 10,000 Hugging Face downloads.\[54\]\[55\]\[56\] It does not compute from data.
- **EarthGPT** (arXiv 2401.16822) and **GeoChat:** multimodal LLMs for interpreting remote-sensing *images* (captioning, detection).\[57\] Research artifacts, not data-query products.
- **GeoLLM:** a research method that pulls geographic knowledge out of LLMs. Not a product.

### 5. Foundation models (complements; possible features)

- **Prithvi-EO-2.0** (NASA/IBM/Jülich): 300M and 600M parameter versions (plus tiny and 100M variants). Trained on 4.2M HLS V2 time-series samples at 30 m. It beats Prithvi-EO-1.0 by 8% on GEO-Bench and is open on Hugging Face and IBM TerraTorch.\[58\]\[59\] Field uses include flood, burn-scar and crop mapping. It is deployed as modules on Purdue's Anvil HPC alongside Clay, Aurora and **TerraMind** (IBM/ESA).\[59\]\[60\]
- **Prithvi WxC:** the weather/climate counterpart.\[61\]
- **SpectralGPT:** a spectral remote-sensing foundation model (research).
- **Google AlphaEarth Foundations:** proprietary embeddings exposed through Earth Engine and Earth AI.
- **Implication:** foundation models give *derived* layers (flood masks, crop types). For citation-grade answers they should be optional, clearly labelled "model-derived" outputs, never mixed silently with observational products.

### 6. Commercial EO and analytics platforms

| Company | What / user | Pricing | NL/LLM | Provenance | Status / notes |
|---|---|---|---|---|---|
| Planet Insights Platform (incl. Sentinel Hub) | Imagery and analytics APIs; analysts and enterprises | Starter $1,100/yr; Professional $5,500/yr; Scale $12,000/yr; Enterprise custom; 30-day free trial; PlanetScope streaming in credits (7 MC per tile)\[62\]\[63\] | No native chat | Product and scene IDs | EO Browser shut Feb 2025, its role split between Copernicus Browser (free) and Planet (paid)\[64\] |
| Descartes Labs → EarthDaily Analytics | Geospatial AI for insurance (Marigold), energy (Iris), mining (Ascend), US government (Retina, Wayfinder)\[12\]\[65\] | Enterprise | Not public | Proprietary | Acquired Oct 15, 2024; tied to the EarthDaily Constellation\[15\]\[66\] |
| Climate TRACE | Free asset-level emissions inventory; policy, media, NGOs | Free, CC BY 4.0\[67\] | No chat found | Versioned releases (v5.x) | 744M+ assets, 2025 global emissions 60.63 Gt CO2e (Feb 26, 2026 release); monthly releases since Mar 2025\[68\]\[69\] |
| Xoople (Spain) | Building an EO "system of record" for AI; enterprise and government | Not public | — | — | $130M Series B, Apr 2026; L3Harris sensor deal\[70\] |

### 7. Climate-risk analytics (enterprise, disclosure-driven)

| Company | What / user | Pricing | NL/LLM | Status |
|---|---|---|---|---|
| Jupiter Intelligence | Asset- and portfolio-level physical risk to 2100; banks, insurers, real estate\[14\]\[71\] | Enterprise, unpublished | Not described | $85–100M raised in total, depending on source (CB Insights $88.53M); $54M Series C co-led by Clearvision Ventures and MPower Partners (October 2021); Arcadis alliance Nov 2025; ERM partnership Feb 2026 |
| Cervest → EarthScan (Mitiga Solutions) | Multi-hazard risk SaaS for real estate and consultancies\[71\] | Per-asset SaaS plus API, unpublished\[72\] | No | Cervest raised a $30M Series A (2021), went into administration in 2023; Mitiga (a Barcelona Supercomputing Center spin-out) acquired the assets\[14\]\[73\]\[74\] |
| Sust Global | Geospatial AI physical-risk data for portfolios\[75\] | Enterprise | No | Acquired by ISS STOXX (announced Aug 5, 2025)\[14\] |
| One Concern | Hazard science + AI for finance, insurance and real estate\[71\] | Enterprise | No | Raised $45M Series C;\[76\] 2025–26 status not verified |
| ClimateAi | ClimateLens; FICE model (May 2025); agribusiness and food supply chains\[77\]\[78\] | Enterprise | Not a chat product | About $38M raised (Series B $22M, 2023); a third-party "ceased operations" claim conflicts with 2025 product news, so treat it as unverified\[79\]\[80\]\[81\] |
| Mitiga Solutions | Hazard and climate risk (see EarthScan) | Enterprise | No | Owns EarthScan\[14\] |
| Climavision | Private weather radar + forecasting | Enterprise | Not verified | Not researched in depth |

**Read-across:** these sell to compliance budgets (ISSB/IFRS S2, CSRD, TCFD). Prices are unpublished, and in practice deals typically run to five or six figures a year. None offers open, citable, re-runnable answers. That is a positioning gift: "show the dataset, version, DOI and code" is the opposite of a black-box risk score.

### 8. Agricultural intelligence

- **Cropin** (India): Cropin Cloud plus **Cropin Sage** (July 17, 2024). Gemini Flash 1.5 translates questions to SQL over 3×3 m, 10×10 m or 5×5 km grids. It covered 13 key crops at launch (almost 80% of world food demand, per Cropin's July 17, 2024 release), runs on GKE, and is sold to agribusinesses and governments.
  - It is the **closest analog in India**, but answers come from Cropin's proprietary crop models, not citable public datasets.
- **Bayer Climate FieldView:** a farm data platform. The US pricing page lists Basic at $0/yr and Plus at $649/yr. Dealers listed Prime at about $250/yr and Premium at $1,399/yr in March 2025, but these may have been discontinued.\[82\]\[83\] No LLM interface was found.
- **aWhere:** ag-weather data. Reportedly absorbed into DTN (not confirmed). DTN agreed in December 2026 to sell its agriculture and weather-risk businesses to Cultura Technologies (Constellation Software), closing expected Q1 2027.\[84\]\[85\]
- **Taranis:** AI crop scouting from aerial imagery, about $99.5M raised (Tracxn).\[86\] It is a field-level tool, not a data-query tool.

### 9. Insurance and parametric

- **Arbol:** AI-powered parametric insurance and reinsurance capacity.\[87\]
  - $60M Series B (April 30, 2024).\[88\]
  - Wildfire parametric cover up to $10M (September 25, 2025).\[87\]
  - Its affiliate dClimate is releasing the TESSERA geospatial foundation model openly on AWS.\[89\]
  - **Relevance:** parametric triggers are built on exactly the kind of index data we serve (IMERG rainfall, reanalysis temperature). Arbol is a potential *customer* for verifiable trigger checks, and it competes only on its in-house data stack.
- **Reask** (tropical cyclone and wind risk models) and **Praedicat** (casualty/liability analytics) are enterprise model vendors with no public pricing. They were not researched in depth and are not data-query products.

### 10. New 2025–2026 AI-geospatial entrants

- **Xoople:** $130M Series B, April 2026.\[90\]
- **Lgnd AI:** raising a $20M Series A for near-instant image analysis (Axios Pro scoop, October 7, 2026; PitchBook lists the round as in progress, with $9M raised earlier).
- **Stellaria (formerly Farmin, UAE):** $6.8M seed at a $114.4M valuation (August 2026) for an "AI operating system for geospatial intelligence."\[18\]
- **Sensat (UK):** £3M (June 2026) for agentic natural-language querying of infrastructure digital twins.\[91\]
- **RAIC Labs (formerly Synthetaic):** marketed as "ChatGPT for satellite imagery" for defense.\[92\]
- **Pattern:** money is flowing to proprietary data plus agents for enterprise and defense. Almost none of it targets open-data, citation-grade answers for non-technical users.

## Market Gaps a New Entrant Can Own

1. **Non-coders.** Every free tool listed is either menu-driven and dataset-specific (Giovanni, AppEEARS) or code-first (Earth Engine, Planetary Computer, earthaccess). Big Tech agents exist but are early-access, enterprise- or developer-gated.
2. **Reproducibility and provenance as the product.** No surveyed product returns, by default, all of the following:
   - collection short name and version (e.g., GPM_3IMERGDF V07, M2T1NXSLV 5.12.4, HLSL30/HLSS30 v2.0);
   - the DOI;
   - granule list, spatial/temporal subset and processing code;
   - known limitations (IMERG Early/Late/Final latency; MERRA-2 resolution of about 0.5°×0.625°; HLS cloud masking).
   This is what journalists, academics, auditors and parametric insurers need.
3. **Verified multi-source answers.** Cross-checks such as "IMERG says X mm, MERRA-2 precipitation says Y, and they disagree by Z%." Disagreement between sources is itself information, and no competitor surfaces it.
4. **Low-cost access.** Earth Engine charges commercial users ($500/month for the Individual & SMB Basic plan per Google Cloud's pricing page, or usage-only fees on the Limited plan), Planet's cheapest plan is $1,100/yr, and climate-risk vendors are enterprise-only. Meanwhile the free compute layers (MPC Hub, EO Browser, unconstrained Earth Engine noncommercial use) were removed or limited in 2023–2026.
5. **India and the Global South.** The monsoon, kharif/rabi seasons, district boundaries (Indian admin units), Indian languages, and INR pricing are underserved. Cropin addresses agribusiness and governments, not individual journalists, FPOs or small insurers.
6. **Honest refusal.** No competitor publishes a refusal policy or a refusal benchmark. Examples of correct refusals:
   - "MERRA-2 can't resolve a single farm."
   - "IMERG over complex terrain is unreliable here."
   - "HLS has too much cloud cover for monsoon-season NDVI."
   Google's GRA actively does the opposite — it falls back to substitute datasets.\[29\]

## Differentiation Strategy

1. **"Citation-grade" answers as the brand promise.** Every answer card carries dataset, version, DOI, temporal and spatial extent, method, a map, a chart, a downloadable CSV and a "Re-run this" notebook link. Generate a BibTeX/APA citation automatically, using NASA's DAAC-recommended dataset citation format.
2. **Agent + sandbox architecture ("the LLM never states a number it didn't compute").**
   - The LLM plans the steps and writes code; the code runs in an isolated sandbox with earthaccess, xarray and rioxarray in AWS us-west-2, next to Earthdata Cloud.
   - Only numbers from executed code may appear in the answer.
   - A verifier pass checks units, bounds and coverage. This mirrors GRA's "execute outside the context window" design, but makes it auditable.
3. **Benchmark-driven accuracy claims.** Publish an open benchmark, e.g. "NASA-EarthQA": a few hundred questions with gold answers computed by experts in Giovanni/AppEEARS, including unanswerable questions. Report numeric accuracy, correct-dataset selection, citation correctness, and refusal precision/recall. Google publishes GeoExpertQueries/CBGB on its own terms; an independent, NASA-product-specific benchmark is a credibility weapon.
4. **Vertical wedge (pick one to start):**
   - **(a) India agriculture/monsoon risk:** district-level IMERG rainfall anomalies, HLS NDVI and MERRA-2 heat stress, for FPOs, agri-lenders, crop insurers (PMFBY ecosystem) and state agencies.
   - **(b) Data journalism:** "fact-check a weather or climate claim with a citable chart in 2 minutes."
   - **(c) Parametric insurance trigger verification** (Arbol-type buyers).
   Recommendation: start with (b) for virality and credibility at low cost, and monetize through (a) and (c).
5. **Positioning against Big Tech:** cooperate, don't fight. Expose an A2A/MCP endpoint so Google's and Microsoft's agents can call *our* verified NASA tools, and partner with NASA programs (IMPACT, Openscapes, SERVIR for South Asia).

## Market Size and Trends (2025–2030)

| Market | Estimate | Source / date | Comment |
|---|---|---|---|
| Geospatial analytics (broad) | $103.75B (2025) → $243.83B (2030), 18.7% CAGR\[93\] | The Business Research Co. / Research and Markets, 2026 | Very broad definition (includes GIS and GPS) |
| Geospatial analytics (broad, alt.) | $69.96B (2022) → $206.93B (2030), 14.7% CAGR\[94\] | Fortune Business Insights, Oct 2023 | |
| Geospatial imagery analytics | $12.12B (2025) → $18.55B (2030), 8.9% CAGR\[95\] | MarketsandMarkets | Narrower and more relevant |
| GeoAI / geospatial intelligence | $37.13B (2025) → $62.88B (2030), 11.1% CAGR\[96\] | Research and Markets, Jan 2026 | |
| Geospatial analytics AI (narrow) | $0.14B (2025) → $0.54B (2030), 30.8% CAGR\[97\] | The Business Research Co., 2026 | Closest to our category; small base |
| Climate risk analytics platforms | +$1.15B increment 2025–2030, 17.8% CAGR\[98\] | Technavio, 2026 | |
| Climate data analytics | $1.61B (2025) → $5.65B (2030), 28.6% CAGR\[99\] | Mordor Intelligence | |
| Climate risk analytics (conservative) | $2.73B (2025) → $5.62B (2035), 7.49% CAGR\[100\] | Spherical Insights | Shows how widely estimates spread |
| AI agents | $7.84B (2025) → $52.62B (2030), 46.3% CAGR\[101\]\[102\] | MarketsandMarkets, Apr 2025 | Grand View: $50.31B by 2030 (45.8%); enterprise-only $24.5B\[103\]\[104\] |

**Interpretation:** the headline "geospatial analytics" figures ($200B+) include all of GIS and location services and should not be used as a TAM in the PRD. A defensible serviceable market is the intersection of climate/geospatial *analytics software* ($1–6B) and AI agents. Growth is high (18–46% CAGR) but comes from a small base. Gartner's June 25, 2025 forecast that over 40% of agentic AI projects will be canceled by the end of 2027 (due to escalating costs, unclear business value or inadequate risk controls) argues for proving accuracy early.

## Pricing Benchmarks

| Product | Entry price | Model |
|---|---|---|
| Google Earth Engine | Free noncommercial (quota tiers); commercial EECU $0.40→$0.16/hr; SMB Basic $500/mo (Google Cloud pricing page) | Subscription + usage |
| Google Earth AI GRA | Early access; model cost about $0.20/expert query (Google's estimate)\[1\] | Not yet priced |
| Microsoft Planetary Computer | Free data/API; Pro: $0.03/GB-mo storage, $0.05/vCPU-hr ingest\[31\]\[32\] | Usage |
| Earth Copilot | No public pricing; self-deploy on Azure\[35\] | Azure consumption |
| AWS Open Data | Free data; pay for compute | Usage |
| Planet Insights Platform | $1,100 / $5,500 / $12,000 per year; Enterprise custom | Subscription + credits\[62\] |
| Copernicus Data Space | Free with monthly quotas | Free / sponsored\[105\] |
| NASA tools (Giovanni, AppEEARS, Worldview, Earthdata Search) | Free | Free |
| Climate FieldView | $0 Basic; $649/yr Plus\[106\] | Subscription |
| Jupiter, EarthScan, One Concern, Reask, Praedicat | Unpublished, enterprise | Annual license |
| ClimateGPT | Free/open for researchers | Open model\[54\] |

**Suggested pricing for a new entrant:**
- Free: about 20 verified answers/month for individuals, journalists and students.
- Pro: about $15–25/month (₹999–1,499 in India).
- Team/API: about $200–500/month.
- Enterprise/vertical (insurers, agri-lenders): $10–50K/yr.
Unit economics look viable: Google's own data puts agent model cost at about $0.15–0.70 per complex query, and in-region compute on cloud-hosted NASA data adds cents.

## Recent News Timeline (2024–2026)

- **Jun 6, 2024:** Microsoft retires the Planetary Computer Hub.\[107\]
- **Jul 17, 2024:** Cropin launches Sage (Gemini).\[16\]
- **Oct 15, 2024:** EarthDaily Analytics acquires Descartes Labs.\[66\]\[108\]
- **Nov 2024:** Microsoft/NASA announce the Earth Copilot prototype.\[35\]
- **Dec 2024:** Prithvi-EO-2.0 preprint (arXiv 2412.02732).
- **Feb 2025:** EO Browser is shut down.\[64\]
- **Aug 5, 2025:** ISS STOXX announces its acquisition of Sust Global.\[14\]
- **Sep 26, 2025:** Earth Engine requires noncommercial verification.\[9\]
- **Nov 2025:** Earth Copilot 2.0 coverage; Arcadis–Jupiter alliance.\[13\]\[33\]
- **Dec 2025:** NASA/Microsoft finalize the multi-agent Earth Copilot / Hydrology Copilot (NLDAS-3).\[3\]
- **Feb 26, 2026:** Climate TRACE 2025 inventory (744M+ assets).\[68\]
- **Apr 6, 2026:** Xoople $130M Series B.\[17\]
- **Apr 27, 2026:** Earth Engine noncommercial quota tiers take effect.\[23\]
- **May 4, 2026:** NASA lists more than 6,000 Earth science collections on the AWS Registry.\[41\]
- **Jul 2026:** agentic NASA dataset-search paper (arXiv 2607.02387).\[50\]
- **Aug 2026:** NASA AstroFetch beta; Stellaria seed.\[6\]\[18\]
- **Oct 14, 2026:** Google widens early access to the Earth AI Geospatial Reasoning agent and publishes its technical report.\[27\]
- **Dec 2026:** DTN agrees to sell its agriculture and weather businesses to Cultura Technologies.\[85\]

## Recommendations

1. **Position as the trust layer:** "Every number computed, every source cited, every answer re-runnable." Make provenance and refusal visible in the UI, not hidden in documentation.
2. **Ship a public benchmark at launch.** Include unanswerable questions, and report accuracy and refusal metrics against ChatGPT, Gemini, GRA (if accessible) and Earth Copilot.
3. **Scope v1 tightly:** IMERG (daily/monthly V07), HLS v2.0 NDVI/EVI, MODIS (MOD13/MOD11), and MERRA-2 (single-level T2M, PRECTOT). Point, district/polygon and time-series queries; anomaly vs climatology; and Indian and global admin boundaries.
4. **Build on NASA's open stack** (earthaccess, Earthdata Cloud in us-west-2, CMR DOIs) and contribute upstream. Explore partnerships with NASA IMPACT, Openscapes and SERVIR/ISRO-adjacent programs for credibility.
5. **Go to market:** journalists and NGOs first (free tier, shareable citable charts), then Indian agri-finance and crop insurance, then parametric insurers through an API.
6. **Hedge against Big Tech:** expose MCP/A2A tools so Google and Microsoft agents become distribution channels rather than substitutes.

## Caveats

- Several vendor details are vendor-sourced (Microsoft customer stories, Google's self-designed benchmarks, Cropin "world's first" claims). Treat performance claims as unverified until independently tested.
- Market-size figures vary by up to 10x depending on definition. Most come from syndicated research press releases with opaque methods.
- Third-party pricing (FieldView Prime/Premium) may be out of date. Confirm on vendor pages before putting it in the PRD.
- Not verified in depth: the 2025–26 status of One Concern, Climavision, Reask, Praedicat and Taranis; whether DTN owns aWhere; and ClimateAi's operating status (conflicting reports).
- NASA "user" counts are not comparable across reports (unique IPs vs Google Analytics users vs downloaders).
- Google's GRA and Earth Copilot are evolving fast. Re-check their access and pricing quarterly.

## Sources

1. [Google's Earth AI Agent: Flash Beats Pro at \$0.20 a Query - FourWeekMBA](https://fourweekmba.com/ai-googles-earth-ai-agent-flash-beats-pro-at-0-20-a-query/)
2. [At NASA, AI is helping scientists unlock discoveries hidden in decades of data](https://news.microsoft.com/source/features/digital-transformation/at-nasa-ai-is-helping-scientists-unlock-discoveries-hidden-in-decades-of-data/)
3. [NASA and Microsoft finalize tool to track Earth’s water changes - Nextgov/FCW](https://www.nextgov.com/digital-government/2025/12/nasa-and-microsoft-finalize-tool-track-earths-water-changes/410238/)
4. [Earth Copilot: NASA and Microsoft Deliver Production Grade AI for Hydrology Data](https://windowsforum.com/threads/earth-copilot-nasa-and-microsoft-deliver-production-grade-ai-for-hydrology-data.394401/)
5. [Google's Geospatial Reasoning Agent Connects Gemini to Satellite and Climate Data](https://alphasignal.ai/news/google-s-geospatial-reasoning-agent-connects-gemini-to-satellite-and-climate)
6. [August 2026 Science Data and Software Highlights](https://science.data.nasa.gov/features-events/data-software-highlights-august-2026)
7. [Retiring the Hub on June 6th, 2024 · microsoft/PlanetaryComputer · Discussion #347 · GitHub](https://github.com/microsoft/PlanetaryComputer/discussions/347)
8. [Open Access Hub](https://scihub.copernicus.eu/)
9. [Google Earth Engine (GEE) Noncommercial Quota Tiers — per Juli 2026](https://lajugandharum.wordpress.com/2026/07/10/google-earth-engine-gee-noncommercial-quota-tiers-dokumen-terbarukan-per-juli-2026/)
10. [developers.google.com](https://developers.google.com/earth-engine/reference/rest/v1beta/ProjectConfig)
11. [EarthDaily Analytics acquires Descartes Labs](https://news.satnews.com/2024/10/17/earthdaily-analytics-acquires-descartes-labs/)
12. [Descartes Labs - 7wData](https://7wdata.be/company/descartes-labs/)
13. [Climate Risk Analytics Market Forecasts to 2032](https://www.marketresearch.com/Stratistics-Market-Research-Consulting-v4058/Climate-Risk-Analytics-Forecasts-Global-43563191/)
14. [Alternatives to Jupiter Intelligence: 7 Climate Risk Platforms Compared for 2026](https://www.smartresilience.com/resources/blogs/jupiter-intelligence-alternatives/)
15. [EarthDaily Acquires Descartes Labs - Via Satellite](https://www.satellitetoday.com/imagery-and-sensing/2024/10/15/earthdaily-acquires-descartes-labs/)
16. [Cropin Launches Sage: Real-Time Gen AI Agri-Intelligence](https://www.cropin.com/press-release/cropin-launches-sage-worlds-first-real-time-gen-ai-powered-agri-intelligence-platform/)
17. [Spain's Xoople raises \$130 million Series B to map the Earth for AI](https://techcrunch.com/2026/04/06/spains-xoople-raises-130-million-series-b-to-map-the-earth-for-ai/)
18. [UAE-Based Stellaria Raises \$6.8M Seed at \$114M Valuation to Build AI Operating System for Geospatial Intelligence](https://arabfounders.net/en/stellaria-raises-6-8-million-seed-geospatial-ai-uae/)
19. [Sensat raises £3M to build agentic geospatial AI for infrastructure](https://app.dealroom.co/news/note/sensat-raises-3m-to-build-agentic-geospatial-ai-for-infrastructure)
20. [About Google Earth Engine | Google for Developers](https://developers.google.com/earth-engine/guides)
21. [Microsoft’s Planetary Computer Vs. Google Earth Engine: A Compare And Contrast - Mapscaping.com](https://mapscaping.com/microsofts-planetary-computer-vs-google-earth-engine-a-compare-and-contrast/)
22. [Earth Engine access | Google Earth Engine | Google for Developers](https://developers.google.com/earth-engine/guides/transition_to_commercial)
23. [Earth Engine Noncommercial Tiers | Google Earth Engine | Google for Developers](https://developers.google.com/earth-engine/guides/noncommercial_tiers)
24. [Google Earth Engine for Satellite Analysis: Power and Limitations](https://offnadir-delta.com/blog/google-earth-engine-satellite-analysis)
25. [Google Earth AI Geospatial Reasoning Agent: Capabilities and a Systematic Evaluation](https://arxiv.org/html/2610.15750v1)
26. [Putting Earth AI to work: Geospatial agents for our planet's biggest challenges](https://research.google/blog/putting-earth-ai-to-work-geospatial-agents-for-our-planets-biggest-challenges/)
27. [Google publishes benchmarks for its mapping AI and opens limited early access](https://superpowerdaily.com/posts/google-publishes-benchmarks-for-its-mapping-ai-and-opens-limited-early-access)
28. [Google Earth AI: Unlocking geospatial insights with foundation models and cross-modal reasoning](https://research.google/blog/google-earth-ai-unlocking-geospatial-insights-with-foundation-models-and-cross-modal-reasoning/)
29. [Google Expands Geospatial AI Agent Access, Citing 12% Better Health Predictions](https://www.zetik.com/news/article/story_id-p008-224005)
30. ["Microsoft shutting down the Planetary Computer Hub, part ... - X](https://x.com/bradneuberg/status/1795847855250571276)
31. [Microsoft Planetary Computer Pro - Pricing](https://azure.microsoft.com/en-us/pricing/details/planetary-computer-pro/)
32. [Microsoft Planetary Computer Pro - Microsoft Q&A](https://learn.microsoft.com/en-us/answers/questions/2279377/microsoft-planetary-computer-pro)
33. [Earth Copilot 2.0: NASA and Microsoft Harness AI to Unlock the Power of Planetary Data - GoGeomatics](https://gogeomatics.ca/earth-copilot-2-0-nasa-and-microsoft-harness-ai-to-unlock-the-power-of-planetary-data/)
34. [NASA and Microsoft’s Earth Copilot AI Initiative - GIS Resources](https://gisresources.com/nasa-and-microsofts-earth-copilot-ai-initiative/)
35. [NASA AI Copilots: Hydrology, Earth Data and Artemis Mission Control Claims Examined](https://windowsforum.com/news/nasa-ai-copilots-hydrology-earth-data-and-artemis-mission-control-claims-examined.446322/)
36. [NASA’s AI Push: Turning Decades of Data Into New Scientific Discoveries](https://www.analyticsinsight.net/news/nasas-ai-push-turning-decades-of-data-into-new-scientific-discoveries)
37. [1,143 datasets and counting: The Registry of Open Data on AWS hits a milestone](https://aws.amazon.com/blogs/publicsector/1143-datasets-and-counting-the-registry-of-open-data-on-aws-hits-a-milestone/)
38. [The Registry of Open Data on AWS surpasses 1,000 datasets](https://aws.amazon.com/blogs/publicsector/the-registry-of-open-data-on-aws-surpasses-1000-datasets/)
39. [Amazon’s Registry of Open Data Hits Over 300 Science Missions](https://science.data.nasa.gov/blog/aws-open-data-300-missions)
40. [open data](https://aws.amazon.com/blogs/publicsector/tag/open-data/)
41. [Providing equitable access to NASA’s Earth science data archive](https://aws.amazon.com/blogs/publicsector/providing-equitable-access-to-nasas-earth-science-data-archive/)
42. [Registry of Open Data on AWS](https://registry.opendata.aws/collab/asdi/)
43. [GES DISC Search: Showing 1 - 25 of 408 alerts](https://disc.gsfc.nasa.gov/information/alerts)
44. [GES DISC](https://daac.gsfc.nasa.gov/)
45. [March 2026 NASA/SP-20260001965 NASA Science Mission Directorate’s FY2024](https://ntrs.nasa.gov/api/citations/20260001965/downloads/NASA%20SMD%20FY2024%20Science%20Data%20Repository%20Metrics.pdf)
46. [OBSERVER: Cool facts for your next conversation about Copernicus (Part 3)](https://copernicus.eu/en/news/news/observer-cool-facts-your-next-conversation-about-copernicus-part-3)
47. [ESDS Data Metrics](https://www.earthdata.nasa.gov/eosdis/system-performance-and-metrics)
48. [NASA EOSDIS 20 Years of Data Usage and User ...](https://ntrs.nasa.gov/api/citations/20230017285/downloads/AGU_2023_poster_Wanchoo.pdf)
49. [Bringing Agentic Search to Earth Observation Data Discovery Minghan Yu∗](https://arxiv.org/pdf/2607.02387)
50. [Bringing Agentic Search to Earth Observation Data Discovery · ArXivSignals](https://arxivsignals.io/papers/2607.02387)
51. [GitHub - earthaccess-dev/earthaccess: Python Library for NASA Earthdata APIs · GitHub](https://github.com/earthaccess-dev/earthaccess)
52. [What is earthaccess? - earthaccess](https://earthaccess.readthedocs.io/)
53. [Search and Visualize NASA Earth Data in QGIS with OpenGeoAgent - Qiusheng Wu](https://gishub.org/blog/nasa-earthdata-with-opengeoagent/)
54. [ClimateGPT's Developer Community Surpass 10,000 Downloads on Hugging Face - Erasmus.AI](https://erasmus.ai/?p=690)
55. [\[PDF\] ClimateGPT: Towards AI Synthesizing Interdisciplinary Research on Climate Change](https://www.semanticscholar.org/paper/ClimateGPT:-Towards-AI-Synthesizing-Research-on-Thulke-Gao/645284e103010343446ebaa39f36a32b168652e6)
56. [ClimateGPT will answer all queries about climate change](https://cybernews.com/news/climategpt-ai-climate-change/)
57. [EarthGPT: A Universal Multi-modal Large Language Model for Multi-sensor Image Comprehension in Remote Sensing Domain · mlsanity](https://mlsanity.com/paper/2401.16822/)
58. [ibm-nasa-geospatial/Prithvi-EO-2.0-300M · Hugging Face](https://huggingface.co/ibm-nasa-geospatial/Prithvi-EO-2.0-300M)
59. [ntrs.nasa.gov](https://ntrs.nasa.gov/citations/20240015391)
60. [www.rcac.purdue.edu](https://www.rcac.purdue.edu/index.php/knowledge/gfms?all=true)
61. [Planet in a Program](https://spinoff.nasa.gov/Planet_in_a_Program)
62. [Planet Insights Platform Pricing](https://www.planet.com/pricing/)
63. [Create new account](https://insights.planet.com/sign-up)
64. [Copernicus Browser (formerly Sentinel Hub Playground, EO Browser)](https://bellingcat.gitbook.io/toolkit/more/all-tools/sentinal-hub-playground)
65. [EarthDaily Analytics announces acquisition of Descartes Labs](https://www.gim-international.com/news/earthdaily-analytics-announces-acquisition-of-descartes-labs)
66. [EarthDaily Analytics Expands with Acquisition of Descartes Labs, Eyes New Market Segments](https://spaceinsider.tech/2024/10/15/earthdaily-analytics-expands-with-acquisition-of-descartes-labs-eyes-new-market-segments/)
67. [Climate TRACE Explained: Accuracy, Data and Top Emitters](https://greencalculus.com/standards/climate-trace/)
68. [Climate TRACE Data Show Global Greenhouse Gas Emissions Hit a New Record High in 2025](https://climatetrace.org/news/climate-trace-data-show-global-greenhouse-gas-emissions-hit-a-new-record-high-in-2025)
69. [Climate TRACE Begins Monthly Data Releases With New Greenhouse Gas Data Showing January 2025 Emissions Worldwide](https://climatetrace.org/news/climate-trace-begins-monthly-data-releases-with-new)
70. [Geospatial Data Crosses to AI Infrastructure as Xoople Raises \$130M](https://themeridiem.com/ai/2026/4/6/geospatial-data-crosses-to-ai-infrastructure-as-xoople-raises-130m)
71. [EarthScan - Products, Competitors, Financials, Employees, Headquarters Locations](https://www.cbinsights.com/company/cervest)
72. [ClimateAi vs Cervest (2026): Data‑driven comparison - RFP.wiki](https://www.rfp.wiki/sustainability-esg/climate-risk-tools/climateai/cervest)
73. [Cervest company information, funding & investors](https://app.dealroom.co/companies/cervest)
74. [Risilience vs Cervest (2026): Pros, Cons & Pricing - RFP.wiki](https://www.rfp.wiki/sustainability-esg/climate-risk-tools/risilience/cervest)
75. [Climate Risk for Investment Industry - 2026 Market & Investments Trends - Tracxn](https://tracxn.com/d/trending-business-models/startups-in-climate-risk-for-investment-industry/__RjikrX1T8zkt8dLvyIPlRWaWL_sN3ANXi0H4MUCCaek)
76. [Climate Risk Assessment: Key Investment Trends to Watch in 2025](https://netzeroinsights.com/resources/climate-risk-assessment-key-investment-trends-to-watch-in-2025/)
77. [ClimateAI: Funding, Team & Investors](https://startupintros.com/orgs/climateai)
78. [What is Brief History of ClimateAI Company?](https://businessmodelcanvastemplate.com/blogs/brief-history/climateai-brief-history)
79. [ClimateAI - 2026 Company Profile, Team, Funding & Competitors - Tracxn](https://tracxn.com/d/companies/climateai/__gxxlYjCYb6Ik62BP5IE_e57oauoSNJQnuPQS-AMv_cM)
80. [ClimateAI IPO Timeline and Financing Details - Forge](https://forgeglobal.com/climateai_ipo/)
81. [How Does ClimateAI Company Work?](https://businessmodelcanvastemplate.com/blogs/how-it-works/climateai-how-it-works)
82. [Fieldview Pricing for Your Operation](https://climate.com/en-us/pricing.html)
83. [MKC - Maximize Your Digital Farming with Climate FieldView](https://www.mkcoop.com/mkc-blog/march-2025/maximize-your-digital-farming-with-climate-fieldvi)
84. [Cultura’s planned DTN agriculture acquisition broadens its software portfolio as DTN turns to energy](https://news.europawire.eu/culturas-planned-dtn-agriculture-acquisition-broadens-its-software-portfolio-as-dtn-turns-to-energy/2026/12/10/09/02/05/193307)
85. [DTN Agrees to Sell Agriculture and Weather Risk Businesses to Cultura Technologies](https://wisevoter.com/world/us/2026/12/10/dtn-sells-agriculture-weather-risk-businesses)
86. [The Climate - 2025 Company Profile, Team, Funding & Competitors - Tracxn](https://tracxn.com/d/companies/the-climate/__ZLwuiS33urzIr18XdSGqu8ddPcqM9BItSzVoJArm3Sk)
87. [Arbol Launches New Wildfire Parametric Insurance Product to Fill Growing Coverage Gap in the Western U.S.](https://www.arbol.io/post/arbol-launches-new-wildfire-parametric-insurance-product-to-fill-growing-coverage-gap-in-the-western-u-s)
88. [Arbol Raises \$60 Million in Series B Funding to Scale Parametric Insurance, responding to Increasing Climate Risk](https://www.streetinsider.com/PRNewswire/Arbol+Raises+$60+Million+in+Series+B+Funding+to+Scale+Parametric+Insurance,+responding+to+Increasing+Climate+Risk/23143591.html)
89. [46 new datasets available on the Registry of Open Data on AWS](https://aws.amazon.com/blogs/publicsector/46-new-datasets-available-on-the-registry-of-open-data-on-aws/)
90. [Xoople Raises \$130M to Map Earth for AI, Aiming to Become 'System of Record' - San Francisco Today](https://nationaltoday.com/us/ca/san-francisco/news/2026/04/11/spains-xoople-raises-130m-to-map-earth-for-ai/)
91. [Sensat raises £3M to build agentic geospatial AI for infrastructure](https://dealroom.co/news/133032-sensat-raises-3m-to-build-agentic-geospatial-ai-for-infrastructure/)
92. [RAIC Labs](https://en.wikipedia.org/wiki/RAIC_Labs)
93. [Geospatial Analytics Market Report 2026 to 2035, Forecast](https://www.thebusinessresearchcompany.com/report/geospatial-analytics-global-market-report)
94. [Geospatial Analytics Market Size to Surpass USD 206.93 Billion by 2030, exhibiting a CAGR of 14.7%](https://finance.yahoo.com/news/geospatial-analytics-market-size-surpass-095400547.html)
95. [Geospatial Imagery Analytics Market Report 2025-2030, by Applications, Geo, Tech](https://www.marketsandmarkets.com/Market-Reports/geospatial-imagery-analytics-market-221633264.html)
96. [Geospatial Intelligence Market Size & Forecast to 2030](https://www.researchandmarkets.com/report/geospatial-analytics)
97. [Geospatial Analytics AI Market Growth Report 2026-2030](https://www.thebusinessresearchcompany.com/report/geospatial-analytics-ai-global-market-report)
98. [Climate Risk Analytics Platforms Market Growth Analysis - Size and Forecast 2026-2030](https://www.technavio.com/report/climate-risk-analytics-platforms-market-industry-analysis)
99. [Climate Data Analytics Market Size & Growth to 2030](https://www.mordorintelligence.com/industry-reports/climate-data-analytics-market)
100. [Top 15 Companies in Global Climate Risk Analytics Market](https://www.sphericalinsights.com/blogs/top-15-companies-in-global-climate-risk-analytics-market-2026-2035-expert-view-by-spherical-insights)
101. [AI Agents Market worth \$52.62 billion by 2030 - Exclusive Report by MarketsandMarkets™](https://finance.yahoo.com/news/ai-agents-market-worth-52-141500130.html)
102. [AI Agents Market Size, Share & Forecast 2025-2030](https://www.marketsandmarkets.com/Market-Reports/ai-agents-market-15761548.html)
103. [Auditing the agent economy: what the forecasts actually say](https://thenextweb.com/news/auditing-agent-economy-agentic-ai-forecasts)
104. [AI Agents Statistics 2026: Market Size, Adoption and Growth](https://www.timeless.ai/ai-agents-statistics)
105. [Copernicus Data Space Ecosystem: Features, Pricing and Alternatives (2026)](https://faun.dev/toolbox/copernicus-data-space-ecosystem/)
106. [GPS Farm Mapping Apps Compared on Accuracy and Price](https://farmonaut.com/precision-farming/farm-mapping-app-7-tools-to-skyrocket-farm-yields)
107. [Looking for an Alternative to the Microsoft Planetary Computer Hub?](https://www.esri.com/arcgis-blog/products/arcgis-pro/imagery/looking-for-an-alternative-to-the-microsoft-planetary-computer-hub-2)
108. [EarthDaily Analytics Announces Acquisition of Descartes Labs](https://www.geoweeknews.com/articles/earthdaily-analytics-announces-acquisition-of-descartes-labs/)
