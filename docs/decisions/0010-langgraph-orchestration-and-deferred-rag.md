# 10. LangGraph for orchestration; RAG deferred to v1.1

- **Status:** Accepted
- **Date:** 2026-12-15
- **Phase:** P3 (LangGraph), v1.1 (RAG)
- **Builds on:** [ADR 0003](0003-llm-plans-code-computes.md), [ADR 0007](0007-planner-model-and-decoding.md), [ADR 0008](0008-hosting-and-commercial-posture.md)

## Context

The question was whether to adopt RAG, LangChain and LangGraph — partly for capability, partly because
they are visible, in-demand technologies.

Both motives are legitimate, and they do not conflict as much as they appear to. The version of this
architecture that is *useful* is also the version that is *defensible*: using a framework precisely where
it earns its place is a stronger engineering story than using one everywhere.

What makes the decision concrete is the Phase 0 benchmark. The planner model scored **50%** on a
constrained translation task, failing almost entirely on fields that are pure arithmetic and keyword
matching ([ADR 0007](0007-planner-model-and-decoding.md)). That measurement sets a hard boundary, and
everything below respects it.

## The boundary that governs everything else

> **No number reaching a user may pass through a language model, a chain, a graph node, or a retrieval.**

Numbers come from tested functions operating on registered datasets. This is not a stylistic preference;
it is the product's entire claim. Any framework adopted here sits *around* that core, never inside it.

## Decision

### LangGraph — adopted for Phase 3 orchestration

The agent layer is built as a LangGraph state graph from the start, not retrofitted later.

```
plan ──► resolve ──► compute ──► verify ──► compose
           │                        │
           ▼ ambiguous              ▼ failed check
      clarify (interrupt)      repair / refuse
           │                        │
           └────────► resolve ◄─────┘
```

Three cycles justify it, and each is real rather than hypothetical:

1. **Human-in-the-loop clarification.** Five district names are duplicated across states (Aurangabad,
   Pratapgarh, Bilaspur, Hamirpur, Balrampur — verified in
   [ADR 0006](0006-boundary-source-and-district-key.md)). The graph must interrupt, ask which state, and
   resume with its state intact. Guessing would produce a confidently wrong number carrying
   perfect-looking provenance, which is the worst output this product can emit.
2. **Verify → repair.** A coverage gap or failed bound sends the flow back to re-plan or to refuse.
3. **Multi-turn state.** "Now compare that to last year" requires the previous query.

Checkpointed graph state doubles as the audit trail P4-04 requires, so the two needs are served by one
mechanism.

### RAG — deferred to v1.1, after launch

A retrieval index over **NASA's own technical documentation** (IMERG ATBD, MERRA-2 file specifications,
DAAC README files, known-issues pages), used for two things:

- **Grounding caveats and refusals in a citable source.** Today a refusal asserts "IMERG is unreliable
  over complex terrain." With this it cites the ATBD section that says so. Citation-grade numbers and
  citation-grade *explanations* — the product's thesis extended to prose, and a genuine use of retrieval,
  where retrieved text grounds generated text.
- **Product routing** once the registry outgrows a lookup table (HLS, MODIS, SMAP in v1.5).

It is deferred because it is **additive**: the product works without it, and it is estimated at 5–8 days
against a plan with 1.5 days of slack. Shipping first and adding it in v1.1 is lower risk and a more
honest sequence.

### LangChain — plumbing only

Document loaders, chunking and embedding/vector-store adapters inside the RAG module when that lands.
Not as a wrapper around the single Ollama call, which already uses native schema-constrained decoding and
would gain nothing but indirection and version churn.

## Alternatives considered

- **Adopt all three now.** Rejected on arithmetic: roughly 8–11 days of work against 1.5 days of buffer.
  The project's own feasibility report names *failing to ship* as the existential risk, and six weeks of
  architecture before launch is the standard way a solo project dies.
- **Adopt none.** Rejected. The clarification cycle is real work that needs doing regardless, and
  retrofitting a pipeline into a graph costs more than starting as one. RAG for documentation is genuine
  product value, not decoration.
- **RAG for answering questions about the data itself.** Rejected outright, and worth stating explicitly
  so nobody proposes it later: retrieving text so a model can produce a rainfall figure is exactly the
  failure mode [ADR 0003](0003-llm-plans-code-computes.md) exists to prevent.

## Consequences

- Phase 3 grows by ~3 days for the graph. Paid for by reducing P3-01 and P3-02, whose work is already
  substantially done — `planner.py` and `schema.py` exist with 20 passing tests from Phase 0.
- LangGraph is a dependency that churns. Confine it to `earth_agent.agent`; the engine, registry and data
  layers must not import it, so the numeric path stays framework-free and independently testable.
- A graph is harder to trace than a function. Mitigated by checkpointed state snapshots, which are
  wanted anyway as the audit log.
- **[unverified]** The 5–8 day RAG estimate is a guess, not a measurement. NASA ATBDs are large technical
  PDFs and acquisition plus chunking could run longer. Scope it properly before committing to v1.1 dates.
- Free-tier hosting constrains the RAG design: embeddings are computed **offline** and a small index is
  shipped, matching how district statistics are already handled under
  [ADR 0008](0008-hosting-and-commercial-posture.md). No embedding model runs at request time.
