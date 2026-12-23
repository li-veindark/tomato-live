"""Order endpoints. Paths are exact from BRIEF.md (":id" is written "{id}")."""

from fastapi import APIRouter, Header, HTTPException

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("")
def create_order(idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    # TODO(you): auth (customer only), request body + validation.
    # TODO(you): idempotency: same (customer_id, Idempotency-Key) returns the
    #            first order, never creates a second one.
    # TODO(you): decide whether a missing Idempotency-Key is an error.
    raise HTTPException(status_code=501, detail="Not implemented")


@router.post("/{id}/status")
def change_status(id: int):
    # TODO(you): state machine: only legal transitions
    #            PLACED -> ACCEPTED -> READY -> PICKED_UP -> DELIVERED, plus cancellation rules.
    # TODO(you): which role may make which transition.
    # TODO(you): READY must enqueue a DISPATCH job (never dispatch inside this request).
    raise HTTPException(status_code=501, detail="Not implemented")


@router.get("/{id}")
def get_order(id: int):
    # TODO(you): auth + ownership check. Response must include id, status, total.
    raise HTTPException(status_code=501, detail="Not implemented")
