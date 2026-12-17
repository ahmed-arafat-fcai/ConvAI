# ADR 0003 — Typed Settings and Canonical State Machines

- **Status:** Accepted
- **Date:** 2026-12-17
- **Phase:** 1

## Context

Configuration was read through module globals and scattered `os.getenv` calls; validation only checked three keys. Stage/status values drifted between schema (`new/qualifying/answering/objection/booking/booked/escalated`), prompt (`qualifying/assessing/negotiating/awaiting_deposit/booked`), polling (`completed`), HITL statuses, receipt `'verified'`, and campaign statuses. Production safety depended on remembering to set optional secrets.

## Decision

1. Introduce `convai.settings.Settings` using `pydantic-settings` with aliases for existing env names, typed fields/validators, cached `get_settings()`, and production fail-closed validation. `config.py` remains a compatibility facade.
2. Define canonical enums and transition tables in `convai.domain`:
   - `ConversationStage`: `new`, `qualifying`, `assessing`, `negotiating`, `awaiting_deposit`, `booked`, `completed`, `escalated`, `closed`. Legacy aliases normalised (`objection → negotiating`, `answering → qualifying`, `booking/awaiting_receipt → awaiting_deposit`, `booking` ambiguity documented).
   - `ReceiptStatus`: `extracted_pending_verification`, `provider_verified`, `manual_verified`, `rejected`, `duplicate_flagged`, `legacy_unverified`.
   - `HitlStatus`: `pending`, `editing`, `approved`, `approved_pending_dispatch`, `dispatched`, `dispatch_failed`, `modified`, `rejected`, `expired`.
   - `CampaignStatus`: `draft`, `pending_approval`, `approved`, `scheduled`, `ready`, `running`, `completed`, `completed_with_errors`, `failed`, `cancelled`.
   - `ConsentStatus`: `unknown`, `opted_in`, `opted_out`.
3. All stage/status writes pass through validated transition functions. LLM-proposed stages are normalised and only accepted if a valid transition is allowed; otherwise keep current stage and log/flag.

## Consequences

- Invalid transitions and false payment/send states are prevented in one place.
- Existing records with legacy values need migration/normalisation (Phase 3) and prompt/state tests updated.
- Some previously accepted arbitrary LLM stage values are now rejected; this is intentional.
- Canonical stage aliases allow existing clients/tests to keep working while vocabulary converges.
