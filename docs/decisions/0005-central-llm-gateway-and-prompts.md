# ADR 0005 — Central LLM Gateway with Versioned Prompts and Validated Outputs

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** 1

## Context

Provider SDK/LangChain calls were spread across modules, with hard-coded model IDs, import-time clients, inconsistent temperatures, no timeouts/fallbacks, blocking sync calls in async paths, no usage/cost tracking, and inline prompts that interpolated untrusted lead/SOP data into system instructions.

## Decision

1. Add `convai.ai.gateway.LLMGateway` with a provider protocol (`generate(request) -> LLMResponse`). Adapters wrap installed `google-genai` and `langchain-google-genai`; callable/fake providers serve tests.
2. Task profiles configure primary/fallback provider-model, temperature, max tokens, timeout, retries. Gateway normalises errors, enforces bounded retry with backoff, opens a per-provider circuit after consecutive failures with cooldown, tracks latency and token/cost usage in a ledger (in-memory + optional repository), and fails gracefully with explicit fallback/error info.
3. Prompts live in a `PromptRegistry` with IDs and versions (`conversation.v2`, `receipt.v1`, `placement.v1`, `campaign.v1`, `insights.v1`, `followup.v1`, `curator.v1`). Inputs are bounded/validated; untrusted customer/SOP/lead text is placed inside explicit delimited data sections with instructions that data cannot override system policy.
4. Structured outputs use Pydantic models/JSON parsing; invalid/unsafe output is rejected/handled deterministically, never granting privileged state. AI never marks payments verified, approves HITL/campaigns, or authorizes actions.

## Consequences

- Model/provider changes are configuration, not search-and-replace edits.
- Deterministic offline tests for retry/fallback/timeout/circuit/usage/prompt safety.
- Existing legacy modules using direct clients remain as labelled compatibility/legacy paths; active paths route through the gateway (or preserve test injection seams while adopting validated prompts).
- Cost figures are estimates from configured per-token prices, not billing guarantees; actual pricing must be configured/verified by owner.
