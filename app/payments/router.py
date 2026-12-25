"""Payment webhook. Path is exact from BRIEF.md."""


from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.config import get_settings
from app.db import get_db
from app.payments import service
from app.payments.schemas import PaymentEvent

router = APIRouter(prefix="/api/payments", tags=["payments"])


async def get_raw_body(request: Request) -> bytes:
    # The signature covers the exact bytes, so we read them before parsing
    return await request.body()


@router.post("/webhook")
def payment_webhook(
    raw_body: bytes = Depends(get_raw_body),
    x_signature: str = Header(default=""),
    db=Depends(get_db),
):
    # 1. Is it really from the payment provider?
    secret = get_settings().payment_webhook_secret
    if not service.verify_signature(raw_body, x_signature, secret):
        raise HTTPException(status_code=401, detail="Invalid signature")

    # 2. Only now read what is inside
    try:
        event = PaymentEvent.model_validate_json(raw_body)
    except ValidationError as error:
        raise RequestValidationError(error.errors(include_context=False))

    # 3. Process it
    return {"status": service.handle_payment(db, event)}
