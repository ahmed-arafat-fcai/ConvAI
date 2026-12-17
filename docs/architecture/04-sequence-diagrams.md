# 04 — Sequence Diagrams

> All participants and calls are taken from source. External calls are labelled with the adapter that performs them. `alt` blocks describe actual branching in code; dashed arrows denote optional or unwired interactions.

Index:

| ID | Scenario | Wired? |
| --- | --- | --- |
| SQ-01 | Text message via long polling (happy path) | ✅ |
| SQ-02 | Text message with invalid model JSON | ✅ |
| SQ-03 | Voice-note assessment | ✅ |
| SQ-04 | Receipt photo verification | ✅ |
| SQ-05 | Webhook text message | 🟡 process not deployed |
| SQ-06 | HITL escalation as designed | 🟡 never invoked |
| SQ-07 | Operator approval via Streamlit | ✅ |
| SQ-08 | Operator approval via admin bot (edit flow) | ✅ |
| SQ-09 | Campaign save → launch → broadcast | ✅ (approval not enforced) |
| SQ-10 | Automated campaign scheduler tick | 🟡 undeployed |
| SQ-11 | Executive metrics + AI insight + email | 🟡 manual |
| SQ-12 | Checkpoint inspection utility | ✅ manual |

---

## SQ-01 — Text message via long polling (happy path)

```mermaid
sequenceDiagram
    autonumber
    actor U as Prospect
    participant TG as Telegram Bot API
    participant PTB as run_polling.py<br/>(MessageHandler)
    participant POOL as AsyncConnectionPool
    participant CKPT as AsyncPostgresSaver
    participant G as graph.py<br/>workflow
    participant R as retriever.py
    participant L as ChatGoogleGenerativeAI
    participant B as booking_manager.py
    participant DB as PostgreSQL

    U->>TG: text message
    TG-->>PTB: Update (getUpdates long poll)
    PTB->>PTB: await USER_LOCKS[chat_id]
    PTB->>POOL: AsyncConnectionPool(conninfo)
    PTB->>CKPT: AsyncPostgresSaver(pool)
    PTB->>G: workflow.compile(checkpointer)
    PTB->>G: ainvoke({telegram_id, messages:[HumanMessage]}, thread_id=chat_id)
    G->>CKPT: load previous state
    CKPT->>DB: SELECT checkpoint
    DB-->>CKPT: state snapshot
    CKPT-->>G: messages, lead, stage, flags

    G->>G: gatekeeper_interceptor<br/>latest_user_query only
    G->>R: get_relevant_knowledge(last_user_text)
    R->>R: read knowledge_base/sop.md, score sections
    R-->>G: ≤3 sections or full document

    G->>L: ainvoke(system prompt + last 6 messages)
    L-->>G: text containing JSON
    G->>G: strip fences, json.loads
    G->>G: merge lead_updates, choose stage

    alt stage == awaiting_deposit AND not booking_confirmed
        G->>B: create_booking(thread_id, lead)
        B->>B: generate MK-#### code
        B->>DB: INSERT INTO bookings
        DB-->>B: OK
        B-->>G: booking_id
        G->>G: append code + 25% deposit instruction
    end

    G->>CKPT: persist new state
    CKPT->>DB: INSERT/UPDATE checkpoint
    G-->>PTB: final_reply + state delta
    PTB->>TG: reply_text(final_reply)
    TG-->>U: message
    PTB->>PTB: release USER_LOCKS[chat_id]
```

**Explanation.** The graph is compiled per update, but state is loaded from the shared checkpointer by `thread_id`. The only database write outside checkpointing is the booking insert. No HITL, analytics, or notification call occurs.

---

## SQ-02 — Text message with invalid model JSON

```mermaid
sequenceDiagram
    autonumber
    actor U as Prospect
    participant PTB as run_polling.py
    participant G as compose_reply
    participant L as Gemini
    participant CKPT as Checkpoint store
    participant TG as Telegram

    U->>PTB: text
    PTB->>G: ainvoke(state)
    G->>L: ainvoke(prompt)
    L-->>G: non-JSON text or truncated JSON
    G->>G: json.loads raises
    G->>G: data = {lead_updates:{}, stage: current_stage, reply: raw_content}
    G->>CKPT: persist stage unchanged, reply=raw text
    G-->>PTB: final_reply
    PTB->>TG: send raw model output
    TG-->>U: message
```

**Explanation.** The fallback preserves conversational continuity but leaks raw model output (which may contain markdown, reasoning, or refused content). It also suppresses the booking transition because `stage` is unchanged.

---

## SQ-03 — Voice-note assessment

```mermaid
sequenceDiagram
    autonumber
    actor U as Prospect
    participant TG as Telegram
    participant PTB as run_polling.py
    participant VA as placement_agent.py
    participant GS as google-genai SDK
    participant DB as PostgreSQL

    U->>TG: voice / audio
    TG-->>PTB: Update
    PTB->>TG: reply_text("جاري الاستماع...")
    PTB->>TG: get_file(file_id)
    TG-->>PTB: file
    PTB->>TG: download_as_bytearray()
    TG-->>PTB: audio bytes

    PTB->>VA: evaluate_voice_test(bytes, "الإنجليزية")
    VA->>GS: models.generate_content<br/>(audio/ogg, JSON mode)<br/>synchronous call on event loop
    GS-->>VA: response.text (JSON)
    VA->>VA: json.loads
    alt SDK/parse error
        VA-->>PTB: fallback assessment<br/>(level "غير محدد")
    else success
        VA-->>PTB: assessment dict
    end

    PTB->>VA: save_evaluation_result(thread, "الإنجليزية", result, "VOICE-TEST")
    VA->>DB: INSERT placement_evaluations
    DB-->>VA: OK or error (error printed only)
    PTB->>TG: reply_text(result.reply_to_user)
    TG-->>U: feedback message
```

**Explanation.** There is no checkpoint read or write, no booking linkage, and no merge into the sales conversation. The synchronous SDK call blocks the event loop for the duration of the Gemini request (other chats can still progress only because `concurrent_updates(True)` schedules them on the same loop — their progress pauses while this call runs).

---

## SQ-04 — Receipt photo verification

```mermaid
sequenceDiagram
    autonumber
    actor U as Prospect
    participant TG as Telegram
    participant PTB as run_polling.py
    participant CKPT as AsyncPostgresSaver
    participant RV as receipt_verifier.py
    participant GS as google-genai SDK
    participant DB as PostgreSQL

    U->>TG: photo
    TG-->>PTB: Update
    PTB->>TG: reply_text("جاري التحقق...")
    PTB->>TG: get_file(largest photo)
    TG-->>PTB: bytes
    PTB->>CKPT: aget_state(thread_id)
    CKPT->>DB: SELECT checkpoint
    DB-->>CKPT: state
    CKPT-->>PTB: last_booking_id (or "N/A")

    PTB->>RV: verify_payment_receipt(bytes, chat_id, booking_id)
    RV->>GS: asyncio.to_thread(generate_content)<br/>vision JSON extraction
    GS-->>RV: JSON fields
    RV->>RV: json.loads

    alt API or parse failure
        RV-->>PTB: {status: error}
    else invalid receipt / missing transaction_id
        RV-->>PTB: {status: rejected}
    else no POSTGRES_DB_URL
        RV-->>PTB: {status: error}
    else transaction_id exists
        RV->>DB: SELECT receipt_transactions WHERE transaction_id
        DB-->>RV: existing row
        RV-->>PTB: {status: fraud_detected}
    else new transaction
        RV->>DB: SELECT (duplicate check)
        DB-->>RV: none
        RV->>DB: INSERT receipt_transactions<br/>status='verified'
        DB-->>RV: OK
        RV-->>PTB: {status: verified, data}
    end

    alt verified
        PTB->>CKPT: aupdate_state(deposit_confirmed=True, stage="completed")
        CKPT->>DB: write checkpoint
        PTB->>TG: success message + tx id + amount + booking code
    else otherwise
        PTB->>TG: verification message / error
    end
    TG-->>U: response
```

**Explanation.** The `SELECT` and `INSERT` are separate statements on an autocommit connection. Without a database `UNIQUE(transaction_id)` constraint, two concurrent photos with the same ID can both pass the check. The booking code shown to the customer comes from checkpoint state, not from the receipt row.

---

## SQ-05 — Webhook text message

```mermaid
sequenceDiagram
    autonumber
    actor TG as Telegram
    participant API as FastAPI<br/>webhook/main.py
    participant CACHE as In-memory<br/>_seen / sessions / _chat_locks
    participant G as graph.py workflow<br/>(no checkpointer)
    participant TGC as integrations.telegram_client
    participant TAPI as Telegram Bot API

    TG->>API: POST /telegram/webhook<br/>X-Telegram-Bot-Api-Secret-Token
    API->>API: check config.TELEGRAM_WEBHOOK_SECRET
    alt secret mismatch
        API-->>TG: 403 Bad secret token
    end

    API->>CACHE: _already_seen(update_id)
    alt duplicate
        API-->>TG: 200 {status: duplicate_skipped}
    else new
        CACHE->>CACHE: record update_id (TTL 3600)
    end

    alt text is /start or /new
        API->>CACHE: sessions[chat_id] = fresh state
        API->>TGC: send_message(chat_id, welcome)
        TGC->>TAPI: POST /bot<token>/sendMessage
        TAPI-->>TGC: 200
        API-->>TG: 200 {status: session_reset}
    else normal text
        loop while chat_id in _chat_locks
            API->>API: await asyncio.sleep(0.3)
        end
        API->>CACHE: add chat_id to _chat_locks
        API->>CACHE: load sessions[chat_id]
        API->>CACHE: append HumanMessage
        API->>G: workflow.ainvoke(state)
        G-->>API: result_state
        API->>CACHE: append AIMessage, copy stage only
        API->>TGC: send_message(chat_id, final_reply)
        TGC->>TAPI: POST sendMessage
        TAPI-->>TGC: HTTP status
        API->>CACHE: discard chat_id lock
        API-->>TG: 200 {status: processed}
    end
```

**Explanation.** No database, no checkpoint, no `lead`/booking propagation. In-memory dedupe, sessions, and locks are per worker process. The update ID is recorded before the graph call, so an exception after dedupe loses the message on retry. The response to Telegram is `200 OK` after processing (not immediately), which risks Telegram retry timeouts on slow Gemini calls.

---

## SQ-06 — HITL escalation as designed (not invoked)

```mermaid
sequenceDiagram
    autonumber
    actor U as Prospect
    participant ING as Customer ingress<br/>(graph / webhook)
    participant GK as hitl.gatekeeper
    participant KB as knowledge_base table
    participant DB as PostgreSQL
    participant N as hitl.notifier
    participant ADM as Admin Telegram bot
    actor O as Operator

    U->>ING: unknown question
    Note over ING: As implemented, ING never calls this path.<br/>gatekeeper_interceptor only records the query.
    ING-->>GK: process_customer_query(thread_id, name, message, suggestion)
    GK->>DB: SELECT approved_answer<br/>WHERE question LIKE ...
    DB-->>GK: answer or none

    alt approved answer found
        GK-->>ING: {status: auto_answered, reply}
    else no answer
        GK->>DB: INSERT hitl_actions<br/>(new_question, pending, payload.question)
        DB-->>GK: action_id
        GK->>N: send_action_request(action_id, details)
        N->>ADM: sendMessage with inline keyboard<br/>approve / edit / reject
        ADM-->>O: notification card
        GK-->>ING: {status: pending_approval, holding reply}
    end
    ING->>U: holding reply (if wired)
```

**Explanation.** This is the intended escalation contract. The sequence stops at the holding reply; the customer never receives the approved answer unless an operator acts through SQ-07 or SQ-08 and a dispatch component runs.

---

## SQ-07 — Operator approval via Streamlit

```mermaid
sequenceDiagram
    autonumber
    actor O as Operator
    participant UI as app.py (Streamlit)
    participant DB as PostgreSQL
    participant D as hitl.dispatcher
    participant TGC as Customer Telegram bot
    participant CL as hitl.cli_manager

    O->>UI: open HITL tab
    UI->>DB: SELECT hitl_actions WHERE status IN ('pending','editing')<br/>(cache 15 s)
    DB-->>UI: rows
    O->>UI: edit response, click "اعتماد وإرسال"
    UI->>DB: UPDATE status='approved',<br/>final_response=COALESCE(text, proposed), resolved_at=NOW()
    DB-->>UI: input_payload, proposed_response, final_response
    UI->>D: dispatch_approved_response(action_id, response)
    D->>DB: SELECT thread_id, customer_name, action_type
    DB-->>D: row
    alt thread_id missing or starts with test_
        D-->>UI: True (skipped)
    else
        D->>TGC: Bot.send_message(chat_id, response)
        alt success
            TGC-->>D: OK
            D-->>UI: True
        else failure
            TGC-->>D: exception
            D-->>UI: False
        end
    end
    alt dispatch True
        UI->>CL: save_to_knowledge_base(question, response)
        CL->>DB: INSERT knowledge_base
        CL->>CL: append academy_sop.txt
        UI-->>O: success
    else dispatch False
        UI-->>O: "saved but could not send"<br/>(status already approved)
    end
```

**Explanation.** Approval is committed before delivery, so delivery failure cannot be retried from the queue. Knowledge capture happens only after successful delivery. `save_to_knowledge_base` is imported from `hitl.cli_manager`, coupling the web UI to the terminal module.

---

## SQ-08 — Operator approval via admin bot (edit flow)

```mermaid
sequenceDiagram
    autonumber
    actor O as Operator
    participant ADM as Admin bot API
    participant C as hitl.controller
    participant DB as PostgreSQL
    participant KB as knowledge_base
    participant FS as academy_sop.txt
    participant CUST as Customer chat

    O->>ADM: click "✏️ تعديل الرد" (edit_<id>)
    ADM-->>C: CallbackQuery
    C->>ADM: answer callback
    C->>DB: UPDATE hitl_actions SET status='editing' WHERE id
    C->>ADM: prompt "type the replacement response"
    O->>ADM: free-text replacement
    ADM-->>C: Update (TypeHandler catches all)
    C->>DB: SELECT latest hitl_actions WHERE status='editing'
    DB-->>C: act_id, payload, thread_id
    C->>DB: UPDATE status='modified',<br/>final_response=text, resolved_at=now<br/>RETURNING payload, final_response, type, thread_id
    DB-->>C: row
    alt action_type = new_question
        C->>DB: INSERT knowledge_base (human_verified)
        C->>FS: append approved Q&A
    end
    C->>ADM: sendMessage(thread_id, final_response)<br/>(admin bot token)
    ADM-->>CUST: message
    C->>ADM: confirmation to operator
```

**Explanation.** The global `editing` state is the critical flaw: any text message can resolve the latest editing row. The customer reply uses the admin bot token, not the customer bot token used by `dispatcher.py`.

For the `approve_<id>` path, the sequence is the same minus the prompt: `UPDATE → optional KB write → send → edit notification`. The `reject_<id>` path only updates status to `rejected` and edits the operator message.

---

## SQ-09 — Campaign save and broadcast

```mermaid
sequenceDiagram
    autonumber
    actor O as Operator
    participant UI as app.py
    participant CA as campaign_agent
    participant GS as google-genai
    participant CM as campaign_manager
    participant DB as PostgreSQL
    participant BS as broadcast_sender
    participant TG as Telegram Bot API
    actor L as Recipients

    O->>UI: campaign idea + audience hint
    UI->>CA: generate_campaign_proposal(idea, audience)
    CA->>CA: load academy_sop.txt
    CA->>GS: generate_content (JSON, temp 0.7)
    GS-->>CA: proposal JSON
    CA-->>UI: {campaign_name, message_copy, target_segment, call_to_action}

    O->>UI: click "حفظ الحملة"
    UI->>CM: save_campaign(data)
    CM->>DB: INSERT broadcast_campaigns<br/>status='pending_approval'
    DB-->>CM: campaign_id
    CM->>DB: INSERT hitl_actions<br/>(broadcast_campaign, thread_id='campaign_broadcast', pending)
    DB-->>CM: action_id
    CM-->>UI: {campaign_id, action_id, status}

    O->>UI: click "إطلاق الحملة المعتمدة"
    UI->>BS: send_campaign_broadcast(campaign_id)
    BS->>DB: SELECT campaign (no status check)
    DB-->>BS: name, segment, template, status
    BS->>CM: get_target_leads(segment)
    CM->>DB: SELECT DISTINCT thread_id, customer_name FROM hitl_actions
    DB-->>CM: leads
    CM-->>BS: leads
    BS->>DB: UPDATE status='running'
    loop each lead
        BS->>BS: replace {name}
        alt thread_id starts with test_
            BS->>BS: count as sent, skip
        else
            BS->>TG: sendMessage(chat_id, text)
            alt success
                TG-->>BS: OK
                BS->>BS: sent_count++
                BS->>BS: sleep(0.1)
            else TelegramError
                TG-->>BS: error
                BS->>BS: failed_count++
            end
        end
    end
    BS->>DB: UPDATE status='completed', sent_count
    BS-->>UI: {success, sent, failed}
    TG-->>L: broadcast messages
```

**Explanation.** The approval ticket is created but never consulted. `send_campaign_broadcast` accepts `pending_approval` campaigns. The segment is accepted but ignored. There is no per-recipient persistence, so delivery cannot be audited or resumed.

---

## SQ-10 — Automated campaign scheduler tick (undeployed path)

```mermaid
sequenceDiagram
    autonumber
    participant SCH as followup.scheduler
    participant DB as PostgreSQL
    participant BS as broadcast_sender
    participant TG as Telegram

    loop every 30 s (standalone) or 60 s (loop helper)
        SCH->>DB: SELECT id, campaign_name<br/>WHERE (status='scheduled' AND scheduled_at<=now)<br/>OR status='ready'
        DB-->>SCH: due campaigns
        loop each campaign
            SCH->>BS: send_campaign_broadcast(id)
            BS->>DB: SELECT campaign + leads
            BS->>TG: send messages
            BS->>DB: UPDATE status='completed', sent_count
            alt exception
                SCH->>SCH: log; campaign may remain 'running'
            end
        end
    end
```

**Explanation.** Default campaign creation yields `pending_approval`, which this query never selects. The polling worker's registration of this job is commented out and the module is absent from Compose/Procfile, so the path runs only when started manually.

---

## SQ-11 — Executive metrics, insight, and email

```mermaid
sequenceDiagram
    autonumber
    actor OP as Operator / test runner
    participant ER as analytics.email_reporter
    participant ME as analytics.metrics_engine
    participant DB as PostgreSQL
    participant AA as analytics.analytics_agent
    participant GS as google-genai
    participant QC as QuickChart
    participant SMTP as SMTP server

    OP->>ER: send_daily_executive_email()
    ER->>ME: fetch_executive_metrics()
    ME->>DB: revenue windows (receipt_transactions)
    ME->>DB: booking counts (bookings)
    ME->>DB: language distribution (bookings)
    ME->>DB: CEFR distribution (placement_evaluations)
    ME->>DB: top objections (pending_objections)
    ME->>DB: voice weaknesses (placement_evaluations)
    DB-->>ME: rows
    ME-->>ER: metrics dict

    ER->>AA: generate_executive_insights(metrics)
    AA->>GS: generate_content (JSON, temp 0.35)
    alt success
        GS-->>AA: insights JSON
    else failure (retry 3×, 2 s apart)
        AA-->>ER: canned fallback insights
    end
    AA-->>ER: insights

    ER->>ER: build_html_template(metrics, insights)
    ER->>QC: embed chart URLs (2 URLs)
    Note over ER,QC: URLs only; image fetch happens in the recipient's mail client.
    alt SMTP credentials complete
        ER->>SMTP: STARTTLS, login, sendmail
        SMTP-->>ER: OK / exception
    else incomplete
        ER->>ER: write executive_report_preview.html
    end
```

**Explanation.** The report has no scheduler. All metric windows are computed in Python (`datetime.utcnow`) and passed as SQL parameters. The HTML interpolates model output without escaping.

---

## SQ-12 — Checkpoint inspection (`read_lead.py`)

```mermaid
sequenceDiagram
    autonumber
    actor OP as Operator
    participant RL as read_lead.py
    participant POOL as AsyncConnectionPool
    participant CK as AsyncPostgresSaver
    participant G as compiled workflow
    participant DB as PostgreSQL

    OP->>RL: python read_lead.py
    RL->>POOL: AsyncConnectionPool(POSTGRES_DB_URL)
    RL->>CK: AsyncPostgresSaver(pool)
    RL->>G: workflow.compile(checkpointer)
    RL->>G: aget_state(thread_id=LEAD_THREAD_ID)
    G->>CK: read checkpoint
    CK->>DB: SELECT checkpoint
    DB-->>CK: state
    CK-->>G: values
    G-->>RL: state.values
    RL-->>OP: lead, stage, message count
```

**Explanation.** The chat ID is read from the `LEAD_THREAD_ID` environment variable (no longer hard-coded). This utility is for diagnostics only and exits without querying if `LEAD_THREAD_ID` is unset.
