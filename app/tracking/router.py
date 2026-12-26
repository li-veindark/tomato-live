"""Live tracking stream. Path is exact from BRIEF.md; it lives under /api/orders."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from app.auth.dependencies import get_current_user
from app.db import get_db
from app.orders.schemas import DbId
from app.orders.service import get_order_for_user
from app.tracking.service import event_stream


router = APIRouter(prefix="/api/orders", tags=["tracking"])


@router.get("/{order_id}/track")
def track_order(order_id: DbId, user=Depends(get_current_user), db=Depends(get_db)):
    get_order_for_user(db, order_id, user)
    db.close()
    return StreamingResponse(event_stream(order_id), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})
