"""
Multilingual AI conversation agent for Dellivery NDR Rescue.

Handles:
1. Opening messages tailored to the NDR failure reason and customer language
   (English, Hindi, Hinglish, Tamil).
2. Multi-turn Groq LLM reasoning with PII-masked prompts and structured JSON output.
3. Pincode serviceability verification before address updates.
4. Idempotent TMS write-backs (reattempt, address, prepaid, RTO, opt-out).
5. One-reminder rule and polite closure on refusal or abuse.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from groq import Groq

from app.config import settings
from app.db import Database
from app.safety import estimate_cost_inr, is_stop_message, mask_pii, sanitize_reply
from app.tms_client import TMSClient, TMSClientError

# --- Section 1: Opening Templates by Reason & Language ---
_OPENING_TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "ADDRESS_ISSUE": "Hi {name}, your {brand} COD order (AWB {awb}) could not be delivered due to an address issue. Please share your complete house/flat number, landmark, and 6-digit pincode so we can re-deliver.",
        "COD_NOT_READY": "Hi {name}, your {brand} COD order (AWB {awb}, ₹{cod}) could not be delivered as cash was not ready. Would you like to switch to online payment (we'll send a link) or reschedule for another slot?",
        "CUSTOMER_REFUSED": "Hi {name}, our rider noted that your {brand} order (AWB {awb}) was refused or marked not ordered. Could you confirm if you'd like us to re-attempt delivery or cancel and return it?",
        "DEFAULT": "Hi {name}, we missed delivering your {brand} COD order (AWB {awb}) today. Which day (today to next 3 days, except Sunday) and slot (morning, afternoon, or evening) works for a re-attempt?",
    },
    "hinglish": {
        "ADDRESS_ISSUE": "Namaste {name}, aapka {brand} COD order (AWB {awb}) galat ya adhure address ki wajah se deliver nahi ho paya. Kripya apna house number, landmark aur 6-digit pincode batayein.",
        "COD_NOT_READY": "Namaste {name}, aapka {brand} order (AWB {awb}, ₹{cod}) cash ready na hone ki wajah se deliver nahi hua. Kya aap online pay karna chahenge ya naya delivery slot book karein?",
        "CUSTOMER_REFUSED": "Namaste {name}, aapke {brand} order (AWB {awb}) par delivery refuse/not-ordered mark hua hai. Kya aap re-delivery chahte hain ya hum ise return (RTO) kar dein?",
        "DEFAULT": "Namaste {name}, aapka {brand} COD order (AWB {awb}) aaj deliver nahi ho paya. Aap agle 3 din mein (Sunday chhodkar) kis din aur kis slot (morning, afternoon, evening) mein delivery chahenge?",
    },
    "hi": {
        "ADDRESS_ISSUE": "नमस्ते {name}, आपका {brand} COD ऑर्डर (AWB {awb}) पते की समस्या के कारण डिलीवर नहीं हो सका। कृपया अपना मकान नंबर, लैंडमार्क और 6 अंकों का पिनकोड साझा करें।",
        "COD_NOT_READY": "नमस्ते {name}, आपका {brand} ऑर्डर (AWB {awb}, ₹{cod}) नकद तैयार न होने के कारण डिलीवर नहीं हो सका। क्या आप ऑनलाइन भुगतान करना चाहेंगे या नया डिलीवरी स्लॉट चुनेंगे?",
        "DEFAULT": "नमस्ते {name}, आपका {brand} COD ऑर्डर (AWB {awb}) आज डिलीवर नहीं हो सका। कृपया बताएं कि आप अगले 3 दिनों में (रविवार छोड़कर) किस दिन और किस समय (सुबह, दोपहर, शाम) डिलीवरी चाहते हैं?",
    },
    "ta": {
        "ADDRESS_ISSUE": "வணக்கம் {name}, உங்கள் {brand} COD ஆர்டர் (AWB {awb}) முகவரி சிக்கலால் டெலிவரி செய்ய முடியவில்லை. உங்கள் வீட்டு எண், அடையாளம் மற்றும் 6 இலக்க பின்கோடை பகிரவும்.",
        "COD_NOT_READY": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் (AWB {awb}, ₹{cod}) பணம் தயாராக இல்லாததால் டெலிவரி ஆகவில்லை. ஆன்லைனில் செலுத்த விரும்புகிறீர்களா அல்லது புதிய நேரத்தை தேர்வு செய்கிறீர்களா?",
        "DEFAULT": "வணக்கம் {name}, உங்கள் {brand} COD ஆர்டர் (AWB {awb}) இன்று டெலிவரி ஆகவில்லை. அடுத்த 3 நாட்களில் (ஞாயிறு தவிர) எந்த நாள் மற்றும் நேரம் (காலை, மதியம், மாலை) வசதியாக இருக்கும்?",
    },
}

_SYSTEM_PROMPT = """You are Dellivery's helpful, polite last-mile delivery rescue assistant.
You are chatting with a customer whose Cash-on-Delivery (COD) shipment failed on an earlier attempt.

RULES YOU MUST FOLLOW:
1. Reply ONLY in the customer's language (English, Hinglish in Roman script, Hindi in Devanagari, or Tamil).
2. NEVER promise discounts, refunds, cashback, coupons, or free delivery.
3. Re-attempt deliveries: only today (day_offset=0) to 3 days ahead (day_offset=3), NEVER Sunday, and slot must be "morning", "afternoon", or "evening".
4. Address updates: you MUST collect house/flat number (line1), landmark, and a 6-digit pincode before choosing action="address_update". If any piece is missing, ask politely with action="none".
5. COD not ready: offer to switch to prepaid (action="switch_prepaid") or reschedule (action="reattempt").
6. If customer insists they never ordered, refuses delivery, or is abusive: stay calm and polite, do NOT argue, and choose action="rto".
7. If an action (like address_update or reattempt) was ALREADY completed in an earlier turn and the customer only replies "Yes, correct" or "Thanks", set action="none" and confirm politely.
8. Before finalizing an action, if the customer's message is already clear and complete (or they confirmed), execute the action right away and confirm it back politely.

Return ONLY valid JSON with this exact schema:
{
  "reply": "string (message to send to customer in their language)",
  "language": "en | hinglish | hi | ta",
  "action": "none | reattempt | address_update | switch_prepaid | rto",
  "day_offset": 0,
  "slot": "morning | afternoon | evening | null",
  "line1": "string or null",
  "landmark": "string or null",
  "city": "string or null",
  "pincode": "6-digit string or null",
  "rto_reason": "string or null"
}"""


class NDRAgent:
    """Orchestrates customer NDR chats, Groq LLM calls, safety checks, and TMS write-backs."""

    # --- Section 2: Initialization & LLM Client ---
    def __init__(self, db: Database, groq_client: Optional[Groq] = None) -> None:
        """Bind the database and optional Groq client (allows mocking in tests)."""
        self.db = db
        self._groq = groq_client or (
            Groq(api_key=settings.GROQ_API_KEY) if settings.GROQ_API_KEY else None
        )

    def _pick_opening_message(self, shipment: dict[str, Any], language: str) -> str:
        """Build the first outbound message based on failure reason and language."""
        lang_map = _OPENING_TEMPLATES.get(language, _OPENING_TEMPLATES["en"])
        reason = shipment.get("reason_code", "DEFAULT")
        template = lang_map.get(reason, lang_map["DEFAULT"])
        return template.format(
            name=shipment.get("customer_name") or "Customer",
            brand=shipment.get("brand") or "Dellivery",
            awb=shipment["awb"],
            cod=shipment.get("cod_amount", 0),
        )

    # --- Section 3: Start a New Conversation ---
    def start_conversation(
        self,
        tms: TMSClient,
        awb: str,
        tms_api_key: Optional[str] = None,
        language_hint: Optional[str] = None,
    ) -> dict[str, Any]:
        """Fetch NDR details from TMS, create conversation, and return opening message."""
        shipment = self.db.get_shipment(awb)
        if not shipment:
            ndr = tms.get_ndr_by_awb(awb)
            if not ndr:
                raise ValueError(f"NDR not found in TMS for AWB {awb}")
            self.db.upsert_shipment(ndr)
            self.db.add_timeline_event(
                awb, "ndr_received", f"NDR fetched from TMS ({ndr.get('reason_code')})"
            )
            shipment = self.db.get_shipment(awb)

        assert shipment is not None
        phone = shipment.get("customer_phone", "")

        # Respect prior STOP opt-outs
        if self.db.is_opted_out(awb, phone):
            conv = self.db.create_conversation(awb, tms_api_key=tms_api_key, language="en")
            self.db.update_conversation_state(conv["id"], status="opted_out", resolved=True)
            msg = "This customer has opted out of messages (STOP)."
            self.db.add_timeline_event(awb, "opt_out_blocked", msg)
            return {"conversation_id": conv["id"], "messages": [{"text": msg}]}

        lang = language_hint or shipment.get("preferred_language") or "en"
        if lang not in _OPENING_TEMPLATES:
            lang = "en"

        conv = self.db.create_conversation(awb, tms_api_key=tms_api_key, language=lang)
        opening = self._pick_opening_message(shipment, lang)
        self.db.add_message(conv["id"], "agent", opening)
        self.db.add_timeline_event(awb, "chat_started", f"Started {lang} chat for {shipment.get('reason_code')}")

        return {"conversation_id": conv["id"], "messages": [{"text": opening}]}

    # --- Section 4: Process Customer Reply & Execute TMS Write-Back ---
    def handle_customer_message(
        self,
        tms: TMSClient,
        conversation_id: str,
        customer_text: str,
    ) -> dict[str, Any]:
        """Process one customer message, run LLM + safety checks, and update TMS."""
        conv = self.db.get_conversation(conversation_id)
        if not conv:
            raise ValueError(f"Conversation {conversation_id} not found")

        awb = conv["awb"]
        shipment = self.db.get_shipment(awb)
        assert shipment is not None

        self.db.add_message(conversation_id, "customer", customer_text)

        # If a human ops agent took over, AI stays silent
        if conv["human_takeover"]:
            self.db.add_timeline_event(awb, "customer_reply_human_mode", "Customer replied while in human takeover")
            return {"messages": []}

        # Immediate STOP opt-out check
        if is_stop_message(customer_text):
            try:
                tms.opt_out(awb, idempotency_key=f"optout-{conversation_id}")
            except TMSClientError:
                pass
            self.db.mark_opted_out(awb, shipment.get("customer_phone"))
            self.db.update_shipment_outcome(awb, "opted_out", "opt_out", {"reason": "STOP"})
            self.db.update_conversation_state(conversation_id, status="opted_out", resolved=True)
            reply = "You have been opted out and will not receive further messages from us."
            self.db.add_message(conversation_id, "agent", reply)
            self.db.add_timeline_event(awb, "opt_out", "Customer opted out with STOP; TMS updated")
            return {"messages": [{"text": reply}]}

        # Call Groq LLM with PII-masked context
        decision, usage = self._call_llm(shipment, conv, customer_text)
        cost_inr = estimate_cost_inr(usage["prompt_tokens"], usage["completion_tokens"])
        self.db.add_token_usage(
            conversation_id, usage["prompt_tokens"], usage["completion_tokens"], cost_inr
        )

        reply = sanitize_reply(decision.get("reply") or "Thank you, we are checking your order.")
        detected_lang = decision.get("language") or conv.get("language") or "en"
        action = decision.get("action") or "none"

        # Execute TMS write-back if an actionable outcome was reached
        reply = self._execute_action(tms, shipment, conv, action, decision, reply)

        self.db.update_conversation_state(conversation_id, language=detected_lang)
        self.db.add_message(conversation_id, "agent", reply)
        return {"messages": [{"text": reply}]}

    def _call_llm(
        self,
        shipment: dict[str, Any],
        conv: dict[str, Any],
        latest_customer_text: str,
    ) -> tuple[dict[str, Any], dict[str, int]]:
        """Send PII-masked shipment context and chat history to Groq JSON mode."""
        if not self._groq:
            raise RuntimeError("GROQ_API_KEY is not configured in .env")

        phone = shipment.get("customer_phone", "")
        addr_line1 = (shipment.get("address") or {}).get("line1", "")

        context_summary = (
            f"Shipment AWB: {shipment['awb']}, Brand: {shipment.get('brand')}, "
            f"Reason: {shipment.get('reason_code')}, Remark: {shipment.get('courier_remark')}, "
            f"Payment: {shipment.get('payment_mode')} (INR {shipment.get('cod_amount')}), "
            f"City: {(shipment.get('address') or {}).get('city', 'Unknown')}, "
            f"Existing Pincode: {(shipment.get('address') or {}).get('pincode', 'Unknown')}."
        )

        messages_for_llm: list[dict[str, str]] = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "system", "content": f"Context: {mask_pii(context_summary, phone, addr_line1)}"},
        ]

        history = self.db.get_messages(conv["id"])
        for msg in history[-10:]:
            role = "assistant" if msg["sender"] == "agent" else "user"
            safe_text = mask_pii(msg["text"], phone, addr_line1)
            messages_for_llm.append({"role": role, "content": safe_text})

        resp = self._groq.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=messages_for_llm,  # type: ignore[arg-type]
            response_format={"type": "json_object"},
            temperature=0.2,
            max_tokens=1024,
        )

        raw = resp.choices[0].message.content or "{}"
        parsed = json.loads(raw)
        usage = {
            "prompt_tokens": getattr(resp.usage, "prompt_tokens", 0) or 0,
            "completion_tokens": getattr(resp.usage, "completion_tokens", 0) or 0,
        }
        return parsed, usage

    def _execute_action(
        self,
        tms: TMSClient,
        shipment: dict[str, Any],
        conv: dict[str, Any],
        action: str,
        decision: dict[str, Any],
        reply: str,
    ) -> str:
        """Perform pincode validation and idempotent TMS write-backs for resolved chats."""
        awb = shipment["awb"]
        conv_id = conv["id"]

        if action == "reattempt":
            day_offset = int(decision.get("day_offset") or 1)
            day_offset = max(0, min(3, day_offset))
            slot = decision.get("slot") or "morning"
            if slot not in {"morning", "afternoon", "evening"}:
                slot = "morning"
            date_str = tms.resolve_reattempt_date(day_offset)
            tms.schedule_reattempt(
                awb,
                date_str=date_str,
                slot=slot,
                idempotency_key=f"reattempt-{conv_id}-{date_str}-{slot}",
            )
            self.db.update_shipment_outcome(
                awb, "rescued", "reattempt", {"date": date_str, "slot": slot}
            )
            self.db.update_conversation_state(conv_id, status="resolved", resolved=True)
            self.db.add_timeline_event(
                awb, "tms_reattempt", f"Scheduled re-attempt on {date_str} ({slot})"
            )
            return reply

        if action == "address_update":
            pincode = str(decision.get("pincode") or "").strip()
            line1 = str(decision.get("line1") or "").strip()
            landmark = str(decision.get("landmark") or "").strip()
            city = str(
                decision.get("city") or (shipment.get("address") or {}).get("city") or "Unknown"
            ).strip()

            if not (pincode.isdigit() and len(pincode) == 6 and line1):
                return reply

            pin_check = tms.check_pincode(pincode)
            self.db.add_timeline_event(
                awb,
                "pincode_checked",
                f"Checked pincode {pincode}: serviceable={pin_check.get('serviceable')}",
                pin_check,
            )
            if not (pin_check.get("valid") and pin_check.get("serviceable")):
                return (
                    f"Sorry, pincode {pincode} is currently not serviceable by Dellivery. "
                    "Could you please share an alternate serviceable pincode or confirm if you'd like to cancel?"
                )

            tms.update_address(
                awb,
                line1=line1,
                landmark=landmark or "Near main road",
                city=city,
                pincode=pincode,
                idempotency_key=f"address-{conv_id}-{pincode}",
            )
            self.db.update_shipment_outcome(
                awb,
                "rescued",
                "address_update",
                {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode},
            )
            self.db.update_conversation_state(conv_id, status="resolved", resolved=True)
            self.db.add_timeline_event(
                awb, "tms_address_updated", f"Updated address to pincode {pincode}"
            )
            return reply

        if action == "switch_prepaid":
            tms.switch_to_prepaid(awb, idempotency_key=f"prepaid-{conv_id}")
            self.db.update_shipment_outcome(awb, "rescued", "switch_prepaid", {"mode": "prepaid"})
            self.db.update_conversation_state(conv_id, status="resolved", resolved=True)
            self.db.add_timeline_event(
                awb, "tms_prepaid", "Switched payment mode to prepaid; TMS will send payment link"
            )
            return reply

        if action == "rto":
            reason = str(decision.get("rto_reason") or "Customer refused or did not order")
            tms.confirm_rto(awb, reason=reason, idempotency_key=f"rto-{conv_id}")
            self.db.update_shipment_outcome(awb, "rto", "rto", {"reason": reason})
            self.db.update_conversation_state(conv_id, status="resolved", resolved=True)
            self.db.add_timeline_event(awb, "tms_rto", f"Confirmed RTO: {reason}")
            return reply

        return reply

    # --- Section 5: One-Reminder Rule & Human Handoff ---
    def send_reminder(self, conversation_id: str) -> dict[str, Any]:
        """Send at most one reminder; escalate to human ops if already reminded."""
        conv = self.db.get_conversation(conversation_id)
        if not conv:
            raise ValueError(f"Conversation {conversation_id} not found")

        awb = conv["awb"]
        if conv["reminder_sent"]:
            self.db.update_conversation_state(conversation_id, human_takeover=True)
            self.db.add_timeline_event(
                awb, "human_handoff", "No reply after 1 reminder; escalated to human ops"
            )
            return {"status": "escalated_to_human", "message": None}

        reminder_text = (
            f"Friendly reminder regarding your order (AWB {awb}): "
            "please reply with your preferred delivery slot or address so we can deliver it soon."
        )
        self.db.add_message(conversation_id, "agent", reminder_text)
        self.db.update_conversation_state(conversation_id, reminder_sent=True)
        self.db.add_timeline_event(awb, "reminder_sent", "Sent single allowed reminder")
        return {"status": "reminder_sent", "message": reminder_text}
