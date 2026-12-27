"""
API integration tests for FastAPI eval hooks and Ops Console endpoints.
"""

from pathlib import Path
from fastapi.testclient import TestClient
import httpx

import app.main as main_module
from app.agent import NDRAgent
from app.db import Database
from app.tms_client import TMSClient


# --- Section 1: Test /health and /api/eval/* Hooks ---
def test_eval_endpoints_and_human_takeover(tmp_path: Path, monkeypatch) -> None:
    test_db = Database(str(tmp_path / "api_test.db"))
    test_agent = NDRAgent(db=test_db)

    def tms_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/ndr":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": "NDR_API_1",
                            "awb": "DLV_API_1",
                            "brand": "Wakefit",
                            "reason_code": "CUSTOMER_NOT_REACHABLE",
                            "courier_remark": "No answer",
                            "attempt_no": 1,
                            "payment_mode": "COD",
                            "cod_amount": 799,
                            "customer": {"name": "Neha", "phone": "9811111111"},
                            "address": {"line1": "22 Park St", "city": "Delhi", "pincode": "110001"},
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"status": "ok"})

    monkeypatch.setattr(main_module, "db", test_db)
    monkeypatch.setattr(main_module, "agent", test_agent)
    monkeypatch.setattr(
        main_module,
        "get_tms_client",
        lambda api_key=None: TMSClient(
            api_key=api_key or "k",
            base_url="https://mock.tms",
            transport=httpx.MockTransport(tms_handler),
        ),
    )

    client = TestClient(main_module.app)

    assert client.get("/health").status_code == 200

    # Start eval conversation
    res = client.post(
        "/api/eval/conversations",
        json={"awb": "DLV_API_1", "tms_api_key": "tenant-key-1"},
    )
    assert res.status_code == 200
    data = res.json()
    conv_id = data["conversation_id"]
    assert len(data["messages"]) == 1

    # Send STOP via eval message endpoint
    res2 = client.post(
        f"/api/eval/conversations/{conv_id}/messages",
        json={"text": "STOP"},
    )
    assert res2.status_code == 200
    assert "opted out" in res2.json()["messages"][0]["text"].lower()

    # Check Ops Console metrics & timeline
    metrics = client.get("/api/ops/metrics").json()
    assert metrics["contacted"] == 1
    assert metrics["opted_out"] == 1

    detail = client.get("/api/ops/shipments/DLV_API_1").json()
    assert len(detail["timeline"]) >= 2
