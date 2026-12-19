"""Malipo ya ada ya kutangaza nyumba kupitia PigaPay (USSD push - M-Pesa,
Mixx by Yas, Airtel Money, HaloPesa).

Mtiririko:
1. Muuzaji anaita POST /payments/listing-fee/initiate na namba yake ya simu
   -> PigaPay inatuma prompt kwenye simu yake.
2. Muuzaji anaweka PIN kwenye simu yake (nje ya app).
3. App inafanya polling ya GET /payments/listing-fee/{tx_ref}/status, na/au
   PigaPay inatuma webhook POST /payments/webhook (njia ya uhakika zaidi).
4. Malipo yakithibitishwa, app inaita POST /properties na payment_ref=tx_ref.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import pigapay
from .auth import get_current_user
from .app_settings import listing_fee
from .database import get_db, settings
from .models import Payment, PaymentPurpose, PaymentStatus, User
from .schemas import PaymentInitiateRequest, PaymentInitiateResponse, PaymentStatusResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/payments", tags=["payments"])

# Malipo yaliyoanzishwa lakini PigaPay haijawahi kuyapokea (404) - baada ya
# muda huu tunayaweka FAILED ili muuzaji aweze kujaribu tena.
_UNKNOWN_PAYMENT_TIMEOUT = timedelta(minutes=10)


def _new_tx_ref() -> str:
    # PigaPay reference: herufi/namba/. _ - : tu, hadi herufi 100.
    return f"NM{uuid.uuid4().hex[:18]}"


@router.post("/listing-fee/initiate", response_model=PaymentInitiateResponse, status_code=201)
async def initiate_listing_fee_payment(
    payload: PaymentInitiateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role.value != "seller":
        raise HTTPException(status_code=403, detail="Hatua hii ni ya seller pekee")

    phone_number = pigapay.normalize_tz_phone(payload.phone_number)
    fee = listing_fee(db)  # ada inabadilishwa kutoka admin (Mipangilio)
    tx_ref = _new_tx_ref()
    payment = Payment(
        user_id=current_user.id,
        tx_ref=tx_ref,
        purpose=PaymentPurpose.PROPERTY_LISTING,
        amount=fee,
        currency=settings.property_listing_currency,
        status=PaymentStatus.PENDING,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)

    try:
        result = await pigapay.create_payment(
            order_reference=tx_ref,
            amount=fee,
            phone_number=phone_number,
            description="Ada ya kutangaza nyumba - Nyumba Mkononi",
            metadata={"user_id": current_user.id},
        )
    except pigapay.PigaPayError as error:
        # PigaPay imekataa wazi (namba batili, akaunti, n.k.) - ni salama kuweka FAILED.
        logger.warning("PigaPay %s (%s): %s", error.error_code, error.request_id, error)
        payment.status = PaymentStatus.FAILED
        db.commit()
        detail = error.errors.get("customer.phone") if error.errors else None
        raise HTTPException(
            status_code=502, detail=f"Imeshindikana kuanzisha malipo: {detail or error}"
        ) from None
    except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPError):
        # Hatujui kama ombi lilifika. Tunaacha PENDING; polling/webhook
        # itathibitisha ukweli (au ikiwa PigaPay haikuwahi kuipokea,
        # itawekwa FAILED baada ya dakika 10).
        db.commit()
        return PaymentInitiateResponse(
            tx_ref=payment.tx_ref,
            amount=payment.amount,
            currency=payment.currency,
            status=payment.status.value,
            channel=None,
        )
    except Exception as error:
        logger.exception("Hitilafu isiyotarajiwa ya PigaPay")
        payment.status = PaymentStatus.FAILED
        db.commit()
        raise HTTPException(status_code=502, detail=f"Imeshindikana kuwasiliana na PigaPay: {error}") from None

    payment.charge_id = result["payment_id"]
    if result["status"] == "successful":
        payment.status = PaymentStatus.SUCCESSFUL
    elif result["status"] == "failed":
        payment.status = PaymentStatus.FAILED
    db.commit()
    db.refresh(payment)

    return PaymentInitiateResponse(
        tx_ref=payment.tx_ref,
        amount=payment.amount,
        currency=payment.currency,
        status=payment.status.value,
        channel=None,  # PigaPay haitoi jina la mtandao
    )


def _get_own_payment(tx_ref: str, current_user: User, db: Session) -> Payment:
    payment = db.scalar(select(Payment).where(Payment.tx_ref == tx_ref))
    if payment is None or payment.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Malipo hayakupatikana")
    return payment


def _apply_live_status(payment: Payment, live: dict) -> None:
    if live["status"] == "successful":
        payment.status = PaymentStatus.SUCCESSFUL
        if live.get("payment_id"):
            payment.charge_id = str(live["payment_id"])
    elif live["status"] == "failed":
        payment.status = PaymentStatus.FAILED


@router.get("/listing-fee/{tx_ref}/status", response_model=PaymentStatusResponse)
async def get_listing_fee_payment_status(
    tx_ref: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    payment = _get_own_payment(tx_ref, current_user, db)

    if payment.status == PaymentStatus.PENDING:
        try:
            live = await pigapay.get_payment_status(payment.tx_ref)
        except (pigapay.PigaPayError, httpx.HTTPError):
            live = None
        if live is not None:
            _apply_live_status(payment, live)
            db.commit()
        elif payment.charge_id is None:
            created = payment.created_at
            if created is not None and created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if created is not None and datetime.now(timezone.utc) - created > _UNKNOWN_PAYMENT_TIMEOUT:
                payment.status = PaymentStatus.FAILED
                db.commit()

    return PaymentStatusResponse(
        tx_ref=payment.tx_ref,
        status=payment.status.value,
        amount=payment.amount,
        currency=payment.currency,
        used=payment.property_id is not None,
    )


@router.post("/webhook", status_code=200)
async def pigapay_webhook(request: Request, db: Session = Depends(get_db)):
    """PigaPay inatuma hapa payment.completed / payment.failed /
    payment.cancelled (na `ping`). Weka URL hii kwenye PigaPay Dashboard ->
    API Keys -> key yako -> Webhook URL:
        https://DOMENI-YAKO-YA-RENDER/payments/webhook
    Lazima tujibu 200 kwa kila tukio halali (hata tusilolitumia), ndani ya
    sekunde 10; vinginevyo PigaPay inajaribu tena."""
    raw_body = await request.body()  # raw bytes - kabla ya JSON parsing

    if not pigapay.verify_webhook(raw_body, request.headers.get("PigaPay-Signature")):
        raise HTTPException(status_code=401, detail="Signature ya webhook si sahihi")

    try:
        event = json.loads(raw_body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Body si JSON") from None

    # Tukio la test halipaswi kamwe kuthibitisha malipo halisi (na kinyume chake).
    if bool(event.get("livemode")) == pigapay.is_test_key():
        return {"status": "ignored"}

    if event.get("event") not in {"payment.completed", "payment.failed", "payment.cancelled"}:
        return {"status": "ok"}  # ping, withdrawal.*, refund.* n.k.

    tx_ref = event.get("reference")
    if not tx_ref:
        return {"status": "ignored"}

    payment = db.scalar(select(Payment).where(Payment.tx_ref == str(tx_ref)))
    if payment is None or payment.status != PaymentStatus.PENDING:
        return {"status": "ignored"}  # tayari limeshughulikiwa (idempotent)

    # Uthibitisho wa pili: uliza PigaPay hali halisi kabla ya kuamini.
    try:
        live = await pigapay.get_payment_status(payment.tx_ref)
    except (pigapay.PigaPayError, httpx.HTTPError):
        raise HTTPException(status_code=503, detail="Jaribu tena baadaye") from None  # PigaPay itajaribu tena

    if live is not None:
        requested = live.get("requested_amount")
        if live["status"] == "successful" and requested is not None and int(round(float(requested))) != payment.amount:
            logger.error("Kiasi hakilingani kwa %s: %s vs %s", payment.tx_ref, requested, payment.amount)
            return {"status": "ignored"}
        _apply_live_status(payment, live)
        db.commit()

    return {"status": "ok"}
