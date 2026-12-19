# Earth Agent

**Plain-English questions about Earth observation data, answered with citations you can check.**

Ask *"How much rain fell in Surat district during the 2024 monsoon, compared to the 10-year average?"*
and get back a number, a chart, a map — and the dataset short name, version, DOI, run type and a
notebook that reproduces the number exactly.

> **Status: Phases 0–3 of 8 complete** (foundations, data layer, analysis engine, agent layer — 41 of
> 70 tasks). The full 1998–2026 rainfall and temperature record is ingested and derived; a question
> can already be parsed, resolved, computed, verified, cited, composed into prose, number-guarded and
> orchestrated through LangGraph end to end from the CLI — there is just no API or web app in front of
> it yet. That's Phase 4, next. Follow [`IMPLEMENTATION-PLAN.md`](IMPLEMENTATION-PLAN.md) for what is
> being built and in what order, and `docs/decisions/` for why.

---

## Why this exists

NASA publishes hundreds of petabytes of free Earth observation data. Using it still requires a Python
developer, a GIS background and hours of work. Meanwhile, general-purpose chatbots will happily invent
a rainfall figure with no source, no version and no way to check it.

Large platforms have shipped natural-language geospatial agents. What none of them ship is an answer
you could defend in a newsroom, a research paper or an insurance dispute: version-pinned, DOI-cited,
re-runnable, and honest enough to refuse when the data cannot support the question.

That refusal matters as much as the answer. A reanalysis product on a ~55 km grid cannot resolve a
single farm. Satellite vegetation indices are unusable under monsoon cloud. An agent that quietly
substitutes a different dataset returns a confident wrong answer, which is worse than no answer.

## The three rules

1. **The model never states a number it did not compute.** The language model's only job is to turn a
   question into a validated structured query. Deterministic, tested code produces every number.
2. **Every answer is citable.** Dataset short name, version, DOI, run type, spatial and temporal extent,
   data cut-off date, method, and a notebook that reproduces the result.
3. **If the data cannot answer the question, say so.** Never substitute a dataset silently. Explain the
   refusal and suggest a question the data *can* answer.

## Architecture, in one rule

> **No number reaching a user passes through a language model, a chain, a graph node, or a retrieval.**

The model's only job is turning a question into a validated structured query. Tested functions compute
every value. This is not caution for its own sake — the planner model was benchmarked at **50% accuracy**
on a constrained translation task, failing almost entirely on date arithmetic and keyword matching
([ADR 0007](docs/decisions/0007-planner-model-and-decoding.md)). So arithmetic was taken away from it.

Frameworks sit around that core, never inside it: **LangGraph** orchestrates the clarification and
verify-repair cycles, and **RAG** over NASA's own technical documentation will ground scientific caveats
in a citable source from v1.1 ([ADR 0010](docs/decisions/0010-langgraph-orchestration-and-deferred-rag.md)).

## Explore India

Besides asking a question, you can **explore**:

- **The map** (`/explore`) colours every Indian district by how far its rainfall or temperature
  was from normal, for a month or a monsoon. Rainfall uses the India Meteorological Department's
  own categories.
- **Each district's page** shows its last twelve months against normal, every year on record,
  and questions about it that the app answers as written.

There is no shortcut behind it: every district's figure is the same composed, verified and
guarded answer a typed question would get, and a district the app refuses is shown as refused,
with the reason. Maps are cached by store day, and the nightly job pre-builds the newest ones
(`tools/warm_explorer.py`). The map is drawn from the LGD boundary layer by the owner's decision;
the browser gets a simplified drawing, never the polygons. See
[ADR 0043](docs/decisions/0043-explore-india-district-map-and-pages.md).

## Documents

| Document | What it is |
|---|---|
| [`nasa-earth-data-agent-prd.md`](nasa-earth-data-agent-prd.md) | Problem brief and product requirements |
| [`nasa-earth-data-agent-feasibility-report.md`](nasa-earth-data-agent-feasibility-report.md) | Honest assessment: what is feasible, what is not, and what is still unverified |
| [`IMPLEMENTATION-PLAN.md`](IMPLEMENTATION-PLAN.md) | 8 phases, 70 tasks, exit gates, cut list |
| [`docs/decisions/`](docs/decisions/) | Architecture decision records |

## Getting started

Requires **Python 3.12+** (see [ADR 0002](docs/decisions/0002-target-python-3-12.md)) and Git.

```bash
git clone https://github.com/NISHITSOMANI/earth-agent.git
cd earth-agent

# Create the virtual environment from a 3.12 interpreter.
# On Windows with Anaconda, that is usually:
#   & "$env:USERPROFILE\anaconda3\python.exe" -m venv .venv
python3.12 -m venv .venv

# Activate it
source .venv/bin/activate          # macOS / Linux
.venv\Scripts\Activate.ps1         # Windows PowerShell

pip install -e ".[dev,data,orchestration,api]"
```

The extras are separate so a broken scientific-stack wheel can never block the plan tooling, but the
test suite imports all four groups — install them all for development (CI does).

Verify the setup:

```bash
python tools/verify.py
```

That runs exactly what CI runs — lint, format check, tests, and plan integrity — and checks every exit
code. Run it before every commit; it is the only verification step you need to remember.

Tests marked `store` read the real derived store under `data/derived/` (built by the ingestion
pipeline, never committed); they are skipped, with the reason printed, wherever it is absent — CI
included. See [`tests/conftest.py`](tests/conftest.py).

### Run the API locally

```bash
uvicorn --factory earth_agent.api.app:create_app --reload
curl -s localhost:8000/api/health
curl -s -X POST localhost:8000/api/jobs -H 'Content-Type: application/json' \
     -d '{"question": "How much rain fell in Surat during the 2023 monsoon?"}'
curl -s localhost:8000/api/jobs/<id>        # poll until status is no longer queued/running
```

Run the web app against it (proxied, so the browser sees one origin as in production):

```bash
cd frontend && npm ci && npm run dev      # http://localhost:5173
```

**Optional: a local AI model for questions the rules cannot read.** With [Ollama](https://ollama.com)
running and `EARTH_AGENT_REWRITE_MODEL=qwen3.5:2b-q4_K_M` in `.env`, a question the parser cannot read
(a typo, a misspelt place) is reworded by the model and shown back for you to confirm before anything is
computed. The model never supplies a number. See
[ADR 0037](docs/decisions/0037-local-model-rewrites-unreadable-questions-user-confirms.md).

**Optional: an AI-written report around each answer.** With `EARTH_AGENT_REPORT_MODEL=qwen3.5:2b-q4_K_M`
also set, the model picks which extra figures help (wettest day, compared with normal, month by month,
...), the app computes them, and the model writes a short report around them with placeholders that the
app fills in, so no number ever comes from the model. It adds roughly 25-35 s per answer on a laptop
CPU. See [ADR 0038](docs/decisions/0038-ai-written-report-app-fills-every-number.md).

**Online, the AI steps use the free Gemini and Groq tiers in turn** (no card needed): set
`EARTH_AGENT_GEMINI_API_KEY` and/or `EARTH_AGENT_GROQ_API_KEY`. When both are used up for the day,
answers come without the AI parts. See [ADR 0042](docs/decisions/0042-free-hosted-models-gemini-then-groq.md).
A self-hosted alternative (Oracle Cloud Always Free, which needs a card) is in
[`deploy/model-server/`](deploy/model-server/README.md) ([ADR 0041](docs/decisions/0041-model-server-on-oracle-always-free.md)).

Interactive API docs are at `/api/docs`. Settings are environment variables prefixed `EARTH_AGENT_API_`
(see [`src/earth_agent/api/settings.py`](src/earth_agent/api/settings.py)); the job model is described in
[ADR 0031](docs/decisions/0031-api-job-model-and-the-one-door-into-the-agent.md).

### Deploying a staging preview (Vercel Hobby + Neon)

The configuration is in the repository (`vercel.json`, `.vercelignore`, `api/index.py`, `requirements.txt`).
The derived store is uploaded from your working copy, since `data/` is never committed. Only the two served
products' Parquet is uploaded; no boundary geometry is (ADR 0012).

1. `vercel login` once (interactive, in a browser).
2. Create a free Neon project and copy its **pooled** connection string.
3. Set these environment variables in the Vercel project (Settings → Environment Variables):

   | Variable | Value |
   |---|---|
   | `EARTH_AGENT_API_ENVIRONMENT` | `staging` |
   | `EARTH_AGENT_API_JOB_EXECUTION` | `inline` (serverless: see ADR 0031) |
   | `EARTH_AGENT_API_DATABASE_URL` | the Neon URL |
   | `EARTH_AGENT_API_CHECKPOINT_URL` | the same Neon URL |
   | `EARTH_AGENT_API_SECRET_KEY` | a long random string (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
   | `EARTH_AGENT_API_TRUST_PROXY_HEADERS` | `true` |
   | `EARTH_AGENT_API_CORS_ORIGINS` | `[]` |

4. `vercel deploy` (a preview, protected by Vercel Authentication by default), then open `/status`.

## Project tracking

`IMPLEMENTATION-PLAN.md` is the single source of truth for tasks. It is parsed by
[`src/earth_agent/plan.py`](src/earth_agent/plan.py), checked in CI, and mirrored into GitHub Issues:

```bash
python tools/create_github_issues.py                                     # dry run
python tools/create_github_issues.py --repo OWNER/NAME --apply           # create
```

Editing the plan and re-running is safe — existing issues are skipped, not duplicated.

## Repository layout

```
src/earth_agent/      Python package
  config.py           Settings and filesystem layout
  plan.py             Implementation-plan parser (drives the issue tracker)
  registry/           Dataset registry: short names, versions, DOIs, latencies, limitations
  data/               Ingestion and the derived per-district store
  engine/             Deterministic analysis functions — these produce every number
  agent/              Question planner and the refusal engine
  api/                FastAPI service
frontend/             React application
benchmark/            Gold questions, including ones that must be refused
docs/decisions/       Architecture decision records
tools/                Developer scripts
data/                 Local data (git-ignored)
```

## A note on the name

"Earth Agent" is a working name, chosen because it is neutral and available
([ADR 0009](docs/decisions/0009-project-naming.md)). This project is **not affiliated with, endorsed by,
or sponsored by NASA**. It reads publicly available NASA Earth science data and cites it. NASA's
branding rules bar third-party products from carrying NASA's name, and this project respects that.

## Non-commercial

**v1 is a non-commercial project** ([ADR 0008](docs/decisions/0008-hosting-and-commercial-posture.md)).
It runs entirely on free hosting tiers whose terms permit personal and non-commercial use only. The NASA
data itself carries no such restriction — this is a constraint of the hosting, chosen deliberately so the
project can ship without a budget.

## Licence

Apache-2.0 for the code. NASA Earth science data is separately subject to NASA's own data use policy, and
the product cites every dataset it uses. Administrative boundary data carries its own, separate licence —
see [ADR 0006](docs/decisions/0006-boundary-source-and-district-key.md), which is the constraint that
actually governs what may be done with derived district statistics.
