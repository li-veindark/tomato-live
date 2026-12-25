"""Order endpoints. Paths are exact from BRIEF.md (":id" is written "{id}")."""

from fastapi import APIRouter, Depends, Header, HTTPException

from app.auth.dependencies import get_current_user, require_role
from app.db import get_db
from app.orders import service
from app.orders.schemas import DbId, OrderCreate, OrderOut

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("", response_model=OrderOut, status_code=201)
def place_order(
    body: OrderCreate,
    idempotency_key: str = Header(min_length=1, max_length=255),
    user=Depends(require_role("CUSTOMER")),
    db=Depends(get_db),
):
    return service.place_order(db, user.id, idempotency_key, body)


@router.post("/{id}/status")
def change_status(id: int):
    # TODO(you): state machine: only legal transitions
    #            PLACED -> ACCEPTED -> READY -> PICKED_UP -> DELIVERED, plus cancellation rules.
    # TODO(you): which role may make which transition.
    # TODO(you): READY must enqueue a DISPATCH job (never dispatch inside this request).
    raise HTTPException(status_code=501, detail="Not implemented")


@router.get("/{order_id}", response_model=OrderOut)
def get_order(order_id: DbId, user=Depends(get_current_user), db=Depends(get_db)):
    return service.get_order_for_user(db, order_id, user)
