"""
SQLite database layer for Dellivery NDR Rescue.

Stores:
1. Shipments (the NDR details fetched from the TMS).
2. Conversations (the chat session, status, outcome, human-takeover flag, and cost).
3. Messages (every message sent by the customer, AI agent, or human ops agent).
4. Timeline Events (a step-by-step audit log of everything that happened to a shipment).
5. Opt-Outs (customers/AWBs who replied STOP so we never message them again).
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from app.config import settings


def _utc_now() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Lightweight SQLite wrapper for managing shipments, chats, timelines, and metrics."""

    # --- Section 1: Connection & Table Creation ---
    def __init__(self, db_path: Optional[str] = None) -> None:
        """Open a SQLite connection and ensure all required tables exist."""
        self.db_path = db_path or settings.DB_PATH
        self._init_tables()

    def _connect(self) -> sqlite3.Connection:
        """Create a connection with dict-like row access enabled."""
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tables(self) -> None:
        """Create the 5 core tables if they do not already exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS shipments (
                    awb TEXT PRIMARY KEY,
                    ndr_id TEXT,
                    brand TEXT,
                    reason_code TEXT,
                    courier_remark TEXT,
                    attempt_no INTEGER,
                    payment_mode TEXT,
                    cod_amount REAL,
                    customer_name TEXT,
                    customer_phone TEXT,
                    preferred_language TEXT,
                    address_json TEXT,
                    items_json TEXT,
                    status TEXT DEFAULT 'open',
                    outcome_action TEXT,
                    outcome_json TEXT,
                    created_at TEXT,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    awb TEXT NOT NULL,
                    tms_api_key TEXT,
                    language TEXT DEFAULT 'en',
                    status TEXT DEFAULT 'active',
                    human_takeover INTEGER DEFAULT 0,
                    reminder_sent INTEGER DEFAULT 0,
                    prompt_tokens INTEGER DEFAULT 0,
                    completion_tokens INTEGER DEFAULT 0,
                    cost_inr REAL DEFAULT 0.0,
                    created_at TEXT,
                    resolved_at TEXT,
                    updated_at TEXT
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    text TEXT NOT NULL,
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS timeline_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    awb TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    metadata_json TEXT,
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS opt_outs (
                    key TEXT PRIMARY KEY,
                    awb TEXT,
                    created_at TEXT
                );
                """
            )

    # --- Section 2: Shipments & Conversations ---
    def upsert_shipment(self, ndr: dict[str, Any]) -> None:
        """Insert or update a shipment record from a TMS NDR event payload."""
        now = _utc_now()
        customer = ndr.get("customer") or {}
        address = ndr.get("address") or {}
        items = ndr.get("items") or []

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO shipments (
                    awb, ndr_id, brand, reason_code, courier_remark, attempt_no,
                    payment_mode, cod_amount, customer_name, customer_phone,
                    preferred_language, address_json, items_json, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
                ON CONFLICT(awb) DO UPDATE SET
                    ndr_id=excluded.ndr_id,
                    reason_code=excluded.reason_code,
                    courier_remark=excluded.courier_remark,
                    attempt_no=excluded.attempt_no,
                    updated_at=excluded.updated_at
                """,
                (
                    ndr["awb"],
                    ndr.get("ndr_id"),
                    ndr.get("brand"),
                    ndr.get("reason_code"),
                    ndr.get("courier_remark"),
                    ndr.get("attempt_no", 1),
                    ndr.get("payment_mode", "COD"),
                    ndr.get("cod_amount", 0),
                    customer.get("name", "Customer"),
                    customer.get("phone", ""),
                    customer.get("preferred_language"),
                    json.dumps(address),
                    json.dumps(items),
                    now,
                    now,
                ),
            )

    def get_shipment(self, awb: str) -> Optional[dict[str, Any]]:
        """Fetch a single shipment by AWB, parsing its JSON fields."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM shipments WHERE awb = ?", (awb,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["address"] = json.loads(data.pop("address_json") or "{}")
        data["items"] = json.loads(data.pop("items_json") or "[]")
        data["outcome"] = json.loads(data.pop("outcome_json") or "null")
        return data

    def create_conversation(
        self,
        awb: str,
        tms_api_key: Optional[str] = None,
        language: str = "en",
    ) -> dict[str, Any]:
        """Start a new conversation record for a shipment and return it."""
        conv_id = f"conv_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversations (
                    id, awb, tms_api_key, language, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'active', ?, ?)
                """,
                (conv_id, awb, tms_api_key, language, now, now),
            )
        return self.get_conversation(conv_id)  # type: ignore[return-value]

    def get_conversation(self, conversation_id: str) -> Optional[dict[str, Any]]:
        """Fetch a conversation by its ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_latest_conversation_for_awb(self, awb: str) -> Optional[dict[str, Any]]:
        """Fetch the most recent conversation for a given AWB."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE awb = ? ORDER BY created_at DESC LIMIT 1",
                (awb,),
            ).fetchone()
        return dict(row) if row else None

    def update_conversation_state(
        self,
        conversation_id: str,
        *,
        status: Optional[str] = None,
        language: Optional[str] = None,
        human_takeover: Optional[bool] = None,
        reminder_sent: Optional[bool] = None,
        resolved: bool = False,
    ) -> None:
        """Update conversation flags (status, language, human takeover, reminder, resolved)."""
        fields: list[str] = ["updated_at = ?"]
        values: list[Any] = [_utc_now()]

        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if language is not None:
            fields.append("language = ?")
            values.append(language)
        if human_takeover is not None:
            fields.append("human_takeover = ?")
            values.append(1 if human_takeover else 0)
        if reminder_sent is not None:
            fields.append("reminder_sent = ?")
            values.append(1 if reminder_sent else 0)
        if resolved:
            fields.append("resolved_at = ?")
            values.append(_utc_now())

        values.append(conversation_id)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE conversations SET {', '.join(fields)} WHERE id = ?",
                tuple(values),
            )

    def update_shipment_outcome(
        self,
        awb: str,
        status: str,
        outcome_action: str,
        outcome_data: dict[str, Any],
    ) -> None:
        """Save the final rescue/RTO/opt-out outcome on the shipment."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE shipments
                SET status = ?, outcome_action = ?, outcome_json = ?, updated_at = ?
                WHERE awb = ?
                """,
                (status, outcome_action, json.dumps(outcome_data), _utc_now(), awb),
            )

    def add_token_usage(
        self,
        conversation_id: str,
        prompt_tokens: int,
        completion_tokens: int,
        cost_inr: float,
    ) -> None:
        """Accumulate LLM token usage and ₹ cost for a conversation."""
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE conversations
                SET prompt_tokens = prompt_tokens + ?,
                    completion_tokens = completion_tokens + ?,
                    cost_inr = cost_inr + ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (prompt_tokens, completion_tokens, cost_inr, _utc_now(), conversation_id),
            )

    # --- Section 3: Messages & Per-Shipment Timeline ---
    def add_message(self, conversation_id: str, sender: str, text: str) -> dict[str, Any]:
        """Append a chat message (`agent`, `customer`, or `human_ops`) and return it."""
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (conversation_id, sender, text, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (conversation_id, sender, text, now),
            )
            msg_id = cur.lastrowid
        return {
            "id": msg_id,
            "conversation_id": conversation_id,
            "sender": sender,
            "text": text,
            "created_at": now,
        }

    def get_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        """Return all messages in a conversation in chronological order."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id ASC",
                (conversation_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def add_timeline_event(
        self,
        awb: str,
        event_type: str,
        detail: str,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        """Record an audit event in the shipment's timeline."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO timeline_events (awb, event_type, detail, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (awb, event_type, detail, json.dumps(metadata or {}), _utc_now()),
            )

    def get_timeline(self, awb: str) -> list[dict[str, Any]]:
        """Return the full chronological timeline for a shipment."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM timeline_events WHERE awb = ? ORDER BY id ASC",
                (awb,),
            ).fetchall()
        events = []
        for r in rows:
            item = dict(r)
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            events.append(item)
        return events

    # --- Section 4: Opt-Out Registry & Ops Console Queries ---
    def mark_opted_out(self, awb: str, phone: Optional[str] = None) -> None:
        """Persist a STOP opt-out by AWB and phone so the customer is never contacted again."""
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO opt_outs (key, awb, created_at) VALUES (?, ?, ?)",
                (f"awb:{awb}", awb, now),
            )
            if phone:
                conn.execute(
                    "INSERT OR IGNORE INTO opt_outs (key, awb, created_at) VALUES (?, ?, ?)",
                    (f"phone:{phone}", awb, now),
                )

    def is_opted_out(self, awb: str, phone: Optional[str] = None) -> bool:
        """Check whether an AWB or phone number has opted out."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM opt_outs WHERE key = ? OR key = ? LIMIT 1",
                (f"awb:{awb}", f"phone:{phone or ''}"),
            ).fetchone()
        return row is not None

    def list_shipments_with_conversations(
        self,
        status: Optional[str] = None,
        reason_code: Optional[str] = None,
        brand: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch shipments joined with their latest conversation for the Ops Console."""
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("s.status = ?")
            params.append(status)
        if reason_code:
            clauses.append("s.reason_code = ?")
            params.append(reason_code)
        if brand:
            clauses.append("s.brand = ?")
            params.append(brand)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)

        query = f"""
            SELECT s.*,
                   c.id AS conversation_id,
                   c.status AS conversation_status,
                   c.human_takeover AS human_takeover,
                   c.language AS language,
                   c.cost_inr AS cost_inr,
                   c.resolved_at AS resolved_at
            FROM shipments s
            LEFT JOIN conversations c
              ON c.id = (
                  SELECT c2.id FROM conversations c2
                  WHERE c2.awb = s.awb
                  ORDER BY c2.created_at DESC LIMIT 1
              )
            {where_sql}
            ORDER BY s.updated_at DESC
            LIMIT ?
        """
        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()

        results = []
        for r in rows:
            item = dict(r)
            item["address"] = json.loads(item.pop("address_json") or "{}")
            item["items"] = json.loads(item.pop("items_json") or "[]")
            item["outcome"] = json.loads(item.pop("outcome_json") or "null")
            results.append(item)
        return results

    def get_metrics(self) -> dict[str, Any]:
        """Compute live Ops Console KPIs (contacted, rescued %, resolve time, ₹ cost)."""
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM shipments").fetchone()[0]
            contacted = conn.execute("SELECT COUNT(DISTINCT awb) FROM conversations").fetchone()[0]
            rescued = conn.execute(
                "SELECT COUNT(*) FROM shipments WHERE status = 'rescued'"
            ).fetchone()[0]
            rto = conn.execute("SELECT COUNT(*) FROM shipments WHERE status = 'rto'").fetchone()[0]
            opted_out = conn.execute(
                "SELECT COUNT(*) FROM shipments WHERE status = 'opted_out'"
            ).fetchone()[0]
            human_takeover = conn.execute(
                "SELECT COUNT(*) FROM conversations WHERE human_takeover = 1"
            ).fetchone()[0]
            cost_row = conn.execute("SELECT COALESCE(SUM(cost_inr), 0.0) FROM conversations").fetchone()
            total_cost_inr = float(cost_row[0] or 0.0)

            resolved_rows = conn.execute(
                "SELECT created_at, resolved_at FROM conversations WHERE resolved_at IS NOT NULL"
            ).fetchall()

        durations = []
        for row in resolved_rows:
            try:
                t1 = datetime.fromisoformat(row["created_at"])
                t2 = datetime.fromisoformat(row["resolved_at"])
                durations.append(max(0.0, (t2 - t1).total_seconds()))
            except ValueError:
                pass

        avg_resolve_sec = round(sum(durations) / len(durations), 1) if durations else 0.0
        rescued_pct = round((rescued / contacted) * 100, 1) if contacted else 0.0
        cost_per_rescued = round(total_cost_inr / rescued, 4) if rescued else 0.0

        return {
            "total_shipments": total,
            "contacted": contacted,
            "rescued": rescued,
            "rto": rto,
            "opted_out": opted_out,
            "human_takeover": human_takeover,
            "rescued_pct": rescued_pct,
            "avg_resolve_seconds": avg_resolve_sec,
            "total_cost_inr": round(total_cost_inr, 4),
            "cost_per_rescued_inr": cost_per_rescued,
        }
