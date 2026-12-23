"""AI support endpoint. Path is exact from BRIEF.md."""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/support", tags=["support"])


@router.post("/ask")
def ask():
    # TODO(you): answer "where is my order?" / "why is it late?" from real order
    #            data through tool calls, never inventing a status (M7).
    raise HTTPException(status_code=501, detail="Not implemented")
