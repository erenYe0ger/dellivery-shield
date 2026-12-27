# Architecture: Dellivery NDR Rescue

## System Diagram

```text
+-------------------+       poll (30 rpm, 5xx retry)       +-----------------------+
|  Dellivery TMS    | <------------------------------------> |  FastAPI Backend      |
|  (Sandbox API)    |   idempotent POSTs (Idempotency-Key)   |  (backend/app/main.py)|
+-------------------+                                        +-----------+-----------+
                                                                         |
          +--------------------------------------------------------------+
          |                              |                               |
          v                              v                               v
+-------------------+        +-----------------------+       +-----------------------+
|  NDRAgent + Groq  |        |  SQLite Database      |       |  Next.js Ops Console  |
|  (agent.py)       |        |  (ndr_rescue.db)      |       |  & WhatsApp Chat UI   |
|  + safety.py      |        |  - shipments          |       |  (frontend/app/)      |
+-------------------+        |  - conversations      |       +-----------------------+
                             |  - messages           |
                             |  - timeline_events    |
                             |  - opt_outs           |
                             +-----------------------+
```

---

## Data Model (`backend/app/db.py`)

1. **`shipments`**: Stores each NDR event (`awb` primary key, `brand`, `reason_code`, `cod_amount`, `customer_name`, `customer_phone`, `address_json`, `status`, `outcome_action`, `outcome_json`).
2. **`conversations`**: Tracks chat sessions (`id`, `awb`, `tms_api_key`, `language`, `status`, `human_takeover`, `reminder_sent`, `prompt_tokens`, `completion_tokens`, `cost_inr`, `resolved_at`).
3. **`messages`**: Chronological chat bubbles (`conversation_id`, `sender`: `agent` | `customer` | `human_ops`, `text`).
4. **`timeline_events`**: Per-shipment audit log (`awb`, `event_type`, `detail`, `metadata_json`, `created_at`).
5. **`opt_outs`**: Persistent `STOP` registry keyed by both `awb:<awb>` and `phone:<phone>`.

---

## Key Engineering Trade-offs

- **Polling vs. Webhooks:** We poll `GET /v1/ndr` (50/page) because the TMS kickoff noted webhooks drop events. Polling is wrapped in a sliding-window rate limiter (`<= 28 req/min`) and exponential backoff on `5xx`.
- **Idempotency Keys:** Every write (`reattempt`, `address`, `payment-mode`, `rto`, `opt-out`) sends a deterministic `Idempotency-Key` header so network retries never double-book a courier.
- **SQLite vs. Postgres:** SQLite provides zero-config persistence for a 5-day pilot; the `Database` class in `backend/app/db.py` isolates all SQL so swapping to Postgres later requires no changes to `agent.py` or `main.py`.
- **PII Masking:** Phone numbers, emails, and street addresses are masked locally in `backend/app/safety.py` before prompts are sent to Groq (`openai/gpt-oss-120b`).
- **Single-Reminder Rule:** `send_reminder()` allows at most 1 reminder; a second trigger escalates to `human_takeover=True` so customers are never spammed.
