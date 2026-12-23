"""Payment webhook. Path is exact from BRIEF.md."""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/payments", tags=["payments"])


@router.post("/webhook")
def payment_webhook():
    # TODO(you): verify X-Signature (t=<unix>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>)
    #            against the RAW body, reject forged and stale (replayed) requests.
    # TODO(you): process idempotently by event id.
    # TODO(you): amount check: parse data.amount as Decimal (never float), divide by
    #            settings.payment_amount_divisor, require an exact match with orders.total.
    #            On mismatch, record an AMOUNT_MISMATCH order_event with both numbers.
    # TODO(you): only let the order move forward after payment.succeeded (M6).
    raise HTTPException(status_code=501, detail="Not implemented")
