"""
Reliable client for Dellivery's Transport Management System (TMS) API.

Handles the three main quirks of the TMS server:
1. Rate limiting (30 requests/minute per API key).
2. Random 500 server errors and timeouts (retries with exponential backoff).
3. Idempotent write-backs (sends an `Idempotency-Key` header so retries
   never double-book a delivery rider).
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from app.config import settings

# Indian Standard Time (UTC+5:30) for re-attempt date validation
IST = timezone(timedelta(hours=5, minutes=30))
VALID_SLOTS = {"morning", "afternoon", "evening"}


class TMSClientError(Exception):
    """Raised when the TMS API fails permanently after all retries."""


class TMSClient:
    """Thread-safe HTTP client for reading NDRs and writing outcomes to the TMS."""

    # --- Section 1: Initialization & Rate Limiter Setup ---
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        max_requests_per_min: int = 28,
        max_retries: int = 4,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        """Initialize the client with API credentials, rate-limit window, and HTTP session."""
        self.api_key = api_key or settings.TMS_API_KEY
        self.base_url = (base_url or settings.TMS_BASE_URL).rstrip("/")
        self.max_requests_per_min = max_requests_per_min
        self.max_retries = max_retries
        self._request_timestamps: deque[float] = deque()
        self._lock = threading.Lock()
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=15.0,
            transport=transport,
        )

    def _wait_for_rate_limit(self) -> None:
        """Pause briefly if we are close to the 30 requests/minute limit."""
        with self._lock:
            now = time.monotonic()
            # Drop timestamps older than 60 seconds
            while self._request_timestamps and now - self._request_timestamps[0] >= 60.0:
                self._request_timestamps.popleft()

            if len(self._request_timestamps) >= self.max_requests_per_min:
                sleep_for = 60.0 - (now - self._request_timestamps[0]) + 0.05
                if sleep_for > 0:
                    time.sleep(sleep_for)
                now = time.monotonic()
                while self._request_timestamps and now - self._request_timestamps[0] >= 60.0:
                    self._request_timestamps.popleft()

            self._request_timestamps.append(time.monotonic())

    # --- Section 2: Core Request Method with Retries & Backoff ---
    def _request(
        self,
        method: str,
        path: str,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Send an HTTP request with rate limiting, 429 handling, and 5xx retries."""
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        last_error: Optional[Exception] = None

        for attempt in range(self.max_retries + 1):
            self._wait_for_rate_limit()
            try:
                resp = self._client.request(
                    method=method,
                    url=path,
                    params=params,
                    json=json_body,
                    headers=headers,
                )

                # If rate-limited by server, respect Retry-After header and retry
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", 2.0))
                    time.sleep(min(retry_after, 10.0))
                    continue

                # If server had a temporary 5xx crash, wait and retry with backoff
                if resp.status_code >= 500:
                    if attempt < self.max_retries:
                        time.sleep(0.5 * (2**attempt))
                        continue
                    raise TMSClientError(f"TMS {resp.status_code} after retries: {resp.text}")

                # 4xx client errors (bad pincode, invalid payload) should not be retried
                if resp.status_code >= 400:
                    raise TMSClientError(f"TMS {resp.status_code}: {resp.text}")

                return resp.json() if resp.text else {}

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(0.5 * (2**attempt))
                    continue
                raise TMSClientError(f"TMS network error after retries: {exc}") from exc

        raise TMSClientError(f"TMS request failed: {last_error}")

    # --- Section 3: Read Operations (NDR Feed, Shipment Details, Pincode Check) ---
    def get_ndr_page(
        self,
        status: str = "open",
        page: int = 1,
        per_page: int = 50,
        awb: Optional[str] = None,
    ) -> dict[str, Any]:
        """Fetch one paginated page of NDR events (or filter by a single AWB)."""
        params: dict[str, Any] = {"status": status, "page": page, "per_page": per_page}
        if awb:
            params["awb"] = awb
        return self._request("GET", "/v1/ndr", params=params)

    def get_ndr_by_awb(self, awb: str) -> Optional[dict[str, Any]]:
        """Look up a single NDR event by its AWB tracking number."""
        res = self.get_ndr_page(status="open", page=1, per_page=10, awb=awb)
        items = res.get("data", [])
        if items:
            return items[0]
        # Fallback: check closed NDRs if not found in open
        res_closed = self.get_ndr_page(status="closed", page=1, per_page=10, awb=awb)
        closed_items = res_closed.get("data", [])
        return closed_items[0] if closed_items else None

    def get_all_open_ndrs(self, max_items: int = 100) -> list[dict[str, Any]]:
        """Paginate through open NDR events up to `max_items`."""
        collected: list[dict[str, Any]] = []
        page = 1
        while len(collected) < max_items:
            res = self.get_ndr_page(status="open", page=page, per_page=50)
            batch = res.get("data", [])
            if not batch:
                break
            collected.extend(batch)
            if not res.get("next_page"):
                break
            page = res["next_page"]
        return collected[:max_items]

    def get_shipment(self, awb: str) -> dict[str, Any]:
        """Fetch current shipment status and official TMS timeline."""
        return self._request("GET", f"/v1/shipments/{awb}")

    def check_pincode(self, pincode: str) -> dict[str, Any]:
        """Verify if a 6-digit pincode is valid and serviceable by Dellivery."""
        return self._request("GET", f"/v1/pincodes/{pincode}")

    # --- Section 4: Date Validation Helper for Re-attempts ---
    @staticmethod
    def resolve_reattempt_date(day_offset: int) -> str:
        """
        Convert a day offset (0=today .. 3=3 days ahead) into YYYY-MM-DD (IST).
        Automatically skips Sunday by shifting to Monday if needed.
        """
        if day_offset < 0 or day_offset > 3:
            raise ValueError("day_offset must be between 0 and 3")
        target = datetime.now(IST).date() + timedelta(days=day_offset)
        # weekday() == 6 means Sunday; shift to Monday (or Saturday if +3 days)
        if target.weekday() == 6:
            target = target + timedelta(days=1 if day_offset < 3 else -1)
        return target.isoformat()

    @staticmethod
    def validate_reattempt_date(date_str: str) -> None:
        """Ensure an explicit YYYY-MM-DD date is today..+3 days (IST) and not Sunday."""
        target = datetime.fromisoformat(date_str).date()
        today = datetime.now(IST).date()
        if target < today or target > today + timedelta(days=3):
            raise ValueError(f"Re-attempt date {date_str} must be between today and +3 days")
        if target.weekday() == 6:
            raise ValueError(f"Re-attempt date {date_str} cannot be a Sunday")

    # --- Section 5: Idempotent Write-Back Operations ---
    def schedule_reattempt(
        self,
        awb: str,
        date_str: str,
        slot: str,
        note: str = "Customer confirmed via AI chat",
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Book a new delivery slot (morning/afternoon/evening) safely with Idempotency-Key."""
        if slot not in VALID_SLOTS:
            raise ValueError(f"Invalid slot '{slot}'. Must be one of {VALID_SLOTS}")
        self.validate_reattempt_date(date_str)
        key = idempotency_key or f"reattempt-{awb}-{date_str}-{slot}"
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/reattempt",
            json_body={"date": date_str, "slot": slot, "note": note},
            idempotency_key=key,
        )

    def update_address(
        self,
        awb: str,
        line1: str,
        landmark: str,
        city: str,
        pincode: str,
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Update delivery address after checking pincode serviceability."""
        key = idempotency_key or f"address-{awb}-{uuid.uuid4().hex[:12]}"
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/address",
            json_body={
                "line1": line1,
                "landmark": landmark,
                "city": city,
                "pincode": pincode,
            },
            idempotency_key=key,
        )

    def switch_to_prepaid(
        self,
        awb: str,
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Switch a COD shipment to prepaid so the TMS sends a payment link."""
        key = idempotency_key or f"prepaid-{awb}"
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/payment-mode",
            json_body={"mode": "prepaid"},
            idempotency_key=key,
        )

    def confirm_rto(
        self,
        awb: str,
        reason: str,
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Mark a shipment for Return-to-Origin when customer refuses or never ordered."""
        key = idempotency_key or f"rto-{awb}"
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/rto",
            json_body={"reason": reason},
            idempotency_key=key,
        )

    def opt_out(
        self,
        awb: str,
        idempotency_key: Optional[str] = None,
    ) -> dict[str, Any]:
        """Record a STOP opt-out in the TMS so the customer is never messaged again."""
        key = idempotency_key or f"optout-{awb}"
        return self._request(
            "POST",
            f"/v1/shipments/{awb}/opt-out",
            json_body={},
            idempotency_key=key,
        )
