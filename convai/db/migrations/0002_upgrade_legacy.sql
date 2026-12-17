-- 0002_upgrade_legacy.sql
-- Additive, non-destructive upgrade for databases that existed before ConvAI
-- had migrations. Safe to run on a clean database too.
--
-- Principles:
--   * never drop tables/columns or delete business rows;
--   * relabel legacy AI-"verified" receipts as legacy_unverified and audit it;
--   * add canonical constraints as NOT VALID so pre-existing legacy rows are
--     preserved while all new/updated rows are validated by PostgreSQL;
--   * fail with a clear message if duplicate business keys require operator
--     review instead of silently deleting data.

-- ---------------------------------------------------------------------------
-- 1. Replace pre-existing/conflicting CHECK constraints on canonical columns.
--    Legacy schemas may have unnamed constraints or old status vocabularies.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    con record;
BEGIN
    FOR con IN
        SELECT conrelid, conname
        FROM pg_constraint
        WHERE contype = 'c'
          AND connamespace = 'public'::regnamespace
          AND conrelid IN (
              'bookings'::regclass,
              'receipt_transactions'::regclass,
              'placement_evaluations'::regclass,
              'hitl_actions'::regclass,
              'broadcast_campaigns'::regclass,
              'contacts'::regclass,
              'campaign_deliveries'::regclass,
              'conversations'::regclass,
              'conversation_messages'::regclass
          )
          AND (
              pg_get_constraintdef(oid) ~* 'status'
              OR pg_get_constraintdef(oid) ~* 'assessed_level'
              OR pg_get_constraintdef(oid) ~* 'stage'
              OR pg_get_constraintdef(oid) ~* 'role'
              OR pg_get_constraintdef(oid) ~* 'dispatch_attempts'
              OR pg_get_constraintdef(oid) ~* 'attempts'
          )
    LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', con.conrelid::regclass, con.conname);
    END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- 2. Normalize known legacy values (preserve rows; audit derived cleanup).
-- ---------------------------------------------------------------------------
UPDATE bookings
SET status = 'pending_deposit'
WHERE status IS NULL OR btrim(status) = '' OR lower(status) = 'pending';

UPDATE bookings
SET payment_status = 'pending_verification'
WHERE payment_status IS NULL OR btrim(payment_status) = '';

-- Legacy receipt rows were inserted as 'verified' straight from AI extraction.
-- They are unverified claims until a provider or authorized human confirms them.
DO $$
DECLARE
    relabelled INTEGER := 0;
BEGIN
    UPDATE receipt_transactions
    SET status = 'legacy_unverified',
        verified_by = COALESCE(verified_by, 'legacy_import'),
        verification_reason = COALESCE(
            verification_reason,
            'Legacy row marked verified by AI extraction without provider/manual proof'
        )
    WHERE lower(COALESCE(status, '')) = 'verified';
    GET DIAGNOSTICS relabelled = ROW_COUNT;

    UPDATE receipt_transactions
    SET status = 'legacy_unverified'
    WHERE status IS NULL OR btrim(status) = '';

    IF relabelled > 0 THEN
        INSERT INTO audit_log (actor, action, entity_type, entity_id, payload)
        VALUES (
            'migration',
            'legacy_receipts_relabelled',
            'migration',
            '0002_upgrade_legacy',
            jsonb_build_object(
                'relabelled_count', relabelled,
                'previous_status', 'verified',
                'new_status', 'legacy_unverified'
            )
        );
    END IF;
END $$;

-- Legacy placement rows could contain the literal fallback "غير محدد".
-- Preserve the row, but never treat that as a CEFR level.
DO $$
DECLARE
    sanitized INTEGER := 0;
BEGIN
    UPDATE placement_evaluations
    SET status = CASE
            WHEN assessed_level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2') THEN 'evaluated'
            WHEN status = 'rejected' THEN 'rejected'
            ELSE 'unavailable'
        END,
        assessed_level = CASE
            WHEN assessed_level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2') THEN assessed_level
            ELSE NULL
        END,
        feedback_summary = COALESCE(feedback_summary, ''),
        strengths = COALESCE(strengths, ''),
        areas_for_growth = COALESCE(areas_for_growth, ''),
        transcription = COALESCE(transcription, '')
    WHERE assessed_level IS NOT NULL
       AND assessed_level NOT IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2');
    GET DIAGNOSTICS sanitized = ROW_COUNT;

    IF sanitized > 0 THEN
        INSERT INTO audit_log (actor, action, entity_type, entity_id, payload)
        VALUES (
            'migration',
            'legacy_placement_levels_sanitized',
            'migration',
            '0002_upgrade_legacy',
            jsonb_build_object(
                'sanitized_count', sanitized,
                'note', 'Non-CEFR legacy fallback levels were cleared and marked unavailable'
            )
        );
    END IF;

    UPDATE placement_evaluations
    SET status = CASE
            WHEN assessed_level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2') THEN 'evaluated'
            WHEN status = 'rejected' THEN 'rejected'
            ELSE 'unavailable'
        END
    WHERE status IS NULL
       OR btrim(status) = ''
       OR status NOT IN ('evaluated', 'unavailable', 'rejected')
       OR (assessed_level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2') AND status <> 'evaluated');
END $$;

UPDATE knowledge_base
SET topic = COALESCE(NULLIF(topic, ''), 'general'),
    source = COALESCE(NULLIF(source, ''), 'human_verified'),
    approved_answer = COALESCE(approved_answer, '');

UPDATE pending_objections
SET objection_text = COALESCE(NULLIF(objection_text, ''), customer_query, ''),
    customer_query = COALESCE(NULLIF(customer_query, ''), objection_text, ''),
    proposed_answer = COALESCE(NULLIF(proposed_answer, ''), proposed_reply, ''),
    proposed_reply = COALESCE(NULLIF(proposed_reply, ''), proposed_answer, ''),
    frequency = GREATEST(COALESCE(frequency, 1), 1)
WHERE objection_text IS NULL
   OR objection_text = ''
   OR customer_query IS NULL
   OR customer_query = ''
   OR proposed_answer IS NULL
   OR proposed_answer = ''
   OR proposed_reply IS NULL
   OR proposed_reply = ''
   OR frequency IS NULL
   OR frequency < 1;

UPDATE broadcast_campaigns
SET message_copy = COALESCE(NULLIF(message_copy, ''), message_template, ''),
    message_template = COALESCE(NULLIF(message_template, ''), message_copy, '')
WHERE message_copy IS NULL
   OR message_copy = ''
   OR message_template IS NULL
   OR message_template = '';

UPDATE broadcast_campaigns
SET status = 'draft'
WHERE status IS NULL OR btrim(status) = '';

UPDATE hitl_actions
SET status = 'pending'
WHERE status IS NULL OR btrim(status) = '';

UPDATE hitl_actions
SET input_payload = '{}'::jsonb
WHERE input_payload IS NULL;

UPDATE hitl_actions
SET dispatch_attempts = 0
WHERE dispatch_attempts IS NULL OR dispatch_attempts < 0;

UPDATE follow_up_queue
SET status = 'pending'
WHERE status IS NULL OR btrim(status) = '';

-- ---------------------------------------------------------------------------
-- 3. Canonical constraints. Added NOT VALID so historical rows are never
--    deleted or blocked; new writes and updates are fully enforced.
-- ---------------------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'bookings_status_check' AND conrelid = 'bookings'::regclass
    ) THEN
        ALTER TABLE bookings ADD CONSTRAINT bookings_status_check
            CHECK (status IN ('pending_deposit', 'confirmed', 'cancelled')) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'bookings_payment_status_check' AND conrelid = 'bookings'::regclass
    ) THEN
        ALTER TABLE bookings ADD CONSTRAINT bookings_payment_status_check
            CHECK (payment_status IN ('pending_verification', 'verified', 'rejected')) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'receipt_transactions_status_check'
          AND conrelid = 'receipt_transactions'::regclass
    ) THEN
        ALTER TABLE receipt_transactions ADD CONSTRAINT receipt_transactions_status_check
            CHECK (status IN (
                'extracted_pending_verification',
                'provider_verified',
                'manual_verified',
                'rejected',
                'duplicate_flagged',
                'legacy_unverified'
            )) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'placement_evaluations_level_check'
          AND conrelid = 'placement_evaluations'::regclass
    ) THEN
        ALTER TABLE placement_evaluations ADD CONSTRAINT placement_evaluations_level_check
            CHECK (assessed_level IS NULL OR assessed_level IN ('A1', 'A2', 'B1', 'B2', 'C1', 'C2'))
            NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'placement_evaluations_status_check'
          AND conrelid = 'placement_evaluations'::regclass
    ) THEN
        ALTER TABLE placement_evaluations ADD CONSTRAINT placement_evaluations_status_check
            CHECK (status IN ('evaluated', 'unavailable', 'rejected')) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'hitl_actions_status_check' AND conrelid = 'hitl_actions'::regclass
    ) THEN
        ALTER TABLE hitl_actions ADD CONSTRAINT hitl_actions_status_check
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
            )) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'hitl_actions_dispatch_attempts_check'
          AND conrelid = 'hitl_actions'::regclass
    ) THEN
        ALTER TABLE hitl_actions ADD CONSTRAINT hitl_actions_dispatch_attempts_check
            CHECK (dispatch_attempts >= 0) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'broadcast_campaigns_status_check'
          AND conrelid = 'broadcast_campaigns'::regclass
    ) THEN
        ALTER TABLE broadcast_campaigns ADD CONSTRAINT broadcast_campaigns_status_check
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
            )) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'broadcast_campaigns_approval_action_id_fkey'
          AND conrelid = 'broadcast_campaigns'::regclass
    ) THEN
        ALTER TABLE broadcast_campaigns ADD CONSTRAINT broadcast_campaigns_approval_action_id_fkey
            FOREIGN KEY (approval_action_id) REFERENCES hitl_actions(id) ON DELETE SET NULL NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'contacts_consent_status_check' AND conrelid = 'contacts'::regclass
    ) THEN
        ALTER TABLE contacts ADD CONSTRAINT contacts_consent_status_check
            CHECK (consent_status IN ('unknown', 'opted_in', 'opted_out')) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'campaign_deliveries_status_check'
          AND conrelid = 'campaign_deliveries'::regclass
    ) THEN
        ALTER TABLE campaign_deliveries ADD CONSTRAINT campaign_deliveries_status_check
            CHECK (status IN ('pending', 'sent', 'failed', 'skipped_no_consent', 'skipped_test'))
            NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'campaign_deliveries_attempts_check'
          AND conrelid = 'campaign_deliveries'::regclass
    ) THEN
        ALTER TABLE campaign_deliveries ADD CONSTRAINT campaign_deliveries_attempts_check
            CHECK (attempts >= 0) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'conversations_stage_check' AND conrelid = 'conversations'::regclass
    ) THEN
        ALTER TABLE conversations ADD CONSTRAINT conversations_stage_check
            CHECK (stage IN (
                'new', 'qualifying', 'assessing', 'negotiating', 'awaiting_deposit',
                'booked', 'completed', 'escalated', 'closed'
            )) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'conversation_messages_role_check'
          AND conrelid = 'conversation_messages'::regclass
    ) THEN
        ALTER TABLE conversation_messages ADD CONSTRAINT conversation_messages_role_check
            CHECK (role IN ('user', 'assistant', 'system')) NOT VALID;
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 4. Unique business keys. Fail with an actionable error if legacy duplicates
--    exist; operators must archive/resolve duplicates rather than lose data.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    dup_count INTEGER;
BEGIN
    SELECT COUNT(*) INTO dup_count FROM (
        SELECT transaction_id
        FROM receipt_transactions
        WHERE transaction_id IS NOT NULL
        GROUP BY transaction_id
        HAVING COUNT(*) > 1
    ) duplicates;
    IF dup_count > 0 THEN
        RAISE EXCEPTION
            'Cannot add unique receipt transaction index: % duplicate transaction_id group(s) exist. Resolve duplicates manually.',
            dup_count;
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS receipt_transactions_transaction_id_uidx
    ON receipt_transactions (transaction_id);

DO $$
DECLARE
    dup_count INTEGER;
BEGIN
    SELECT COUNT(*) INTO dup_count FROM (
        SELECT booking_id
        FROM bookings
        WHERE booking_id IS NOT NULL
        GROUP BY booking_id
        HAVING COUNT(*) > 1
    ) duplicates;
    IF dup_count > 0 THEN
        RAISE EXCEPTION
            'Cannot add unique booking id index: % duplicate booking_id group(s) exist. Resolve duplicates manually.',
            dup_count;
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS bookings_booking_id_uidx
    ON bookings (booking_id);

CREATE UNIQUE INDEX IF NOT EXISTS hitl_actions_idempotency_key_uidx
    ON hitl_actions (idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- ---------------------------------------------------------------------------
-- 5. Ensure legacy-sync triggers exist (0001 normally creates them; this makes
--    0002 self-sufficient if run alone during emergency repair).
-- ---------------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_pending_objections_sync ON pending_objections;
CREATE TRIGGER trg_pending_objections_sync
    BEFORE INSERT OR UPDATE ON pending_objections
    FOR EACH ROW EXECUTE FUNCTION convai_sync_pending_objection();

DROP TRIGGER IF EXISTS trg_broadcast_campaigns_sync_copy ON broadcast_campaigns;
CREATE TRIGGER trg_broadcast_campaigns_sync_copy
    BEFORE INSERT OR UPDATE ON broadcast_campaigns
    FOR EACH ROW EXECUTE FUNCTION convai_sync_campaign_copy();
