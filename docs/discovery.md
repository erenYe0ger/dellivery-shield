# Discovery Note: Dellivery NDR Rescue Pilot

**Author:** Forward Deployed Engineer (5-Day Pilot)  
**Client:** Dellivery (Last-Mile Operations)  
**Date:** December 2026

---

## 1. Users & Stakeholders

| Role | Who They Are | What They Need |
| :--- | :--- | :--- |
| **End Customer** | Shoppers ordering COD from 2,000+ D2C brands across India | A quick, polite, zero-friction chat in their own language (English, Hindi, Hinglish, or Tamil) to fix delivery issues without phone tag. |
| **NDR Desk Agent** | 40-person ops team in Gurugram (led by Fatima) | A live dashboard showing all AI chats, automatic escalation when a customer doesn't reply or needs human help, and a 1-click **Human Takeover** button. |
| **Operations Head** | Ritu Malhotra, Head of Last-Mile Operations | Measurable reduction in Return-to-Origin (RTO) rates, fast time-to-resolve, and transparent AI cost per rescued shipment (< ₹10). |
| **TMS / Engineering** | Karan & TMS engineering team | Safe API usage that respects the 30 req/min limit, handles `500` errors gracefully, and never double-books a courier run. |

---

## 2. Today's Process & Pain Points

- **18% First-Attempt Failure:** Roughly 18% of Cash-on-Delivery (COD) shipments fail on the first attempt due to unreachable customers, wrong/incomplete addresses, cash not ready, or order refusals.
- **Manual Spreadsheet Calling:** The 40-person Gurugram NDR desk calls customers manually from a spreadsheet.
- **Low Reach & High RTO Cost:** Only **~35%** of customers are reached, often *after* the courier has already marked the shipment for return. Every RTO costs the brand **₹150–₹200** in two-way freight, causing brand churn (current pilot brand RTO rate is **31%**).

---

## 3. Success Metrics (4-Week Pilot Targets)

| Metric | Current Baseline | Pilot Target |
| :--- | :--- | :--- |
| **Pilot Brand RTO Rate** | 31% | **< 24%** |
| **Customer Reach Time** | Hours / Next day | **Within 30 minutes** of NDR event |
| **Re-attempt Delivery Success** | ~35% reached | **> 70%** |
| **Median Time to Resolve** | Manual / > 4 hours | **< 2 hours** |
| **Cost per Rescued Shipment** | Manual ops overhead | **< ₹10** (LLM + infra cost) |

---

## 4. Pilot Scope & Non-Scope

### In Scope (5-Day Build)
- **TMS Integration:** Polling the paginated NDR feed (50/page), rate-limited to ≤ 30 req/min, with exponential backoff on `500`s, pincode serviceability checks, and `Idempotency-Key` headers on all write-backs.
- **Multilingual AI Chat Agent:** WhatsApp-style web chat supporting English, Hindi, Hinglish (Roman script), and Tamil. Handles rescheduling (today to +3 days, no Sundays; morning/afternoon/evening slots), address updates (house no. + landmark + pincode check), COD-to-prepaid switches, 1-reminder follow-up, and polite closure on refusal/abuse.
- **Ops Console:** Live shipment list with filters, per-shipment event timeline, human takeover toggle, and real-time rescue/cost metrics.
- **Safety & Compliance:** PII masking (phone numbers and addresses stripped before LLM calls/logs), strict no-discount/no-refund guardrails, and immediate `STOP` opt-out enforcement.
- **Automated Eval Hooks & Harness:** Required `/api/eval/*` endpoints plus evaluation against the 300 sample conversations.

### Out of Scope (Non-Scope)
- **Outbound Voice Calls:** Deferred to post-pilot (optional bonus only).
- **Live WhatsApp Business / Twilio Production Billing:** Pilot uses a WhatsApp-style web chat UI and eval hooks rather than paid BSP onboarding.
- **Custom Payment Gateway Integration:** COD-to-prepaid triggers the TMS payment-link flow rather than building a new checkout.
- **Per-Brand Billing / ERP Changes:** Pilot tracks ₹ cost per rescued shipment in the Ops Console without modifying finance ERPs.

---

## 5. Key Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **Double-booking a courier re-attempt** | Courier penalties & ops chaos when a write response is lost and retried | Send a deterministic `Idempotency-Key` header on every TMS write-back request. |
| **TMS instability & rate limits** | Missed NDRs or `429`/`500` failures | Poll (don't rely on webhooks), enforce a token-bucket rate limiter (≤ 30 req/min), and retry `500`s with backoff. |
| **PII leakage to third-party AI** | Legal/compliance violation | Mask phone numbers, names, and street addresses locally before sending text to the LLM; store raw PII only in local DB/TMS. |
| **Unauthorized promises by AI** | Brands billing Dellivery for promised discounts/refunds | Enforce strict system prompt rules + output guardrails blocking discount/refund promises. |
| **Spamming or ignoring `STOP`** | Legal penalty & customer complaints | Limit non-responders to **1 reminder** before human handoff; immediately call TMS opt-out on `STOP`. |
