"""
Unit tests for safety guardrails and NDRAgent (using a mocked Groq client & TMS).
"""

import json
from pathlib import Path
from types import SimpleNamespace
import httpx

from app.agent import NDRAgent
from app.db import Database
from app.safety import is_stop_message, mask_pii, sanitize_reply
from app.tms_client import TMSClient


class _FakeGroqCompletions:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.last_messages = []

    def create(self, **kwargs):
        self.last_messages = kwargs["messages"]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.payload)))],
            usage=SimpleNamespace(prompt_tokens=150, completion_tokens=40),
        )


class _FakeGroq:
    def __init__(self, payload: dict) -> None:
        self.completions = _FakeGroqCompletions(payload)
        self.chat = SimpleNamespace(completions=self.completions)


# --- Section 1: Test PII Masking & Forbidden Promises ---
def test_safety_guardrails() -> None:
    masked = mask_pii("Call me on 9876543210 at 12 MG Road", "9876543210", "12 MG Road")
    assert "9876543210" not in masked
    assert "12 MG Road" not in masked
    assert "[PHONE]" in masked
    assert "[ADDRESS]" in masked

    assert is_stop_message("STOP")
    assert is_stop_message("stop")
    assert not is_stop_message("Please deliver tomorrow")

    safe = sanitize_reply("We will give you a 10% off discount!")
    assert "discount" not in safe.lower()


# --- Section 2: Test Pincode Rejection & Successful Reattempt ---
def test_agent_rejects_unserviceable_pincode_and_handles_stop(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "agent.db"))

    def tms_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/ndr":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": "NDR1",
                            "awb": "DLV555",
                            "brand": "Bewakoof",
                            "reason_code": "ADDRESS_ISSUE",
                            "courier_remark": "Wrong pincode",
                            "attempt_no": 1,
                            "payment_mode": "COD",
                            "cod_amount": 599,
                            "customer": {"name": "Ravi", "phone": "9876543210"},
                            "address": {"line1": "10 Main St", "city": "Bengaluru", "pincode": "560001"},
                        }
                    ]
                },
            )
        if request.url.path == "/v1/pincodes/999999":
            return httpx.Response(200, json={"pincode": "999999", "valid": True, "serviceable": False})
        if request.url.path.endswith("/opt-out"):
            return httpx.Response(200, json={"status": "opted_out"})
        return httpx.Response(200, json={"status": "ok"})

    tms = TMSClient(api_key="k", base_url="https://mock.tms", transport=httpx.MockTransport(tms_handler))
    fake_groq = _FakeGroq(
        {
            "reply": "Updated!",
            "language": "en",
            "action": "address_update",
            "line1": "Flat 201",
            "landmark": "Near Park",
            "city": "Bengaluru",
            "pincode": "999999",
        }
    )

    agent = NDRAgent(db=db, groq_client=fake_groq)  # type: ignore[arg-type]
    start = agent.start_conversation(tms, "DLV555")
    conv_id = start["conversation_id"]

    res = agent.handle_customer_message(tms, conv_id, "Flat 201, near park, 999999")
    assert "not serviceable" in res["messages"][0]["text"].lower()
    # Ensure phone number was masked before sending to LLM
    joined_prompts = " ".join(m["content"] for m in fake_groq.completions.last_messages)
    assert "9876543210" not in joined_prompts

    # Now customer sends STOP
    stop_res = agent.handle_customer_message(tms, conv_id, "STOP")
    assert "opted out" in stop_res["messages"][0]["text"].lower()
    assert db.is_opted_out("DLV555", "9876543210")
