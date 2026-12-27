"""
Unit tests for TMSClient (retries, idempotency keys, and Sunday date guard).

Uses httpx.MockTransport so tests run fast and offline without hitting
the live sandbox rate limit.
"""

from datetime import datetime, timedelta
import httpx
import pytest

from app.tms_client import IST, TMSClient, TMSClientError


# --- Section 1: Test Retries & Idempotency-Key Preservation ---
def test_retries_500_and_preserves_idempotency_key() -> None:
    seen_keys: list[str | None] = []
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        seen_keys.append(request.headers.get("Idempotency-Key"))
        if attempts < 3:
            return httpx.Response(500, json={"error": "flaky server"})
        return httpx.Response(200, json={"status": "scheduled"})

    client = TMSClient(
        api_key="test-key",
        base_url="https://mock.tms",
        transport=httpx.MockTransport(handler),
    )

    # Pick a valid non-Sunday date (today or tomorrow)
    today = datetime.now(IST).date()
    valid_date = today if today.weekday() != 6 else today + timedelta(days=1)

    res = client.schedule_reattempt(
        awb="DLV123",
        date_str=valid_date.isoformat(),
        slot="morning",
        idempotency_key="fixed-key-123",
    )

    assert res == {"status": "scheduled"}
    assert attempts == 3
    # Every retry must carry the exact same Idempotency-Key
    assert seen_keys == ["fixed-key-123", "fixed-key-123", "fixed-key-123"]


# --- Section 2: Test Permanent 4xx Errors Do Not Retry ---
def test_4xx_error_raises_immediately() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(400, json={"error": "bad pincode"})

    client = TMSClient(
        api_key="test-key",
        base_url="https://mock.tms",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(TMSClientError):
        client.check_pincode("000000")

    assert attempts == 1


# --- Section 3: Test Sunday Validation for Re-attempts ---
def test_sunday_date_is_rejected() -> None:
    client = TMSClient(api_key="test-key", base_url="https://mock.tms")
    today = datetime.now(IST).date()
    # Find the upcoming Sunday within 0..6 days
    days_until_sunday = (6 - today.weekday()) % 7
    sunday = today + timedelta(days=days_until_sunday)

    if days_until_sunday <= 3:
        with pytest.raises(ValueError, match="Sunday"):
            client.validate_reattempt_date(sunday.isoformat())
    else:
        # Otherwise test that resolve_reattempt_date never returns a Sunday
        for offset in range(4):
            resolved = datetime.fromisoformat(client.resolve_reattempt_date(offset)).date()
            assert resolved.weekday() != 6
