# 41. The online model runs on our own Oracle Cloud "Always Free" server

- **Status:** Accepted — chosen by the owner on 2026-12-19
- **Date:** 2026-12-19
- **Phase:** P4 follow-up (no plan task)
- **Builds on:** [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0037](0037-local-model-rewrites-unreadable-questions-user-confirms.md), [ADR 0038](0038-ai-written-report-app-fills-every-number.md)

## Context

The AI rewording (ADR 0037) and the AI report (ADR 0038) ran only on the owner's laptop, because the
model is served by a local Ollama. The owner wants everything online, completely free, with a model
that is always up. A Vercel function cannot run a model itself: 2 GB of memory at most and no GPU.

Options considered, December 2026:

| Option | Why not chosen |
|---|---|
| Hugging Face free Spaces | CPU and Docker Spaces now need PRO. ZeroGPU gives 3.5–5 GPU minutes a day, too few for the owner. |
| Free hosted APIs (Gemini, Groq, Cloudflare, OpenRouter) | Free, but users' questions go to third parties, and Gemini's free tier may train on them. The owner preferred to run the model themselves. |
| Paid APIs or a paid VM | Not free (ADR 0008). |
| Triton Inference Server | Built for GPU batching. For one small model on a CPU, Ollama is simpler and fits the app's existing client. |
| The laptop behind a tunnel | Up only while the laptop is on, and exposes it. |

## Decision

- **Our own model server** on Oracle Cloud's Always Free tier: one Ampere A1 machine, reported in 2026
  as 2 OCPUs and 12 GB. It runs Ollama with the same model as locally, `qwen3.5:2b-q4_K_M`.
- **`deploy/model-server/setup.sh`** sets the machine up from scratch, and is safe to re-run:
  - Ollama is bound to `127.0.0.1`, with the model kept in memory and one request at a time.
  - It creates a random 256-bit token.
  - Caddy obtains a Let's Encrypt certificate for `<ip>.sslip.io`, which needs no domain or account.
    It forwards **only** `/api/chat` and `/api/tags`, **only** with the exact bearer token; everything
    else gets 401. Model management is never exposed.
  - Request bodies are capped at 64 KB.
  - Ports 80 and 443 are opened in Oracle's image firewall.
  - The model is loaded into memory before the first real question.
- **`deploy/model-server/check.sh`** verifies the server from outside: no token → 401, a wrong token →
  401, model management → 401 even with the token, and a real chat request is answered and timed.
- **The app sends the token** (`EARTH_AGENT_OLLAMA_API_KEY`, a `SecretStr`) from both model clients.
  `earth_agent.agent.model_http.auth_headers` is the one place that builds the header, and it
  **refuses to send it over plain HTTP to any host other than this machine**. That refusal is
  treated like a server that is down: no call is made, and the app falls back.
- **Vercel `maxDuration` goes from 60 to 300 seconds**, the Hobby maximum with Fluid compute. A report
  on 2 ARM cores is estimated at 1–3 minutes, with each model call capped by its own timeout.

## Consequences

- The owner creates the Oracle account (a card is needed for identity verification only) and the
  instance, then runs `setup.sh`. Step by step in `deploy/model-server/README.md`.
- No question leaves infrastructure the project controls.
- **Slower than the laptop.** Measure it with `check.sh` once the server exists. If reports run too
  long, pick a smaller model with `MODEL=... setup.sh`, or turn the report step off online and keep
  only the rewording.
- **Idle reclamation:** Oracle may stop an Always Free machine it judges idle for 7 days. It is
  stopped, not deleted. Meanwhile the app serves plain answers, exactly as when the server is down.
- Nothing about the number rules changes (ADR 0010): the model words things, the app computes and
  checks every figure.
