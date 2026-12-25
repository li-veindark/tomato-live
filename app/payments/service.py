
import hashlib
import hmac
import time
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.models import Order, OrderEvent, OrderStatus, Payment
from app.payments.schemas import PaymentEvent

MAX_AGE_SECONDS = 300


def verify_signature(raw_body: bytes, header: str, secret: str) -> bool:
    """Check a header that looks like: t=1766600000,v1=5f2b..."""
    try:
        parts = dict(part.strip().split("=", 1) for part in header.split(","))
        timestamp, signature = parts["t"], parts["v1"]
        age = abs(time.time() - int(timestamp))
    except (KeyError, ValueError):
        return False  # the header is in the wrong format

    if age > MAX_AGE_SECONDS:
        return False  # too old: someone may be resending a real webhook

    message = timestamp.encode() + b"." + raw_body
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


def handle_payment(db, event: PaymentEvent) -> str:
    """Save the payment and mark the order as paid. Returns what happened."""
    # 1. Seen this event before? Do nothing
    if db.scalar(select(Payment).where(Payment.event_id == event.id)):
        return "duplicate"

    # 2. Find the order, and lock it so nobody can cancel it while we work
    order = db.scalar(
        select(Order).where(Order.id == event.data.order_id).with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    amount = event.data.amount / get_settings().payment_amount_divisor

    try:
        # 3. Save the payment. A repeated event_id is refused by the database
        db.add(
            Payment(order_id=order.id, event_id=event.id, type=event.type, amount=amount)
        )
        db.flush()

        # 4. Decide what this payment means for the order
        if event.type != "payment.succeeded":
            result = "PAYMENT_NOT_SUCCESSFUL"
        elif amount != order.total:
            result = "AMOUNT_MISMATCH"
        elif order.status == OrderStatus.CANCELLED or order.paid_at is not None:
            result = "REFUND_NEEDED"  # paid after cancelling, or paid twice
        else:
            order.paid_at = datetime.now(timezone.utc)
            result = "PAID"

        # 5. Write it in the order's history, and save everything together
        details = {
            "event_id": event.id,
            "type": event.type,
            "amount": str(amount),
            "order_total": str(order.total),
        }
        db.add(OrderEvent(order_id=order.id, event=result, details=details))
        db.commit()
    except IntegrityError:
        # The same event arrived twice at the same moment, and the other one won
        db.rollback()
        return "duplicate"
    return result.lower()

