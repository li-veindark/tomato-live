"""Rider endpoints. Paths are exact from BRIEF.md (":id" is "{id}", ":offerId" is "{offerId}")."""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from app.auth.dependencies import require_role
from app.db import get_db
from app.orders.schemas import DbId, OrderOut
from app.models import Order, OrderStatus
from app.riders import service
from app.dispatch import service as dispatch_service
from app.tracking.service import publish_update


router = APIRouter(prefix="/api/riders", tags=["riders"])

class LocationIn(BaseModel):
    lat: float = Field(ge=-85, le=85)
    lng: float = Field(ge=-180, le=180)


def check_is_me(rider_id, user):
    if user.id != rider_id:
        raise HTTPException(status_code=403, detail="This is not your rider account")


@router.post("/{rider_id}/location")
def post_location(rider_id: DbId, body: LocationIn, user=Depends(require_role("RIDER")), db=Depends(get_db)):
    check_is_me(rider_id, user)
    service.save_location(rider_id, body.lat, body.lng)

    orders = db.scalars(select(Order).where(
    Order.rider_id == rider_id,
    Order.status.in_([OrderStatus.READY, OrderStatus.PICKED_UP]),)).all()
    for order in orders:
        publish_update(db, order)
    return {"status": "ok"}
    


@router.get("/{rider_id}/offers")
def list_offers(rider_id: DbId, user=Depends(require_role("RIDER")), db=Depends(get_db)):
    check_is_me(rider_id, user)
    return {"offers": service.get_open_offers(db, rider_id)}


@router.post("/{rider_id}/offers/{offer_id}/accept", response_model=OrderOut)
def accept_offer(rider_id: DbId, offer_id: DbId, user = Depends(require_role("RIDER")), db=Depends(get_db)):  
    check_is_me(rider_id, user)
    return dispatch_service.accept_offer(db, rider_id, offer_id)
