# Dellivery NDR Rescue 🚚💬

An AI-powered WhatsApp-style customer chat agent and Operations Console that rescues failed Cash-on-Delivery (COD) shipments before they turn into expensive returns (RTOs).

---

## What This Project Does (In Simple Words)

When a delivery rider cannot deliver a Cash-on-Delivery package (maybe the customer didn't pick up the phone, the address was wrong, or they didn't have cash), the system creates an **NDR (Non-Delivery Report)**.

Instead of a human calling customers one by one from a spreadsheet, this system:
1. **Reads failed deliveries** from Dellivery's Transport Management System (TMS).
2. **Messages the customer** in a WhatsApp-style chat in their preferred language (**English, Hindi, Hinglish, or Tamil**).
3. **Fixes the issue** through a short chat:
   - Books a new delivery slot (morning, afternoon, or evening — no Sundays).
   - Collects a corrected address (house number, landmark, and verified pincode).
   - Switches Cash-on-Delivery to online prepaid payment.
   - Respects `STOP` opt-outs and ends politely if the customer refuses or is abusive.
4. **Updates the TMS safely** (using idempotency keys so a rider is never double-booked).
5. **Shows everything in an Ops Console** where Dellivery's human team can monitor chats, see live metrics, and take over any conversation.

---

## Tech Stack

- **Backend:** Python + FastAPI (managed with `uv`)
- **AI / LLM:** Groq API (fast inference with PII masking so phone numbers & addresses are never sent to external AI logs)
- **Database:** SQLite (lightweight local persistence for conversations, timelines, and opt-outs)
- **Frontend:** Next.js (WhatsApp-style customer simulator + Ops Console dashboard)

---

## Folder Structure

```text
.
├── backend/              # FastAPI server, TMS client, AI agent, SQLite store, evals
│   └── pyproject.toml    # Python dependencies managed by uv
├── frontend/             # Next.js web app (Ops Console & Customer Chat UI)
├── docs/                 # Discovery note (docs/discovery.md) & architecture docs
├── .env.example          # Environment variable template
├── plan.md               # Step-by-step build checkpoints
└── README.md             # You are here
```

---

## Setup Instructions

> Detailed setup, test logins, feature status, and AI usage log will be finalized as each checkpoint in `plan.md` is completed.

### 1. Environment Variables
Copy `.env.example` to `.env` and fill in your keys:
- `GROQ_API_KEY` — Your Groq API key
- `TMS_API_KEY` — Created from `POST https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants`

### 2. Backend (`uv`)
```bash
cd backend
uv sync
```

### 3. Frontend (`Next.js`)
```bash
cd frontend
npm install
npm run dev
```
