"""
FastAPI server for Dellivery NDR Rescue.

Exposes two groups of endpoints:
1. Automated Hackathon Eval Hooks (`/api/eval/conversations`, `/api/eval/conversations/{id}/messages`).
2. Ops Console & WhatsApp Simulator APIs (`/api/ops/*`) for the Next.js frontend.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.agent import NDRAgent
from app.config import settings
from app.db import Database
from app.tms_client import TMSClient, TMSClientError

# --- Section 1: App, CORS & Core Singletons ---
app = FastAPI(title="Dellivery NDR Rescue API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

db = Database()
agent = NDRAgent(db=db)


def get_tms_client(api_key: Optional[str] = None) -> TMSClient:
    """Create a TMSClient using the provided key or the default .env key."""
    return TMSClient(api_key=api_key or settings.TMS_API_KEY)


# --- Section 2: Request/Response Schemas ---
class EvalStartRequest(BaseModel):
    awb: str
    tms_api_key: str


class MessageRequest(BaseModel):
    text: str


class StartChatRequest(BaseModel):
    language: Optional[str] = None


class TakeoverRequest(BaseModel):
    enabled: bool


# --- Section 3: Health Check ---
@app.get("/health")
def health() -> dict[str, str]:
    """Simple liveness endpoint for deployment health checks."""
    return {"status": "ok"}


# --- Section 4: Mandatory Hackathon Eval Endpoints ---
@app.post("/api/eval/conversations")
def eval_start_conversation(body: EvalStartRequest) -> dict[str, Any]:
    """Start an NDR conversation for automated evaluation using the caller's TMS key."""
    if not settings.ENABLE_EVAL_HOOKS:
        raise HTTPException(status_code=404, detail="Eval hooks are disabled")
    tms = get_tms_client(body.tms_api_key)
    try:
        return agent.start_conversation(tms=tms, awb=body.awb, tms_api_key=body.tms_api_key)
    except (ValueError, TMSClientError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/eval/conversations/{conversation_id}/messages")
def eval_send_message(conversation_id: str, body: MessageRequest) -> dict[str, Any]:
    """Deliver one customer message and return the agent's reply after TMS write-back."""
    if not settings.ENABLE_EVAL_HOOKS:
        raise HTTPException(status_code=404, detail="Eval hooks are disabled")
    conv = db.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    tms = get_tms_client(conv.get("tms_api_key"))
    try:
        return agent.handle_customer_message(
            tms=tms, conversation_id=conversation_id, customer_text=body.text
        )
    except (ValueError, TMSClientError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Section 5: Ops Console & WhatsApp Simulator Endpoints ---
@app.post("/api/ops/sync")
def ops_sync_ndrs(limit: int = 50) -> dict[str, Any]:
    """Pull open NDR events from the TMS sandbox and store them locally."""
    tms = get_tms_client()
    try:
        ndrs = tms.get_all_open_ndrs(max_items=limit)
    except TMSClientError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    synced = 0
    for ndr in ndrs:
        existing = db.get_shipment(ndr["awb"])
        db.upsert_shipment(ndr)
        if not existing:
            db.add_timeline_event(
                ndr["awb"],
                "ndr_received",
                f"Synced from TMS ({ndr.get('reason_code')})",
            )
        synced += 1
    return {"synced": synced}


@app.get("/api/ops/shipments")
def ops_list_shipments(
    status: Optional[str] = None,
    reason_code: Optional[str] = None,
    brand: Optional[str] = None,
    limit: int = 100,
) -> dict[str, Any]:
    """List shipments with optional filters for the Ops Console."""
    items = db.list_shipments_with_conversations(
        status=status or None,
        reason_code=reason_code or None,
        brand=brand or None,
        limit=limit,
    )
    return {"shipments": items}


@app.get("/api/ops/shipments/{awb}")
def ops_get_shipment_detail(awb: str) -> dict[str, Any]:
    """Return full shipment info, chat history, and event timeline for one AWB."""
    shipment = db.get_shipment(awb)
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found")
    conv = db.get_latest_conversation_for_awb(awb)
    messages = db.get_messages(conv["id"]) if conv else []
    timeline = db.get_timeline(awb)
    return {
        "shipment": shipment,
        "conversation": conv,
        "messages": messages,
        "timeline": timeline,
    }


@app.post("/api/ops/shipments/{awb}/start-chat")
def ops_start_chat(awb: str, body: Optional[StartChatRequest] = None) -> dict[str, Any]:
    """Trigger the AI agent to send the opening WhatsApp message for a shipment."""
    tms = get_tms_client()
    try:
        return agent.start_conversation(
            tms=tms,
            awb=awb,
            language_hint=body.language if body else None,
        )
    except (ValueError, TMSClientError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/ops/conversations/{conversation_id}/customer-message")
def ops_customer_message(conversation_id: str, body: MessageRequest) -> dict[str, Any]:
    """Send a simulated customer reply from the WhatsApp UI."""
    conv = db.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    tms = get_tms_client(conv.get("tms_api_key"))
    try:
        return agent.handle_customer_message(
            tms=tms, conversation_id=conversation_id, customer_text=body.text
        )
    except (ValueError, TMSClientError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/ops/conversations/{conversation_id}/takeover")
def ops_toggle_takeover(conversation_id: str, body: TakeoverRequest) -> dict[str, Any]:
    """Enable or disable human takeover so an ops agent can reply manually."""
    conv = db.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    db.update_conversation_state(conversation_id, human_takeover=body.enabled)
    db.add_timeline_event(
        conv["awb"],
        "human_takeover",
        "Human ops agent took over chat" if body.enabled else "Returned chat to AI agent",
    )
    return {"conversation_id": conversation_id, "human_takeover": body.enabled}


@app.post("/api/ops/conversations/{conversation_id}/human-message")
def ops_send_human_message(conversation_id: str, body: MessageRequest) -> dict[str, Any]:
    """Send a manual message from a human ops agent in the Ops Console."""
    conv = db.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    msg = db.add_message(conversation_id, "human_ops", body.text)
    db.add_timeline_event(conv["awb"], "human_reply", "Human ops agent sent a message")
    return {"message": msg}


@app.post("/api/ops/conversations/{conversation_id}/reminder")
def ops_send_reminder(conversation_id: str) -> dict[str, Any]:
    """Send the single allowed reminder, or escalate to human ops if already sent."""
    try:
        return agent.send_reminder(conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/ops/metrics")
def ops_metrics() -> dict[str, Any]:
    """Return live KPI metrics for the Ops Console header."""
    return db.get_metrics()
