"""Mteja wa PigaPay API - hutumika kutoza ada ya kutangaza nyumba kwa
USSD push (M-Pesa, Mixx by Yas, Airtel Money, HaloPesa).

Mtiririko:
1. Backend inaita POST /payments -> PigaPay inatuma prompt kwenye simu ya
   muuzaji (status: "forwarded").
2. Muuzaji anaweka PIN kwenye simu yake.
3. PigaPay inatuma webhook iliyosainiwa (payment.completed / failed /
   cancelled) kwenye /payments/webhook, na/au app inafanya polling ya
   GET /payments/{reference}.

Rejea: PigaPay Developer Guide (https://pay.pigatech.com/api/v1).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import time

import httpx

from .database import settings


class PigaPayError(Exception):
    """Hitilafu yoyote kutoka PigaPay (jibu lisilo 2xx)."""

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        error_code: str | None = None,
        errors: dict | None = None,
        request_id: str | None = None,
        retry_after: int | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.error_code = error_code
        self.errors = errors or {}
        self.request_id = request_id
        self.retry_after = retry_after


def is_test_key() -> bool:
    return settings.pigapay_api_key.startswith("pp_test_")


def normalize_tz_phone(raw_phone: str) -> str:
    """PigaPay inakubali 0712345678, 255712345678 au +255712345678.
    Tunaigeuza kuwa 255XXXXXXXXX ili iwe sawa kila mara."""
    digits = "".join(ch for ch in raw_phone if ch.isdigit())
    if digits.startswith("255") and len(digits) == 12:
        return digits
    if digits.startswith("0") and len(digits) == 10:
        return "255" + digits[1:]
    if len(digits) == 9:
        return "255" + digits
    return digits  # PigaPay yenyewe itakataa kwa 422 validation_failed


def normalize_status(raw_status: str) -> str:
    status = (raw_status or "").lower()
    if status == "completed":
        return "successful"
    if status in {"failed", "cancelled"}:
        return "failed"
    return "pending"  # pending, forwarded, au chochote kingine


def _headers() -> dict:
    if not settings.pigapay_api_key:
        raise PigaPayError("PIGAPAY_API_KEY haijawekwa kwenye server")
    return {
        "Authorization": f"Bearer {settings.pigapay_api_key}",
        "Content-Type": "application/json",
    }


def _parse_error(response: httpx.Response) -> PigaPayError:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    message = body.get("message") or body.get("error") or f"PigaPay HTTP {response.status_code}"
    retry_after = response.headers.get("Retry-After")
    return PigaPayError(
        str(message),
        status=response.status_code,
        error_code=body.get("error"),
        errors=body.get("errors") if isinstance(body.get("errors"), dict) else None,
        request_id=body.get("request_id") or response.headers.get("X-Request-Id"),
        retry_after=int(retry_after) if retry_after and retry_after.isdigit() else None,
    )


async def create_payment(
    *, order_reference: str, amount: int, phone_number: str, description: str, metadata: dict | None = None
) -> dict:
    """POST /payments. `order_reference` ni yetu (tx_ref): ikitumwa tena,
    PigaPay inarudisha malipo ya kwanza badala ya kutoza mara mbili, kwa
    hiyo kujaribu tena baada ya timeout ni salama."""
    payload = {
        "amount": int(amount),
        "reference": order_reference,
        "description": description[:200],
        "customer": {"phone": phone_number},
    }
    if metadata:
        payload["metadata"] = metadata

    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(
                    f"{settings.pigapay_base_url}/payments", headers=_headers(), json=payload
                )
        except (httpx.TimeoutException, httpx.ConnectError) as error:
            last_error = error
            if attempt >= 3:
                raise
            await asyncio.sleep(2 ** attempt)
            continue

        if response.status_code in (429, 503) and attempt < 3:
            error = _parse_error(response)
            await asyncio.sleep(error.retry_after or 2 ** attempt)
            continue
        if response.status_code >= 400:
            raise _parse_error(response)

        data = (response.json() or {}).get("data") or {}
        if not data.get("id"):
            raise PigaPayError("PigaPay haikurudisha payment id", status=response.status_code)
        return {
            "payment_id": str(data["id"]),
            "status": normalize_status(str(data.get("status", ""))),
            "raw": data,
        }
    raise last_error or PigaPayError("Imeshindikana kuwasiliana na PigaPay")


async def get_payment_status(order_reference: str) -> dict | None:
    """GET /payments/{reference}. Inarudisha None kama haijapatikana (404)."""
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            f"{settings.pigapay_base_url}/payments/{order_reference}", headers=_headers()
        )
    if response.status_code == 404:
        return None
    if response.status_code >= 400:
        raise _parse_error(response)
    data = (response.json() or {}).get("data") or {}
    if not data:
        return None
    return {
        "payment_id": data.get("id"),
        "status": normalize_status(str(data.get("status", ""))),
        "requested_amount": data.get("requested_amount"),
        "livemode": data.get("livemode"),
        "failure_reason": data.get("failure_reason"),
        "raw": data,
    }


def verify_webhook(raw_body: bytes, signature_header: str | None, tolerance_seconds: int = 300) -> bool:
    """Header: PigaPay-Signature: t=<unix>,v1=<hex HMAC-SHA256 ya "t.raw_body">.
    Lazima itumie raw body (kabla ya JSON parsing). Inakataa matukio ya
    zaidi ya dakika 5."""
    secret = settings.pigapay_webhook_secret
    if not secret or not signature_header:
        return False
    parts = dict(
        item.split("=", 1) for item in signature_header.split(",") if "=" in item
    )
    timestamp, received = parts.get("t"), parts.get("v1")
    if not timestamp or not received or not timestamp.isdigit():
        return False
    if abs(time.time() - int(timestamp)) > tolerance_seconds:
        return False
    signed = timestamp.encode() + b"." + raw_body
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, received)
