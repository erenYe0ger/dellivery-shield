"""
Unit tests for the SQLite Database layer (shipments, messages, timelines, opt-outs, metrics).
"""

from pathlib import Path
from app.db import Database


# --- Section 1: Test Shipment, Conversation, Timeline & Metrics ---
def test_db_lifecycle_and_metrics(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "test.db"))

    ndr = {
        "ndr_id": "NDR001",
        "awb": "DLV999",
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "courier_remark": "Phone switched off",
        "attempt_no": 1,
        "payment_mode": "COD",
        "cod_amount": 499,
        "customer": {"name": "Asha", "phone": "9999999999"},
        "address": {"line1": "12 MG Road", "city": "Bengaluru", "pincode": "560001"},
        "items": [{"sku": "SKU1", "name": "Pillow", "qty": 1}],
    }

    db.upsert_shipment(ndr)
    conv = db.create_conversation("DLV999", tms_api_key="k1", language="en")
    db.add_message(conv["id"], "agent", "Hi Asha, when can we re-deliver?")
    db.add_message(conv["id"], "customer", "Tomorrow morning")
    db.add_timeline_event("DLV999", "ndr_received", "NDR received from TMS")
    db.add_timeline_event("DLV999", "tms_writeback", "Scheduled tomorrow morning")

    db.update_shipment_outcome("DLV999", "rescued", "reattempt", {"slot": "morning"})
    db.update_conversation_state(conv["id"], status="resolved", resolved=True)
    db.add_token_usage(conv["id"], prompt_tokens=200, completion_tokens=50, cost_inr=0.05)

    assert len(db.get_messages(conv["id"])) == 2
    assert len(db.get_timeline("DLV999")) == 2

    metrics = db.get_metrics()
    assert metrics["total_shipments"] == 1
    assert metrics["contacted"] == 1
    assert metrics["rescued"] == 1
    assert metrics["rescued_pct"] == 100.0
    assert metrics["cost_per_rescued_inr"] == 0.05


# --- Section 2: Test STOP Opt-Out Persistence ---
def test_opt_out_persistence(tmp_path: Path) -> None:
    db = Database(str(tmp_path / "test_optout.db"))
    assert not db.is_opted_out("DLV100", "9876543210")

    db.mark_opted_out("DLV100", "9876543210")
    assert db.is_opted_out("DLV100")
    assert db.is_opted_out("DLV_OTHER", "9876543210")
