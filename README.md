# Dellivery NDR Rescue 🚚💬

An AI-powered WhatsApp-style customer chat agent and Operations Console that rescues failed Cash-on-Delivery (COD) shipments before they turn into expensive returns (RTOs).

---

## What This Project Does (In Simple Words)

When a delivery rider cannot deliver a Cash-on-Delivery package, Dellivery's system creates an **NDR (Non-Delivery Report)**. Instead of a 40-person team manually calling customers from a spreadsheet, this system:
1. **Reads failed deliveries** from Dellivery's TMS (with rate limiting & automatic retries).
2. **Messages the customer** in a WhatsApp-style chat in **English, Hindi, Hinglish, or Tamil**.
3. **Resolves the issue** (books a new delivery slot excluding Sundays, updates an address after checking pincode serviceability, switches COD to prepaid, or confirms RTO politely).
4. **Writes the outcome back to the TMS** using `Idempotency-Key` headers so riders are never double-booked.
5. **Gives the Ops team a live console** with filters, per-shipment timelines, KPIs, ₹ cost tracking, and 1-click **Human Takeover**.

---

## Feature Status

- [x] **M1 Discovery Note:** [docs/discovery.md](docs/discovery.md)
- [x] **M2 Reliable TMS Client:** Rate limiter (≤ 28 req/min), `5xx` exponential backoff, pagination, pincode check, `Idempotency-Key` writes (`backend/app/tms_client.py`)
- [x] **M3 Multilingual AI Agent:** English, Hindi, Hinglish, Tamil; reattempt (today..+3 days, no Sundays), address + pincode check, prepaid switch, 1-reminder rule, polite RTO/abuse closure (`backend/app/agent.py`)
- [x] **M4 Write-Back & Timeline:** SQLite persistence + full per-shipment event timeline (`backend/app/db.py`)
- [x] **M5 Ops Console & WhatsApp Simulator:** Live shipment list, filters, chat UI, human takeover, KPIs (`frontend/app/page.tsx`)
- [x] **M6 Safety Guardrails:** PII masking in LLM prompts, no discount/refund promises, `STOP` opt-out (`backend/app/safety.py`)
- [x] **Eval Hooks:** `POST /api/eval/conversations` and `POST /api/eval/conversations/{id}/messages` (`backend/app/main.py`)
- [x] **G1 Eval Harness & Cost:** 10/10 (100%) on sample suite at **₹0.15 per rescued shipment** (`backend/eval_harness.py`)

---

## Tech Stack

- **Backend:** Python 3.14, FastAPI, `uv`, SQLite, `httpx`, `groq` (`openai/gpt-oss-120b`)
- **Frontend:** Next.js 16, React, TypeScript, Tailwind CSS
- **Architecture:** See [ARCHITECTURE.md](ARCHITECTURE.md)

---

## Setup & Local Run

### 1. Environment Variables
Copy `.env.example` to `.env` in the root folder and fill in:
```env
GROQ_API_KEY=your_groq_api_key
TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net
TMS_API_KEY=your_tms_sandbox_key
ENABLE_EVAL_HOOKS=true
```
(In `frontend/`, copy `frontend/.env.example` to `frontend/.env.local` if pointing to a deployed backend URL.)

### 2. Backend (`uv`)
```bash
cd backend
uv sync
uv run pytest -v
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 3. Frontend (`Next.js`)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`, click **Sync NDRs from TMS**, select any shipment, and click **Start AI Chat**.

### 4. Run Eval Harness
```bash
cd backend
uv run python eval_harness.py --limit 10
```

---

## Test Logins / Demo Access
- No login wall on the pilot Ops Console (opens directly in an incognito window).
- Automated eval endpoints are enabled via `ENABLE_EVAL_HOOKS=true`.

---

## AI Usage Log
- **Assistant:** Antigravity (Gemini) used for step-by-step architecture design, FastAPI/Next.js implementation, unit tests, and eval harness tuning.
- **Runtime LLM:** Groq API (`openai/gpt-oss-120b`) for multilingual customer intent & JSON outcome extraction with local PII masking.
