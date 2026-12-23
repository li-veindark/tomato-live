"""Test hook used by the graders. Path is exact from BRIEF.md."""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/actors")
def create_actors():
    # TODO(you): only works when settings.eval_enabled is true.
    # TODO(you): create riders, restaurants, customers near {"lat", "lng"} with
    #            rider_capacity, and return their ids and tokens (shape in BRIEF.md).
    raise HTTPException(status_code=501, detail="Not implemented")
