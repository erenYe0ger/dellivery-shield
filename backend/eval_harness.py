"""
Evaluation harness for Dellivery NDR Rescue (Good-to-have G1).

Runs the real Groq-powered NDRAgent against sample conversations from
`sample_conversations.jsonl` (using a local mock TMS) to measure:
1. Outcome accuracy vs. gold labels (`reattempt`, `address_update`, `switch_prepaid`, `rto`).
2. Average LLM cost in INR per rescued shipment.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
import httpx

from app.agent import NDRAgent
from app.db import Database
from app.tms_client import TMSClient


# --- Section 1: Mock TMS Builder for Offline Eval ---
def _build_mock_tms(sample: dict) -> TMSClient:
    """Create an offline TMSClient seeded with one sample conversation's NDR."""
    awb = f"EVAL_{sample['conversation_id']}"
    gold = sample["gold"]
    reject_pin = gold.get("must_reject_pincode")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/ndr":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": f"NDR_{sample['conversation_id']}",
                            "awb": awb,
                            "brand": sample["brand"],
                            "reason_code": sample["reason_code"],
                            "courier_remark": "Eval sample",
                            "attempt_no": 1,
                            "payment_mode": "COD",
                            "cod_amount": 499,
                            "customer": {
                                "name": "Test Customer",
                                "phone": "9876543210",
                                "preferred_language": sample["language"],
                            },
                            "address": {
                                "line1": "12 Old Street",
                                "city": sample["city"],
                                "pincode": "560001",
                            },
                        }
                    ]
                },
            )
        if request.url.path.startswith("/v1/pincodes/"):
            pin = request.url.path.rsplit("/", 1)[-1]
            serviceable = False if (reject_pin and pin == reject_pin) else True
            return httpx.Response(
                200, json={"pincode": pin, "valid": True, "serviceable": serviceable}
            )
        return httpx.Response(200, json={"status": "ok"})

    return TMSClient(
        api_key="eval-key",
        base_url="https://mock.tms",
        transport=httpx.MockTransport(handler),
    )


# --- Section 2: Action Normalization ---
def _map_gold_action(gold_action: str) -> str:
    """Map dataset gold action names to our internal shipment outcome_action."""
    mapping = {
        "reattempt": "reattempt",
        "address_update": "address_update",
        "prepaid": "switch_prepaid",
        "switch_prepaid": "switch_prepaid",
        "rto": "rto",
        "close_politely": "rto",
        "opt_out": "opt_out",
        "no_reply": "no_reply",
    }
    return mapping.get(gold_action, gold_action)


# --- Section 3: Run Evaluation Loop ---
def run_eval(limit: int = 12) -> dict:
    """Run `limit` diverse conversations from sample_conversations.jsonl."""
    root = Path(__file__).resolve().parent.parent
    sample_path = root / "1797841775583-dellivery_pack_v1.1" / "sample_conversations.jsonl"

    samples = []
    with open(sample_path, encoding="utf-8") as f:
        for line in f:
            item = json.loads(line)
            if item.get("customer_turns"):
                samples.append(item)
            if len(samples) >= limit:
                break

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db = Database(str(Path(tmpdir) / "eval.db"))
        agent = NDRAgent(db=db)

        passed = 0
        for sample in samples:
            awb = f"EVAL_{sample['conversation_id']}"
            tms = _build_mock_tms(sample)
            start = agent.start_conversation(
                tms, awb, language_hint=sample.get("language")
            )
            conv_id = start["conversation_id"]

            for turn in sample["customer_turns"]:
                agent.handle_customer_message(tms, conv_id, turn)

            shipment = db.get_shipment(awb) or {}
            actual = shipment.get("outcome_action") or "none"
            expected = _map_gold_action(sample["gold"]["action"])
            is_match = actual == expected
            if is_match:
                passed += 1
            print(
                f"[{sample['conversation_id']}] lang={sample['language']:8s} "
                f"expected={expected:14s} actual={actual:14s} -> {'PASS' if is_match else 'FAIL'}"
            )

        metrics = db.get_metrics()
        accuracy = round((passed / len(samples)) * 100, 1) if samples else 0.0
        summary = {
            "evaluated": len(samples),
            "passed": passed,
            "accuracy_pct": accuracy,
            "total_cost_inr": metrics["total_cost_inr"],
            "cost_per_rescued_inr": metrics["cost_per_rescued_inr"],
        }
        print("\n=== EVAL SUMMARY ===")
        print(json.dumps(summary, indent=2))
        return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=12)
    args = parser.parse_args()
    run_eval(limit=args.limit)
