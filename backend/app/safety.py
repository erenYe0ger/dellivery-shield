"""
Safety & compliance guardrails for Dellivery NDR Rescue.

Enforces three mandatory legal & brand rules:
1. PII Masking: strips phone numbers, emails, and street addresses before
   sending text to external LLM APIs or logs.
2. STOP Opt-Out Detection: detects STOP/unsubscribe requests immediately.
3. No False Promises: blocks replies that promise discounts, refunds, or free delivery.
"""

from __future__ import annotations

import re
from typing import Optional

# Regex for 10-digit Indian mobile numbers (with optional +91 / 0 prefix) and emails
_PHONE_RE = re.compile(r"(?:\+?91[\s-]?)?[6-9]\d{9}\b")
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")

# Keywords that trigger immediate STOP opt-out
_STOP_PATTERNS = re.compile(
    r"^\s*(stop|unsubscribe|opt\s*out|band\s*karo|mat\s*bhejo)\s*[.!]*\s*$",
    re.IGNORECASE,
)

# Forbidden promises that brands penalize Dellivery for
_FORBIDDEN_PROMISE_RE = re.compile(
    r"\b(discount|cashback|coupon|refund|free\s+delivery|waive|10%\s*off|20%\s*off)\b",
    re.IGNORECASE,
)


# --- Section 1: PII Masking ---
def mask_pii(
    text: str,
    customer_phone: Optional[str] = None,
    address_line1: Optional[str] = None,
) -> str:
    """Replace phone numbers, emails, and known address lines with safe placeholders."""
    if not text:
        return text
    masked = _PHONE_RE.sub("[PHONE]", text)
    masked = _EMAIL_RE.sub("[EMAIL]", masked)
    if customer_phone and len(customer_phone) >= 6:
        masked = masked.replace(customer_phone, "[PHONE]")
    if address_line1 and len(address_line1) >= 6:
        masked = masked.replace(address_line1, "[ADDRESS]")
    return masked


# --- Section 2: Opt-Out & Promise Guardrails ---
def is_stop_message(text: str) -> bool:
    """Return True if the customer message is an explicit STOP / opt-out request."""
    return bool(_STOP_PATTERNS.match(text or ""))


def sanitize_reply(reply: str) -> str:
    """Ensure the AI never promises refunds, discounts, or free delivery."""
    if _FORBIDDEN_PROMISE_RE.search(reply or ""):
        return (
            "I can help reschedule your delivery, update your address, or switch to online payment. "
            "Please let me know what works best for you."
        )
    return reply


# --- Section 3: Cost Calculation (Groq Llama 3.3 70B) ---
def estimate_cost_inr(prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate LLM API cost in INR (approx $0.59/1M input, $0.79/1M output @ ₹85/USD)."""
    usd_cost = (prompt_tokens * 0.59 + completion_tokens * 0.79) / 1_000_000
    return round(usd_cost * 85.0, 6)
