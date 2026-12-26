"""Rider endpoints. Paths are exact from BRIEF.md (":id" is "{id}", ":offerId" is "{offerId}")."""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field

from app.auth.dependencies import require_role
from app.db import get_db
from app.orders.schemas import DbId
from app.riders import service

router = APIRouter(prefix="/api/riders", tags=["riders"])

class LocationIn(BaseModel):
    lat: float = Field(ge=-85, le=85)
    lng: float = Field(ge=-180, le=180)


def check_is_me(rider_id, user):
    if user.id != rider_id:
        raise HTTPException(status_code=403, detail="This is not your rider account")


@router.post("/{rider_id}/location")
def post_location(rider_id: DbId, body: LocationIn, user=Depends(require_role("RIDER"))):
    check_is_me(rider_id, user)
    service.save_location(rider_id, body.lat, body.lng)
    return {"status": "ok"}
    


@router.get("/{rider_id}/offers")
def list_offers(rider_id: DbId, user=Depends(require_role("RIDER")), db=Depends(get_db)):
    check_is_me(rider_id, user)
    return {"offers": service.get_open_offers(db, rider_id)}


@router.post("/{rider_id}/offers/{offerId}/accept")
def accept_offer(id: int, offerId: int):  # noqa: N803 (name kept exact from the brief)
    # TODO(you): accept (M4): safe under races, respects capacity,
    #            rejects an offer that expired or was already taken.
    raise HTTPException(status_code=501, detail="Not implemented")
