# 05 — Database Architecture

> **Critical caveat:** the repository contains **no SQL schema, migration, or DDL file** (the only `.sql` files in the workspace belong to `venv/Lib/site-packages/chromadb`). Every entity below is reconstructed from SQL strings in Python. Column names are evidence-backed; **types, constraints, indexes, defaults, nullability, and foreign keys are unverified**.

---

## 1. Entity–relationship model (inferred)

```mermaid
erDiagram
    BOOKINGS {
        text booking_id PK "MK-#### generated in code"
        text thread_id "Telegram chat id"
        text customer_name
        text target_language
        text preferred_slot
        timestamptz created_at "read for metrics"
        text status "expected by dashboard"
    }

    RECEIPT_TRANSACTIONS {
        text transaction_id PK "extracted from image"
        text booking_id FK "booking code or N/A"
        text thread_id FK "Telegram chat id"
        numeric amount
        text sender_account
        text receiver_account
        text payment_method
        text status "always 'verified' on insert"
        timestamptz created_at
    }

    PLACEMENT_EVALUATIONS {
        bigint id PK "implied"
        text thread_id FK
        text booking_id FK "hard-coded VOICE-TEST"
        text target_language
        text assessed_level
        text strengths
        text areas_for_growth
        text feedback_summary
        timestamptz created_at
    }

    HITL_ACTIONS {
        bigint id PK
        text action_type "new_question | broadcast_campaign"
        text thread_id "customer chat | campaign_broadcast | test_*"
        text customer_name
        jsonb input_payload "question or campaign_id"
        text proposed_response
        text final_response
        text status "pending|editing|approved|modified|rejected"
        timestamptz resolved_at
        timestamptz created_at
    }

    KNOWLEDGE_BASE {
        bigint id PK
        text topic
        text question
        text approved_answer
        text source "human_verified"
        timestamptz created_at "implied"
    }

    BROADCAST_CAMPAIGNS {
        bigint id PK
        text campaign_name
        text target_segment
        text message_template
        timestamptz scheduled_at
        text status "pending_approval|scheduled|ready|running|completed"
        integer sent_count
    }

    FOLLOW_UP_QUEUE {
        bigint id PK "implied"
        text thread_id FK
        text campaign_type
        text lead_name
        text target_language
        text generated_message
        text status "sent"
        timestamptz created_at
    }

    PENDING_OBJECTIONS {
        bigint id PK "implied"
        text thread_id FK
        text customer_query "writer"
        text proposed_reply "writer"
        text status "pending|auto_learned"
        text objection_text "reader expectation"
        integer frequency "reader expectation"
        text proposed_answer "reader expectation"
        timestamptz created_at
    }

    BOOKINGS ||--o{ RECEIPT_TRANSACTIONS : "booking_id (logical)"
    BOOKINGS ||--o{ PLACEMENT_EVALUATIONS : "booking_id (logical)"
    BOOKINGS ||--o{ FOLLOW_UP_QUEUE : "thread_id (logical)"
    HITL_ACTIONS ||--o{ FOLLOW_UP_QUEUE : "no link"
    BROADCAST_CAMPAIGNS ||--o| HITL_ACTIONS : "input_payload.campaign_id (JSON, logical)"
```

**Explanation.** Only **logical** relationships exist. No `FOREIGN KEY` is created or referenced anywhere in the code. `hitl_actions` is the de-facto contact directory, so it is the hub for campaigns. `broadcast_campaigns` and `hitl_actions` are linked only by a JSON field (`input_payload->>'campaign_id'`) that no query ever reads back.

---

## 2. Table catalogue

### 2.1 `bookings`

| Column | Written by | Read by | Inferred role |
| --- | --- | --- | --- |
| `booking_id` | `create_booking` | `test_followup`, dashboard display | Business key `MK-####` (4 random digits → collision-prone) |
| `thread_id` | `create_booking` | `test_followup` | Telegram chat ID / graph thread |
| `customer_name` | `create_booking` | `test_followup`, dashboard | Lead name or "عميل الأكاديمية" |
| `target_language` | `create_booking` | metrics, dashboard | Free text, default "غير محدد" |
| `preferred_slot` | `create_booking` | dashboard | Free text from lead profile, default "غير محدد" |
| `created_at` | **not written** (assumed DB default) | metrics, dashboard, tests | Time-window filtering |
| `status` | **never written** | `dashboard_app.py` funnel chart | Expected values `confirmed/pending/cancelled` |

**Observations**
- No unique constraint on `booking_id` is verifiable; generation uses `random.choices(digits, k=4)` with no retry.
- No course, price, teacher, slot timestamp, or confirmation state is stored.
- The dashboard's funnel chart is empty for `status` unless an external process populates it.

### 2.2 `receipt_transactions`

| Column | Written | Read | Role |
| --- | --- | --- | --- |
| `transaction_id` | verifier | verifier duplicate check | Extracted reference; logical PK candidate |
| `booking_id` | verifier | — | From checkpoint (`last_booking_id`) or `N/A`; **not validated against `bookings`** |
| `thread_id` | verifier | — | Chat that uploaded the image |
| `amount` | verifier | metrics, dashboard | Extracted amount (may be `None` → `0.0`) |
| `sender_account` | verifier | — | Extracted sender |
| `receiver_account` | verifier | — | Extracted receiver; **not compared with the official number** |
| `payment_method` | verifier | — | Extracted string |
| `status` | verifier (`'verified'`) | metrics/dashboard filters | Only `verified` is produced by code |
| `created_at` | not written (assumed default) | metrics, dashboard | Revenue time windows |

**Observations**
- Duplicate protection = `SELECT` then `INSERT`; correctness depends on an unverified `UNIQUE(transaction_id)`.
- Revenue is derived from a model-extracted amount.
- `fraud_signals` and `is_valid_receipt` are not stored; only validity gating happens in memory.

### 2.3 `placement_evaluations`

| Column | Written | Read | Role |
| --- | --- | --- | --- |
| `thread_id` | `save_evaluation_result` | metrics | Student identity |
| `booking_id` | `save_evaluation_result` | — | Always `VOICE-TEST` in the wired path |
| `target_language` | `save_evaluation_result` | dashboard filter | Always `الإنجليزية` in the wired path |
| `assessed_level` | `save_evaluation_result` | metrics (CEFR distribution), dashboard | Model output or "غير محدد" |
| `strengths` | `save_evaluation_result` | — | Model text |
| `areas_for_growth` | `save_evaluation_result` | metrics, dashboard | Model text |
| `feedback_summary` | `save_evaluation_result` | — | `reply_to_user` |
| `created_at` | not written | metrics, dashboard | Time filtering |

**Observations**
- `transcription` returned by the model is discarded.
- A fallback row is inserted even when Gemini fails, contaminating CEFR metrics with "غير محدد".

### 2.4 `hitl_actions`

| Column | Written | Read | Role |
| --- | --- | --- | --- |
| `id` | DB sequence | all operator surfaces | Action key |
| `action_type` | `new_question`, `broadcast_campaign`, tests | controller, dispatcher | Branching (`new_question` triggers KB write) |
| `thread_id` | customer chat / `campaign_broadcast` / `test_user_101` | dispatcher, controller, campaign recipient query | **Contact address** |
| `customer_name` | gatekeeper/campaign UI | campaigns, UI | Personalisation |
| `input_payload` | JSON `{question}` or `{campaign_id, target_segment, call_to_action}` | UI, controller, dispatcher | Code handles `dict` and `str` (json.loads) |
| `proposed_response` | gatekeeper/UI/campaign | UI, dispatcher, controller | AI proposal / campaign copy |
| `final_response` | resolve paths | dispatcher, controller | Approved text |
| `status` | `pending`, `editing`, `approved`, `modified`, `rejected` | queries use pending/editing; history uses approved/modified | State machine |
| `resolved_at` | resolution paths | — | Audit timestamp |
| `created_at` | assumed default | `get_customer_context_history` | Ordering |

**Observations**
- Docstrings mention a `dispatched` state; **no code writes it**.
- `thread_id='campaign_broadcast'` is a synthetic value placed in a column otherwise used as a Telegram chat ID, creating ambiguous semantics.
- Status transitions are not enforced in SQL; three independent code paths mutate the row.

### 2.5 `knowledge_base`

| Column | Written | Read | Role |
| --- | --- | --- | --- |
| `topic` | `'general'` | — | Always general in wired writes |
| `question` | handler/cli/UI | gatekeeper LIKE match, UI search | Lookup key |
| `approved_answer` | handler/cli/UI | gatekeeper, UI search | Answer text |
| `source` | `'human_verified'` | — | Provenance |
| `id` | assumed sequence | order by DESC | Recency |
| `created_at` | not referenced | — | — |

**Observations**
- Matching is `LOWER(question) LIKE %q%` or the query containing the stored question; no embeddings, no full-text index guaranteed.
- The conversation graph never reads this table; it reads `knowledge_base/sop.md` only.

### 2.6 `broadcast_campaigns`

| Column | Written | Read | Role |
| --- | --- | --- | --- |
| `id` | sequence | all campaign paths | Key |
| `campaign_name` | `save_campaign` | sender/scheduler logs | Display |
| `target_segment` | `save_campaign` | sender passes to `get_target_leads` (ignored) | Declared audience |
| `message_template` | `save_campaign` | sender | Copy with `{name}` |
| `scheduled_at` | `save_campaign` (may be `NULL`) | scheduler | Due check |
| `status` | `pending_approval` → `running` → `completed` | scheduler, UI | Lifecycle |
| `sent_count` | sender | `get_campaign_details`, UI | Delivery metric |

**Observations**
- `failed_count` is only returned in memory, never persisted.
- `required_approval`/`approved_by` are not modelled.
- No `created_at`, `started_at`, `completed_at`, or segment snapshot.

### 2.7 `follow_up_queue`

| Column | Written | Read | Role |
| --- | --- | --- | --- |
| `thread_id` | `test_followup.py` only | dashboard (count by `campaign_type`) | Recipient |
| `campaign_type` | `'pending_deposit'` | dashboard | Grouping |
| `lead_name` | test script | — | Display |
| `target_language` | test script | — | Display |
| `generated_message` | test script | — | Content |
| `status` | `'sent'` | — | Outcome |
| `created_at` | not written | dashboard | Filtering |

**Observation:** this is the only table with **no production writer**; the dashboard section "نشاط حملات المتابعة التلقائية" reads data produced solely by a manual test script.

### 2.8 `pending_objections`

Two conflicting contracts exist.

| Column | Writer (`objections_manager`, `curator_agent`) | Reader (`metrics_engine`, `dashboard`) |
| --- | --- | --- |
| `thread_id` | ✅ | — |
| `customer_query` | ✅ | fallback if `objection_text` missing |
| `proposed_reply` | ✅ | — |
| `status` | ✅ `pending` / `auto_learned` | — |
| `objection_text` | ✖ | ✅ top-objections query |
| `frequency` | ✖ | ✅ `ORDER BY frequency DESC` |
| `proposed_answer` | ✖ | ✅ dashboard display |
| `created_at` | ✖ | ✅ dashboard ordering |

**Observation:** the metrics query `SELECT objection_text, frequency FROM pending_objections` will fail on a schema that matches the writer, unless the live database has extra columns. Both writers are unwired, so the table is likely empty in practice.

### 2.9 LangGraph checkpoint tables

Managed by `AsyncPostgresSaver` (`langgraph-checkpoint-postgres==3.1.2`). The repository never creates or documents them. They hold serialised graph state per `thread_id`, including `messages`, `lead`, `stage`, `booking_confirmed`, `deposit_confirmed`, `last_booking_id`. Operational impact: losing or migrating these tables loses all live conversations, since `run_polling.py` relies on them instead of a `leads` table.

---

## 3. Status vocabularies (observed)

```mermaid
stateDiagram-v2
    [*] --> pending: gatekeeper / campaign / test
    pending --> editing: admin bot "edit"
    pending --> approved: Streamlit / admin bot / CLI
    pending --> rejected: Streamlit / admin bot / CLI
    editing --> modified: next admin text
    editing --> rejected: possible via CLI/UI
    approved --> dispatched: NOT IMPLEMENTED
    modified --> dispatched: NOT IMPLEMENTED
    approved --> [*]
    modified --> [*]
    rejected --> [*]
```

| Domain | Values in code | Enforced? |
| --- | --- | --- |
| `hitl_actions.status` | `pending`, `editing`, `approved`, `modified`, `rejected` (+ `dispatched` only in docstring) | No DB constraint observed |
| `broadcast_campaigns.status` | `pending_approval`, `scheduled`, `ready`, `running`, `completed` | No transition guard |
| Graph stage | prompt: `qualifying`, `assessing`, `negotiating`, `awaiting_deposit`, `booked`; schema literal: `new`, `qualifying`, `answering`, `objection`, `booking`, `booked`, `escalated`; polling writes `completed`; webhook initialises `new` | No runtime validation |
| `receipt_transactions.status` | only `verified` written | — |
| `pending_objections.status` | `pending`, `auto_learned` | — |

---

## 4. Data ownership

| Data domain | System of record | Authoritative writer | Other writers | Notes |
| --- | --- | --- | --- | --- |
| Lead profile / conversation | LangGraph checkpoint | `graph.py` via checkpointer | webhook in-memory (lost) | No relational lead table |
| Booking intent | `bookings` | `booking_manager` | none | Status/price absent |
| Payment claim | `receipt_transactions` | `receipt_verifier` | none | Model output treated as fact |
| Language level | `placement_evaluations` | `placement_agent` | none | No sales-state merge |
| Human review | `hitl_actions` | gatekeeper, campaign manager | `app.py`, controller, CLI | Multiple owners of same columns |
| Approved answers | `knowledge_base` | `csv?` — `cli_manager`/`controller`/`app.py` | — | Not consumed by graph |
| Marketing campaigns | `broadcast_campaigns` | `campaign_manager` | `broadcast_sender` (status/count) | Approval not modelled |
| Follow-up history | `follow_up_queue` | test script only | — | Orphaned |
| Objections | `pending_objections` | unwired modules | — | Contract mismatch |
| Policy documents | filesystem | `hitl/cli_manager`, `hitl/controller`, `curator_agent` | — | `sop.md` vs `academy_sop.txt` divergence |

---

## 5. Important database operations

| Operation | Caller | SQL shape | Transaction | Failure handling |
| --- | --- | --- | --- | --- |
| Insert booking | `create_booking` | `INSERT INTO bookings (booking_id, thread_id, customer_name, target_language, preferred_slot)` | autocommit | raise `RuntimeError` |
| Duplicate receipt lookup | `verify_payment_receipt` | `SELECT booking_id, thread_id, created_at FROM receipt_transactions WHERE transaction_id=%s` | autocommit | returns `error` |
| Insert receipt | `verify_payment_receipt` | `INSERT ... status='verified'` | autocommit | returns `error` |
| Insert placement | `save_evaluation_result` | `INSERT INTO placement_evaluations (...)` | autocommit | print only |
| Query pending actions | `app.pending_actions` | `SELECT ... WHERE status IN ('pending','editing') ORDER BY id` | read | `st.error` |
| Resolve action (UI) | `app.resolve_action` | `UPDATE ... SET status, final_response=COALESCE(...), resolved_at=NOW() RETURNING ...` | explicit commit | none |
| Resolve action (bot/CLI) | `controller/cli_manager` | `UPDATE ... RETURNING ...` | explicit commit | none |
| Read dispatch target | `dispatch_approved_response` | `SELECT thread_id, customer_name, action_type FROM hitl_actions WHERE id=%s` | read | returns `False` |
| Read prior context | `get_customer_context_history` | `SELECT ... WHERE thread_id=%s AND status IN ('approved','modified') ORDER BY id DESC LIMIT %s` | read | propagates |
| Search knowledge (gatekeeper) | `search_verified_knowledge` | `SELECT approved_answer, question ... LIKE ... LIMIT 1` | read | raises if no URL |
| Search knowledge (UI) | `knowledge_search` | `SELECT topic, question, approved_answer, source ... ILIKE ... LIMIT 100` | read | `st.error` |
| Save knowledge | `cli_manager`/`controller` | `INSERT INTO knowledge_base (...) VALUES (..., 'human_verified')` | explicit commit | caught + printed |
| Insert campaign | `save_campaign` | `INSERT INTO broadcast_campaigns (...) RETURNING id` | explicit commit (same cursor as action insert) | propagates |
| Insert approval ticket | `save_campaign` | `INSERT INTO hitl_actions (...) RETURNING id` | same transaction as campaign | propagates |
| Recipient query | `get_target_leads` | `SELECT DISTINCT thread_id, customer_name FROM hitl_actions` with exclusions | read | propagates |
| Campaign status update | `broadcast_sender` | `UPDATE broadcast_campaigns SET status='running'` / `SET status='completed', sent_count=%s` | explicit commit | propagates |
| Due campaign query | `scheduler` | `SELECT ... WHERE (status='scheduled' AND scheduled_at<=%s) OR status='ready'` | read | logged |
| Metrics queries | `metrics_engine` | 8 aggregate queries across 4 tables | read (autocommit) | propagates |
| Dashboard bulk reads | `dashboard_app` | `SELECT * FROM` five tables | read | `pending_objections` wrapped in try |
| Checkpoint read/write | `AsyncPostgresSaver` | library SQL | library-managed | propagates |

**Concurrency notes**
- Booking code collision is possible; no retry on unique violation.
- Receipt duplicate check is race-prone without a DB constraint.
- `save_campaign` correctly uses one transaction for campaign + ticket.
- `broadcast_sender` has no per-recipient transactional record.
- `hitl_actions` updates are last-write-wins with no optimistic locking.

---

## 6. Missing database architecture

| Missing artefact | Consequence |
| --- | --- |
| DDL / migrations | Environment drift; queries may fail on real schema |
| Foreign keys | Orphan receipts/actions; no referential integrity |
| Unique constraint on `transaction_id` | Double-crediting under concurrency |
| Unique constraint on `booking_id` | Code collision possible |
| Indexes on `created_at`, `thread_id`, `status`, `transaction_id` | Dashboard/metric scans degrade |
| `leads` / `customers` table | Identity spread across checkpoints and `hitl_actions` |
| Campaign recipient snapshot / delivery log | No audit, consent, or resumability |
| `consent` / `opt_out` / suppression | Broadcast may message users who opted out |
| Approval linkage (`campaign_id` FK, `approved_by`) | Approval cannot be enforced or audited |
| Report/insight history | No trend of generated analyses |
| PII classification, retention, encryption | Names, phone numbers, chat IDs stored in plaintext |
| Backup/restore, migration runbook | Recovery is undefined |
| Schema for LangGraph checkpoints | First-run bootstrap is not documented |
