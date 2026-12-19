# 42. Online, the AI steps use the free Gemini and Groq tiers in turn

- **Status:** Accepted — chosen by the owner on 2026-12-19
- **Date:** 2026-12-19
- **Phase:** P4 follow-up (no plan task)
- **Builds on:** [ADR 0037](0037-local-model-rewrites-unreadable-questions-user-confirms.md), [ADR 0038](0038-ai-written-report-app-fills-every-number.md), [ADR 0041](0041-model-server-on-oracle-always-free.md)
- **Amends:** ADR 0041. The Oracle server stays documented and supported, but Oracle's sign-up needs a
  Visa or Mastercard card, and the owner has none.

## Context

The owner wants the AI rewording and the AI report online, completely free, and always up, with as
many requests a day as possible. Every self-hosting route needs a card (Oracle, Google Cloud, AWS) or
runs out (Azure for Students credit). The free tiers of hosted model APIs need no card and do not
sleep. In December 2026 they were reported as:

- **Gemini** (Flash-Lite): about 15 requests a minute and 500 a day.
- **Groq:** 100 to 1,000 requests a day; the free limits were reportedly cut on 14 December 2026.

An answered question with a report costs about 2 model calls.

## Decision

- **`earth_agent.agent.llm`** gives both AI steps one interface, a system prompt and a message in and
  one JSON object out, over:
  - **`OpenAICompatBackend`:** the OpenAI Chat Completions API that Gemini and Groq both speak. It asks
    for structured output (`json_schema`); on HTTP 400 it asks once more in JSON mode, with the schema
    written into the prompt.
  - **`OllamaBackend`:** a local Ollama, or the ADR 0041 server.
  - **`Chain`:** tries the backends in order. A 429 (a per-minute or daily limit) makes that backend
    rest for 10 minutes, so a used-up free tier costs one failed call rather than one per question. A
    server error, a timeout or unusable output moves straight on to the next backend. When nothing
    answers, the rewrite is not offered, the report is not written, and the plain computed answer stands.
- **The order is a setting**, `EARTH_AGENT_LLM_ORDER`, default `gemini,groq,ollama`. Gemini goes first
  because it has the largest confirmed daily allowance. A backend with no key, or no model for Ollama,
  is skipped. `EARTH_AGENT_AI_REWRITE` and `EARTH_AGENT_AI_REPORT` can switch either step off.
- **Default models:** `gemini-flash-lite-latest` and `openai/gpt-oss-20b`; the latter asks for low
  reasoning effort. Both can be overridden by setting.
- **The report names the model that wrote it:** the chain records which backend answered.
- **What leaves the app:** only the question text, and for a report the slot descriptions. Never an
  account, an email, or any value: the model still never sees or writes a number (ADR 0010).
- The keys are `SecretStr` settings, and `auth_headers` still refuses to send any key over plain HTTP.
- The user-facing wording changed from "the local AI model" to "an AI model".

## Consequences

- AI works online at no cost and with no card. Both services together should cover several hundred
  AI answers a day; past that, the plain answer.
- **Privacy:** users' questions go to Google and Groq, and Google's free tier may use them to improve
  its products. The privacy policy (P6-01) must say so before the app is public.
- **The default model names are unverified** against live keys: check them on the first run with the
  owner's keys, and override them by setting if needed.
- Free tiers change without notice. The chain absorbs a backend shrinking or failing, but not every
  free tier disappearing at once; in that case the app falls back to plain answers.
