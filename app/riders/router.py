"""Rider endpoints. Paths are exact from BRIEF.md (":id" is "{id}", ":offerId" is "{offerId}")."""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/riders", tags=["riders"])


@router.post("/{id}/location")
def post_location(id: int):
    # TODO(you): auth (that rider only), validate lat/lng.
    # TODO(you): store the ping efficiently (M3) and publish it for tracking (M5).
    raise HTTPException(status_code=501, detail="Not implemented")


@router.get("/{id}/offers")
def list_offers(id: int):
    # TODO(you): test hook. Return {"offers": [{"offer_id", "order_id"}]} for this rider.
    raise HTTPException(status_code=501, detail="Not implemented")


@router.post("/{id}/offers/{offerId}/accept")
def accept_offer(id: int, offerId: int):  # noqa: N803 (name kept exact from the brief)
    # TODO(you): accept (M4): safe under races, respects capacity,
    #            rejects an offer that expired or was already taken.
    raise HTTPException(status_code=501, detail="Not implemented")
