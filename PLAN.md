# Build Plan: Dellivery NDR Rescue

A step-by-step checklist to build, test, and deploy the project cleanly.

- [x] **Checkpoint 1: Discovery & TMS Sandbox Exploration**
  - Write `docs/discovery.md` (users, current process, success metrics, scope, risks).
  - Inspect the TMS Sandbox API docs and create a sandbox tenant key.

- [x] **Checkpoint 2: Reliable TMS Client**
  - Build a Python client for the TMS API with rate limiting (30 req/min), retries with exponential backoff for `500` errors, pagination, pincode serviceability check, and `Idempotency-Key` headers on writes.

- [ ] **Checkpoint 3: Database & Shipment Timeline**
  - Set up SQLite tables for shipments, conversations, messages, opt-outs, and a per-shipment event timeline.

- [ ] **Checkpoint 4: Multilingual AI Agent & Safety Guardrails**
  - Build the Groq-powered conversation agent (English, Hindi, Hinglish, Tamil) with PII masking, no discount/refund promises, `STOP` opt-out, 1-reminder rule, and structured outcome write-back to TMS.

- [ ] **Checkpoint 5: FastAPI Server & Automated Eval Hooks**
  - Expose REST APIs for the frontend and the exact required eval endpoints (`POST /api/eval/conversations` and `POST /api/eval/conversations/{id}/messages`).

- [ ] **Checkpoint 6: Eval Harness & Cost Tracking**
  - Run an evaluation script against `sample_conversations.jsonl` to measure outcome accuracy and ₹ cost per rescued shipment.

- [ ] **Checkpoint 7: Next.js Frontend (WhatsApp Chat + Ops Console)**
  - Build the live shipment list with filters, WhatsApp-style chat view, human takeover toggle, event timeline, and metrics dashboard.

- [ ] **Checkpoint 8: Final Docs, End-to-End Testing & Live Deployment**
  - Complete `ARCHITECTURE.md` and `README.md`, test in incognito, push to public GitHub repo, and deploy live links.
