# ADR 0006 — Offline-Capable Hybrid RAG and Bounded Memory

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** 1

## Context

The retriever split Markdown on `##`, applied Arabic keyword boosts and word overlap, re-read the SOP file every call, returned the whole document for unmatched queries, cited no sources, had no evaluation, and depended on a single public runtime `sop.md` with concrete business policy. Memory was limited to the last six messages with no summarisation, budget, or redaction.

## Decision

1. `convai.ai.retrieval.KnowledgeRetriever`:
   - ingestion parses Markdown headings/paragraphs into chunks with metadata (`source`, `section`, `chunk_id`, `content_hash`);
   - duplicate chunks are dropped by hash; index cache keyed by file path + mtime/size/hash (refreshed on change);
   - tokens normalised for Arabic (diacritics, alef/ya/ta-marbuta variants) and English; scoring blends BM25-style lexical ranking with cosine similarity of deterministic hashing embeddings (no external model/service);
   - top-k with score threshold, context character budget, and citations; no raw whole-document dump in the new path (legacy wrapper preserves old fallback behavior for compatibility tests while exposing improved method);
   - optional DB `knowledge_base` verified answers are a separate `KnowledgeService` source, not mixed silently;
   - evaluation dataset with hit@k/section-match/context-budget tests.
2. Private SOP handling: publishable `knowledge_base/sop.md` becomes generic sample content; real policy is supplied by owner locally via `academy_sop.txt` (ignored/protected) or `CONVAI_SOP_PATH`, loaded at runtime when present. No secrets/business policy in repo docs.
3. `convai.ai.memory.ContextWindow` bounds recent messages by count and character budget, produces an extractive deterministic summary for older turns, and includes PII redaction helpers; no extra LLM call for summarisation. Full state remains in checkpoint for continuity/audit.

## Consequences

- No vector database/model dependency; deterministic offline evaluation and faster cached retrieval.
- Lexical+hash hybrid is not a neural semantic model; paraphrase recall is limited and documented. A future embedding provider can implement the same retriever interface.
- Generic public SOP means Docker without a mounted private SOP gives generic answers; readiness/config check warns if no private SOP is configured in production.
