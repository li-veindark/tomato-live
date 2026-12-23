"""Live tracking stream. Path is exact from BRIEF.md; it lives under /api/orders."""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/orders", tags=["tracking"])


@router.get("/{id}/track")
def track_order(id: int):
    # TODO(you): auth (the order's customer). Stream rider location, status and ETA
    #            in real time (M5). SSE, or a WebSocket documented in the README.
    raise HTTPException(status_code=501, detail="Not implemented")
