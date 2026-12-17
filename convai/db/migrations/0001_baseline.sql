-- 0001_baseline.sql
-- ConvAI clean-install schema (modular monolith, PostgreSQL 14+).
-- Additive and forward-only. The migration runner creates `schema_migrations`;
-- this script creates every application table, constraint, trigger and index.

-- ---------------------------------------------------------------------------
-- Shared trigger functions
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION convai_set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := NOW();
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION convai_sync_pending_objection()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.customer_query IS NULL OR NEW.customer_query = '' THEN
        NEW.customer_query := NEW.objection_text;
    END IF;
    IF NEW.objection_text IS NULL OR NEW.objection_text = '' THEN
        NEW.objection_text := NEW.customer_query;
    END IF;
    IF NEW.proposed_reply IS NULL OR NEW.proposed_reply = '' THEN
        NEW.proposed_reply := NEW.proposed_answer;
    END IF;
    IF NEW.proposed_answer IS NULL OR NEW.proposed_answer = '' THEN
        NEW.proposed_answer := NEW.proposed_reply;
    END IF;
    IF NEW.frequency IS NULL OR NEW.frequency < 1 THEN
        NEW.frequency := 1;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION convai_sync_campaign_copy()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.message_copy IS NULL OR NEW.message_copy = '' THEN
        NEW.message_copy := NEW.message_template;
    END IF;
    IF NEW.message_template IS NULL OR NEW.message_template = '' THEN
        NEW.message_template := NEW.message_copy;
    END IF;
    RETURN NEW;
END;
$$;

-- ---------------------------------------------------------------------------
-- Bookings
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bookings (
    booking_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    customer_name TEXT NOT NULL DEFAULT 'عميل الأكاديمية',
    target_language TEXT NOT NULL DEFAULT 'غير محدد',
    preferred_slot TEXT NOT NULL DEFAULT 'غير محدد',
    status TEXT NOT NULL DEFAULT 'pending_deposit'
        CONSTRAINT bookings_status_check
        CHECK (status IN ('pending_deposit', 'confirmed', 'cancelled')),
    payment_status TEXT NOT NULL DEFAULT 'pending_verification'
        CONSTRAINT bookings_payment_status_check
        CHECK (payment_status IN ('pending_verification', 'verified', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Receipt claims (AI extraction is never payment verification)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS receipt_transactions (
    transaction_id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL DEFAULT 'N/A',
    thread_id TEXT NOT NULL,
    amount NUMERIC(12, 2),
    sender_account TEXT,
    receiver_account TEXT,
    payment_method TEXT,
    status TEXT NOT NULL DEFAULT 'extracted_pending_verification'
        CONSTRAINT receipt_transactions_status_check
        CHECK (status IN (
            'extracted_pending_verification',
            'provider_verified',
            'manual_verified',
            'rejected',
            'duplicate_flagged',
            'legacy_unverified'
        )),
    fraud_signals JSONB NOT NULL DEFAULT '[]'::jsonb,
    verified_by TEXT,
    verification_reference TEXT,
    verification_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Voice placement evaluations
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS placement_evaluations (
    id BIGSERIAL PRIMARY KEY,
    thread_id TEXT NOT NULL,
    booking_id TEXT NOT NULL DEFAULT 'N/A',
    target_language TEXT NOT NULL DEFAULT 'الإنجليزية',
    assessed_level TEXT
        CONSTRAINT placement_evaluations_level_check
        CHECK (assessed_level IS NULL OR assessed_level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')),
    strengths TEXT,
    areas_for_growth TEXT,
    feedback_summary TEXT,
    status TEXT NOT NULL DEFAULT 'unavailable'
        CONSTRAINT placement_evaluations_status_check
        CHECK (status IN ('evaluated', 'unavailable', 'rejected')),
    transcription TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Verified knowledge base
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS knowledge_base (
    id BIGSERIAL PRIMARY KEY,
    topic TEXT NOT NULL DEFAULT 'general',
    question TEXT NOT NULL,
    approved_answer TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'human_verified',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Pending objections (dual column set kept in sync for legacy readers)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pending_objections (
    id BIGSERIAL PRIMARY KEY,
    thread_id TEXT NOT NULL,
    customer_query TEXT,
    proposed_reply TEXT,
    objection_text TEXT,
    proposed_answer TEXT,
    frequency INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Follow-up queue (legacy manual/follow-up engine)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS follow_up_queue (
    id BIGSERIAL PRIMARY KEY,
    thread_id TEXT NOT NULL,
    campaign_type TEXT NOT NULL DEFAULT 'follow_up',
    lead_name TEXT,
    target_language TEXT,
    generated_message TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    scheduled_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- HITL tickets
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS hitl_actions (
    id BIGSERIAL PRIMARY KEY,
    action_type TEXT NOT NULL DEFAULT 'new_question',
    thread_id TEXT NOT NULL,
    customer_name TEXT NOT NULL DEFAULT '',
    input_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    proposed_response TEXT,
    final_response TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CONSTRAINT hitl_actions_status_check
        CHECK (status IN (
            'pending',
            'editing',
            'approved',
            'modified',
            'approved_pending_dispatch',
            'dispatched',
            'dispatch_failed',
            'rejected',
            'expired'
        )),
    idempotency_key TEXT,
    editing_by TEXT,
    dispatch_attempts INTEGER NOT NULL DEFAULT 0
        CONSTRAINT hitl_actions_dispatch_attempts_check CHECK (dispatch_attempts >= 0),
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Broadcast campaigns
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS broadcast_campaigns (
    id BIGSERIAL PRIMARY KEY,
    campaign_name TEXT NOT NULL,
    target_segment TEXT NOT NULL DEFAULT 'all',
    message_copy TEXT NOT NULL DEFAULT '',
    message_template TEXT,
    call_to_action TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft'
        CONSTRAINT broadcast_campaigns_status_check
        CHECK (status IN (
            'draft',
            'pending_approval',
            'approved',
            'scheduled',
            'ready',
            'running',
            'completed',
            'completed_with_errors',
            'failed',
            'cancelled'
        )),
    approval_action_id BIGINT REFERENCES hitl_actions(id) ON DELETE SET NULL,
    scheduled_at TIMESTAMPTZ,
    sent_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    created_by TEXT,
    approved_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Contacts / consent and delivery log
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS contacts (
    thread_id TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT 'عميل',
    consent_status TEXT NOT NULL DEFAULT 'unknown'
        CONSTRAINT contacts_consent_status_check
        CHECK (consent_status IN ('unknown', 'opted_in', 'opted_out')),
    segment TEXT NOT NULL DEFAULT 'all',
    is_test BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS campaign_deliveries (
    campaign_id BIGINT NOT NULL REFERENCES broadcast_campaigns(id) ON DELETE CASCADE,
    thread_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CONSTRAINT campaign_deliveries_status_check
        CHECK (status IN ('pending', 'sent', 'failed', 'skipped_no_consent', 'skipped_test')),
    attempts INTEGER NOT NULL DEFAULT 0
        CONSTRAINT campaign_deliveries_attempts_check CHECK (attempts >= 0),
    error TEXT,
    sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (campaign_id, thread_id)
);

-- ---------------------------------------------------------------------------
-- Audit log / LLM usage ledger / conversations / webhook dedupe
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    actor TEXT NOT NULL DEFAULT 'system',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS llm_usage (
    id BIGSERIAL PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd NUMERIC(12, 6) NOT NULL DEFAULT 0,
    latency_ms INTEGER,
    error TEXT,
    request_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS conversations (
    thread_id TEXT PRIMARY KEY,
    customer_name TEXT,
    stage TEXT NOT NULL DEFAULT 'new'
        CONSTRAINT conversations_stage_check
        CHECK (stage IN (
            'new',
            'qualifying',
            'assessing',
            'negotiating',
            'awaiting_deposit',
            'booked',
            'completed',
            'escalated',
            'closed'
        )),
    lead_profile JSONB NOT NULL DEFAULT '{}'::jsonb,
    state JSONB NOT NULL DEFAULT '{}'::jsonb,
    risk_flags JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_waiting_for_human BOOLEAN NOT NULL DEFAULT FALSE,
    pending_action_id BIGINT REFERENCES hitl_actions(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id BIGSERIAL PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES conversations(thread_id) ON DELETE CASCADE,
    role TEXT NOT NULL
        CONSTRAINT conversation_messages_role_check
        CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS processed_webhook_updates (
    update_id BIGINT PRIMARY KEY,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ---------------------------------------------------------------------------
-- Legacy table column compatibility.
-- On a clean database every statement below is a no-op. On an existing legacy
-- database (where tables predate migrations) these additive ALTERs ensure the
-- columns used by the baseline indexes/triggers exist before they are created.
-- Data normalization and canonical constraints are handled by 0002.
-- ---------------------------------------------------------------------------
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending_deposit';
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS payment_status TEXT NOT NULL DEFAULT 'pending_verification';
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE receipt_transactions ADD COLUMN IF NOT EXISTS fraud_signals JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE receipt_transactions ADD COLUMN IF NOT EXISTS verified_by TEXT;
ALTER TABLE receipt_transactions ADD COLUMN IF NOT EXISTS verification_reference TEXT;
ALTER TABLE receipt_transactions ADD COLUMN IF NOT EXISTS verification_reason TEXT;
ALTER TABLE receipt_transactions ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE receipt_transactions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE placement_evaluations ADD COLUMN IF NOT EXISTS booking_id TEXT NOT NULL DEFAULT 'N/A';
ALTER TABLE placement_evaluations ADD COLUMN IF NOT EXISTS target_language TEXT NOT NULL DEFAULT 'الإنجليزية';
ALTER TABLE placement_evaluations ADD COLUMN IF NOT EXISTS strengths TEXT;
ALTER TABLE placement_evaluations ADD COLUMN IF NOT EXISTS areas_for_growth TEXT;
ALTER TABLE placement_evaluations ADD COLUMN IF NOT EXISTS feedback_summary TEXT;
ALTER TABLE placement_evaluations ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'unavailable';
ALTER TABLE placement_evaluations ADD COLUMN IF NOT EXISTS transcription TEXT;
ALTER TABLE placement_evaluations ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE knowledge_base ADD COLUMN IF NOT EXISTS topic TEXT NOT NULL DEFAULT 'general';
ALTER TABLE knowledge_base ADD COLUMN IF NOT EXISTS approved_answer TEXT NOT NULL DEFAULT '';
ALTER TABLE knowledge_base ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'human_verified';
ALTER TABLE knowledge_base ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE knowledge_base ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE pending_objections ADD COLUMN IF NOT EXISTS customer_query TEXT;
ALTER TABLE pending_objections ADD COLUMN IF NOT EXISTS proposed_reply TEXT;
ALTER TABLE pending_objections ADD COLUMN IF NOT EXISTS objection_text TEXT;
ALTER TABLE pending_objections ADD COLUMN IF NOT EXISTS proposed_answer TEXT;
ALTER TABLE pending_objections ADD COLUMN IF NOT EXISTS frequency INTEGER NOT NULL DEFAULT 1;
ALTER TABLE pending_objections ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending';
ALTER TABLE pending_objections ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE pending_objections ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE follow_up_queue ADD COLUMN IF NOT EXISTS campaign_type TEXT NOT NULL DEFAULT 'follow_up';
ALTER TABLE follow_up_queue ADD COLUMN IF NOT EXISTS lead_name TEXT;
ALTER TABLE follow_up_queue ADD COLUMN IF NOT EXISTS target_language TEXT;
ALTER TABLE follow_up_queue ADD COLUMN IF NOT EXISTS generated_message TEXT;
ALTER TABLE follow_up_queue ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending';
ALTER TABLE follow_up_queue ADD COLUMN IF NOT EXISTS scheduled_at TIMESTAMPTZ;
ALTER TABLE follow_up_queue ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE follow_up_queue ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS action_type TEXT NOT NULL DEFAULT 'new_question';
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS thread_id TEXT NOT NULL DEFAULT '';
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS customer_name TEXT NOT NULL DEFAULT '';
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS input_payload JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS proposed_response TEXT;
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS final_response TEXT;
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending';
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS idempotency_key TEXT;
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS editing_by TEXT;
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS dispatch_attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS last_error TEXT;
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;
ALTER TABLE hitl_actions ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS campaign_name TEXT NOT NULL DEFAULT 'حملة تسويقية جديدة';
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS target_segment TEXT NOT NULL DEFAULT 'all';
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS message_copy TEXT NOT NULL DEFAULT '';
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS message_template TEXT;
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS call_to_action TEXT NOT NULL DEFAULT '';
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'draft';
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS approval_action_id BIGINT;
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS scheduled_at TIMESTAMPTZ;
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS sent_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS failed_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS skipped_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS created_by TEXT;
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS approved_by TEXT;
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
ALTER TABLE broadcast_campaigns ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- ---------------------------------------------------------------------------
-- Indexes
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS bookings_thread_id_idx ON bookings (thread_id);
CREATE INDEX IF NOT EXISTS bookings_created_at_idx ON bookings (created_at DESC);
CREATE INDEX IF NOT EXISTS bookings_status_idx ON bookings (status);

CREATE INDEX IF NOT EXISTS receipt_transactions_thread_id_idx ON receipt_transactions (thread_id);
CREATE INDEX IF NOT EXISTS receipt_transactions_booking_id_idx ON receipt_transactions (booking_id);
CREATE INDEX IF NOT EXISTS receipt_transactions_status_idx ON receipt_transactions (status);
CREATE INDEX IF NOT EXISTS receipt_transactions_created_at_idx ON receipt_transactions (created_at DESC);

CREATE INDEX IF NOT EXISTS placement_evaluations_thread_id_idx ON placement_evaluations (thread_id);
CREATE INDEX IF NOT EXISTS placement_evaluations_created_at_idx ON placement_evaluations (created_at DESC);
CREATE INDEX IF NOT EXISTS placement_evaluations_level_idx ON placement_evaluations (assessed_level);

CREATE INDEX IF NOT EXISTS knowledge_base_question_lower_idx ON knowledge_base (LOWER(question));
CREATE INDEX IF NOT EXISTS knowledge_base_topic_idx ON knowledge_base (topic);

CREATE INDEX IF NOT EXISTS pending_objections_status_idx ON pending_objections (status);
CREATE INDEX IF NOT EXISTS pending_objections_created_at_idx ON pending_objections (created_at DESC);
CREATE INDEX IF NOT EXISTS pending_objections_customer_query_idx ON pending_objections (LOWER(objection_text));

CREATE INDEX IF NOT EXISTS follow_up_queue_status_schedule_idx ON follow_up_queue (status, scheduled_at);
CREATE INDEX IF NOT EXISTS follow_up_queue_thread_id_idx ON follow_up_queue (thread_id);

CREATE INDEX IF NOT EXISTS hitl_actions_status_created_idx ON hitl_actions (status, created_at DESC);
CREATE INDEX IF NOT EXISTS hitl_actions_thread_id_idx ON hitl_actions (thread_id);
CREATE UNIQUE INDEX IF NOT EXISTS hitl_actions_idempotency_key_uidx
    ON hitl_actions (idempotency_key) WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS broadcast_campaigns_status_schedule_idx
    ON broadcast_campaigns (status, scheduled_at);
CREATE INDEX IF NOT EXISTS broadcast_campaigns_created_at_idx ON broadcast_campaigns (created_at DESC);
CREATE INDEX IF NOT EXISTS broadcast_campaigns_approval_action_idx
    ON broadcast_campaigns (approval_action_id);

CREATE INDEX IF NOT EXISTS contacts_segment_consent_idx ON contacts (segment, consent_status);

CREATE INDEX IF NOT EXISTS campaign_deliveries_thread_id_idx ON campaign_deliveries (thread_id);
CREATE INDEX IF NOT EXISTS campaign_deliveries_status_idx ON campaign_deliveries (campaign_id, status);

CREATE INDEX IF NOT EXISTS audit_log_entity_idx ON audit_log (entity_type, entity_id);
CREATE INDEX IF NOT EXISTS audit_log_created_at_idx ON audit_log (created_at DESC);
CREATE INDEX IF NOT EXISTS audit_log_action_idx ON audit_log (action);

CREATE INDEX IF NOT EXISTS llm_usage_created_at_idx ON llm_usage (created_at DESC);
CREATE INDEX IF NOT EXISTS llm_usage_provider_model_idx ON llm_usage (provider, model);
CREATE INDEX IF NOT EXISTS llm_usage_task_idx ON llm_usage (task);

CREATE INDEX IF NOT EXISTS conversations_stage_idx ON conversations (stage);
CREATE INDEX IF NOT EXISTS conversations_updated_at_idx ON conversations (updated_at DESC);
CREATE INDEX IF NOT EXISTS conversation_messages_thread_created_idx
    ON conversation_messages (thread_id, created_at ASC);
CREATE INDEX IF NOT EXISTS processed_webhook_updates_received_idx
    ON processed_webhook_updates (received_at DESC);

-- ---------------------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_bookings_updated_at ON bookings;
CREATE TRIGGER trg_bookings_updated_at
    BEFORE UPDATE ON bookings FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_receipt_transactions_updated_at ON receipt_transactions;
CREATE TRIGGER trg_receipt_transactions_updated_at
    BEFORE UPDATE ON receipt_transactions FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_knowledge_base_updated_at ON knowledge_base;
CREATE TRIGGER trg_knowledge_base_updated_at
    BEFORE UPDATE ON knowledge_base FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_pending_objections_sync ON pending_objections;
CREATE TRIGGER trg_pending_objections_sync
    BEFORE INSERT OR UPDATE ON pending_objections
    FOR EACH ROW EXECUTE FUNCTION convai_sync_pending_objection();

DROP TRIGGER IF EXISTS trg_pending_objections_updated_at ON pending_objections;
CREATE TRIGGER trg_pending_objections_updated_at
    BEFORE UPDATE ON pending_objections FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_follow_up_queue_updated_at ON follow_up_queue;
CREATE TRIGGER trg_follow_up_queue_updated_at
    BEFORE UPDATE ON follow_up_queue FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_hitl_actions_updated_at ON hitl_actions;
CREATE TRIGGER trg_hitl_actions_updated_at
    BEFORE UPDATE ON hitl_actions FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_broadcast_campaigns_sync_copy ON broadcast_campaigns;
CREATE TRIGGER trg_broadcast_campaigns_sync_copy
    BEFORE INSERT OR UPDATE ON broadcast_campaigns
    FOR EACH ROW EXECUTE FUNCTION convai_sync_campaign_copy();

DROP TRIGGER IF EXISTS trg_broadcast_campaigns_updated_at ON broadcast_campaigns;
CREATE TRIGGER trg_broadcast_campaigns_updated_at
    BEFORE UPDATE ON broadcast_campaigns FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_contacts_updated_at ON contacts;
CREATE TRIGGER trg_contacts_updated_at
    BEFORE UPDATE ON contacts FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_campaign_deliveries_updated_at ON campaign_deliveries;
CREATE TRIGGER trg_campaign_deliveries_updated_at
    BEFORE UPDATE ON campaign_deliveries FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

DROP TRIGGER IF EXISTS trg_conversations_updated_at ON conversations;
CREATE TRIGGER trg_conversations_updated_at
    BEFORE UPDATE ON conversations FOR EACH ROW EXECUTE FUNCTION convai_set_updated_at();

-- ---------------------------------------------------------------------------
-- Compatibility view
-- ---------------------------------------------------------------------------
CREATE OR REPLACE VIEW delivery_log AS
SELECT campaign_id, thread_id, status, attempts, error, sent_at, created_at, updated_at
FROM campaign_deliveries;
